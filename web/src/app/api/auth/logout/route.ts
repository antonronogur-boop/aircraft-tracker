// POST /api/auth/logout — clear the session cookie. Writes nothing.
import { NextRequest } from "next/server";
import { sessionCookie } from "@/lib/auth";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

export async function POST(req: NextRequest) {
  return Response.json({ ok: true }, {
    headers: { "Cache-Control": "no-store", "Set-Cookie": sessionCookie(req, "", 0) },
  });
}
