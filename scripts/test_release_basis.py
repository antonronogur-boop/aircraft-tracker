# -*- coding: utf-8 -*-
"""P0.1 — one release basis (AT-01, AT-02, AT-03 partial, AT-26 partial).

Fixture: scripts/fixtures/w51_release_reconstruction.json — a RECONSTRUCTION
of the W51 payload from the published PDFs (F51, C51, B51). The event ids and
texts are the published ones; the withheld KJs' supporting_event_ids are
inferred from the gaps text and marked as such. When the read-only export of
the real W51 row is available, test_release_basis_real.py runs the same
assertions on it.

Offline; no model, no database.
"""
import copy
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.environ.setdefault("SUPABASE_URL", "https://offline.invalid")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "offline-test-key")
import ac_release as R  # noqa: E402
import ac_intel  # noqa: E402

FX = json.load(open(os.path.join(HERE, "fixtures", "w51_release_reconstruction.json"), encoding="utf-8"))
FAILS = []


def check(label, ok, extra=""):
    print("  {} {}{}".format("ok  " if ok else "FAIL", label, "  — " + str(extra)[:200] if extra else ""))
    if not ok:
        FAILS.append(label)


def fresh():
    return copy.deepcopy(FX["developments"]), copy.deepcopy(FX["judgements"])


print("AT-01 — the withheld CCA judgement cannot reach any product")
devs, j = fresh()
before = {d["title"] for d in devs}
rel, held, man = R.apply(devs, j)
titles = {d["title"] for d in held}
fo = {d["title"][:30]: d for d in rel if d.get("release_status") == "fact_only"}
check("CCA (KJ-01's evidence): fact kept, analysis withheld → 'fact only'",
      any("USAF CCA" in t for t in fo) and all(not d["capability_delta"] and not d["so_what"] for d in fo.values()), list(fo))
check("NYX (KJ-05's evidence): fact only", any("UK awards" in t for t in fo), list(fo))
check("the CCA reported fact itself survives (17 June contract award, attributed)",
      any("17 June 2026" in (d.get("fact") or "") for d in fo.values()))
check("fact-only items are not leadership material", not any(d in R.leadership(rel) for d in fo.values()))
check("the other six developments are released unchanged",
      len(R.leadership(rel)) == len(before) - 2 and not held, [d["title"][:30] for d in R.leadership(rel)])
check("watch item 'USAF CCA Increment 1 — weapons integration' is dropped",
      not any("CCA" in (w.get("issue") or "") for w in j["priority_watch"]))
check("the other four watch items stay", len(j["priority_watch"]) == 4, [w["issue"][:30] for w in j["priority_watch"]])
check("the CCA intelligence gap (names events 1609…1516) is dropped",
      not any("YFQ-44A" in g for g in j["intelligence_gaps"]))
check("the Viper Shield, Peru and Israel gaps stay", len(j["intelligence_gaps"]) == 3)

briefing = ac_intel.build_briefing("2026-W51", j, R.leadership(rel), [], {"watch": [], "programmes": []},
                                   {"events_this_week": 92, "wow": 19})
slides = json.dumps(briefing, ensure_ascii=False)
check("briefing slide 1: no CCA headline", "CCA" not in json.dumps(briefing["slides"][0]["body"]["headline_changes"]))
check("briefing deep dive is not the CCA item", "CCA" not in (briefing["slides"][2]["body"] or {}).get("title", ""),
      (briefing["slides"][2]["body"] or {}).get("title"))
check("no slide text restates KJ-01 / KJ-05 (post-build check)",
      not R.leaks(R.product_texts({"briefing": briefing}), man, FX["judgements"]["judgements_requiring_review"], FX["developments"]),
      R.leaks(R.product_texts({"briefing": briefing}), man, FX["judgements"]["judgements_requiring_review"], FX["developments"]))

print("\nAT-01 negative — content put back by hand is caught")
bad = copy.deepcopy(briefing)
bad["slides"][3]["body"]["watch"].insert(0, {
    "issue": "USAF CCA Increment 1 — weapons integration and crewed-uncrewed teaming status",
    "why": "Production delivery and independent operation of YFQ-44A have occurred, but the gap between "
           "independent flight and combat-integrated employment is the decisive capability threshold."})
check("re-inserted watch line → leak reported",
      R.leaks(R.product_texts({"briefing": bad}), man, FX["judgements"]["judgements_requiring_review"], FX["developments"]))
bad_cb = {"page1": {"secondary_watch": [{"line": "USAF CCA Increment 1 production contracts awarded to Anduril "
                                                 "(YFQ-44A) and General Atomics (YFQ-42A), targeting 150+ aircraft "
                                                 "by 2030; first YFQ-44A in independent USAF operation, events 1517, 1516."}]}}
check("CCA line put into the Command Brief secondary watch → leak reported",
      R.leaks(R.product_texts({"command_brief": bad_cb}), man, FX["judgements"]["judgements_requiring_review"], FX["developments"]))

print("\nAT-01 — a separately evidenced fact of the same programme is NOT lost")
devs2, j2 = fresh()
devs2.append({
    "title": "YFQ-42A completes first weapons-release test", "event_ids": [1700],
    "fact": "General Atomics reported on 12 December 2026 that a YFQ-42A released an inert AIM-120 over "
            "the Pacific test range.",
    "capability_delta": "Demonstrates a single weapons-release event in test; no operational clearance.",
    "so_what": "A test milestone, not an operational capability.", "significance": 3,
    "effect_timing": ">3 years", "confidence": "moderate"})
rel2, held2, _ = R.apply(devs2, j2)
check("the separate YFQ-42A test (own evidence, own claim) stays released with its analysis",
      any("weapons-release" in d["title"] and d["capability_delta"] for d in R.leadership(rel2)), [d["title"][:40] for d in held2])

print("\nAT-02 — QA counts are stated once, never by generated prose")
check("bottom-line sentence 'no withheld items reaching the analytical threshold' is dropped",
      "withheld" not in j["bottom_line"] and "analytical threshold" not in j["bottom_line"], j["bottom_line"])
check("bottom-line sentence 'One item is held for analyst review' is dropped",
      "held for analyst review" not in j["bottom_line"])
check("the factual bottom-line sentences stay (Israel F-35I, Taiwan MQ-9B)",
      "F-35I" in j["bottom_line"] and "MQ-9B" in j["bottom_line"], j["bottom_line"])
check("slide 1 states the withheld count from the manifest: 2",
      briefing["slides"][0]["body"]["withheld"] == 2 == len(man["withheld_judgements"]))

print("\nAT-03 — one lineage count per item")
lead = {"title": "x", "event_ids": [1], "independent_lineages": 3,
        "lineage_basis": "4 event record(s) across 3 independent source chain(s)",
        "capability_delta": "Something changed.", "significance": 5, "effect_timing": ">3 years"}
b3 = ac_intel.build_briefing("W", {"judgements_requiring_review": []}, [lead], [], {}, {})
txt = json.dumps(b3["slides"][2]["body"])
check("3 chains in the basis → the deep dive does not also say 'single evidence chain'",
      "single evidence chain" not in txt)

print("\nAT-26 (part) — slide text is never cut mid-word")
for s in briefing["slides"][0]["body"]["headline_changes"]:
    check("slide 1 '{}' ends a sentence".format(s["label"][:24]), (s["what"] or "").rstrip().endswith((".", "!", "?")), s["what"][-30:])
for col in briefing["slides"][1]["body"]["columns"]:
    for it in col["items"]:
        check("slide 2 '{}' ends a sentence".format(it["label"][:24]), (it["note"] or "").rstrip().endswith((".", "!", "?")), it["note"][-30:])


print("\nAT-04 / AT-19 — one HU decision; 'no change' carries its scope")
import ac_command_brief as CB  # noqa: E402
brief = {"page1": {"primary": [], "primary_empty": None, "secondary_watch": []},
         "page2": {"rows": [], "no_material_change": [{"name": "Croatia", "coverage": "PARTIAL"},
                                                      {"name": "Russia", "coverage": "ADEQUATE"}]},
         "page3": {"sections": [], "change_table": {"rows": [
             {"country": "Czechia", "capability": "CZ Gripen IRIS-T 2029", "hu_relevance": "MEDIUM"},
             {"country": "Croatia", "capability": "HR Mi-171Sh MRO", "hu_relevance": "MEDIUM"},
             {"country": "Canada", "capability": "CA MQ-9B IOC 2030", "hu_relevance": "MINIMAL"}]}}}
CB.reconcile_brief(brief)
pe = brief["page1"]["primary_empty"]
check("two MEDIUM rows on p.3 → page 1 does NOT say 'no HIGH or MEDIUM development'",
      "No development of HIGH or MEDIUM" not in pe and "2 item(s)" in pe, pe)
check("Croatia (accepted change on p.3) is not listed as 'no material change' on p.2",
      [x["name"] for x in brief["page2"]["no_material_change"]] == ["Russia"])
check("'no material change' states its scope (procurement only, not air operations)",
      "not a statement that the air situation is unchanged" in brief["page2"]["no_change_scope"])
empty = {"page1": {"primary": []}, "page2": {"rows": [], "no_material_change": []},
         "page3": {"sections": [], "change_table": {"rows": [{"country": "Canada", "hu_relevance": "MINIMAL"}]}}}
CB.reconcile_brief(empty)
check("with really nothing HIGH/MEDIUM the plain statement stays",
      empty["page1"]["primary_empty"].startswith("No development of HIGH or MEDIUM"))
print("\n{} — release basis ({} failure(s))".format("PASS" if not FAILS else "FAIL", len(FAILS)))
sys.exit(1 if FAILS else 0)
