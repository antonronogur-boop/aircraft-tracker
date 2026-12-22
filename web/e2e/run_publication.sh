#!/usr/bin/env bash
# P0 edition publication — browser check on a fixture with a legacy (W46) and
# a p0-1 draft edition (W52). Needs `npx next build`. Writes only temp files.
set -u
cd "$(dirname "$0")/.."
PORT="${PORT:-3313}"; TMP="$(mktemp -d)"
node -e '
const rows=require("./e2e/fixture_rows.json");const l=rows.find(r=>r.week_label==="2026-W46");
const f=JSON.parse(JSON.stringify(l));f.week_label="2026-W52";f.period_start="2026-12-23";f.period_end="2026-12-29";f.report_id=99;
f.payload.week_label="2026-W52";f.payload.report_meta.week_label="2026-W52";
if(f.payload.command_brief){f.payload.command_brief.week_label="2026-W52";f.payload.command_brief.meta.week_label="2026-W52";}
f.payload.publication={status:"draft",rule:"p0-1"};require("fs").writeFileSync(process.argv[1],JSON.stringify([f,l]));' "$TMP/rows.json"
mkdir -p "$TMP/drafts"
export TOKEN="$(node -e 'process.stdout.write(require("crypto").randomBytes(32).toString("hex"))')"
SECRET="$(node -e 'process.stdout.write(require("crypto").randomBytes(32).toString("hex"))')"
REV="$(node -e 'const h=(s)=>require("crypto").createHash("sha256").update(s).digest("hex");process.stdout.write(JSON.stringify({"Analyst A":h(process.env.TOKEN)}))')"
pkill -f "next-server" >/dev/null 2>&1; sleep 1
AT_SESSION_SECRET="$SECRET" AT_REVIEWERS="$REV" AC_REPORT_FIXTURE="$TMP/rows.json" AC_DRAFT_STORE="file:$TMP/drafts" \
AC_EVENT_STATUS_FIXTURE="$(pwd)/e2e/fixture_event_states.json" nohup npx next start -p "$PORT" > "$TMP/server.log" 2>&1 &
for i in $(seq 1 30); do curl -s "http://localhost:$PORT/weekly" >/dev/null && break; sleep 1; done
BASE="http://localhost:$PORT" node e2e/publication.e2e.cjs; rc=$?
BASE="http://localhost:$PORT" ROWS="$TMP/rows.json" DRAFTS="$TMP/drafts" node e2e/editions.e2e.cjs || rc=1
pkill -f "next-server" >/dev/null 2>&1; rm -rf "$TMP"; exit $rc
