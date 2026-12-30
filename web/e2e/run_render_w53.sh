#!/usr/bin/env bash
# The W53 page 4 (38 px too long in the reviewer's browser) must fit now, and
# the air-war items of page 2 must be editable. Needs `npx next build` first.
set -u
cd "$(dirname "$0")/.."
PORT="${PORT:-3314}"
TMP="$(mktemp -d)"
node e2e/make_w53_rows.cjs "$TMP/rows.json"
export TOKEN="$(node -e 'process.stdout.write(require("crypto").randomBytes(32).toString("hex"))')"
SECRET="$(node -e 'process.stdout.write(require("crypto").randomBytes(32).toString("hex"))')"
REV="$(node -e 'process.stdout.write(JSON.stringify({"Analyst A":require("crypto").createHash("sha256").update(process.env.TOKEN).digest("hex")}))')"
pkill -f "next-server" >/dev/null 2>&1; sleep 1
AT_SESSION_SECRET="$SECRET" AT_REVIEWERS="$REV" AC_REPORT_FIXTURE="$TMP/rows.json" AC_DRAFT_STORE="file:$TMP" \
AC_EVENT_STATUS_FIXTURE="$PWD/e2e/fixture_event_states.json" nohup npx next start -p "$PORT" > "$TMP/server.log" 2>&1 &
for i in $(seq 1 30); do curl -s "http://localhost:$PORT/weekly" >/dev/null && break; sleep 1; done
BASE="http://localhost:$PORT" node e2e/w53.e2e.cjs; rc=$?
pkill -f "next-server" >/dev/null 2>&1
rm -rf "$TMP"
exit $rc
