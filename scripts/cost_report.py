# -*- coding: utf-8 -*-
"""AI-KOLTSEG ELSZAMOLAS — csak olvas (RH-06).

  python scripts/cost_report.py [--days 30] [--since YYYY-MM-DD] [--until YYYY-MM-DD]
  python scripts/cost_report.py --since 2026-11-18 --until 2026-11-18 --console-usd 0.43

Forras: pipeline_runs.details.usage (ac_* futasok). Ket formatum:
  usage_v2 — RH-06 ota: hivasonkenti konyvelesi sorok (ido, cel, modell,
             tokenek, koltseg, statusz, retry-kapcsolat);
  usage_v1 — korabbi napi futasok: csak futasonkenti osszeg (a futas
             kezdonapjahoz rendelve).
A modellt hivo scriptek usage nelkuli futasai "MERETLEN" sorkent jelennek
meg (pl. a heti jelentes RH-06 elott) — ezek koltsege ismeretlen, nem nulla.

Bontas: nap (UTC), ISO-het, honap; termek (napi feldolgozas, heti jelentes,
Command Brief, validacio, egyeb); cel; modell.

RECONCILIATION (--console-usd): az Anthropic Console ugyanarra az UTC-
idoszakra mutatott osszegevel veti ossze a sajat szamitast. 2% feletti
elteresnel data/cost_reconciliation_<idoszak>.md jelentes keszul a lehetseges
okokkal es azok szamszeru nagysagaval. A 2% NEM hard failure (RH-06 dontes),
hanem vizsgalati kuszob.
"""
import json
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import usage_tracker as usage  # noqa: E402

MODEL_SCRIPTS = {  # a modellt hivo futasok (leltar: docs/LLM_CALL_INVENTORY.md)
    "ac_process_articles": "daily_processing",
    "ac_weekly_report": "weekly_report",
    "ac_backfill_command_brief": "command_brief",
    "ac_validate_relevance_gate": "validation",
}
RECONCILE_THRESHOLD_PCT = 2.0


def _day(ts):
    return str(ts or "")[:10]


def _week(day):
    try:
        y, w, _ = datetime.strptime(day, "%Y-%m-%d").isocalendar()
        return "{}-W{:02d}".format(y, w)
    except ValueError:
        return "?"


def product_of(script, purpose):
    if script == "ac_validate_relevance_gate":
        return "validation"
    return usage.PRODUCT_BY_PURPOSE.get(purpose) or MODEL_SCRIPTS.get(script, "other")


def load_runs(since, until, select=None):
    if select is None:
        import supabase_client as db
        select = db.select
    return select("pipeline_runs", {
        "select": "run_id,script_name,status,started_at,finished_at,details",
        "script_name": "like.ac_*",
        "started_at": "gte.{}".format((since - timedelta(days=1)).isoformat()),
        "order": "run_id.asc"})


def ledger(runs, since, until):
    """Egyseges konyvelesi sorok + meretlen futasok + jelzesek."""
    rows, unmeasured, flags = [], [], []
    for r in runs:
        script = r.get("script_name")
        u = ((r.get("details") or {}).get("usage")) if isinstance(r.get("details"), dict) else None
        if not u:
            if script in MODEL_SCRIPTS and r.get("status") in ("success", "error"):
                d = _day(r.get("started_at"))
                if since.isoformat() <= d <= until.isoformat():
                    unmeasured.append({"run_id": r["run_id"], "script": script, "day": d,
                                       "status": r.get("status")})
            continue
        if u.get("schema") == usage.SCHEMA and isinstance(u.get("calls"), list):
            for c in u["calls"]:
                d = _day(c.get("at"))
                if not (since.isoformat() <= d <= until.isoformat()):
                    continue
                rows.append({
                    "run_id": r["run_id"], "script": script, "day": d,
                    "purpose": c.get("purpose") or "unlabelled",
                    "product": product_of(script, c.get("purpose")),
                    "model": c.get("model"), "status": c.get("status"),
                    "attempt": c.get("attempt") or 1,
                    "usd": c.get("usd"), "legacy": False,
                    **{f: int(c.get(f) or 0) for f in usage.TOKEN_FIELDS}})
            if u.get("unrecorded_calls"):
                flags.append("run {} ({}): {} response(s) without readable usage".format(
                    r["run_id"], script, u["unrecorded_calls"]))
            if u.get("untracked_paths"):
                flags.append("run {} ({}): untracked API path(s) {}".format(
                    r["run_id"], script, ", ".join(u["untracked_paths"])))
        else:
            d = _day(r.get("started_at"))
            if not (since.isoformat() <= d <= until.isoformat()):
                continue
            tot = u.get("tokens_total") or {}
            rows.append({
                "run_id": r["run_id"], "script": script, "day": d,
                "purpose": "(legacy run total)", "product": MODEL_SCRIPTS.get(script, "other"),
                "model": "(mixed)", "status": "ok", "attempt": 1,
                "usd": u.get("estimated_usd_total"), "legacy": True,
                **{f: int(tot.get(f) or 0) for f in usage.TOKEN_FIELDS}})
            if u.get("unrecorded_calls"):
                flags.append("run {} ({}): {} unrecorded call(s)".format(
                    r["run_id"], script, u["unrecorded_calls"]))
    for x in rows:
        if x["purpose"] == "unlabelled":
            flags.append("run {} ({}): call without purpose label".format(x["run_id"], x["script"]))
        if x["usd"] is None and any(x[f] for f in usage.TOKEN_FIELDS):
            flags.append("run {} ({}): no price for model {}".format(x["run_id"], x["script"], x["model"]))
    return rows, unmeasured, sorted(set(flags))


def aggregate(rows):
    out = {k: defaultdict(lambda: {"usd": 0.0, "calls": 0, "input": 0, "output": 0,
                                   "cache_write": 0, "cache_read": 0})
           for k in ("day", "week", "month", "product", "purpose", "model")}
    total = {"usd": 0.0, "calls": 0, "errors": 0, "retries": 0}
    for x in rows:
        keys = {"day": x["day"], "week": _week(x["day"]), "month": x["day"][:7],
                "product": x["product"], "purpose": x["purpose"], "model": x["model"]}
        for dim, key in keys.items():
            a = out[dim][key]
            a["usd"] = round(a["usd"] + (x["usd"] or 0.0), 6)
            a["calls"] += 0 if x["legacy"] else 1
            for f in usage.TOKEN_FIELDS:
                a[f] += x[f]
        total["usd"] = round(total["usd"] + (x["usd"] or 0.0), 6)
        if not x["legacy"]:
            total["calls"] += 1
            total["errors"] += x["status"] != "ok"
            total["retries"] += x["attempt"] > 1
    return {k: dict(v) for k, v in out.items()}, total


def reconcile(rows, unmeasured, total, console_usd, since, until):
    own = total["usd"]
    diff = own - console_usd
    pct = (abs(diff) / console_usd * 100.0) if console_usd else None
    prices, _ = usage._price_table()
    cw = sum(x["cache_write"] for x in rows)
    cache_1h_delta = 0.0
    for x in rows:
        p = prices.get(x["model"]) if isinstance(prices, dict) else None
        if isinstance(p, dict) and p.get("input"):
            cache_1h_delta += x["cache_write"] * (2.0 * p["input"] - p.get("cache_write", p["input"])) / 1e6
    legacy = [x for x in rows if x["legacy"]]
    edge = [x for x in rows if x["day"] in (since.isoformat(), until.isoformat())]
    causes = [
        ("Model-calling runs without usage in the window (cost unknown, counted as 0)",
         "{} run(s): {}".format(len(unmeasured), ", ".join("{}#{}".format(u["script"], u["run_id"]) for u in unmeasured) or "none")),
        ("Legacy runs (usage_v1) booked on their start day, not per call",
         "{} run(s), ${:.4f}".format(len(legacy), sum(x["usd"] or 0 for x in legacy))),
        ("Day boundaries: calls on the first / last day (the Console may use another time zone)",
         "{} call(s), ${:.4f}".format(len(edge), sum(x["usd"] or 0 for x in edge))),
        ("Cache writes priced as 5-minute writes (1.25×); a 1-hour write costs 2×",
         "{:,} cache-write tokens; at 1-hour pricing +${:.4f}".format(cw, cache_1h_delta)),
        ("Rounding: per-call cost rounded to 6 decimals",
         "at most ±${:.6f}".format(0.0000005 * max(1, total["calls"]))),
        ("Usage outside this pipeline on the same API key / workspace (manual runs, other projects such as the drone monitor)",
         "not visible here — filter the Console by API key and workspace"),
        ("Price table date (config/model_prices.json) vs the prices the Console applied",
         "compare the per-model rates"),
    ]
    return {"own_usd": round(own, 6), "console_usd": console_usd, "diff_usd": round(diff, 6),
            "diff_pct": None if pct is None else round(pct, 3),
            "within_threshold": pct is not None and pct <= RECONCILE_THRESHOLD_PCT, "causes": causes}


def write_reconciliation(rec, agg, since, until):
    out = ROOT / "data" / "cost_reconciliation_{}_{}.md".format(since, until)
    out.parent.mkdir(exist_ok=True)
    lines = ["# AI cost reconciliation {} → {} (UTC)".format(since, until), "",
             "| | USD |", "|---|---|",
             "| Own accounting (pipeline_runs) | {:.4f} |".format(rec["own_usd"]),
             "| Anthropic Console | {:.4f} |".format(rec["console_usd"]),
             "| Difference | {:+.4f} ({}%) |".format(rec["diff_usd"], rec["diff_pct"]), "",
             "## By model", "", "| Model | Calls | Input | Output | Cache write | Cache read | USD |",
             "|---|---|---|---|---|---|---|"]
    for m, a in sorted(agg["model"].items()):
        lines.append("| {} | {} | {:,} | {:,} | {:,} | {:,} | {:.4f} |".format(
            m, a["calls"], a["input"], a["output"], a["cache_write"], a["cache_read"], a["usd"]))
    lines += ["", "## Possible causes", "", "| Cause | Size in this window |", "|---|---|"]
    lines += ["| {} | {} |".format(c, s) for c, s in rec["causes"]]
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out


def summarise(days=7, select=None, now=None):
    """Rovid osszegzes mas scripteknek (ops_status, digest)."""
    now = now or datetime.now(timezone.utc)
    until = now.date()
    since = until - timedelta(days=days - 1)
    rows, unmeasured, flags = ledger(load_runs(since, until, select), since, until)
    agg, total = aggregate(rows)
    return {"since": since.isoformat(), "until": until.isoformat(), "total": total,
            "by_product": {k: v["usd"] for k, v in agg["product"].items()},
            "unmeasured_runs": len(unmeasured), "flags": flags}


def main(argv):
    def arg(name, default=None):
        return argv[argv.index(name) + 1] if name in argv else default
    today = datetime.now(timezone.utc).date()
    until = datetime.strptime(arg("--until", today.isoformat()), "%Y-%m-%d").date()
    since = (datetime.strptime(arg("--since"), "%Y-%m-%d").date() if arg("--since")
             else until - timedelta(days=int(arg("--days", "30")) - 1))
    rows, unmeasured, flags = ledger(load_runs(since, until), since, until)
    agg, total = aggregate(rows)

    print("AI COST — {} → {} (UTC), source: pipeline_runs.details.usage".format(since, until))
    print("Total: ${:.4f} · {} API call(s) · {} error(s) · {} retry attempt(s)".format(
        total["usd"], total["calls"], total["errors"], total["retries"]))
    for dim in ("product", "purpose", "model", "week", "month"):
        print("\nBy {}:".format(dim))
        for k, a in sorted(agg[dim].items()):
            print("  {:<32} ${:>9.4f}  calls {:>5}  in {:>10,}  out {:>9,}  cache r/w {:>10,}/{:>8,}".format(
                k, a["usd"], a["calls"], a["input"], a["output"], a["cache_read"], a["cache_write"]))
    print("\nBy day:")
    for k, a in sorted(agg["day"].items()):
        print("  {}  ${:.4f}".format(k, a["usd"]))
    if unmeasured:
        print("\nUNMEASURED model-calling runs (cost unknown): {}".format(len(unmeasured)))
        for u in unmeasured[-10:]:
            print("  {} #{} {} {}".format(u["day"], u["run_id"], u["script"], u["status"]))
    print("\nFlags: {}".format("none" if not flags else ""))
    for f in flags:
        print("  - " + f)

    if arg("--console-usd") is not None:
        rec = reconcile(rows, unmeasured, total, float(arg("--console-usd")), since, until)
        print("\nRECONCILIATION: own ${:.4f} vs Console ${:.4f} → {:+.4f} ({}%)".format(
            rec["own_usd"], rec["console_usd"], rec["diff_usd"], rec["diff_pct"]))
        if rec["within_threshold"]:
            print("  within {}% — consistent".format(RECONCILE_THRESHOLD_PCT))
        else:
            path = write_reconciliation(rec, agg, since, until)
            print("  above {}% — reconciliation report: {}".format(RECONCILE_THRESHOLD_PCT, path))
    if "--json" in argv:
        Path(arg("--json")).write_text(json.dumps({"total": total, "aggregate": agg, "flags": flags,
                                                   "unmeasured": unmeasured}, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
