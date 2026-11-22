// RH-01 — write-path authentication (Reliability Hardening).
//
// ONE guard for every write path. Rules:
//   * FAIL CLOSED: if the deployment has no reviewer configuration, every
//     write answers 503 — never "open because nothing is configured".
//   * Identity comes from the credential, never from a free-text field: the
//     audit trail (draft audit log, ac_events.reviewed_by) carries the
//     authenticated reviewer name.
//   * Only Web Crypto is used, so the same code runs in the Edge middleware
//     and in the Node route handlers.
//
// Configuration (Vercel → Environment Variables, type Secret):
//   AT_SESSION_SECRET  random string, at least 32 characters (session HMAC key)
//   AT_REVIEWERS       JSON object { "<reviewer name>": "<sha256 hex of token>" }
// Only the SHA-256 of a reviewer token is stored; the token itself lives in
// the reviewer's password manager. See docs/SECURITY.md.

export const SESSION_COOKIE = "at_session";
export const SESSION_TTL_S = 12 * 3600;

export type AuthConfig = { reviewers: Record<string, string>; secret: string };
export type AuthResult =
  | { ok: true; name: string; via: "session" | "token" }
  | { ok: false; status: 401 | 403 | 503; error: string };

type Env = { AT_SESSION_SECRET?: string; AT_REVIEWERS?: string; VERCEL_ENV?: string };

/** RH S1 — Preview / Production isolation. Vercel sets VERCEL_ENV to
 *  "production", "preview" or "development". Preview deployments are built
 *  from any pushed branch and, unless the variables are scoped, see the same
 *  Supabase project as production. Therefore NO deployment other than
 *  production accepts a write, whatever its secrets are — there is no
 *  switch to turn this off. (Local `next start` has no VERCEL_ENV and keeps
 *  working against fixtures / a local database.) */
export const NONPROD_WRITES_REFUSED =
  "writes are disabled on non-production deployments (VERCEL_ENV is not \"production\") — this deployment cannot change any data";
export function nonProductionDeployment(env?: Env): boolean {
  const v = ((env ? env.VERCEL_ENV : process.env.VERCEL_ENV) ?? "").trim();
  return v !== "" && v !== "production";
}

const NOT_CONFIGURED =
  "write access is not configured on this deployment (AT_REVIEWERS / AT_SESSION_SECRET) — all writes are disabled";

/** Parsed configuration, or null when it is missing or malformed (= closed). */
export function authConfig(env?: Env): AuthConfig | null {
  const secret = ((env ? env.AT_SESSION_SECRET : process.env.AT_SESSION_SECRET) ?? "").trim();
  const raw = ((env ? env.AT_REVIEWERS : process.env.AT_REVIEWERS) ?? "").trim();
  if (secret.length < 32 || !raw) return null;
  let obj: unknown;
  try { obj = JSON.parse(raw); } catch { return null; }
  if (!obj || typeof obj !== "object" || Array.isArray(obj)) return null;
  const reviewers: Record<string, string> = {};
  for (const [name, hash] of Object.entries(obj as Record<string, unknown>)) {
    const n = name.trim();
    if (!n || n.length > 80 || typeof hash !== "string") return null;
    if (!/^[0-9a-f]{64}$/i.test(hash)) return null;
    reviewers[n] = hash.toLowerCase();
  }
  if (!Object.keys(reviewers).length) return null;
  return { reviewers, secret };
}

const enc = new TextEncoder();

function toHex(buf: ArrayBuffer): string {
  return Array.from(new Uint8Array(buf)).map((b) => b.toString(16).padStart(2, "0")).join("");
}

function b64url(s: string): string {
  return btoa(unescape(encodeURIComponent(s))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function unb64url(s: string): string | null {
  try {
    const pad = s.length % 4 ? "=".repeat(4 - (s.length % 4)) : "";
    return decodeURIComponent(escape(atob(s.replace(/-/g, "+").replace(/_/g, "/") + pad)));
  } catch { return null; }
}

export async function sha256Hex(text: string): Promise<string> {
  return toHex(await crypto.subtle.digest("SHA-256", enc.encode(text)));
}

async function hmacHex(secret: string, data: string): Promise<string> {
  const key = await crypto.subtle.importKey("raw", enc.encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  return toHex(await crypto.subtle.sign("HMAC", key, enc.encode(data)));
}

/** Constant-time comparison of two strings of hex digits. */
function safeEqual(a: string, b: string): boolean {
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}

/** Reviewer name for a presented token, or null. Every entry is compared. */
export async function reviewerForToken(token: string, cfg: AuthConfig): Promise<string | null> {
  if (!token || token.length < 16 || token.length > 512) return null;
  const h = await sha256Hex(token);
  let found: string | null = null;
  for (const [name, hash] of Object.entries(cfg.reviewers)) {
    if (safeEqual(h, hash)) found = name;
  }
  return found;
}

export async function makeSession(name: string, cfg: AuthConfig, nowS = Math.floor(Date.now() / 1000)): Promise<string> {
  const payload = b64url(JSON.stringify({ n: name, exp: nowS + SESSION_TTL_S }));
  return `${payload}.${await hmacHex(cfg.secret, payload)}`;
}

/** Reviewer name of a valid, unexpired session whose reviewer is still configured. */
export async function readSession(value: string | undefined | null, cfg: AuthConfig,
                                  nowS = Math.floor(Date.now() / 1000)): Promise<string | null> {
  if (!value) return null;
  const dot = value.lastIndexOf(".");
  if (dot <= 0) return null;
  const payload = value.slice(0, dot), sig = value.slice(dot + 1);
  if (!safeEqual(sig, await hmacHex(cfg.secret, payload))) return null;
  const json = unb64url(payload);
  if (!json) return null;
  let p: { n?: unknown; exp?: unknown };
  try { p = JSON.parse(json); } catch { return null; }
  if (typeof p.n !== "string" || typeof p.exp !== "number" || p.exp <= nowS) return null;
  // A removed reviewer loses access at once, even with an unexpired session.
  return Object.prototype.hasOwnProperty.call(cfg.reviewers, p.n) ? p.n : null;
}

function cookieValue(req: Request, name: string): string | null {
  const header = req.headers.get("cookie") ?? "";
  for (const part of header.split(";")) {
    const i = part.indexOf("=");
    if (i > 0 && part.slice(0, i).trim() === name) return part.slice(i + 1).trim();
  }
  return null;
}

/** A browser sends Origin on every state-changing request. With cookie auth a
 *  present Origin must be this site (the cookie is also SameSite=Strict). */
function crossOrigin(req: Request): boolean {
  const origin = req.headers.get("origin");
  if (!origin) return false;
  const host = req.headers.get("x-forwarded-host") ?? req.headers.get("host") ?? "";
  try { return new URL(origin).host !== host; } catch { return true; }
}

/** The single decision point: who is making this request? */
export async function authenticate(req: Request, env?: Env): Promise<AuthResult> {
  if (nonProductionDeployment(env) && !(req.method === "GET" || req.method === "HEAD")) {
    return { ok: false, status: 503, error: NONPROD_WRITES_REFUSED };
  }
  const cfg = authConfig(env);
  if (!cfg) return { ok: false, status: 503, error: NOT_CONFIGURED };
  const bearer = /^Bearer\s+(.+)$/i.exec(req.headers.get("authorization") ?? "");
  if (bearer) {
    const name = await reviewerForToken(bearer[1].trim(), cfg);
    return name ? { ok: true, name, via: "token" }
                : { ok: false, status: 401, error: "invalid reviewer token" };
  }
  const name = await readSession(cookieValue(req, SESSION_COOKIE), cfg);
  if (!name) return { ok: false, status: 401, error: "sign-in required" };
  const safe = req.method === "GET" || req.method === "HEAD";
  if (!safe && crossOrigin(req)) return { ok: false, status: 403, error: "cross-origin request refused" };
  return { ok: true, name, via: "session" };
}

function isLocal(req: Request): boolean {
  const host = req.headers.get("x-forwarded-host") ?? req.headers.get("host") ?? "";
  return /^(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$/.test(host);
}

/** Set-Cookie value. Secure everywhere except a local development host. */
export function sessionCookie(req: Request, value: string, maxAgeS = SESSION_TTL_S): string {
  return `${SESSION_COOKIE}=${value}; Path=/; HttpOnly; SameSite=Strict; Max-Age=${maxAgeS}`
    + (isLocal(req) ? "" : "; Secure");
}

/** Only same-site paths are accepted as a post-login destination. */
export function safeNext(next: string | null | undefined): string {
  return next && /^\/(?!\/)[\w\-./%]*$/.test(next) ? next : "/admin/review";
}
