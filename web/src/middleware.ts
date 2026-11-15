// RH-01 — deny by default for every write path (Reliability Hardening).
//
//   * every /api request that is not GET / HEAD / OPTIONS needs an
//     authenticated reviewer — including routes added later, so a new write
//     endpoint cannot be shipped unprotected by omission;
//   * everything under /api/admin needs it regardless of the method;
//   * the review queue and the Command Brief editor pages need a session,
//     otherwise the visitor is sent to /login.
// The route handlers call the same authenticate() again (defence in depth and
// to learn the reviewer name). Public read pages are not touched.
import { NextResponse, type NextRequest } from "next/server";
import { authenticate } from "@/lib/auth";

const SAFE_METHODS = new Set(["GET", "HEAD", "OPTIONS"]);
// They establish / clear the session, so they cannot require one. Both verify
// their own input; neither writes to the database.
const SELF_AUTHENTICATING = new Set(["/api/auth/login", "/api/auth/logout"]);

const PROTECTED_PAGES = [
  /^\/admin(\/|$)/,
  /^\/weekly\/[^/]+\/command\/edit\/?$/,
  /^\/weekly\/command-brief\/edit\/?$/,
];

export async function middleware(req: NextRequest) {
  const { pathname } = req.nextUrl;

  if (pathname.startsWith("/api/")) {
    const admin = pathname.startsWith("/api/admin/");
    if (!admin && SAFE_METHODS.has(req.method)) return NextResponse.next();
    if (SELF_AUTHENTICATING.has(pathname)) return NextResponse.next();
    const a = await authenticate(req);
    if (!a.ok) {
      return NextResponse.json({ error: a.error }, { status: a.status, headers: { "Cache-Control": "no-store" } });
    }
    return NextResponse.next();
  }

  if (PROTECTED_PAGES.some((rx) => rx.test(pathname))) {
    const a = await authenticate(req);
    if (!a.ok) {
      const url = req.nextUrl.clone();
      url.pathname = "/login";
      url.search = `?next=${encodeURIComponent(pathname)}`;
      return NextResponse.redirect(url);
    }
  }
  return NextResponse.next();
}

export const config = {
  matcher: ["/api/:path*", "/admin/:path*", "/weekly/:path*"],
};
