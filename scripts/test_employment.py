# -*- coding: utf-8 -*-
"""P1.1 / P1.2 — AT-19 (scope), AT-21, AT-22, AT-23, AT-24 and the pilot week.
Synthetic cases carry no real incident; the pilot numbers are the issuers' own."""
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.environ.setdefault("SUPABASE_URL", "https://offline.invalid")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "offline-test-key")
import ac_employment as E  # noqa: E402
import employment_extract as X  # noqa: E402

FAILS = []


def check(at, label, ok, extra=""):
    print("  {} {} {}{}".format("ok  " if ok else "FAIL", at, label, "" if ok else "  — " + str(extra)[:300]))
    if not ok:
        FAILS.append(at)


def use(**k):
    base = {"record_kind": "employment", "context": "combat_use", "role": "strike", "equipment": "one-way attack drone",
            "equipment_level": "category", "use_status": "confirmed_by_operator", "result_status": "none_stated",
            "event_start": "2030-01-02", "summary": "State A used one-way attack drones against an airfield in State B.",
            "side": "third", "country_id": "aaa", "article_id": "x"}
    return dict(base, **k)


def tally(day, side="ukr", n=100, unit="U", **k):
    return dict({"record_kind": "daily_tally", "side": side, "issuer": "I-" + side, "window": "overnight", "report_day": day,
                 "published_at": day, "article_id": "{}-{}".format(side, day),
                 "tally": {"unit": unit, "launched": n, "launched_jet": n // 2, "neutralised_combined": n - 20}}, **k)


W = E.week_days("2030-01-02", "2030-01-08")

print("\nAT-21  demonstration, exercise, proven use, unproven result")
r, n = E.clean(use(context="demonstration", result_status="confirmed", result="destroyed the target",
                   summary="The aircraft relayed data in a trial. It was the first combat use of the relay."))
check("AT-21", "a trial keeps the function, loses the combat result and the 'first' claim",
      r["result_status"] == "none_stated" and r["result"] == "" and r["summary"] == "The aircraft relayed data in a trial.", (r, n))
r, _ = E.clean(use(type_id="mq-9", equipment_level="category"))
check("AT-21", "unproven subtype dropped, proven category kept", r and r["type_id"] is None and r["equipment"] == "one-way attack drone", r)
r, n = E.clean(use(summary="State A used glide bombs against the airfield, for the first time in this war."))
check("AT-21", "the use stays when only the priority claim is unproven",
      r and "first" not in r["summary"].lower() and r["summary"].startswith("State A used glide bombs"), r)
ch = E.build([use(incident_key="a", context="demonstration"), use(incident_key="b", context="exercise"), use(incident_key="c", use_status="claimed",
              result_status="claimed", result="hit")], W[0], W[-1])
v = {x["id"]: x for x in ch["other_uses"]}
check("AT-21", "three environments stay three, each with its own limit",
      len({x["context"] for x in v.values()}) == 3 and "operational clearance" in v["a"]["limit"] and "combat performance" in v["b"]["limit"]
      and "not independently confirmed" in v["c"]["limit"], v)

print("\nAT-22  one night, two updates, one weekly summary")
rec = [tally(W[2], n=50, published_at=W[2] + "T07:00"), tally(W[2], n=60, published_at=W[2] + "T09:00", article_id="u2"),
       tally(W[2], n=70, published_at=W[2] + "T12:00", article_id="u3"),
       tally(W[6], n=700, window="weekly", article_id="week")] + [tally(d) for d in W if d != W[2]]
s = E.side_week(E.tally_versions([E.clean(x)[0] for x in rec]), "ukr", W)
check("AT-22", "the last version counts once, the weekly summary is not added",
      s["complete"] and s["total"]["launched"] == 670 and s["days_covered"] == 7, s.get("total"))
check("AT-22", "all versions of the night stay traceable", [d for d in s["daily"] if d["day"] == W[2]][0]["article_ids"] == ["ukr-" + W[2], "u2", "u3"], s["daily"])
m = E.merge_incidents([E.clean(use(incident_key="n", article_id=a, published_at=p, event_start=e))[0] for a, p, e in (
    ("1", "2030-01-03", "2030-01-02"), ("2", "2030-01-04", "2030-01-02"), ("3", "2030-01-08", "2030-01-03"))])
check("AT-22", "one use, three reports, the original day kept", len(m) == 1 and m[0]["reports"] == 3 and m[0]["event_start"] == "2030-01-02", m)

print("\nAT-23  six days of seven, combined category")
ch = E.build([tally(d) for d in W[:6]] + [tally(d, "rus") for d in W], W[0], W[-1])
check("AT-23", "missing day: no weekly total, no share, a ticket for the day",
      "total" not in ch["ukr"] and ch["state"] == "partial" and ch["tickets"] == [{"day": W[6], "side": "ukr", "action": "find the missing daily report"}]
      and "6 of 7" in ch["text"][0] and not any("%" in t for t in ch["text"]), (ch["text"], ch["tickets"]))
ch = E.build([tally(d) for d in W] + [tally(d, "rus") for d in W], W[0], W[-1], [tally(d) for d in E.week_days("2029-12-26", "2029-12-31")])
txt = " ".join(ch["text"] + ch["text_rus"] + ch["limits"])
check("AT-23", "combined figure: no shoot-down count or rate is formed",
      ch["ukr"]["separate_shootdowns"] is False and "shot down or suppressed, in one combined figure" in txt and "No interception rate" in txt, txt)
check("AT-23", "an incomplete week before gives no comparison", "the week before" not in txt and ch["ukr"]["prior"] is None, txt)
mixed = E.build([tally(d, unit="U" if i < 3 else "V") for i, d in enumerate(W)], W[0], W[-1])
check("AT-23", "changed categories are not summed", "total" not in mixed["ukr"] and "categories" in mixed["ukr"]["not_summed"], mixed["ukr"])

print("\nAT-24  quiet checked week, then a week without sources")
quiet = E.build([tally(d, n=0) for d in W] + [tally(d, "rus", n=0) for d in W], W[0], W[-1])
gone = E.build([], W[0], W[-1])
check("AT-24", "two different internal states", quiet["state"] == "covered_no_releasable_item" and gone["state"] == "not_collected", (quiet["state"], gone["state"]))
both = " ".join(sum((c["text"] + c["text_rus"] + c["limits"] for c in (quiet, gone)), []))
check("AT-24", "neither claims an unchanged situation", not any(w in both.lower() for w in ("no change", "unchanged", "quiet", "calm")), both)

print("\nExtraction rows")
rows = X.rows([{"record_kind": "employment", "context": "air_policing", "operator_country": "Poland", "role": "air_policing", "equipment": "F-16",
                "equipment_level": "category", "event_start": "2030-01-02", "issuer": "I", "side": "third", "use_status": "confirmed_by_operator",
                "result_status": "none_stated", "summary": "Poland scrambled fighters."}, {"record_kind": "employment", "summary": "x"}, "junk"],
              {"article_id": "a1", "publish_date": "2030-01-02"}, lambda c: {"Poland": "pol"}.get(c), lambda t: "f-16")
check("P1.1", "pending, hashed, type only when evidenced, unusable output dropped",
      len(rows) == 1 and rows[0]["review_status"] == "pending" and rows[0]["type_id"] is None and len(rows[0]["record_hash"]) == 64
      and rows[0]["incident_key"] == "pol-air_policing-air_policing-2030-01-02", rows)
two = X.rows([dict(use(), operator_country="Poland", location=p) for p in ("North base", "South base", None)], {"article_id": "a"},
             lambda c: "pol", lambda t: None)
check("P1.1", "two uses on one day stay two; no place, no merging key",
      len({r.get("incident_key") for r in two}) == 3 and "incident_key" not in two[2], [r.get("incident_key") for r in two])

arts = [{"title": t, "collected_date": "2030-01-0{}".format(i)} for i, t in enumerate((
    "Ministry opens a new barracks", "Romanian F-16s scrambled after drones near the border",
    "Повітряні Сили: вночі збито та подавлено 134 ворожі БПЛА", "Силы ПВО за ночь сбили 122 украинских беспилотника"), 1)]
got = [a["title"][:12] for a in X.ordered(arts)]
check("P1.2", "daily counts are read first, in either language; barracks news is not read",
      len(got) == 3 and set(got[:2]) == {"Повітряні Си", "Силы ПВО за "} and got[2].startswith("Romanian"), got)

two = X.rows([{"record_kind": "daily_tally", "side": "ukr", "issuer": "Air Force Command", "report_day": "2030-01-02", "window_kind": "overnight",
               "tally": {"unit": "cruise missiles", "launched": 25, "neutralised_combined": 24}},
              {"record_kind": "daily_tally", "side": "ukr", "issuer": "Air Force Command", "report_day": "2030-01-02", "window_kind": "overnight",
               "tally": {"unit": "Shahed-type UAVs", "launched": 123, "neutralised_combined": 92}}], {"article_id": "a"}, lambda c: None, lambda t: None)
check("P1.2", "drones and missiles of one report become one count, not mixed", len(two) == 1 and two[0]["tally"]["launched"] == 123
      and two[0]["tally"]["missiles_launched"] == 25 and two[0]["tally"]["missiles_neutralised"] == 24, two)
mix = [tally(d, unit=u, issuer=i) for d, u, i in zip(W, ("strike UAVs (Shahed-type)", "ворожі БпЛА", "enemy UAVs", "Shahed drones", "БпЛА", "UAV", "drones"),
       ("Ukrainian Air Force", "Командування Повітряних сил ЗСУ", "Air Force of Ukraine") * 3)]
mix += [tally(W[3], n=9999, unit="UAVs", issuer="General Staff of Ukraine", article_id="gs")]
s = E.side_week(E.tally_versions([E.clean(x)[0] for x in mix]), "ukr", W)
check("P1.2", "the same series in changing words and languages is one series; another issuer's figure stays out",
      s["complete"] and s["total"]["launched"] == 700, (s.get("not_summed"), s.get("total")))

print("\nAT-25  official news page without a feed")
import page_reader as PR  # noqa: E402
page = """<nav><a href="/en/news/menu-item-that-is-long-enough-to-pass">Menu entry that is long enough here</a></nav>
<div>12.03.2030 <a href="/en/news/two-fighters-scrambled">Two fighters scrambled from the northern air base</a></div>
<a href="/en/news/second-item-of-the-day">Second article of the day with a real title</a>
<a href="/en/news/third-item-of-the-day"><img alt=""><h3>Third article of the day &amp; its title</h3></a>
<a href="https://other.example/x/long-path-to-somewhere">Another site is never followed from here</a><a href="/en/news/">More</a>"""
e = PR.entries(page, "https://mod.example/en/news")
check("AT-25", "articles of the page only: no menu, no other site; date read", [x["link"][-12:] for x in e] == ["rs-scrambled", "m-of-the-day", "m-of-the-day"]
      and e[0]["published"] == "2030-03-12" and e[2]["title"].endswith("& its title"), e)
PR.fetch = lambda u, timeout=25: (u, "<html><body>Under construction</body></html>")
try:
    PR.read("https://mod.example/en/news")
    failed = False
except ValueError:
    failed = True
import collect_rss as C  # noqa: E402
n, sk, stt = C.collect_source({"source_id": "Z", "rss_url": "page:https://mod.example/en/news", "language": "en"}, set())
check("AT-25", "an empty page with HTTP 200 is a failed source, not a covered one", failed and n == 0 and stt["ok"] is False and "without article links" in stt["error"], stt)

print("\nPilot: 9-15 December 2026")
P = json.load(open(HERE / "fixtures" / "employment" / "pilot_w50_w51.json", encoding="utf-8"))
day = lambda x: x.get("report_day") or x["event_start"]
ch = E.build([x for x in P["records"] if "2026-12-09" <= day(x) <= "2026-12-15"], "2026-12-09", "2026-12-15",
             [x for x in P["records"] if day(x) < "2026-12-09"], [], {})
check("P1.2", "both sides, seven of seven days", ch["state"] == "covered" and ch["days_checked_both"] == 7, ch["log"])
check("P1.2", "totals equal the daily figures", ch["ukr"]["total"]["launched"] == sum((76, 105, 158, 151, 105, 123, 131)) == 849
      and ch["ukr"]["total"]["launched_jet"] == sum((76, 87, 107, 86, 98, 99, 102)) and ch["rus"]["total"]["neutralised_combined"] == 1910)
ids = {a["article_id"] for a in P["articles"]}
check("P1.2", "every figure has its page", all(a in ids for a in E.article_ids(ch)) and all(a["url"].startswith("https://") for a in P["articles"]))
check("P1.2", "left-out claims are on record", len(P["_left_out"]) >= 3)

print("\n{} — employment ({} failure(s))".format("FAIL" if FAILS else "PASS", len(FAILS)))
sys.exit(1 if FAILS else 0)
