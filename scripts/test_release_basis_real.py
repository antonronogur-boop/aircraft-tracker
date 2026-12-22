# -*- coding: utf-8 -*-
"""AT-01 on the REAL published weeks W47–W51 (read-only export, offline).

  AT_P00_EXPORT=<export dir> python scripts/test_release_basis_real.py

1. reproduces the fault on the published products (withheld KJ text found);
2. re-derives every week in isolation with the current rules
   (scripts/rebuild_week.py) and requires 0 restatements in all three
   products, while the separately reported facts stay (fact-only items).
Skips (exit 0) when the export is not available.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
EXPORT = os.environ.get("AT_P00_EXPORT")
if not EXPORT or not os.path.isdir(EXPORT):
    print("[skip] AT_P00_EXPORT not set — real-week test skipped")
    sys.exit(0)
import ac_release as R  # noqa: E402
import rebuild_week as RW  # noqa: E402

FAILS = []


def check(label, ok, extra=""):
    print("  {} {}{}".format("ok  " if ok else "FAIL", label, "  — " + str(extra)[:200] if extra else ""))
    if not ok:
        FAILS.append(label)


for wk in ("2026-W47", "2026-W48", "2026-W49", "2026-W50", "2026-W51"):
    pub, p = RW.rebuild(EXPORT, wk)
    wh = pub.get("judgements_requiring_review") or []
    before = R.leaks(R.product_texts(pub), {}, wh, pub.get("developments"))
    after = R.leaks(R.product_texts(p), p["release_manifest"], wh, pub.get("developments"))
    print("{} withheld {}".format(wk, [j.get("id") for j in wh]))
    if wh:
        check("{}: the published products restate the withheld judgement(s) ({} place(s)) — fault reproduced".format(
            wk, len(before)), len(before) > 0, [x["where"] for x in before][:6])
    check("{}: re-derived products — 0 restatements".format(wk), not after, [x["where"] for x in after])
    fo = [d for d in p["developments"] if d.get("release_status") == "fact_only"]
    if wh:
        check("{}: the reported facts on the withheld evidence stay, as facts ({})".format(wk, len(fo)),
              fo and all(d.get("fact") for d in fo), [d.get("title", "")[:40] for d in fo])
        cb = p["command_brief"]
        refs = {r for x in cb["page1"]["primary"] + cb["page1"]["secondary_watch"] for r in x.get("refs") or []}
        check("{}: no fact-only item is a leadership item".format(wk),
              not any(d.get("ref") in refs for d in fo))
print("\n{} — release basis on real weeks ({} failure(s))".format("PASS" if not FAILS else "FAIL", len(FAILS)))
sys.exit(1 if FAILS else 0)
