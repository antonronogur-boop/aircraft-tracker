// GET /api/auth/me — who is signed in (the reviewer name shown in the editor).
import { NextRequest } from "next/server";
import { authenticate } from "@/lib/auth";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

export async function GET(req: NextRequest) {
  const a = await authenticate(req);
  const headers = { "Cache-Control": "no-store" };
  if (!a.ok) return Response.json({ error: a.error }, { status: a.status, headers });
  return Response.json({ name: a.name }, { headers });
}
