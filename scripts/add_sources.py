# -*- coding: utf-8 -*-
"""Celzott forrasbovites — CSAK az uj forrasokat veszi fel.

A config/source_expansion.json forrasai kozul azokat szurja be az
ac_sources-ba, amelyek meg nincsenek ott. Meglevo forrast (a source policy
altal kikapcsoltat sem) NEM modosit — ezert nem a seed_database.py-t
hasznaljuk, ami minden forrast ujra enabled=true-ra allitana.

A "feed_url_fixes" bejegyzesek (meglevo forras javitott feed-URL-je) itt
is ervenyesulnek; a napi gyujtes (collect_rss.py) ugyanezt automatikusan
megteszi, ezert ez a script csak azonnali hatashoz kell.

Usage: python scripts/add_sources.py [--dry-run]
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import supabase_client as db  # noqa: E402

CFG = Path(__file__).resolve().parent.parent / "config" / \
    "source_expansion.json"


def main():
    dry = "--dry-run" in sys.argv
    cfg = Path(sys.argv[sys.argv.index("--file") + 1]) if "--file" in sys.argv else CFG
    wanted = json.loads(cfg.read_text(encoding="utf-8"))["sources"]
    if "--wave" in sys.argv:        # P1.3: sources are switched on in steps
        wave = int(sys.argv[sys.argv.index("--wave") + 1])
        wanted = [s for s in wanted if s.get("_wave") == wave]
    have = {s["source_id"] for s in db.select(
        "ac_sources", {"select": "source_id"})}
    new = [{k: v for k, v in s.items() if not k.startswith("_")}
           for s in wanted if s["source_id"] not in have]
    for s in wanted:
        print("  {} {:<32} {}".format(
            "NEW " if s["source_id"] not in have else "have",
            s["source_name"], s.get("rss_url")))
    if not dry:
        import collect_rss  # noqa: E402  (ugyanaz a javito logika)
        fixed = collect_rss.apply_feed_url_fixes()
        if fixed:
            print("Fixed {} feed URL(s).".format(fixed))
    if not new:
        print("Nothing to add.")
        return
    if dry:
        print("DRY RUN — {} source(s) would be added.".format(len(new)))
        return
    db.insert_ignore_duplicates("ac_sources", new, "source_id")
    print("Added {} source(s). They are collected from the next daily "
          "run.".format(len(new)))


if __name__ == "__main__":
    main()
