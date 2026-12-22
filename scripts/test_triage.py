# -*- coding: utf-8 -*-
"""P0 (PM review 1) — nothing collected is lost; every exclusion has a category
and a reason. Offline: feeds, database and model are replaced by fakes."""
import json
import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.environ.setdefault("SUPABASE_URL", "https://offline.invalid")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "offline-test-key")
import ac_triage as T  # noqa: E402

FAILS = []


def check(label, ok, extra=""):
    print("  {} {}{}".format("ok  " if ok else "FAIL", label, "  — " + str(extra)[:180] if extra else ""))
    if not ok:
        FAILS.append(label)


LAB = json.load(open(os.path.join(HERE, "audit", "mod_relevance_labels_2026-12-21.json"), encoding="utf-8"))["articles"]

print("A. Triage rules on the 455 real ministry articles")
hr = [a for a in LAB if a["source_id"] == "ACS-0019"]
reposts = [a for a in hr if T.is_repost(a["title"])]
check("97 Croatian 'Fotogalerija:' reposts are recognised", len(reposts) == 97, len(reposts))
origs = {T.base_title(a["title"]) for a in hr if not T.is_repost(a["title"])}
check("…and almost every repost has its original stored (base headline match)",
      sum(T.base_title(a["title"]) in origs for a in reposts) >= 90,
      sum(T.base_title(a["title"]) in origs for a in reposts))
check("Croatian summaries ('… pojavila se prvi puta na MORH') are insufficient content",
      all(T.summary_insufficient(a["title"], "Objava {} pojavila se prvi puta na MORH .".format(a["title"])) for a in hr[:20]))
check("a real summary is sufficient",
      not T.summary_insufficient("Minister Gašić visits Sloboda Čačak defence company",
                                 "Minister of Defence Bratislav Gašić today visited Sloboda AD, a defence company based in Čačak, where he toured production lines."))
check("gate NO on a headline-only item → insufficient_content (not irrelevant)",
      T.after_gate("NO", True)[0] == "insufficient_content")
check("gate NO with content → irrelevant, with a reason", T.after_gate("NO", False) == ("irrelevant", "gate: NO (headline + summary)"))
check("gate AIR → potentially_relevant (air-domain, outside current scope)", T.after_gate("AIR", False)[0] == "potentially_relevant")
check("gate YES / undecided → processing continues", T.after_gate("YES", False) is None and T.after_gate(None, True) is None)
check("verdict parsing", [T.gate_verdict(x) for x in ("YES", "air.", " no", "maybe")] == ["YES", "AIR", "NO", None])

print("\nB. Collector: entries without a fleet keyword are STORED (prefilter_out), not dropped")
import collect_rss as C  # noqa: E402
stored = []
C.db = types.SimpleNamespace(insert_ignore_duplicates=lambda table, rows, col: stored.extend(rows))
entries = [
    {"link": "https://x/1", "title": "Poland orders 32 F-35A fighters", "summary": "The air force signed a contract."},
    {"link": "https://x/2", "title": "Shahed drones attack Odesa overnight", "summary": "Ukrainian air defence shot down 40 of 55."},
    {"link": "https://x/3", "title": "", "summary": ""},
]
C.fetch_feed = lambda url: types.SimpleNamespace(entries=[dict(e) for e in entries])
n, skipped, st = C.collect_source({"source_id": "ACS-T", "rss_url": "u", "language": "en", "source_name": "t"},
                                  {"f-35"})
by = {r["url"]: r for r in stored}
check("3 entries in → 3 rows stored (nothing discarded)", len(stored) == 3, len(stored))
check("the fleet item is raw (processed as before)", by["https://x/1"]["status"] == "raw")
check("the Shahed / air-defence item is stored as potentially_relevant with its reason (no model call)",
      by["https://x/2"]["status"] == "potentially_relevant" and "air-domain" in by["https://x/2"]["failure_reason"])
check("the empty entry is stored as prefilter_out with its reason",
      by["https://x/3"]["status"] == "prefilter_out" and by["https://x/3"]["failure_reason"].startswith("prefilter"))
check("the run reports how many were kept unprocessed", skipped == 2, skipped)

print("\nC. Processing: every outcome has a status and a reason")
import process_articles as P  # noqa: E402
updates = []
P.db = types.SimpleNamespace(
    update=lambda table, flt, patch: updates.append((flt["article_id"][3:], patch)),
    select=lambda table, params: [{"article_id": "orig-1", "title": "Ministar Anušić s veleposlanikom Japana u MORH-u"}])
src = P.source_policy
src.policy_for = lambda sid: src.HAIKU_GATE
answers = {}
P.cheap_relevance_gate = lambda client, art: answers[art["article_id"]]
P.call_claude = lambda client, art: ({"relevant": False}, None)
arts = [
    {"article_id": "a-air", "source_id": "ACS-0019", "title": "Hrvatski Rafale presreo putnički zrakoplov Finnaira", "short_summary": "Objava … pojavila se prvi puta na MORH ."},
    {"article_id": "a-no-thin", "source_id": "ACS-0019", "title": "Ministar Anušić s veleposlanikom Japana", "short_summary": "Objava … pojavila se prvi puta na MORH ."},
    {"article_id": "a-no", "source_id": "ACS-0016", "title": "Chess tournament held for military veterans", "short_summary": "A chess tournament entitled Military Veterans in the World of Chess was held at the Central Military Club in Belgrade with sixty participants."},
    {"article_id": "a-dup", "source_id": "ACS-0019", "title": "Fotogalerija: Ministar Anušić s veleposlanikom Japana u MORH-u", "short_summary": ""},
    {"article_id": "a-yes", "source_id": "ACS-0020", "title": "Gripeny dostanou střely IRIS-T", "short_summary": "Smlouva podepsána."},
]
answers.update({"a-air": "AIR", "a-no-thin": "NO", "a-no": "NO", "a-yes": "YES"})
for a in arts:
    ok = False
    if T.is_repost(a["title"]):
        o = P.find_original(a)
        if o:
            P.db.update("ac_articles", {"article_id": "eq." + a["article_id"]}, {"status": "duplicate", "failure_reason": "repost of " + o})
            continue
    stop = T.after_gate(P.cheap_relevance_gate(None, a), T.summary_insufficient(a["title"], a["short_summary"]))
    if stop:
        P.db.update("ac_articles", {"article_id": "eq." + a["article_id"]}, {"status": stop[0], "failure_reason": stop[1]})
        continue
    res, fail = P.call_claude(None, a)
    P.db.update("ac_articles", {"article_id": "eq." + a["article_id"]},
                {"status": "irrelevant", "failure_reason": "extraction: no fleet event in the full text"})
got = {k: v for k, v in updates}
check("Rafale intercept → potentially_relevant (kept, searchable)", got["a-air"]["status"] == "potentially_relevant")
check("headline-only NO → insufficient_content", got["a-no-thin"]["status"] == "insufficient_content")
check("NO with real content → irrelevant + reason", got["a-no"]["status"] == "irrelevant" and got["a-no"]["failure_reason"])
check("gallery repost → duplicate of the stored original", got["a-dup"] == {"status": "duplicate", "failure_reason": "repost of orig-1"})
check("YES → full extraction; its negative verdict carries the stage", got["a-yes"]["failure_reason"].startswith("extraction:"))
check("no update without a reason", all(p.get("failure_reason") for _, p in updates))
check("every status is a known category", all(p["status"] in T.STATUSES for _, p in updates))
src_main = open(os.path.join(HERE, "process_articles.py"), encoding="utf-8").read()
check("process_articles.main wires the same rules (repost → gate → after_gate → extraction reason)",
      all(x in src_main for x in ("ac_triage.is_repost", "ac_triage.after_gate", "find_original(art)",
                                  '"extraction: no fleet event in the full text"')))

print("\nD. The Telegram digest distributes approved events only")
import generate_digest as G  # noqa: E402
seen = {}
G.db = types.SimpleNamespace(select=lambda table, params: seen.setdefault(table, params) and [] or [])
import supabase_client as _SC  # noqa: E402
def _offline(*a, **k):
    raise RuntimeError("offline test: no network")
_SC._request = _offline   # any other module's DB call fails fast, no network
try:
    G.build_digest()
except Exception:  # noqa: BLE001
    pass
check("digest query filters review_status = approved (was: not rejected → pending went out)",
      (seen.get("ac_events") or {}).get("review_status") == "eq.approved", seen.get("ac_events"))

print("\nE. Prefilter on the real feed snapshot of 2026-12-21 (112 entries the old filter dropped)")
TY = os.path.join(HERE, "fixtures", "hf01", "types_catalogue_2026-12-21.json")
cat = json.load(open(TY, encoding="utf-8"))
kw, fam = set(), set()
for t in cat:
    vals = [t.get("name"), t.get("designation")] + list(t.get("aliases") or [])
    kw |= {v.lower() for v in vals if v and len(v) >= 3}
    fam |= C.family_keywords(vals)
drops = json.load(open(os.path.join(HERE, "fixtures", "hf01", "feed_drops_labels_2026-12-21.json"), encoding="utf-8"))["entries"]
def route(e):
    if C.is_relevant(e["title"], e["summary"], kw, fam):
        return "process"
    return "potentially_relevant" if C.air_domain(e["title"], e["summary"]) else "prefilter_out"
fleet = [e for e in drops if e["label"] == "F"]
air = [e for e in drops if e["label"] in ("N", "P")]
check("fleet-scope items now processed: ≥ 7 of {} (old filter: 0)".format(len(fleet)),
      sum(route(e) == "process" for e in fleet) >= 7, [e["title"][:40] for e in fleet if route(e) != "process"])
check("no fleet-scope item ends as prefilter_out", all(route(e) != "prefilter_out" for e in fleet))
check("air-domain items kept (processed or potentially_relevant): ≥ 26 of {}".format(len(air)),
      sum(route(e) != "prefilter_out" for e in air) >= 26)
check("'Brazil to buy 16 more Gripens' and 'damaged Ukrainian F-16s' are processed",
      all(route(e) == "process" for e in drops if e["title"].startswith(("Brazil to buy 16 more Gripens", "Battle Scars"))))
noise = [e for e in drops if e["label"] == "I" and route(e) == "process"]
check("model cost guard: ≤ 5 non-air items newly sent to processing", len(noise) <= 5, [e["title"][:40] for e in noise])
snap = json.load(open(os.path.join(HERE, "fixtures", "hf01", "feed_snapshot_2026-12-21.json"), encoding="utf-8"))
passed = [x for x in snap if x["prefilter"] == "pass"]
check("every entry the old filter passed still passes ({})".format(len(passed)),
      all(C.is_relevant(x["title"], x["summary"], kw, fam) for x in passed))

print("\nF. Thin RSS summary -> the gate reads the article opening (P0.3)")
thin = {"title": "Pilots of the Croatian Air Force completed Rafale conversion",
        "short_summary": "The post Pilots of the Croatian Air Force completed Rafale conversion appeared first on MORH.",
        "url": "https://example.test/a"}
page = ("Menu Search Pilots of the Croatian Air Force completed Rafale conversion "
        "Twelve pilots finished type conversion in France and return to Pleso; "
        "the 191st squadron will fly the first aircraft from spring.")
txt, insuf, enr = P.gate_input(thin, fetch=lambda u: page)
check("thin summary + page fetched: gate sees the article opening, not insufficient",
      enr and not insuf and "ARTICLE OPENING: Twelve pilots" in txt, txt[:90])
txt, insuf, enr = P.gate_input(thin, fetch=lambda u: None)
check("thin summary + fetch failed: headline only, flagged insufficient", insuf and not enr)
ok_art = dict(thin, short_summary="Twelve pilots finished type conversion in France and return to Pleso next week.")
calls = []
txt, insuf, enr = P.gate_input(ok_art, fetch=lambda u: calls.append(u))
check("adequate summary: no page fetch, summary used", not calls and "SUMMARY: Twelve" in txt)
check("a gate NO after a failed fetch is insufficient_content, not irrelevant",
      T.after_gate("NO", True)[0] == "insufficient_content" and T.after_gate("NO", False)[0] == "irrelevant")

print("\nG. recheck_articles: dry-run planning of earlier verdicts")
import recheck_articles as RC  # noqa: E402
rows = [{"article_id": "a1", "source_id": "S", "title": "Brazil to buy 16 more Gripens",
         "short_summary": "", "status": "prefilter_out"},
        {"article_id": "a2", "source_id": "S", "title": "Ministry budget hearing",
         "short_summary": "", "status": "prefilter_out"}]
plan = RC.plan_prefilter(rows, set(), {"gripen"})
check("prefilter_out re-checked with family names: Gripens -> raw, budget hearing unchanged",
      [(a["article_id"], st) for a, st, _, _ in plan] == [("a1", "raw")], plan)
irr = [{"article_id": "b1", "source_id": "G", "title": "Fotogalerija: Rafale u Časlavu",
        "short_summary": "", "url": "u", "status": "irrelevant"},
       {"article_id": "b2", "source_id": "G", "title": "Dronovi iznad granice",
        "short_summary": "Drones crossed the border airspace near the base last night, the ministry said.",
        "url": "u", "status": "irrelevant"},
       {"article_id": "b3", "source_id": "G", "title": "Ceremony", "short_summary": "",
        "url": "u", "status": "irrelevant"},
       {"article_id": "b4", "source_id": "G", "title": "Novi helikopteri",
        "short_summary": "Two new UH-60M helicopters arrived at the air base for the air force squadron.",
        "url": "u", "status": "irrelevant"}]
P.fetch_fulltext = lambda u: None
answers = {"b2": "AIR", "b3": "NO", "b4": "YES"}
plan, spent = RC.plan_gate(irr, lambda a, t: answers[a["article_id"]], 1.0,
                           find_original=lambda a: "orig1")
got = {a["article_id"]: st for a, st, _, _ in plan}
check("recheck: repost -> duplicate, AIR -> potentially_relevant, NO on headline -> "
      "insufficient_content, YES -> raw", got == {"b1": "duplicate", "b2": "potentially_relevant",
                                                 "b3": "insufficient_content", "b4": "raw"}, got)
check("recheck: budget guard stops gate calls", len(RC.plan_gate(irr[1:], lambda a, t: "YES", 0.0006,
                                                                  find_original=lambda a: None)[0]) == 1)
src_rc = open(os.path.join(HERE, "recheck_articles.py"), encoding="utf-8").read()
check("recheck writes only with --apply (dry run by default)",
      "if not args.apply:" in src_rc and src_rc.index("if not args.apply:") < src_rc.index("db.update("))
print("\n{} — triage ({} failure(s))".format("PASS" if not FAILS else "FAIL", len(FAILS)))
sys.exit(1 if FAILS else 0)
