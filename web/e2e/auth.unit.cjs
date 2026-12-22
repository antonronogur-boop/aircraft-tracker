/* RH-01 — authentication guard and middleware: unit tests (no browser, no
 * database, no network).   node e2e/auth.unit.cjs
 * Uses the real TypeScript modules through jiti. Exit code 1 on any failure. */
const path = require("path");
const crypto = require("crypto");
const jiti = require("jiti")(__filename, { alias: { "@": path.join(__dirname, "..", "src") }, interopDefault: true });
const A = jiti("../src/lib/auth.ts");
const { NextRequest } = require("next/server");

const fails = [];
const ok = (label, cond, extra = "") => {
  console.log(`  ${cond ? "ok  " : "FAIL"} ${label}${extra ? "  — " + extra : ""}`);
  if (!cond) fails.push(label);
};
const sha = (s) => crypto.createHash("sha256").update(s, "utf8").digest("hex");

const TOKEN_A = "a".repeat(64), TOKEN_B = "b".repeat(64);
const SECRET = "unit-test-session-secret-0123456789abcdef";
const ENV = { AT_SESSION_SECRET: SECRET, AT_REVIEWERS: JSON.stringify({ "Analyst A": sha(TOKEN_A), "Duty Officer": sha(TOKEN_B) }) };
const BASE = "https://tracker.example";
const req = (method, p, headers = {}) => new Request(BASE + p, { method, headers: { host: "tracker.example", ...headers } });

(async () => {
  console.log("Configuration (fail closed)");
  ok("no environment → not configured", A.authConfig({}) === null);
  ok("secret shorter than 32 characters → not configured", A.authConfig({ ...ENV, AT_SESSION_SECRET: "short" }) === null);
  ok("AT_REVIEWERS not JSON → not configured", A.authConfig({ ...ENV, AT_REVIEWERS: "Anton:abc" }) === null);
  ok("AT_REVIEWERS empty object → not configured", A.authConfig({ ...ENV, AT_REVIEWERS: "{}" }) === null);
  ok("a reviewer hash that is not SHA-256 hex → not configured (never a plain token)",
     A.authConfig({ ...ENV, AT_REVIEWERS: JSON.stringify({ Anton: TOKEN_A.slice(0, 20) }) }) === null);
  ok("valid configuration parsed", Object.keys(A.authConfig(ENV).reviewers).length === 2);

  console.log("authenticate()");
  let r = await A.authenticate(req("POST", "/api/x"), {});
  ok("not configured → 503 even with no credentials", !r.ok && r.status === 503);
  r = await A.authenticate(req("POST", "/api/x", { authorization: "Bearer " + TOKEN_A }), {});
  ok("not configured → 503 even with a token that would be valid", !r.ok && r.status === 503);
  r = await A.authenticate(req("POST", "/api/x"), ENV);
  ok("no credentials → 401", !r.ok && r.status === 401);
  r = await A.authenticate(req("POST", "/api/x", { authorization: "Bearer " + "c".repeat(64) }), ENV);
  ok("unknown token → 401", !r.ok && r.status === 401);
  r = await A.authenticate(req("POST", "/api/x", { authorization: "Bearer " + sha(TOKEN_A) }), ENV);
  ok("the stored hash is not accepted as a token → 401", !r.ok && r.status === 401);
  r = await A.authenticate(req("POST", "/api/x", { authorization: "Bearer " + TOKEN_A }), ENV);
  ok("valid token → reviewer name from the configuration", r.ok && r.name === "Analyst A" && r.via === "token");
  r = await A.authenticate(req("POST", "/api/x", { "x-brief-editor-token": TOKEN_A }), ENV);
  ok("the retired x-brief-editor-token header grants nothing → 401", !r.ok && r.status === 401);

  const cfg = A.authConfig(ENV);
  const now = Math.floor(Date.now() / 1000);
  const sess = await A.makeSession("Duty Officer", cfg, now);
  const cookie = (v) => ({ cookie: `other=1; ${A.SESSION_COOKIE}=${v}` });
  r = await A.authenticate(req("POST", "/api/x", { ...cookie(sess), origin: BASE }), ENV);
  ok("valid session cookie, same origin → reviewer name", r.ok && r.name === "Duty Officer" && r.via === "session");
  r = await A.authenticate(req("POST", "/api/x", { ...cookie(sess), origin: "https://evil.example" }), ENV);
  ok("valid session cookie, cross-origin POST → 403", !r.ok && r.status === 403);
  r = await A.authenticate(req("GET", "/admin/review", cookie(sess)), ENV);
  ok("valid session cookie on a page GET → ok", r.ok);
  const tampered = sess.slice(0, -1) + (sess.endsWith("0") ? "1" : "0");
  r = await A.authenticate(req("POST", "/api/x", cookie(tampered)), ENV);
  ok("tampered signature → 401", !r.ok && r.status === 401);
  const forged = Buffer.from(JSON.stringify({ n: "Analyst A", exp: now + 999 })).toString("base64url") + "." + "0".repeat(64);
  r = await A.authenticate(req("POST", "/api/x", cookie(forged)), ENV);
  ok("forged payload with a made-up signature → 401", !r.ok && r.status === 401);
  const old = await A.makeSession("Duty Officer", cfg, now - A.SESSION_TTL_S - 5);
  r = await A.authenticate(req("POST", "/api/x", cookie(old)), ENV);
  ok("expired session → 401", !r.ok && r.status === 401);
  const ENV_REMOVED = { ...ENV, AT_REVIEWERS: JSON.stringify({ "Analyst A": sha(TOKEN_A) }) };
  r = await A.authenticate(req("POST", "/api/x", cookie(sess)), ENV_REMOVED);
  ok("session of a reviewer removed from the configuration → 401", !r.ok && r.status === 401);
  const ENV_ROTATED = { ...ENV, AT_SESSION_SECRET: SECRET + "-rotated" };
  r = await A.authenticate(req("POST", "/api/x", cookie(sess)), ENV_ROTATED);
  ok("session signed with a rotated secret → 401", !r.ok && r.status === 401);

  console.log("Cookie and redirect target");
  const c1 = A.sessionCookie(req("POST", "/api/auth/login"), "v");
  ok("production cookie: HttpOnly, SameSite=Strict, Secure", /HttpOnly/.test(c1) && /SameSite=Strict/.test(c1) && /; Secure/.test(c1));
  const c2 = A.sessionCookie(new Request("http://localhost:3311/api/auth/login", { method: "POST", headers: { host: "localhost:3311" } }), "v");
  ok("localhost cookie: no Secure flag (development only)", !/; Secure/.test(c2) && /HttpOnly/.test(c2));
  ok("post-login target: same-site path kept", A.safeNext("/weekly/2026-W46/command/edit") === "/weekly/2026-W46/command/edit");
  ok("post-login target: absolute / protocol-relative URL refused",
     A.safeNext("https://evil.example") === "/admin/review" && A.safeNext("//evil.example") === "/admin/review");

  console.log("Middleware (deny by default)");
  const set = (e) => { for (const k of ["AT_SESSION_SECRET", "AT_REVIEWERS"]) { if (e[k] === undefined) delete process.env[k]; else process.env[k] = e[k]; } };
  set(ENV);
  const M = jiti("../src/middleware.ts");
  const nreq = (method, p, headers = {}) => new NextRequest(BASE + p, { method, headers: { host: "tracker.example", ...headers } });
  const passed = (res) => res.headers.get("x-middleware-next") === "1";
  let m = await M.middleware(nreq("POST", "/api/admin/review"));
  ok("POST /api/admin/review without credentials → 401", m.status === 401);
  m = await M.middleware(nreq("POST", "/api/command-brief/2026-W46/draft"));
  ok("POST /api/command-brief/<week>/draft without credentials → 401", m.status === 401);
  for (const method of ["POST", "PUT", "PATCH", "DELETE"]) {
    m = await M.middleware(nreq(method, "/api/some/route/added/later"));
    ok(`${method} on an API route that does not exist yet → 401 (deny by default)`, m.status === 401);
  }
  m = await M.middleware(nreq("GET", "/api/admin/anything"));
  ok("GET under /api/admin without credentials → 401", m.status === 401);
  m = await M.middleware(nreq("GET", "/api/command-brief/2026-W46/draft"));
  ok("GET /api/command-brief/<week>/draft stays public", passed(m));
  m = await M.middleware(nreq("GET", "/api/command-brief/2026-W46/docx"));
  ok("GET /api/command-brief/<week>/docx stays public", passed(m));
  m = await M.middleware(nreq("POST", "/api/auth/login"));
  ok("POST /api/auth/login reaches its handler", passed(m));
  m = await M.middleware(nreq("POST", "/api/admin/review", { authorization: "Bearer " + TOKEN_A }));
  ok("POST /api/admin/review with a valid token passes", passed(m));
  m = await M.middleware(nreq("POST", "/api/admin/review", { cookie: `${A.SESSION_COOKIE}=${sess}`, origin: BASE }));
  ok("POST /api/admin/review with a valid session passes", passed(m));
  for (const p of ["/admin/review", "/admin", "/weekly/2026-W46/command/edit", "/weekly/command-brief/edit"]) {
    m = await M.middleware(nreq("GET", p));
    const loc = m.headers.get("location") || "";
    ok(`GET ${p} without a session → redirect to /login`, m.status >= 300 && m.status < 400 && loc.includes("/login?next=" + encodeURIComponent(p)), `${m.status} ${loc}`);
    m = await M.middleware(nreq("GET", p, { cookie: `${A.SESSION_COOKIE}=${sess}` }));
    ok(`GET ${p} with a session passes`, passed(m));
  }
  for (const p of ["/weekly", "/weekly/2026-W46", "/weekly/2026-W46/command", "/weekly/2026-W46/command/sources", "/weekly/command-brief", "/weekly/2026-W46/brief"]) {
    m = await M.middleware(nreq("GET", p));
    ok(`GET ${p} stays public`, passed(m));
  }
  set({});
  m = await M.middleware(nreq("POST", "/api/admin/review", { authorization: "Bearer " + TOKEN_A }));
  ok("deployment not configured: POST /api/admin/review → 503 even with a token", m.status === 503);
  m = await M.middleware(nreq("GET", "/admin/review"));
  ok("deployment not configured: GET /admin/review → redirect to /login", m.status >= 300 && m.status < 400);
  m = await M.middleware(nreq("GET", "/weekly/2026-W46/command"));
  ok("deployment not configured: public read still passes", passed(m));

  console.log("\nPreview / Production isolation (VERCEL_ENV)");
  set(ENV);
  for (const v of ["preview", "development"]) {
    r = await A.authenticate(req("POST", "/api/x", { authorization: "Bearer " + TOKEN_A }), { ...ENV, VERCEL_ENV: v });
    ok(`VERCEL_ENV=${v}: a valid reviewer token still cannot write → 503`, !r.ok && r.status === 503 && /non-production/.test(r.error));
    process.env.VERCEL_ENV = v;
    m = await M.middleware(nreq("POST", "/api/admin/review", { authorization: "Bearer " + TOKEN_A }));
    ok(`VERCEL_ENV=${v}: POST /api/admin/review → 503 at the middleware`, m.status === 503);
    m = await M.middleware(nreq("POST", "/api/command-brief/2026-W46/draft", { authorization: "Bearer " + TOKEN_A }));
    ok(`VERCEL_ENV=${v}: POST draft → 503 at the middleware`, m.status === 503);
    m = await M.middleware(nreq("GET", "/weekly/2026-W46/command"));
    ok(`VERCEL_ENV=${v}: public read still passes`, passed(m));
  }
  process.env.VERCEL_ENV = "production";
  m = await M.middleware(nreq("POST", "/api/admin/review", { authorization: "Bearer " + TOKEN_A }));
  ok("VERCEL_ENV=production: an authenticated write passes the middleware", passed(m));
  delete process.env.VERCEL_ENV;
  m = await M.middleware(nreq("POST", "/api/admin/review", { authorization: "Bearer " + TOKEN_A }));
  ok("no VERCEL_ENV (local next start / tests): unchanged", passed(m));
  {
    const review = jiti("../src/app/api/admin/review/route.ts");
    const draft = jiti("../src/app/api/command-brief/[week]/draft/route.ts");
    const sent = [];
    const realFetch = global.fetch;
    global.fetch = async (u, i) => { sent.push(String(u)); return new Response("[]", { status: 200 }); };
    process.env.VERCEL_ENV = "preview";
    process.env.NEXT_PUBLIC_SUPABASE_URL = "https://db.example"; process.env.SUPABASE_SERVICE_ROLE_KEY = "service-test-key";
    const rr = await review.POST(nreq("POST", "/api/admin/review", { authorization: "Bearer " + TOKEN_A, "content-type": "application/json" }));
    const dr = await draft.POST(nreq("POST", "/api/command-brief/2026-W46/draft", { authorization: "Bearer " + TOKEN_A, "content-type": "application/json" }), { params: { week: "2026-W46" } });
    ok("preview: the route handlers refuse too (defence in depth) and make NO database call, even with a service key present",
       rr.status === 503 && dr.status === 503 && sent.length === 0, `${rr.status}/${dr.status}, ${sent.length} call(s)`);
    delete process.env.VERCEL_ENV; delete process.env.SUPABASE_SERVICE_ROLE_KEY; delete process.env.NEXT_PUBLIC_SUPABASE_URL;
    global.fetch = realFetch;
  }

  console.log(`\n${fails.length ? "FAIL" : "PASS"} — auth unit tests (${fails.length} failure(s))`);
  process.exit(fails.length ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
