# -*- coding: utf-8 -*-
"""RH S1 — the pipeline cannot write production from a non-master Actions run.
Offline: no network call is made (the refusal happens before the request)."""
import os
import sys

os.environ.setdefault("SUPABASE_URL", "https://offline.invalid")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "offline-test-key")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import supabase_client as S  # noqa: E402

FAILS = []


def check(label, cond, extra=""):
    print("  {} {}{}".format("ok  " if cond else "FAIL", label, "  — " + extra if extra else ""))
    if not cond:
        FAILS.append(label)


check("local run (no GITHUB_ACTIONS): writes allowed", S.write_refusal({}) is None)
check("Actions on master: allowed", S.write_refusal({"GITHUB_ACTIONS": "true", "GITHUB_REF_NAME": "master", "GITHUB_REF_TYPE": "branch"}) is None)
check("Actions on s1-release-gate: refused", S.write_refusal({"GITHUB_ACTIONS": "true", "GITHUB_REF_NAME": "s1-release-gate", "GITHUB_REF_TYPE": "branch"}) is not None)
check("Actions on a tag named master: refused", S.write_refusal({"GITHUB_ACTIONS": "true", "GITHUB_REF_NAME": "master", "GITHUB_REF_TYPE": "tag"}) is not None)
check("Actions without a ref: refused", S.write_refusal({"GITHUB_ACTIONS": "true"}) is not None)

calls = []
S.urllib.request.urlopen = lambda *a, **k: calls.append(a) or (_ for _ in ()).throw(AssertionError("network"))
os.environ.update({"GITHUB_ACTIONS": "true", "GITHUB_REF_NAME": "s1-release-gate", "GITHUB_REF_TYPE": "branch"})
for fn, args in (("insert", ("ac_events", {"x": 1})), ("update", ("ac_events", {"event_id": "eq.1"}, {"x": 1})),
                 ("upsert", ("ac_fleets", [{"x": 1}], "fleet_id"))):
    try:
        getattr(S, fn)(*args)
        check("{} from a branch run is refused".format(fn), False, "accepted")
    except SystemExit as e:
        check("{} from a branch run is refused before any request".format(fn), "REFUSED" in str(e) and not calls)
print("\n{} — branch guard ({} failure(s))".format("PASS" if not FAILS else "FAIL", len(FAILS)))
sys.exit(1 if FAILS else 0)
