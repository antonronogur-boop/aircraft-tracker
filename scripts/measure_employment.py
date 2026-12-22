# -*- coding: utf-8 -*-
"""P1.1 — does the extraction read documented use correctly?

  A) the pilot pages with known figures (scripts/fixtures/employment): each is
     read by both models, and compared field by field with the recorded values;
  B) today's items from the proposed war and neighbour feeds, for a manual check.
No database. Anthropic API: about USD 0.7, hard stop at --max-usd.

  python scripts/measure_employment.py <out_dir> [--max-usd 1.5]"""
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.environ["SUPABASE_URL"] = "https://offline.invalid"
os.environ["SUPABASE_SERVICE_ROLE_KEY"] = "offline"
import collect_rss as C  # noqa: E402
import employment_extract as X  # noqa: E402
import process_articles as P  # noqa: E402
import usage_tracker as usage  # noqa: E402

FEEDS = ("ACS-0021", "ACS-0022", "ACS-0023", "ACS-0024", "ACS-0026", "ACS-0027", "ACS-0029", "ACS-0030", "ACS-0050", "ACS-0053")
FIELDS = ("launched", "launched_jet", "neutralised_combined", "missiles_launched", "missiles_neutralised", "hit_locations")


def spent():
    return sum(v.get("usd") or 0 for v in (usage.summary().get("by_purpose") or {}).values())


def main(out, cap):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    client = usage.client()
    countries = {}
    for c in json.load(open(HERE.parent / "data" / "countries.json", encoding="utf-8")):
        for n in [c["name"]] + list(c.get("aliases") or []):
            countries[n.lower()] = c["country_id"]
    mc = lambda v: countries.get(str(v or "").strip().lower())
    pilot = json.load(open(HERE / "fixtures" / "employment" / "pilot_w50_w51.json", encoding="utf-8"))
    arts = {a["article_id"]: a for a in pilot["articles"]}
    res = {"pilot": [], "live": []}

    def run(art, body, model):
        try:
            raw = X.call(client, model, art, body, usage)
            return {"raw": raw, "rows": X.rows(raw, art, mc, lambda v: str(v or "").lower())}
        except Exception as e:  # noqa: BLE001
            return {"error": "{}: {}".format(type(e).__name__, str(e)[:160])}

    print("A) pilot pages with known figures: {}".format(len(pilot["records"])))
    for r in pilot["records"]:
        if spent() >= cap:
            print("STOPPED at the budget")
            break
        art = arts[r["article_id"]]
        body = P.fetch_fulltext(art["url"])
        row = {"article_id": r["article_id"], "expected": r, "text": (body or "")[:2500], "models": {}}
        if body:
            for m in (P.MODEL, P.GATE_MODEL):
                row["models"][m] = run(art, body, m)
        res["pilot"].append(row)
        got = ((row["models"].get(P.MODEL) or {}).get("rows") or [{}])[0].get("tally") or {}
        want = r.get("tally") or {}
        print("  {:<20} {}".format(r["article_id"], "page not readable" if not body else " ".join(
            "{}:{}{}".format(k[:9], got.get(k), "" if got.get(k) == want.get(k) else "(!{})".format(want.get(k))) for k in FIELDS if want.get(k) is not None) or "read"))
    cfg = json.load(open(HERE.parent / "config" / "source_expansion_p1.json", encoding="utf-8"))["sources"]
    print("B) today's items")
    pool = []
    for s in cfg:
        if s["source_id"] not in FEEDS:
            continue
        try:
            C.MAX_PER_FEED = 100
            rows = [C.article_row(e, s) for e in C.fetch_feed(s["rss_url"]).entries if e.get("link")]
            rx = C.store_only_air(s["source_id"])
            keep = [x for x in rows if not rx or rx.search("{} {}".format(x["title"], x["short_summary"] or ""))]
            pick = X.ordered(keep)[:3]
            print("  {:<28} {} items, {} air, {} operational, {} read".format(s["source_name"][:28], len(rows), len(keep), len(X.ordered(keep)), len(pick)))
            pool += pick
        except Exception as e:  # noqa: BLE001
            print("  {:<28} FAILED {}".format(s["source_name"][:28], str(e)[:90]))
    for art in pool:
        if spent() >= cap:
            print("STOPPED at the budget")
            break
        body = P.fetch_fulltext(art["url"]) or art.get("short_summary") or ""
        x = run(art, body, P.MODEL)
        res["live"].append({"article": art, "text": body[:2500], "result": x})
        print("  {} -> {} record(s)".format(art["title"][:70], len(x.get("rows") or [])))
    res["usage"] = usage.summary()
    res["at"] = datetime.now(timezone.utc).isoformat()
    (out / "results.json").write_text(json.dumps(res, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print("TOTAL USD {:.3f} -> {}".format(spent(), out / "results.json"))


if __name__ == "__main__":
    a = sys.argv[1:]
    main(a[0], float(a[a.index("--max-usd") + 1]) if "--max-usd" in a else 1.5)
