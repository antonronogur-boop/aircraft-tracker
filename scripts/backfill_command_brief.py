# -*- coding: utf-8 -*-
"""Command Brief egy MAR PUBLIKALT heti jelentesbol — modell nelkul.

Ugyanaz a build_command_brief(), amit a szerdai generator hiv; itt a tarolt
ac_reports payloadbol fut. Nem general uj elemzest: a developments /
key_judgements / since_last_week valtozatlan, csak a brief (es a coverage
audit) epul fole.

Alapertelmezesben CSAK OLVAS az adatbazisbol, es fajlba ir:
  data/command_brief_<het>.json        — a brief
  data/command_brief_rows_<het>.json   — a teljes sor (a webes E2E-hez)

--write: a brief bekerul a tarolt jelentesbe — LATHATO restatementkent
         ("Command Brief added; analytical content unchanged"), mert egy
         publikalt jelentest csendben nem modositunk.
--synthesis: executive synthesis modellhivassal (ANTHROPIC_API_KEY kell);
         nelkule a bottom line determinisztikus.

Usage: python scripts/backfill_command_brief.py [--week 2026-W45|latest]
                                                [--write] [--synthesis]
                                                [--reason "<restatement reason>"]

A szerkesztett publikacios reteg (payload.command_brief_draft: szerkesztett
szoveg, jovahagyas, kiadasok) --write eseten valtozatlanul atkerul.
"""
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import supabase_client as db  # noqa: E402
import ac_hungary  # noqa: E402
import ac_command_brief  # noqa: E402
import coverage_audit  # noqa: E402
import ac_articles  # noqa: E402
import usage_tracker as usage  # noqa: E402  (RH-06)
import ac_brief_draft  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def main():
    args = sys.argv[1:]
    week = args[args.index("--week") + 1] if "--week" in args else "latest"
    write = "--write" in args
    reason = (args[args.index("--reason") + 1] if "--reason" in args
              else "Command Brief added (methodology v3.1); analytical "
                   "content unchanged")
    q = {"select": "*", "order": "period_end.desc", "limit": "1"}
    if week != "latest":
        q = {"select": "*", "week_label": "eq." + week, "limit": "1"}
    rows = db.select("ac_reports", q)
    if not rows:
        sys.exit("No report found for {}".format(week))
    row = rows[0]
    payload = row["payload"]
    if isinstance(payload, str):
        payload = json.loads(payload)
    week = row["week_label"]
    print("Report {} ({} -> {}), {} development(s), {} judgement(s)".format(
        week, row.get("period_start"), row.get("period_end"),
        len(payload.get("developments") or []),
        len(payload.get("key_judgements") or [])))

    countries = {c["country_id"]: c for c in db.select(
        "ac_countries", {"select": "country_id,name,region,aliases"})}
    end = datetime.fromisoformat(str(row.get("period_end"))[:10])
    since = (end - timedelta(days=95)).isoformat()
    events = db.select("ac_events", {
        "select": "event_id,country_id,article_id,event_date,"
                  "announcement_date,created_at,review_status,"
                  "originating_evidence_id",
        "review_status": "neq.rejected", "created_at": "gte." + since})
    # Ugyanaz a cikk-betolto, mint a generatore — anthropic nelkul.
    articles = ac_articles.load_articles(
        db, (e.get("article_id") for e in events))
    try:
        sources_by_id = {s["source_id"]: s for s in db.select(
            "ac_sources", {"select": "source_id,source_name,language,"
                                     "homepage"})}
    except Exception:  # noqa: BLE001
        sources_by_id = {}
    start = datetime.fromisoformat(str(row.get("period_start"))[:10])
    window = {"start_date": start.date(), "end_date": end.date()}
    hu_cfg = ac_hungary.load_config()
    cov = coverage_audit.audit(events, articles, countries, hu_cfg,
                               window=window, now=end + timedelta(days=1))
    payload["coverage"] = cov
    client = None
    if "--synthesis" in args:
        client = usage.client()  # RH-06: minden hivas elszamolva
    brief = ac_command_brief.build_command_brief(
        payload, countries, coverage=cov, cfg=hu_cfg, client=client,
        events_by_id={e["event_id"]: e for e in events},
        articles_by_id=articles, sources_by_id=sources_by_id)
    payload["command_brief"] = brief
    if client is not None:
        # RH-06: a kezi szintezis-futas koltsege is a futasnaploba kerul.
        usage.report("BACKFILL — COMMAND BRIEF SZINTEZIS")
        run = db.start_run("ac_backfill_command_brief") if write else None
        if run:
            db.finish_run(run, "success", items_processed=1,
                          details={"usage": usage.summary(), "week": week})
        else:
            print("  [info] usage saved to {} (not booked in pipeline_runs{})".format(
                usage.save_local("ac_backfill_command_brief"),
                ": dry run" if not write else
                " — apply supabase/add_rh_observability.sql"))

    out = ROOT / "data" / "command_brief_{}.json".format(week)
    out.write_text(json.dumps(brief, ensure_ascii=False, indent=1,
                              default=str), encoding="utf-8")
    rows_out = ROOT / "data" / "command_brief_rows_{}.json".format(week)
    rows_out.write_text(json.dumps([dict(row, payload=payload)],
                                   ensure_ascii=False, default=str),
                        encoding="utf-8")
    p1 = brief["page1"]
    print("\nBottom line ({}):".format(p1["bottom_line"]["origin"]))
    for s in p1["bottom_line"]["sentences"]:
        print("  - {} {}".format(s["text"], s.get("sources") or ""))
    print("\nPage 1 primary key judgements:")
    for k in p1["primary"]:
        print("  {:<6} HU {:<8} SIG {}  {}".format(
            k["id"], k["hu_relevance"]["level"], k["significance"],
            k["statement"][:90]))
    print("Secondary watch: {}".format(", ".join(
        s["line"][:60] for s in p1["secondary_watch"]) or "—"))
    print("\nPage 2 regional rows: {}".format(len(brief["page2"]["rows"])))
    for r in brief["page2"]["rows"]:
        print("  {:<26} HU {:<8} {}".format(r["country"][:26],
                                            r["hu_relevance"], r["ref"]))
    print("  no material change: {}".format(", ".join(
        x["name"] for x in brief["page2"]["no_material_change"])))
    print("  collection gap:     {}".format(", ".join(
        brief["page2"]["collection_gap"])))
    tr = brief["traceability"]
    print("\nSources in register: {}".format(len(brief["page5"]["sources"])))
    print("Unresolved refs/sources: {}".format(
        (tr["unresolved_refs"] + tr["unresolved_sources"]) or "none"))
    print("Items without source: {}".format(
        tr["items_without_source"] or "none"))
    print("Saved {}\n      {}".format(out, rows_out))

    if write:
        meta = payload.setdefault("report_meta", {})
        prev = meta.get("restatement") or {}
        meta["restatement"] = {
            "reason": reason,
            "previous_generated_utc": row.get("generated_at"),
            "restated_utc": datetime.now(timezone.utc).strftime(
                "%Y-%m-%d %H:%M UTC"),
            "number": int(prev.get("number") or 0) + 1,
        }
        brief["meta"]["revision"] = {
            "number": meta["restatement"]["number"],
            "reason": meta["restatement"]["reason"],
            "restated_utc": meta["restatement"]["restated_utc"]}
        ac_brief_draft.carry_draft(db, week, payload,
                                   "backfill — {}".format(reason))
        db.upsert("ac_reports", [{
            "week_label": week, "period_start": row.get("period_start"),
            "period_end": row.get("period_end"),
            "generated_at": row.get("generated_at"), "payload": payload,
        }], "week_label")
        print("Written to ac_reports ({}) as restatement #{}.".format(
            week, meta["restatement"]["number"]))


if __name__ == "__main__":
    main()
