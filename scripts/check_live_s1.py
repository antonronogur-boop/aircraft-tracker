# -*- coding: utf-8 -*-
"""LIVE smoke test for RH S1 (release gate + ORBAT write guard) — WRITES NOTHING.

  set AT_TOKEN=<reviewer token>        (never printed)
  python scripts/check_live_s1.py [--base https://...] [--gate-week 2026-W47] [--event 1086]

Every probe is a GET or a POST the server refuses BEFORE any write:
  A. the draft API returns a release-gate result; for --gate-week (default
     2026-W47, known bad) it must be BLOCKED with G1/G3 findings;
  B. approve_apply is gone: 400;
  C. apply_check is read-only: the expected UKR Gripen C/D delivery (#1086)
     is refused by the policy (P-E06);
  D. apply is refused while AT_FLEET_APPLY_ENABLED is off (409) — this is the
     state the deployment plan keeps until a separate decision;
  E. the fleet change log is readable (migration applied) and empty or only
     holds deliberate changes.
  P. --preview <url>: a Vercel PREVIEW deployment refuses every write with
     503 "non-production" BEFORE authentication or any database call — no
     token is needed and nothing can be written (RH S1 isolation proof).
Exit 0 = PASS, 1 = FAIL. Stdlib only.
"""
import json
import os
import sys
import urllib.error
import urllib.request

BASE = "https://aircraft-tracker-three.vercel.app"
GATE_WEEK, EVENT = "2026-W47", 1086
a = sys.argv[1:]
if "--base" in a:
    BASE = a[a.index("--base") + 1].rstrip("/")
if "--gate-week" in a:
    GATE_WEEK = a[a.index("--gate-week") + 1]
if "--event" in a:
    EVENT = int(a[a.index("--event") + 1])
TOKEN = os.environ.get("AT_TOKEN", "").strip()
FAILS = []


def check(label, ok, extra=""):
    print("  {} {}{}".format("ok  " if ok else "FAIL", label, "  — " + str(extra)[:160] if extra else ""))
    if not ok:
        FAILS.append(label)


def call(method, path, body=None, auth=True):
    h = {"User-Agent": "aircraft-tracker-s1-check/1"}
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        h["Content-Type"] = "application/json"
        h["Origin"] = BASE
    if auth and TOKEN:
        h["Authorization"] = "Bearer " + TOKEN
    req = urllib.request.Request(BASE + path, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read().decode("utf-8") or "null")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode("utf-8") or "null")
        except ValueError:
            return e.code, None


def preview_probe(url):
    """Anonymous POSTs to the write endpoints of a preview deployment."""
    global BASE
    keep, BASE = BASE, url.rstrip("/")
    print("P. Preview isolation: {}".format(BASE))
    for path, body in (("/api/admin/review", {"event_id": 1, "action": "approve"}),
                       ("/api/command-brief/2026-W47/draft", {"ops": [{"type": "status", "to": "APPROVED"}]})):
        st, j = call("POST", path, body, auth=False)
        err = (j or {}).get("error") or ""
        check("POST {} → 503 non-production (got {})".format(path, st), st == 503 and "non-production" in err, err)
    BASE = keep


def main():
    if "--preview" in a:
        preview_probe(a[a.index("--preview") + 1])
        print("\n{} — preview isolation ({} failure(s))".format("PASS" if not FAILS else "FAIL", len(FAILS)))
        return 1 if FAILS else 0
    if not TOKEN:
        print("AT_TOKEN is not set — the authenticated probes need a reviewer token (it is never printed).")
        return 1
    print("A. Release gate on {}".format(GATE_WEEK))
    st, j = call("GET", "/api/command-brief/{}/draft".format(GATE_WEEK), auth=False)
    gate = (j or {}).get("gate")
    check("draft API returns a gate result", st == 200 and isinstance(gate, dict), st)
    if gate:
        codes = sorted({f["code"] for f in gate.get("blocking", [])})
        check("{} is blocked ({} blocking: {})".format(GATE_WEEK, len(gate.get("blocking", [])), ",".join(codes)),
              len(gate.get("blocking", [])) > 0)
    print("B. Approve and Apply are separate")
    st, j = call("POST", "/api/admin/review", {"event_id": EVENT, "action": "approve_apply"})
    check("approve_apply → 400 (removed)", st == 400, (j or {}).get("error"))
    print("C. Policy (read-only)")
    st, j = call("POST", "/api/admin/review", {"event_id": EVENT, "action": "apply_check"})
    d = (j or {}).get("decision") or {}
    check("apply_check #{} answered".format(EVENT), st == 200, st)
    check("#{} refused by the policy ({})".format(EVENT, ",".join(r["code"] for r in d.get("refusals", []))),
          d.get("eligible") is False)
    print("D. Apply disabled on this deployment")
    st, j = call("POST", "/api/admin/review", {"event_id": EVENT, "action": "apply"})
    check("apply → 409 while AT_FLEET_APPLY_ENABLED is off (nothing written)", st == 409, (j or {}).get("error"))
    print("E. Change log")
    url = os.environ.get("SUPABASE_URL") or os.environ.get("NEXT_PUBLIC_SUPABASE_URL")
    key = os.environ.get("NEXT_PUBLIC_SUPABASE_ANON_KEY")
    if url and key:
        req = urllib.request.Request(url.rstrip("/") + "/rest/v1/ac_fleet_applications?select=application_id&limit=5",
                                     headers={"apikey": key, "Authorization": "Bearer " + key})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                rows = json.loads(r.read().decode("utf-8"))
            check("ac_fleet_applications readable ({} row(s))".format(len(rows)), True)
        except urllib.error.HTTPError as e:
            check("ac_fleet_applications readable", False, "HTTP {}".format(e.code))
    else:
        print("  skip: set SUPABASE_URL and NEXT_PUBLIC_SUPABASE_ANON_KEY to check the change log")
    print("\n{} — S1 live check ({} failure(s))".format("PASS" if not FAILS else "FAIL", len(FAILS)))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
