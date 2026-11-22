#!/usr/bin/env bash
# G5R on the REAL W47 brief (archived baseline, no analyst draft): proves the
# page-fit check sees the p.3 overflow that the released PDF clipped, and that
# the server refuses the approval. Needs `npx next build` first. Writes only
# into a temporary draft store.
set -u
cd "$(dirname "$0")/.."
PORT="${PORT:-3312}"
TMP="$(mktemp -d)"
node -e 'const d=require("./e2e/fixtures/w47_release_gate.json");require("fs").writeFileSync(process.argv[1]+"/rows.json",JSON.stringify([d.row]));require("fs").writeFileSync(process.argv[1]+"/states.json",JSON.stringify(d.event_states))' "$TMP"
export TOKEN="$(node -e 'process.stdout.write(require("crypto").randomBytes(32).toString("hex"))')"
SECRET="$(node -e 'process.stdout.write(require("crypto").randomBytes(32).toString("hex"))')"
REV="$(node -e 'const h=(s)=>require("crypto").createHash("sha256").update(s).digest("hex");process.stdout.write(JSON.stringify({"Analyst A":h(process.env.TOKEN)}))')"
pkill -f "next-server" >/dev/null 2>&1; sleep 1
AT_SESSION_SECRET="$SECRET" AT_REVIEWERS="$REV" AC_REPORT_FIXTURE="$TMP/rows.json" AC_DRAFT_STORE="file:$TMP" \
AC_EVENT_STATUS_FIXTURE="$TMP/states.json" nohup npx next start -p "$PORT" > "$TMP/server.log" 2>&1 &
for i in $(seq 1 30); do curl -s "http://localhost:$PORT/weekly" >/dev/null && break; sleep 1; done
BASE="http://localhost:$PORT" WEEK=2026-W47 node e2e/render-fit.e2e.cjs; rc=$?
pkill -f "next-server" >/dev/null 2>&1
rm -rf "$TMP"
exit $rc
