# -*- coding: utf-8 -*-
"""Regenerate past weekly editions with the CURRENT code, isolated.

Runs the real generate_weekly_report.main() for each week, at that week's
original generation time, on an in-memory copy of a read-only export. No
network except the Anthropic API; the production database is never opened.

  python scripts/regen_weeks.py <export_dir> <out_dir> [--weeks W47,W48] [--max-usd 4]

Known limits, written into every payload (_regeneration): programme and fleet
rows are today's state, and an event's review status is today's.
"""
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.environ["SUPABASE_URL"] = "https://offline.invalid"
os.environ["SUPABASE_SERVICE_ROLE_KEY"] = "offline"
import supabase_client as db  # noqa: E402


class MemDB(object):
    """The PostgREST filters the report uses, on plain lists."""

    def __init__(self, tables):
        self.t = tables

    def select(self, table, params=None):
        rows = list(self.t.get(table, []))
        params = params or {}
        for k, v in params.items():
            if k in ("select", "order", "limit", "offset"):
                continue
            op, _, val = str(v).partition(".")
            if op == "neq":
                rows = [r for r in rows if str(r.get(k)) != val]
            elif op == "eq":
                want = {"true": "True", "false": "False"}.get(val, val)
                rows = [r for r in rows if str(r.get(k)) == want]
            elif op == "gte":
                rows = [r for r in rows if str(r.get(k) or "") >= val[:19]]
            elif op == "in":
                ids = {x.strip().strip('"') for x in val.strip("()").split(",")}
                rows = [r for r in rows if str(r.get(k)) in ids]
            elif op == "not":
                rows = [r for r in rows if r.get(k) is not None]
            else:
                raise RuntimeError("filter not supported offline: {}={}".format(k, v))
        order = str(params.get("order") or "")
        if order:
            f, _, how = order.split(",")[0].partition(".")
            rows.sort(key=lambda r: str(r.get(f) or ""), reverse=how.startswith("desc"))
        if params.get("limit"):
            rows = rows[:int(params["limit"])]
        return json.loads(json.dumps(rows))

    def upsert(self, table, rows, conflict):
        cur = self.t.setdefault(table, [])
        for r in rows:
            cur[:] = [x for x in cur if x.get(conflict) != r.get(conflict)]
            cur.append(json.loads(json.dumps(r, default=str)))

    def start_run(self, name):
        return {"run": name}

    def finish_run(self, run, status, **kw):
        self.last = (status, kw)

    def update(self, *a, **k):
        raise RuntimeError("offline regeneration never updates")

    insert = insert_ignore_duplicates = update


PILOT = HERE / "fixtures" / "employment" / "pilot_w50_w51.json"


def main(export_dir, out_dir, weeks=None, max_usd=4.0):
    L = lambda n: json.load(open(os.path.join(export_dir, n + ".json"), encoding="utf-8"))
    reports = sorted(L("reports_w46_w51"), key=lambda r: r["week_label"])
    events = L("events_recent")
    mem = MemDB({"ac_countries": L("countries"), "ac_aircraft_types": L("types"), "ac_articles": L("articles_recent"),
                 "ac_fleets": L("fleets"), "ac_programmes": L("programmes"), "ac_sources": L("sources"),
                 "ac_reports": [reports[0]], "ac_report_metrics": []})
    # P1.2 pilot: two weeks of daily war reports collected from public pages.
    # Shown as approved only inside this isolated run, and labelled below.
    pilot = json.load(open(PILOT, encoding="utf-8"))
    mem.t["ac_employment"] = [dict(r, employment_id=i + 1, review_status="approved",
                                   created_at=(r.get("published_at") or r["report_day"]) + "T12:00:00")
                              for i, r in enumerate(pilot["records"])]
    for r in mem.t["ac_employment"]:
        r["report_day"] = r.get("report_day") or r.get("event_start")
    mem.t["ac_articles"] += pilot["articles"]
    for k in ("select", "upsert", "start_run", "finish_run", "update", "insert", "insert_ignore_duplicates"):
        setattr(db, k, getattr(mem, k))
    import generate_weekly_report as G
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    total, log = 0.0, []
    for r in reports[1:]:
        w = r["week_label"]
        if weeks and w[-3:] not in weeks and w not in weeks:
            continue
        if total >= max_usd:
            print("STOPPED: budget USD {} reached".format(max_usd))
            break
        now = str(r["generated_at"])
        mem.t["ac_events"] = [e for e in events if str(e.get("created_at")) <= now]
        os.environ["AC_REPORT_NOW"] = now[:19] + "Z"
        print("\n===== {} (as of {})".format(w, now[:16]))
        G.main(dry_run=False)
        by = ((mem.last[1].get("details") or {}).get("usage") or {}).get("by_purpose") or {}
        usd = sum(v.get("usd") or 0 for v in by.values())
        # the tracker accumulates over the process: take the increase
        cost, total = max(0.0, usd - total), max(total, usd)
        row = next((x for x in mem.t["ac_reports"] if x["week_label"] == w), None)
        if not row:
            print("  no report produced for", w)
            continue
        row["payload"]["_regeneration"] = {
            "kind": "isolated regeneration, not a release", "original_generated_at": now,
            "limits": ["programme and fleet rows are the state of the export date",
                       "review status of events is the state of the export date",
                       "the Russia-Ukraine daily log is a pilot collected on 22 December 2026, not yet approved in the review queue"]}
        log.append({"week": w, "usd": round(cost, 4), "status": mem.last[0],
                    "developments": len(row["payload"]["developments"]),
                    "key_judgements": len(row["payload"]["key_judgements"])})
        (out / "{}.json".format(w)).write_text(json.dumps(row, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "summary.json").write_text(json.dumps({"usd_total": round(total, 4), "weeks": log}, indent=1), encoding="utf-8")
    print("\nTOTAL USD {:.3f}".format(total), json.dumps(log))
    return mem, log


if __name__ == "__main__":
    a = sys.argv[1:]
    wk = a[a.index("--weeks") + 1].split(",") if "--weeks" in a else None
    mx = float(a[a.index("--max-usd") + 1]) if "--max-usd" in a else 4.0
    main(a[0], a[1], wk, mx)
