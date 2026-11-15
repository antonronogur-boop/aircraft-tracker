# -*- coding: utf-8 -*-
"""ELES fust-teszt az irasi utak vedelmere (RH-01) — SEMMIT NEM IR.

  python scripts/check_live_auth.py [--base https://...] [--week 2026-W46]

Minden proba vagy GET, vagy olyan POST, amelyet a vegpont MEG AZ ADATBAZIS
ELERESE ELOTT elutasit: hitelesites nelkul 401-gyel, ervenyes tokennel pedig
ures keres miatt 400-zal. Ezt a web/e2e/write-guard.unit.cjs bizonyitja
(a kezelok ilyenkor egyetlen kimeno hivast sem tesznek).

Mit ellenoriz:
  A. a nyilvanos, csak olvaso oldalak es API-k tovabbra is mukodnek;
  B. hitelesites nelkul MINDEN irasi vegpont 401 (nem 400, nem 200) —
     a meg nem letezo API-utak is (alapertelmezett tiltas);
  C. a megszunt x-brief-editor-token fejlec es egy hamis token semmit nem nyit;
  D. a review-sor es a szerkeszto oldal bejelentkezesre iranyit at;
  E. (opcionalis) ervenyes reviewer-tokennel a hitelesites atmegy: az ures
     keres 400-at kap. A token az AT_TOKEN kornyezeti valtozobol jon; a
     szkript soha nem irja ki.

503 az irasi vegponton = a telepites ZARVA van, de nincs beallitva
(AT_REVIEWERS / AT_SESSION_SECRET hianyzik): biztonsagos, de a szerkesztes
nem mukodik — FIGYELMEZTETES, nem hiba.

Kilepesi kod: 0 = PASS, 1 = FAIL. Csak stdlib.
"""
import json
import os
import sys
import urllib.error
import urllib.request

BASE = "https://aircraft-tracker-three.vercel.app"
WEEK = "latest"
args = sys.argv[1:]
if "--base" in args:
    BASE = args[args.index("--base") + 1].rstrip("/")
if "--week" in args:
    WEEK = args[args.index("--week") + 1]

FAILS, WARNS = [], []


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):  # ne kovesse: a Location kell
        return None


OPENER = urllib.request.build_opener(_NoRedirect)


def call(method, path, body=None, headers=None, limit=2000):
    data = None if body is None else json.dumps(body).encode("utf-8")
    h = {"User-Agent": "aircraft-tracker-live-auth-check/1"}
    if data is not None:
        h["Content-Type"] = "application/json"
    h.update(headers or {})
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers=h)
    try:
        with OPENER.open(req, timeout=30) as r:
            return r.status, dict(r.headers), r.read(limit)
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read(limit)
    except Exception as e:  # noqa: BLE001
        return 0, {}, str(e).encode("utf-8")


def check(label, ok, extra=""):
    print("  {} {}{}".format("ok  " if ok else "FAIL", label,
                            "  — " + str(extra) if extra != "" else ""))
    if not ok:
        FAILS.append(label)


def closed(label, status):
    """Hitelesites nelkuli iras: 401 a jo; 503 = zarva, de nincs beallitva."""
    if status == 503:
        print("  warn {}  — 503: closed, but the deployment is not "
              "configured (editing disabled)".format(label))
        WARNS.append(label)
        return
    check(label + " → 401", status == 401, status)


def main():
    print("Live write-path check — {} (nothing is written)".format(BASE))

    print("\nA. Public read-only functions still work")
    for p in ("/", "/weekly", "/countries", "/aircraft",
              "/weekly/command-brief"):
        s, _, _ = call("GET", p)
        check("GET {} → 200".format(p), s == 200, s)
    s, _, body = call("GET", "/api/command-brief/{}/draft".format(WEEK),
                      limit=20_000_000)
    check("GET /api/command-brief/{}/draft → 200 (public read)".format(WEEK),
          s == 200, s)
    rev0 = None
    try:
        d = json.loads(body.decode("utf-8", "replace"))["draft"]
        rev0 = (d["revision"], d["status"], len(d.get("audit") or []))
    except Exception:  # noqa: BLE001
        rev0 = None
    s, h, _ = call("GET", "/api/command-brief/template")
    check("GET /api/command-brief/template → 200", s == 200, s)

    print("\nB. Every write endpoint refuses an unauthenticated request")
    writes = [
        ("POST", "/api/admin/review", {}),
        ("POST", "/api/admin/review", {"event_id": 0, "action": "noop"}),
        ("POST", "/api/command-brief/{}/draft".format(WEEK), {"ops": []}),
        ("PUT", "/api/command-brief/{}/draft".format(WEEK), {"ops": []}),
        ("PATCH", "/api/admin/review", {}),
        ("DELETE", "/api/admin/review", None),
        ("POST", "/api/rh01-route-that-does-not-exist", {}),
        ("DELETE", "/api/command-brief/{}/docx".format(WEEK), None),
    ]
    for method, path, body in writes:
        s, _, _ = call(method, path, body)
        closed("{} {} without credentials".format(method, path), s)
    s, _, _ = call("GET", "/api/admin/anything")
    closed("GET /api/admin/* without credentials", s)

    print("\nC. Retired and forged credentials open nothing")
    forged = [
        ("x-brief-editor-token header", {"x-brief-editor-token": "0" * 64}),
        ("forged bearer token", {"Authorization": "Bearer " + "0" * 64}),
        ("forged session cookie", {"Cookie": "at_session=eyJuIjoieCJ9." + "0" * 64}),
        ("cross-site Origin", {"Origin": "https://example.invalid"}),
    ]
    for name, hdr in forged:
        for path, body in (("/api/admin/review", {}),
                           ("/api/command-brief/{}/draft".format(WEEK),
                            {"ops": []})):
            s, _, _ = call("POST", path, body, hdr)
            closed("POST {} with {}".format(path, name), s)
    s, h, _ = call("POST", "/api/auth/login", {"token": "0" * 64})
    check("sign-in with a wrong token → 401 or 503, no session cookie",
          s in (401, 503) and "at_session=" not in (h.get("Set-Cookie") or
                                                    h.get("set-cookie") or ""), s)

    print("\nD. Review queue and editor pages require sign-in")
    for p in ("/admin/review", "/weekly/command-brief/edit",
              "/weekly/{}/command/edit".format(
                  WEEK if WEEK != "latest" else "2026-W46")):
        s, h, _ = call("GET", p)
        loc = h.get("Location") or h.get("location") or ""
        check("GET {} → redirect to /login".format(p),
              300 <= s < 400 and "/login" in loc, "{} {}".format(s, loc))

    token = (os.environ.get("AT_TOKEN") or "").strip()
    if token:
        print("\nE. A valid reviewer token authenticates (empty request → 400)")
        hdr = {"Authorization": "Bearer " + token}
        s, _, body = call("POST", "/api/admin/review", {}, hdr)
        if s == 500 and b"server not configured" in body:
            # A hitelesites atment; a telepitesen nincs adatbazis-irokulcs
            # (pl. a STEP 0 kapcsoloja utan), tehat iras nem lehetseges.
            print("  warn POST /api/admin/review, valid token  — authenticated, "
                  "but SUPABASE_SERVICE_ROLE_KEY is not set on this "
                  "deployment (review decisions cannot be saved)")
            WARNS.append("review: database write key not configured")
        else:
            check("POST /api/admin/review, valid token, empty body → 400",
                  s == 400, s)
        s, _, _ = call("POST", "/api/command-brief/{}/draft".format(WEEK),
                       {"ops": []}, hdr)
        check("POST /api/command-brief/{}/draft, valid token, empty ops → 400"
              .format(WEEK), s == 400, s)
        s, _, body = call("GET", "/api/auth/me", None, hdr)
        check("GET /api/auth/me, valid token → 200 with the reviewer name",
              s == 200 and b'"name"' in body, s)
    else:
        print("\nE. skipped — set AT_TOKEN to also verify that a valid "
              "reviewer token authenticates")

    print("\nF. This check changed nothing")
    s, _, body = call("GET", "/api/command-brief/{}/draft".format(WEEK),
                      limit=20_000_000)
    try:
        d = json.loads(body.decode("utf-8", "replace"))["draft"]
        rev1 = (d["revision"], d["status"], len(d.get("audit") or []))
    except Exception:  # noqa: BLE001
        rev1 = None
    check("draft revision / status / audit length identical before and after "
          "{}".format(rev0), rev0 is not None and rev0 == rev1, rev1)

    print("\n{} — {} failure(s), {} warning(s)".format(
        "FAIL" if FAILS else "PASS", len(FAILS), len(WARNS)))
    closed_503 = [w for w in WARNS if "credentials" in w or " with " in w]
    if closed_503:
        print("  {} write probe(s) answered 503: every write is CLOSED, but "
              "AT_REVIEWERS / AT_SESSION_SECRET are not set on this "
              "deployment, so reviewers cannot sign in yet.".format(
                  len(closed_503)))
    for w in WARNS:
        if w not in closed_503:
            print("  warning: {}".format(w))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
