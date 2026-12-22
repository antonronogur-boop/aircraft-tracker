# -*- coding: utf-8 -*-
"""AT-01..AT-30: runs the automated tests and writes one results table.
  python scripts/run_acceptance.py <export_dir> [web_log ...] [--out docs/AT_RESULTS.md]
States: PASS, FAIL, BLOCKED (cannot be decided here), NOT RUN. A test that did
not run is never a PASS. Web logs are the saved output of the browser tests."""
import os
import re
import subprocess
import sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
NOTES = {      # what the automated check does not prove
    "AT-03": "source counts come from the stored event records; articles are not re-read",
    "AT-17": "W46 predecessor (W45) is not in the export",
    "AT-25": "page reader and empty-page rule tested; see docs/SOURCE_PLAN_P1.csv for the countries still open",
    "AT-28": "tested on a throw-away database and stub feeds, not in production",
    "AT-30": "tested on a throw-away database, not in production"}
TITLES = {1: "Withheld claim on no route", 2: "One QA count", 3: "One origin count per claim", 4: "One decision on Hungary relevance",
          5: "Planned signature is a plan", 6: "Viper Shield counted once", 7: "One date per milestone", 8: "Late source, old event",
          9: "Background is not evidence", 10: "Repeated F-35I adds nothing", 11: "Changed event counts explained", 12: "Every record classified",
          13: "Wrong version cannot be released", 14: "Repeat, correction, two contracts", 15: "Time window edges", 16: "One release, four languages",
          17: "Fate of the 25 watch items", 18: "Returning programmes need news", 19: "Procurement cover is not air activity cover",
          20: "Hungarian domestic news", 21: "Trial, exercise, use, result", 22: "One night, four reports", 23: "Six of seven days",
          24: "Quiet week, lost source", 25: "All countries accounted for", 26: "Four landscape slides", 27: "Readable, nothing cut off",
          28: "Source, export, collector failure", 29: "Same input, same output", 30: "Rollback during collection"}


def main(a):
    out = Path(a[a.index("--out") + 1]) if "--out" in a else HERE.parent / "docs" / "AT_RESULTS.md"
    a = [x for i, x in enumerate(a) if x != "--out" and (i == 0 or a[i - 1] != "--out")]
    env = dict(os.environ, AT_P00_EXPORT=a[0], SUPABASE_URL="https://offline.invalid", SUPABASE_SERVICE_ROLE_KEY="offline")
    res, broken = {}, []

    def take(name, text):
        head = None
        for line in text.splitlines():
            if not line.startswith("  "):
                head = re.findall(r"AT-\d\d", line) or (None if line.strip() else head)
                continue
            m = re.match(r"\s+(ok|FAIL|PASS)\b\s*(.*)", line)
            if m:
                for at in set(re.findall(r"AT-\d\d", m.group(2)) or head or []):
                    res.setdefault(at, []).append((m.group(1) != "FAIL", name))
    for t in sorted(HERE.glob("test_*.py")):
        r = subprocess.run([sys.executable, str(t)], capture_output=True, text=True, env=env, cwd=str(HERE.parent), timeout=600)
        take(t.name, r.stdout)
        if r.returncode:
            broken.append(t.name)
    for w in a[1:]:
        t = Path(w).read_text(encoding="utf-8", errors="replace")
        head = "deck.e2e.cjs" if "landscape pages" in t else Path(w).name
        for line in t.splitlines():
            m = re.match(r"\s+(ok|FAIL)\s+(.*)", line)
            if m and head == "deck.e2e.cjs":
                for at in ("AT-26", "AT-27"):
                    res.setdefault(at, []).append((m.group(1) == "ok", head))
    rows, n = [], {}
    for i in range(1, 31):
        at = "AT-{:02d}".format(i)
        c = res.get(at, [])
        st = "NOT RUN" if not c else "FAIL" if not all(ok for ok, _ in c) else "PASS"
        if at in ("AT-26",) and not any(f == "deck.e2e.cjs" for _, f in c):
            st = "NOT RUN"
        n[st] = n.get(st, 0) + 1
        rows.append("| {} | {} | {} | {} | {} | {} |".format(at, TITLES[i], st, len(c), ", ".join(sorted({f for _, f in c})) or "-", NOTES.get(at, "")))
    out.write_text("# Acceptance tests AT-01 to AT-30\n\n{}\n\n| ID | Case | State | Checks | Test file | What this does not prove |\n|---|---|---|---|---|---|\n{}\n".format(
        ", ".join("{}: {}".format(k, v) for k, v in sorted(n.items())) + (". Test files with an error: " + ", ".join(broken) if broken else ". All test files finished without error") + ".",
        "\n".join(rows)), encoding="utf-8")
    print(out.read_text(encoding="utf-8"))
    return 1 if broken or n.get("FAIL") else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
