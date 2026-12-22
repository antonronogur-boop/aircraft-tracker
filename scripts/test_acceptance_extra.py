# -*- coding: utf-8 -*-
"""AT-11, AT-20, AT-28 (collector part), AT-29 (whole edition).
  AT_P00_EXPORT=<export dir> python scripts/test_acceptance_extra.py"""
import hashlib
import json
import os
import sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.environ.setdefault("SUPABASE_URL", "https://offline.invalid")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "offline-test-key")
import ac_state as S  # noqa: E402
FAILS = []


def check(at, label, ok, extra=""):
    print("  {} {} {}{}".format("ok  " if ok else "FAIL", at, label, "" if ok else "  — " + str(extra)[:300]))
    if not ok:
        FAILS.append(at)


ev = lambda c, r=None: {"created_at": c, "reviewed_at": r}
r = S.reconcile_base({"events_this_week": 10, "collection_health": {"new_confirmations_of_older_events": 3}},
                     [ev("2030-01-01")] * 5 + [ev("2030-01-09")] * 2, [ev("2030-01-01", "2030-01-10"), ev("2030-01-01", "2030-01-02")], "2030-01-08")
check("AT-11", "published 10 = 7 today: 3 older evidence, 1 rejected, 2 late, remainder named",
      (r["published"], r["recomputed"], r["older_evidence"], r["rejected_since"], r["arrived_since"], r["unexplained"]) == (10, 7, 3, 1, 2, -1)
      and "not used as a trend" in r["note"], r)
C = {"swe": {"country_id": "swe", "name": "Sweden"}, "hun": {"country_id": "hun", "name": "Hungary"}}
hu = lambda **k: dict({"country_id": "hun", "counterparty_country_id": None, "summary": "The base at Kecskemet held an open day for its pilots."}, **k)
check("AT-20", "purely Hungarian item leaves the products", S.domestic_hungarian(hu(), C))
check("AT-20", "a foreign Gripen programme stays", not S.domestic_hungarian(dict(hu(), country_id="swe"), C))
check("AT-20", "an international matter with a Hungarian party stays", not S.domestic_hungarian(hu(counterparty_country_id="swe"), C)
      and not S.domestic_hungarian(hu(summary="Hungary took over NATO air policing over Slovenia."), C))

eds = [{"week_label": "2030-W01", "payload": {"developments": [{"title": "One fighter lost", "event_ids": [5], "country_ids": ["aaa"]}]}},
       {"week_label": "2030-W02", "payload": {"developments": [{"title": "Other item", "event_ids": [6]}]}}]
late = [{"event_id": 9, "evidence_kind": "correction", "same_incident_as": 5, "summary": "The aircraft returned to base."},
        {"event_id": 10, "evidence_kind": "new_event", "same_incident_as": 6, "summary": "x"}]
got = S.published_corrections(late, eds)
check("AT-16", "a late refutation names the edition, what it stated and what is reported now; nothing else is touched",
      len(got) == 1 and (got[0]["week"], got[0]["stated"], got[0]["now"]) == ("2030-W01", "One fighter lost", "The aircraft returned to base.")
      and eds[0]["payload"]["developments"][0]["title"] == "One fighter lost", got)
import ac_employment as M  # noqa: E402
u = lambda s, p: M.clean({"record_kind": "employment", "context": "combat_use", "incident_key": "k", "use_status": s, "published_at": p,
                          "event_start": "2030-01-02", "summary": "A base was struck by drones.", "side": "third"})[0]
check("AT-16", "a use confirmed first and refuted later is shown as disputed", M.merge_incidents([
      u("independently_confirmed", "2030-01-03"), u("disputed", "2030-01-05")])[0]["use_status"] == "disputed")
check("AT-16", "a claim disputed first and then proven independently is confirmed", M.merge_incidents([
      u("disputed", "2030-01-03"), u("independently_confirmed", "2030-01-05")])[0]["use_status"] == "independently_confirmed")

want = ("blr bgr cze hun pol mda rou rus svk ukr dnk est fin isl irl lva ltu nor swe gbr alb and bih hrv grc vat ita mlt mne mkd prt smr srb "
        "svn esp aut bel fra deu lie lux mco nld che cyp tur geo arm aze kaz xkx").split()
plan = {c["country_id"]: c for c in json.load(open(HERE.parent / "config" / "source_plan.json", encoding="utf-8"))["countries"]}
check("AT-25", "51 of 51 countries are in the plan; every one without two channels carries its gap",
      sorted(plan) == sorted(want) and all(c["status"] == "ready" or c["gap"] for c in plan.values()), sorted(set(want) - set(plan)))
check("AT-25", "no country counts as covered on a site without readable items", all(
      c["primary"] or c["control"] for c in plan.values() if c["status"] != "open") and all(
      s["_measured"]["entries"] > 0 and s["_measured"]["sample"] for s in json.load(open(
          HERE.parent / "config" / "source_expansion_p1.json", encoding="utf-8"))["sources"]))

import collect_rss as K  # noqa: E402
import supabase_client as db  # noqa: E402
store, runs = {}, []


class F(object):
    def __init__(self, n):
        self.entries = [{"title": "F-16 order {}".format(i), "link": "https://s{}/{}".format(n, i), "summary": "Order for F-16 fighters."} for i in range(3)]


def feed(u):
    if u == "bad":
        raise OSError("connection refused")
    return F(u)


K.fetch_feed, K.time.sleep, K.apply_feed_url_fixes = feed, lambda s: None, lambda: 0
db.select = lambda t, p=None: [] if t != "ac_sources" else [{"source_id": u, "source_name": u, "rss_url": u, "language": "en"} for u in ("a", "bad", "b")]
db.start_run = lambda n: n
db.finish_run = lambda run, status, **k: runs.append((status, k.get("details")))


def put(t, rows, col):
    for x in rows:
        store.setdefault(x[col], x)


db.insert_ignore_duplicates = put
K.main()
n1 = len(store)
K.main()        # restart: the same feeds again
check("AT-28", "one failed source, the other two collected; the failure is on record",
      n1 == 6 and runs[0][0] == "success" and runs[0][1]["sources_failed"] == ["bad"], runs[0])
check("AT-28", "a restarted run duplicates nothing", len(store) == 6)

D = os.environ.get("AT_P00_EXPORT")
if D:
    import rebuild_week as B
    for w in ("2026-W47", "2026-W48", "2026-W49", "2026-W50", "2026-W51"):
        h = []
        for _ in range(2):
            _pub, p = B.rebuild(D, w)
            h.append(hashlib.sha256(json.dumps(p, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")).hexdigest())
        b = p["command_brief"]
        src = {x["id"]: x for x in b["page5"]["sources"]}
        bad = []
        for x in b["page1"]["primary"] + [dict(y, refs=[y["ref"]]) for y in b["page2"]["rows"]]:
            ds = [d for d in p["developments"] if d.get("ref") in (x.get("refs") or [])]
            n = len({src[i]["lineage"] for i in x["sources"]})
            # a smaller count is allowed only where the brief marks the rest as context
            if len(ds) == 1 and ds[0].get("independent_lineages") != n and not (n < ds[0]["independent_lineages"] and x.get("context_sources")):
                bad.append((ds[0]["title"][:40], ds[0].get("independent_lineages"), n))
        check("AT-03", w + ": report and Command Brief count the same origins per item", not bad, bad)
        check("AT-29", w + ": same records, rules and stored model output give the same three products", h[0] == h[1], h)
    reps = {r["week_label"]: r for r in json.load(open(os.path.join(D, "reports_w46_w51.json"), encoding="utf-8"))}
    E = json.load(open(os.path.join(D, "events_recent.json"), encoding="utf-8"))
    import ac_intel
    from datetime import date
    for w, pub in (("2026-W46", 60), ("2026-W47", 111), ("2026-W48", 60), ("2026-W49", 119), ("2026-W50", 73)):
        q = reps[w]
        inw = [e for e in E if ac_intel.effective_day(e) and date.fromisoformat(q["period_start"]) <= ac_intel.effective_day(e).date()
               <= date.fromisoformat(q["period_end"])]
        x = S.reconcile_base(q["payload"]["stats"], [e for e in inw if e["review_status"] != "rejected"],
                             [e for e in inw if e["review_status"] == "rejected"], q["generated_at"])
        ok = x["published"] == pub and x["published"] - x["older_evidence"] - x["rejected_since"] + x["arrived_since"] + x["unexplained"] == x["recomputed"]
        check("AT-11", "{}: {} published, {} by date now = -{} older evidence -{} rejected +{} late {:+d} unknown".format(
            w, pub, x["recomputed"], x["older_evidence"], x["rejected_since"], x["arrived_since"], x["unexplained"]), ok, x)
else:
    print("  [skip] AT-29 and AT-11 on real weeks: AT_P00_EXPORT not set")
print("\n{} — acceptance extra ({} failure(s))".format("FAIL" if FAILS else "PASS", len(FAILS)))
sys.exit(1 if FAILS else 0)
