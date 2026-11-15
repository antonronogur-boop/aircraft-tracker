// POST /api/auth/login { token } — exchange a reviewer token for a session.
// Never writes to the database. Fails closed when the deployment is not
// configured. The session cookie is HttpOnly + SameSite=Strict (+ Secure).
import { NextRequest } from "next/server";
import { authConfig, makeSession, reviewerForToken, sessionCookie } from "@/lib/auth";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const NO_STORE = { "Cache-Control": "no-store" };

export async function POST(req: NextRequest) {
  const cfg = authConfig();
  if (!cfg) {
    return Response.json({ error: "sign-in is not configured on this deployment — all writes are disabled" },
                         { status: 503, headers: NO_STORE });
  }
  const inp = (await req.json().catch(() => null)) as { token?: unknown } | null;
  const token = typeof inp?.token === "string" ? inp.token.trim() : "";
  const name = token ? await reviewerForToken(token, cfg) : null;
  if (!name) {
    // A fixed delay makes guessing slow; reviewer tokens are 256-bit random.
    await new Promise((r) => setTimeout(r, 400));
    return Response.json({ error: "invalid reviewer token" }, { status: 401, headers: NO_STORE });
  }
  const session = await makeSession(name, cfg);
  return Response.json({ ok: true, name }, {
    headers: { ...NO_STORE, "Set-Cookie": sessionCookie(req, session) },
  });
}
