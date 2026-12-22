#!/usr/bin/env bash
# Command Brief — teljes ellenorzes egy adatkeszleten (adatbazis nelkul).
#   web/e2e/run_all.sh [rows.json] [week]
# Alapertelmezes: a szintetikus fixture (web/e2e/fixture_rows.json, 2026-W46).
# Kell: `next build` utan; Playwright + Chromium; pdftotext; LibreOffice (opcionalis).
set -u
cd "$(dirname "$0")/.."
ROWS="$(realpath "${1:-e2e/fixture_rows.json}")"
WEEK="${2:-2026-W46}"
OUT="$(pwd)/e2e-out/${WEEK}"
STORE="$(mktemp -d)"
PORT="${PORT:-3311}"
rm -rf "$OUT"; mkdir -p "$OUT"
pkill -f "next-server" >/dev/null 2>&1; sleep 1
# RH-01: a szerkesztes hitelesitett reviewerhez kotott. A tesztkornyezet ket
# TESZT-reviewert kap (csak ehhez a futashoz generalt tokenekkel); a szerver
# csak a tokenek SHA-256 lenyomatat ismeri, ugyanugy, mint elesben.
export E2E_TOKEN_A="$(node -e 'process.stdout.write(require("crypto").randomBytes(32).toString("hex"))')"
export E2E_TOKEN_B="$(node -e 'process.stdout.write(require("crypto").randomBytes(32).toString("hex"))')"
AT_SESSION_SECRET="$(node -e 'process.stdout.write(require("crypto").randomBytes(32).toString("hex"))')"
AT_REVIEWERS="$(node -e 'const h=(s)=>require("crypto").createHash("sha256").update(s).digest("hex");process.stdout.write(JSON.stringify({"Analyst A":h(process.env.E2E_TOKEN_A),"Duty Officer":h(process.env.E2E_TOKEN_B)}))')"
AT_SESSION_SECRET="$AT_SESSION_SECRET" AT_REVIEWERS="$AT_REVIEWERS" \
AC_REPORT_FIXTURE="$ROWS" AC_DRAFT_STORE="file:$STORE" AC_EVENT_STATUS_FIXTURE="$(pwd)/e2e/fixture_event_states.json" nohup npx next start -p "$PORT" > "$OUT/server.log" 2>&1 &
for i in $(seq 1 30); do curl -s "http://localhost:$PORT/weekly" >/dev/null && break; sleep 1; done
rc=0
echo "== auth guard unit tests";        node e2e/auth.unit.cjs || rc=1
echo "== write-endpoint inventory";     node e2e/write-guard.unit.cjs || rc=1
echo "== fleet apply policy + API";   node e2e/fleet-apply.unit.cjs || rc=1
echo "== edition publication";       node e2e/publication.unit.cjs || rc=1
echo "== release gate (W47 + API)";  node e2e/release-gate.unit.cjs || rc=1
echo "== draft model unit tests"; node e2e/draft.unit.cjs "$ROWS" "$WEEK" || rc=1
echo "== browser E2E";            BASE="http://localhost:$PORT" OUT="$OUT" WEEK="$WEEK" STRESS_WEEK="${STRESS_WEEK-2026-W40}" LEGACY_WEEK="${LEGACY_WEEK:-2026-W45}" node e2e/command-brief.e2e.cjs || rc=1
echo "== render fit (G5R)";       BASE="http://localhost:$PORT" WEEK="$WEEK" TOKEN="$E2E_TOKEN_A" node e2e/render-fit.e2e.cjs || rc=1
echo "== PDF / Word parity";      python3 e2e/check_parity.py "$OUT/published_brief.json" "$OUT/command_brief.pdf" "$OUT/command_brief.docx" || rc=1
echo "== Word template";          python3 e2e/check_template.py "$OUT/Command_Air_Intelligence_Brief.dotx" || rc=1
pkill -f "next-server" >/dev/null 2>&1
echo "== RESULT: $([ $rc = 0 ] && echo PASS || echo FAIL) ($WEEK)"
exit $rc
