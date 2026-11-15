/* RH-01 — WRITE-ENDPOINT INVENTORY + anonymous-write regression test.
 *   node e2e/write-guard.unit.cjs [--inventory]
 *
 * The inventory is DISCOVERED, not listed by hand: every src/app/api route
 * file is scanned for exported POST / PUT / PATCH / DELETE handlers. For each
 * one found the test proves, with the real handler and the real middleware:
 *   1. the source calls authenticate() before anything else can happen;
 *   2. without credentials the handler answers 401 and makes NO outbound call
 *      (global fetch is replaced by a recorder — the database is never reached);
 *   3. on an unconfigured deployment it answers 503 — also with a valid token;
 *   4. the middleware refuses the same request before the handler runs;
 *   5. with a valid reviewer token and an EMPTY body it answers 400 and still
 *      makes no outbound call — this is what makes the production smoke test
 *      (scripts/check_live_auth.py) non-mutating.
 * A route added later without the guard fails this test. No database, no
 * network, no browser. Exit code 1 on any failure. */
const fs = require("fs");
const path = require("path");
const crypto = require("crypto");
const SRC = path.join(__dirname, "..", "src");
const jiti = require("jiti")(__filename, { alias: { "@": SRC }, interopDefault: true });
const { NextRequest } = require("next/server");

const fails = [];
const ok = (label, cond, extra = "") => {
  console.log(`  ${cond ? "ok  " : "FAIL"} ${label}${extra ? "  — " + extra : ""}`);
  if (!cond) fails.push(label);
};
const sha = (s) => crypto.createHash("sha256").update(s, "utf8").digest("hex");
const TOKEN = "f".repeat(64);
const ENV = { AT_SESSION_SECRET: "write-guard-unit-secret-0123456789abcdef", AT_REVIEWERS: JSON.stringify({ "Test Reviewer": sha(TOKEN) }) };
const setEnv = (e) => { for (const k of ["AT_SESSION_SECRET", "AT_REVIEWERS"]) { if (e[k] === undefined) delete process.env[k]; else process.env[k] = e[k]; } };

// These establish / clear the session, so they cannot require one. They are
// still exercised below: they must never reach the database.
const SELF_AUTHENTICATING = { "/api/auth/login": "exchanges a reviewer token for a session; verifies the token itself",
                              "/api/auth/logout": "clears the session cookie" };
const WRITE_METHODS = ["POST", "PUT", "PATCH", "DELETE"];
const SAMPLE = { week: "2026-W46", id: "1" };

function walk(dir) {
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap((e) =>
    e.isDirectory() ? walk(path.join(dir, e.name)) : /^route\.(ts|tsx|js)$/.test(e.name) ? [path.join(dir, e.name)] : []);
}
function exportedMethods(source) {
  const out = new Set();
  for (const m of source.matchAll(/export\s+(?:async\s+)?function\s+([A-Z]+)\b/g)) out.add(m[1]);
  for (const m of source.matchAll(/export\s+const\s+([A-Z]+)\s*=/g)) out.add(m[1]);
  for (const m of source.matchAll(/export\s*\{([^}]*)\}/g)) m[1].split(",").forEach((x) => out.add(x.trim().split(/\s+as\s+/).pop()));
  return [...out].filter((x) => ["GET", "HEAD", "OPTIONS", ...WRITE_METHODS].includes(x));
}
/** The first statement of a guarded handler body is the authenticate() call. */
function guardedFirst(source, method) {
  const i = source.search(new RegExp(`export\\s+(?:async\\s+)?function\\s+${method}\\b`));
  if (i < 0) return false;
  const body = source.slice(source.indexOf("{", source.indexOf(")", i)) + 1);
  const firstCode = body.replace(/\/\/[^\n]*\n/g, "\n").replace(/\/\*[\s\S]*?\*\//g, "").trimStart();
  return /^const\s+\w+\s*=\s*await\s+authenticate\(req\)\s*;\s*if\s*\(\s*!\w+\.ok\s*\)/.test(firstCode);
}

const files = walk(path.join(SRC, "app", "api"));
const inventory = files.map((f) => {
  const rel = path.relative(path.join(SRC, "app"), f).split(path.sep).join("/");
  const route = "/" + rel.replace(/\/route\.\w+$/, "");
  const source = fs.readFileSync(f, "utf8");
  return { file: "web/src/app/" + rel, route, url: route.replace(/\[(\w+)\]/g, (_, k) => SAMPLE[k] || "x"),
           source, methods: exportedMethods(source) };
});
const writers = inventory.flatMap((r) => r.methods.filter((m) => WRITE_METHODS.includes(m)).map((m) => ({ ...r, method: m })));

if (process.argv.includes("--inventory")) {
  for (const r of inventory) console.log(`${r.route}\t${r.methods.join(",")}\t${r.file}`);
  process.exit(0);
}

(async () => {
  console.log(`Write-endpoint inventory: ${writers.length} write handler(s) in ${inventory.length} API route file(s)`);
  for (const r of inventory) console.log(`    ${r.route}  [${r.methods.join(", ")}]`);
  ok("the inventory is not empty (the scanner sees the route files)", writers.length >= 2 && inventory.length >= 4);

  console.log("The scanner itself (negative controls)");
  ok("an unguarded handler is detected", guardedFirst('export async function POST(req: Request) {\n  const b = await req.json();\n  return save(b);\n}', "POST") === false);
  ok("a guard that is not the first statement is detected", guardedFirst('export async function POST(req: Request) {\n  const b = await req.json();\n  const who = await authenticate(req);\n  if (!who.ok) return x;\n}', "POST") === false);
  ok("a guarded handler is recognised", guardedFirst('export async function POST(req: Request) {\n  // comment\n  const who = await authenticate(req);\n  if (!who.ok) {\n    return x;\n  }\n}', "POST") === true);
  ok("export const POST = … is seen as a write handler", exportedMethods("export const POST = async () => {};").includes("POST"));

  const realFetch = globalThis.fetch;
  let calls = [];
  globalThis.fetch = async (...a) => { calls.push(String(a[0])); throw new Error("outbound call attempted in a guard test: " + a[0]); };
  process.env.NEXT_PUBLIC_SUPABASE_URL = "https://offline.invalid";
  process.env.SUPABASE_SERVICE_ROLE_KEY = "offline-test-key";
  const M = jiti("../src/middleware.ts");
  const mk = (r, headers, bodyText) => new NextRequest("https://tracker.example" + r.url, {
    method: r.method, headers: { host: "tracker.example", "content-type": "application/json", ...headers },
    body: bodyText });
  const ctx = { params: SAMPLE };

  for (const r of writers) {
    const label = `${r.method} ${r.route}`;
    console.log(label);
    const handler = jiti(path.join(SRC, "app", r.route.slice(1), "route.ts"))[r.method];
    ok(`${label}: handler is exported`, typeof handler === "function");
    const selfAuth = Object.prototype.hasOwnProperty.call(SELF_AUTHENTICATING, r.route);
    if (selfAuth) {
      console.log(`    (self-authenticating: ${SELF_AUTHENTICATING[r.route]})`);
      setEnv(ENV); calls = [];
      let res = await handler(mk(r, {}, "{}"), ctx);
      ok(`${label}: no token → no session cookie is issued`, !/at_session=[^;]{10,}/.test(res.headers.get("set-cookie") || ""), String(res.status));
      res = await handler(mk(r, {}, JSON.stringify({ token: "0".repeat(64) })), ctx);
      ok(`${label}: wrong token → no session cookie is issued`, !/at_session=[^;]{10,}/.test(res.headers.get("set-cookie") || ""), String(res.status));
      setEnv({});
      res = await handler(mk(r, {}, JSON.stringify({ token: TOKEN })), ctx);
      ok(`${label}: unconfigured deployment → no session cookie is issued`, !/at_session=[^;]{10,}/.test(res.headers.get("set-cookie") || ""), String(res.status));
      ok(`${label}: never reaches the database`, calls.length === 0, calls.join(" "));
      continue;
    }
    ok(`${label}: authenticate() is the first statement of the handler`, guardedFirst(r.source, r.method));

    setEnv(ENV); calls = [];
    let res = await handler(mk(r, {}, JSON.stringify({ event_id: 1, action: "approve", ops: [{ type: "status", to: "APPROVED" }] })), ctx);
    ok(`${label}: no credentials → 401`, res.status === 401, String(res.status));
    res = await handler(mk(r, { authorization: "Bearer " + "0".repeat(64) }, JSON.stringify({ event_id: 1, action: "approve" })), ctx);
    ok(`${label}: wrong token → 401`, res.status === 401, String(res.status));
    res = await handler(mk(r, { "x-brief-editor-token": TOKEN }, JSON.stringify({ ops: [{ type: "status", to: "APPROVED" }] })), ctx);
    ok(`${label}: retired editor-token header → 401`, res.status === 401, String(res.status));
    ok(`${label}: refused requests never reach the database`, calls.length === 0, calls.join(" "));
    let mres = await M.middleware(mk(r, {}, "{}"));
    ok(`${label}: middleware refuses it before the handler (401)`, mres.status === 401, String(mres.status));

    setEnv({}); calls = [];
    res = await handler(mk(r, { authorization: "Bearer " + TOKEN }, JSON.stringify({ event_id: 1, action: "approve" })), ctx);
    ok(`${label}: unconfigured deployment → 503 even with a valid token (fail closed)`, res.status === 503, String(res.status));
    ok(`${label}: unconfigured deployment never reaches the database`, calls.length === 0, calls.join(" "));
    mres = await M.middleware(mk(r, { authorization: "Bearer " + TOKEN }, "{}"));
    ok(`${label}: middleware answers 503 on an unconfigured deployment`, mres.status === 503, String(mres.status));

    setEnv(ENV); calls = [];
    const empty = r.route.includes("/draft") ? JSON.stringify({ ops: [] }) : "{}";
    res = await handler(mk(r, { authorization: "Bearer " + TOKEN }, empty), ctx);
    ok(`${label}: valid token + empty request → 400 (authenticated, nothing to do)`, res.status === 400, String(res.status));
    ok(`${label}: the empty authenticated probe makes no database call (smoke test is non-mutating)`, calls.length === 0, calls.join(" "));
  }

  // The review decision and its audit trail are ONE write (no decision without a reviewer).
  console.log("Review decision audit trail");
  {
    setEnv(ENV);
    const review = jiti(path.join(SRC, "app", "api", "admin", "review", "route.ts")).POST;
    const post = (body) => new NextRequest("https://tracker.example/api/admin/review", { method: "POST",
      headers: { host: "tracker.example", "content-type": "application/json", authorization: "Bearer " + TOKEN }, body: JSON.stringify(body) });
    let sent = [];
    const fake = (handler) => { sent = []; globalThis.fetch = async (url, init = {}) => { sent.push({ url: String(url), method: init.method || "GET", body: init.body ? JSON.parse(init.body) : null }); return handler(String(url), init); }; };
    const resp = (status, body = []) => new Response(status === 204 ? null : JSON.stringify(body), { status });

    fake(() => resp(204, null));
    let res = await review(post({ event_id: 77, action: "approve", actor: "Mallory", reviewed_by: "Mallory" }));
    let j = await res.json();
    const patch = sent.find((x) => x.method === "PATCH");
    ok("approve: 200 and the response names the authenticated reviewer", res.status === 200 && j.reviewed_by === "Test Reviewer");
    ok("approve: ONE update carries status + reviewed_by + reviewed_at", sent.filter((x) => x.method === "PATCH").length === 1
       && patch.body.review_status === "approved" && patch.body.reviewed_by === "Test Reviewer" && /^\d{4}-\d\d-\d\dT/.test(patch.body.reviewed_at));
    ok("approve: the update targets exactly the one event id", /ac_events\?event_id=eq\.77$/.test(patch.url));
    ok("a reviewer name sent in the request body is ignored", patch.body.reviewed_by !== "Mallory");

    fake((url, init) => (init.method === "PATCH" ? resp(400, { code: "PGRST204" }) : resp(400, { code: "42703" })));
    res = await review(post({ event_id: 77, action: "reject" }));
    ok("audit columns missing → 503, the decision is NOT stored", res.status === 503 && /add_rh_review_audit\.sql/.test((await res.json()).error));
    ok("audit columns missing → no fallback update without the reviewer", sent.filter((x) => x.method === "PATCH").every((x) => "reviewed_by" in x.body) && sent.filter((x) => x.method === "PATCH").length === 1);

    fake((url, init) => (init.method === "PATCH" ? resp(500) : resp(200, [{ reviewed_by: null }])));
    res = await review(post({ event_id: 77, action: "approve" }));
    ok("database error → 502, no decision stored, no retry without audit", res.status === 502 && sent.filter((x) => x.method === "PATCH").length === 1);

    fake(() => resp(204, null));
    for (const bad of [{ event_id: "77&review_status=eq.pending", action: "approve" }, { event_id: "77", action: "approve" },
                       { event_id: -1, action: "approve" }, { event_id: 1.5, action: "approve" }, { event_id: 77, action: "delete" }]) {
      res = await review(post(bad));
      ok(`crafted request ${JSON.stringify(bad)} → 400, nothing sent`, res.status === 400 && sent.length === 0);
      sent = [];
    }
    globalThis.fetch = async (...a) => { calls.push(String(a[0])); throw new Error("outbound call attempted"); };
  }

  // Source-level backstop: nothing under src/ writes to the database outside a guarded route.
  console.log("Service-role key usage");
  const all = (function w(d) { return fs.readdirSync(d, { withFileTypes: true }).flatMap((e) => e.isDirectory() ? w(path.join(d, e.name)) : /\.(ts|tsx)$/.test(e.name) ? [path.join(d, e.name)] : []); })(SRC);
  const users = all.filter((f) => /SUPABASE_SERVICE_ROLE_KEY/.test(fs.readFileSync(f, "utf8"))).map((f) => path.relative(SRC, f).split(path.sep).join("/")).sort();
  const EXPECTED = ["app/api/admin/review/route.ts", "lib/draftStore.ts"];
  ok("the service-role key is read only by the two known server modules", JSON.stringify(users) === JSON.stringify(EXPECTED), users.join(", "));
  const clientUse = all.filter((f) => { const s = fs.readFileSync(f, "utf8"); return /^\s*["']use client["']/.test(s) && /SERVICE_ROLE/.test(s); });
  ok("no client component references the service-role key", clientUse.length === 0);
  const draftStoreUsers = all.filter((f) => /saveDraft\(/.test(fs.readFileSync(f, "utf8")) && !f.endsWith("draftStore.ts")).map((f) => path.relative(SRC, f).split(path.sep).join("/"));
  ok("saveDraft() is called only from the guarded draft route", JSON.stringify(draftStoreUsers) === JSON.stringify(["app/api/command-brief/[week]/draft/route.ts"]), draftStoreUsers.join(", "));

  globalThis.fetch = realFetch;
  console.log(`\n${fails.length ? "FAIL" : "PASS"} — write-guard regression (${writers.length} write handler(s), ${fails.length} failure(s))`);
  process.exit(fails.length ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
