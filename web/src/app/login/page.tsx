"use client";

import { useEffect, useState } from "react";

/* /login — reviewer sign-in (RH-01). The token is exchanged for an HttpOnly
 * session cookie; it is never stored in the browser. */
export default function LoginPage() {
  const [token, setToken] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [me, setMe] = useState<string | null>(null);
  const [next, setNext] = useState("/admin/review");

  useEffect(() => {
    const n = new URLSearchParams(window.location.search).get("next");
    if (n && /^\/(?!\/)[\w\-./%]*$/.test(n)) setNext(n);
    // The body is always consumed, so the request completes even on 401.
    fetch("/api/auth/me", { cache: "no-store" })
      .then(async (r) => { const j = await r.json().catch(() => null); if (r.ok && j?.name) setMe(j.name); })
      .catch(() => undefined);
  }, []);

  async function signIn(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true); setError(null);
    try {
      const r = await fetch("/api/auth/login", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token }),
      });
      const j = await r.json().catch(() => ({}));
      if (!r.ok) { setError(j.error ?? `sign-in failed (${r.status})`); return; }
      window.location.assign(next);
    } catch (err) { setError(String(err)); } finally { setBusy(false); }
  }

  async function signOut() {
    await fetch("/api/auth/logout", { method: "POST" }).catch(() => undefined);
    setMe(null);
  }

  return (
    <div className="mx-auto mt-16 max-w-sm space-y-4 rounded border border-slate-700 bg-slate-900/60 p-5 text-sm">
      <h1 className="text-lg font-semibold text-slate-100">Reviewer sign-in</h1>
      <p className="text-slate-400">
        Reviewing events and editing the Command Brief require a reviewer token. Reading the site does not.
      </p>
      {me ? (
        <div className="space-y-3" data-login-state="signed-in">
          <p className="text-emerald-300">Signed in as <b data-login-name>{me}</b>.</p>
          <div className="flex gap-2">
            <a href={next} className="rounded border border-sky-600 bg-sky-500/15 px-3 py-1 text-sky-100">Continue</a>
            <button type="button" onClick={signOut} data-action="sign-out"
                    className="rounded border border-slate-600 px-3 py-1 text-slate-200">Sign out</button>
          </div>
        </div>
      ) : (
        <form onSubmit={signIn} className="space-y-3" data-login-state="signed-out">
          <input type="password" autoComplete="current-password" value={token} data-login-token
                 onChange={(e) => setToken(e.target.value)} placeholder="reviewer token"
                 className="w-full rounded border border-slate-600 bg-slate-950 px-2 py-1.5 text-slate-100" />
          <button type="submit" disabled={busy || !token} data-action="sign-in"
                  className="rounded border border-sky-600 bg-sky-500/15 px-3 py-1 text-sky-100 disabled:opacity-40">
            {busy ? "Signing in…" : "Sign in"}
          </button>
          {error && <p className="text-rose-300" data-login-error>{error}</p>}
        </form>
      )}
    </div>
  );
}
