# -*- coding: utf-8 -*-
"""P0.3 — re-check articles earlier classified by the OLD rules.

DRY RUN BY DEFAULT: writes a report, changes nothing. --apply changes
statuses in ac_articles and therefore needs a separate approval on the
production database (PM directive 2026-12-21).

  python scripts/recheck_articles.py --since 2026-10-01            # report
  python scripts/recheck_articles.py --since 2026-10-01 --apply    # approved only

Two passes, both limited to --since:

  A. prefilter_out (no model cost): the current collector prefilter
     (family names, HF-01 + P0.3) is applied again; a pass -> status raw, so
     the next process_articles run handles it like any new article.
  B. irrelevant from a haiku_gate source whose reason is empty or a gate NO
     (the old gate saw headline + thin summary): the P0 gate runs again
     (gate_input: repost -> duplicate; thin summary -> page opening).
     YES -> raw (re-processed, one extraction call each, ~USD 0.0124);
     AIR -> potentially_relevant; NO on a bare headline ->
     insufficient_content; NO with content -> unchanged (irrelevant).
     Gate cost ~USD 0.0005 per article. --max-usd caps it (default 1.00).

Never touched: processed, failed, duplicate, rows with events.
"""
import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import supabase_client as db  # noqa: E402
import ac_triage  # noqa: E402
import collect_rss  # noqa: E402
import process_articles as P  # noqa: E402
import source_policy  # noqa: E402

GATE_USD = 0.0005


def plan_prefilter(rows, type_keywords, family=None):
    out = []
    for a in rows:
        if collect_rss.is_relevant(a.get("title"), a.get("short_summary"), type_keywords,
                                   family):
            out.append((a, "raw", None, "recheck: passes the current prefilter"))
    return out


def plan_gate(rows, gate, budget_usd, find_original=None):
    """gate(article, text) -> verdict. Returns [(article, new_status, ...)]."""
    out, spent = [], 0.0
    for a in rows:
        if ac_triage.is_repost(a.get("title")):
            orig = (find_original or P.find_original)(a)
            if orig:
                out.append((a, "duplicate", None, "recheck: repost of " + orig))
                continue
        if spent + GATE_USD > budget_usd:
            break
        text, insufficient, enriched = P.gate_input(a)
        v = gate(a, text)
        spent += GATE_USD
        if v == "AIR":
            out.append((a, "potentially_relevant", v, "recheck: gate AIR"))
        elif v == "NO":
            if insufficient:
                out.append((a, "insufficient_content", v, "recheck: NO on headline only"))
        else:   # YES or undecided -> re-process
            out.append((a, "raw", v, "recheck: gate {}{}".format(
                v or "undecided", " (page opening)" if enriched else "")))
    return out, spent


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", required=True)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--max-usd", type=float, default=1.00)
    args = ap.parse_args()
    with_event = {e["article_id"] for e in db.select("ac_events", {
        "select": "article_id", "article_id": "not.is.null"})}
    sel = "article_id,source_id,title,url,short_summary,status,failure_reason"
    pre = [a for a in db.select("ac_articles", {
        "select": sel, "status": "eq.prefilter_out",
        "collected_date": "gte." + args.since}) if a["article_id"] not in with_event]
    gated_sources = {s for s, e in source_policy.load()["policies"].items()
                     if e["policy"] == source_policy.HAIKU_GATE}
    irr = [a for a in db.select("ac_articles", {
        "select": sel, "status": "eq.irrelevant", "collected_date": "gte." + args.since})
        if a["source_id"] in gated_sources and a["article_id"] not in with_event
        and (not a.get("failure_reason") or str(a["failure_reason"]).startswith("gate"))]
    a_plan = plan_prefilter(pre, collect_rss.build_keyword_index())
    client = P.usage.client()
    b_plan, spent = plan_gate(irr, lambda art, text: P.cheap_relevance_gate(client, art, text),
                              args.max_usd)
    report = {"since": args.since, "apply": args.apply,
              "generated_utc": datetime.now(timezone.utc).isoformat(),
              "prefilter_out_checked": len(pre), "irrelevant_checked": len(irr),
              "gate_usd_estimate": round(spent, 4),
              "changes": [{"article_id": a["article_id"], "from": a["status"], "to": st,
                           "verdict": v, "reason": r, "title": (a.get("title") or "")[:140]}
                          for a, st, v, r in a_plan + b_plan]}
    fn = Path(os.environ.get("RECHECK_OUT", ".")) / "recheck_{}.json".format(
        datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
    fn.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print("checked: prefilter_out {}, irrelevant {} · changes {} · gate ~USD {:.3f} -> {}".format(
        len(pre), len(irr), len(report["changes"]), spent, fn))
    if not args.apply:
        print("DRY RUN — nothing changed.")
        return
    for a, st, v, r in a_plan + b_plan:
        db.update("ac_articles", {"article_id": "eq." + a["article_id"],
                                  "status": "eq." + a["status"]},
                  {"status": st, "failure_reason": None if st == "raw" else r})
    print("APPLIED {} status changes.".format(len(a_plan) + len(b_plan)))


if __name__ == "__main__":
    main()
