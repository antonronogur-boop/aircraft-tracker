# -*- coding: utf-8 -*-
"""Confusion of the pipeline's article status against the independent labels.
  python scripts/audit/relevance_confusion.py scripts/audit/mod_relevance_labels_2026-12-21.json"""
import collections
import json
import sys

d = json.load(open(sys.argv[1], encoding="utf-8"))["articles"]
NAME = {"ACS-0016": "Serbia (sr→en feed)", "ACS-0018": "Slovakia (sk)", "ACS-0019": "Croatia (hr)", "ACS-0020": "Czechia (cs)"}


def outcome(a, scope):
    pos = a["label"] in (("R",) if scope == "fleet" else ("R", "N"))
    passed = a["pipeline_status"] == "processed"
    if a["pipeline_status"] == "failed":
        return "processing error" + (" (relevant)" if pos else "")
    if a["label"] == "P":
        return "insufficient content (P)" + (" — passed" if passed else " — excluded")
    if pos and passed:
        return "true positive"
    if pos and not passed:
        return "FALSE NEGATIVE"
    if not pos and passed:
        return "false positive"
    return "true negative"


for scope in ("fleet", "mandate"):
    print("\n== scope:", "current fleet scope (R)" if scope == "fleet" else "2026-12-21 mandate (R + N)")
    tot = collections.Counter(outcome(a, scope) for a in d)
    for k, v in sorted(tot.items()):
        print("  {:<36} {:>4}".format(k, v))
    for sid in sorted(NAME):
        c = collections.Counter(outcome(a, scope) for a in d if a["source_id"] == sid)
        print("  {:<22} {}".format(NAME[sid], dict(c)))
    fn = [a for a in d if outcome(a, scope) == "FALSE NEGATIVE"]
    for a in fn:
        print("    FN {} {} — {}".format(a["source_id"], a["title"][:70], a["label_reason"][:60]))
print("\nduplicates (Croatian 'Fotogalerija' reposts):", sum(a["duplicate_gallery_repost"] for a in d))
print("summary insufficient (boilerplate / <40 chars):",
      collections.Counter(a["source_id"] for a in d if a["summary_insufficient"]))
