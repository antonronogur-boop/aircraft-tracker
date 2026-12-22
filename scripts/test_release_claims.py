# -*- coding: utf-8 -*-
"""AT-01 sub-tests requested in PM review 1 (claim level). Some of them are
KNOWN GAPS of the current (development-level) release basis; they are run and
reported as FAIL on purpose until claim records exist (P0.1 data objects).
Exit 0 only if every sub-test passes."""
import copy
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ac_release as R  # noqa: E402

FX = json.load(open(os.path.join(HERE, "fixtures", "w51_release_reconstruction.json"), encoding="utf-8"))
RES = []


def sub(sid, label, ok, note=""):
    RES.append((sid, ok))
    print("  {} {} {}{}".format("ok  " if ok else "FAIL", sid, label, "  — " + note if note else ""))


def fresh():
    return copy.deepcopy(FX["developments"]), copy.deepcopy(FX["judgements"])


wh = FX["judgements"]["judgements_requiring_review"]
basis = R.withheld_basis(FX["judgements"], FX["developments"])

# 1. same inference, different wording, no event reference
t = ("Washington is close to fielding a new kind of uncrewed teammate: the YFQ-44A "
     "is already flying with the US Air Force, so the jump from prototypes to an "
     "operational loyal-wingman force has effectively happened.")
sub("AT-01.a", "same inference in different words (no shared events cited)", R.echoes(t, basis) == "KJ-01",
    "" if R.echoes(t, basis) == "KJ-01" else "text matching relies on shared vocabulary; synonyms escape it — needs claim ids")

# 2. withheld claim under another development id: the evidence link catches it
devs, j = fresh()
d = copy.deepcopy(devs[0]); d["ref"] = "D-99"; d["title"] = "Anduril Fury in USAF service"
devs.append(d)
rel, held, man = R.apply(devs, j)
sub("AT-01.b", "the same claim under another development id", all(x.get("release_status") == "fact_only"
    for x in rel if x.get("ref") in ("D-01", "D-99")))

# 3. map label / speaker note carrying the claim
cb = {"page1": {"map_cee": {"hotspots": [{"label": "USAF crossing to early-production autonomous wingman capability — YFQ-44A independent operation"}]}},
      "speaker_notes": ["Stress that the USAF has crossed the threshold to early-production autonomous wingman capability with the YFQ-44A."]}
sub("AT-01.c", "claim in a map label or a speaker note is found by the post-build check",
    len(R.leaks(R.product_texts({"command_brief": cb}), man, wh, FX["developments"])) == 2)

# 4. one source, an unverified and a verified claim — the verified one stays usable
devs, j = fresh()
extra = {"ref": "D-10", "title": "USAF accepts second YFQ-44A Lot 1 aircraft", "event_ids": [1517],
         "fact": "The USAF accepted a second production YFQ-44A on 11 December 2026 (official release).",
         "capability_delta": "Adds one production aircraft to the test fleet.", "so_what": "A delivery fact.",
         "significance": 3, "confidence": "high", "effect_timing": "immediate"}
devs.append(extra)
rel, held, man = R.apply(devs, j)
x = [d for d in rel if d.get("ref") == "D-10"][0]
sub("AT-01.d", "a separately verified claim from the same source keeps its analysis",
    x.get("release_status") == "released", "now: {} — evidence-level, not claim-level".format(x.get("release_status")))

# 5. withheld inference + an independently verified fact with leadership relevance
sub("AT-01.e", "the verified fact stays usable in the leadership products",
    x in R.leadership(rel), "fact-only items are excluded from leadership products today")

bad = [s for s, okk in RES if not okk]
print("\n{} — claim-level sub-tests ({} of {} pass; FAIL = known gap: {})".format(
    "PASS" if not bad else "FAIL", len(RES) - len(bad), len(RES), ", ".join(bad) or "none"))
sys.exit(1 if bad else 0)
