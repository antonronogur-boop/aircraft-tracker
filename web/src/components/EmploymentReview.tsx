"use client";
/** P1.1 — review of documented-use records and daily war counts. Shown only
 *  when the table exists. The reviewer sees what the extraction left out. */
import { useEffect, useState } from "react";

interface Rec {
  employment_id: number; record_kind: string; side: string; issuer: string | null; issuer_period: string | null; report_day: string | null;
  event_start: string | null; country_id: string | null; context: string | null; role: string | null; equipment: string | null;
  equipment_level: string | null; use_status: string | null; result_status: string | null; result: string | null; summary: string;
  tally: Record<string, unknown> | null; extraction_notes: string[] | null; article_id: string | null;
  ac_articles?: { title: string | null; url: string | null } | null;
}
const URL_ = process.env.NEXT_PUBLIC_SUPABASE_URL ?? "";
const KEY = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY ?? "";
const words = (s?: string | null) => (s ?? "").replace(/_/g, " ");
const FIG: [string, string][] = [["launched", "launched"], ["launched_jet", "of these jet-powered"], ["neutralised_combined", "shot down or suppressed"],
  ["shot_down", "shot down"], ["suppressed", "suppressed"], ["missiles_launched", "missiles"], ["missiles_neutralised", "missiles stopped"],
  ["hit_locations", "hit locations"], ["debris_locations", "debris locations"]];

export function EmploymentReview() {
  const [recs, setRecs] = useState<Rec[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    fetch(`${URL_}/rest/v1/ac_employment?review_status=eq.pending&order=report_day.desc.nullslast&limit=200&select=*,ac_articles(title,url)`,
      { headers: { apikey: KEY, Authorization: `Bearer ${KEY}` } })
      .then(async (r) => setRecs(r.ok ? ((await r.json()) as Rec[]) : null)).catch(() => setRecs(null));
  }, []);
  if (!recs) return null;
  async function decide(id: number, action: "approve" | "reject") {
    setError(null);
    const r = await fetch("/api/admin/review", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ employment_id: id, action }) }).catch(() => null);
    if (r?.ok) setRecs((x) => (x ?? []).filter((e) => e.employment_id !== id));
    else setError(r && (r.status === 401 || r.status === 403) ? "Your session has ended. Sign in again at /login."
      : `Record ${id}: the decision was not saved.`);
  }
  return (
    <section className="mt-10" data-employment-review>
      <h2 className="text-lg font-semibold text-slate-100">Air war and documented use</h2>
      <p className="mt-1 text-sm text-slate-500">
        {recs.length} pending. Daily counts and single uses go into the Russia–Ukraine chapter only after approval.
      </p>
      {error && <p className="mt-2 text-sm text-rose-400">{error}</p>}
      <div className="mt-3 space-y-2">
        {recs.map((e) => (
          <div key={e.employment_id} className="flex items-start gap-3 rounded-lg border border-slate-800 bg-slate-900/40 p-3">
            <div className="min-w-0 flex-1 text-sm text-slate-300">
              <p className="text-xs text-slate-400">
                {e.record_kind === "daily_tally" ? "Daily count" : words(e.context)} · {e.issuer ?? "issuer not stated"} · {e.report_day ?? e.event_start ?? "no date"}
                {e.record_kind === "employment" && <> · {e.country_id ?? "?"} · {words(e.use_status)}</>}
              </p>
              {e.tally ? (
                <p className="mt-1">{FIG.filter(([k]) => e.tally![k] != null).map(([k, l]) => `${String(e.tally![k])} ${l}`).join(", ")}
                  <span className="block text-xs text-slate-500">{String(e.tally.unit ?? "")}{e.issuer_period ? ` · ${e.issuer_period}` : ""}</span></p>
              ) : <p className="mt-1">{e.summary} <span className="text-xs text-slate-500">({e.equipment}, evidence: {e.equipment_level})</span></p>}
              {e.result && <p className="text-xs text-slate-400">Stated result ({words(e.result_status)}): {e.result}</p>}
              {(e.extraction_notes ?? []).length > 0 && <p className="text-xs text-amber-300">Left out: {e.extraction_notes!.join("; ")}</p>}
              {e.ac_articles?.url && <a href={e.ac_articles.url} target="_blank" rel="noreferrer" className="text-xs text-sky-300 hover:underline">{e.ac_articles.title ?? "source"}</a>}
            </div>
            <div className="flex shrink-0 gap-1.5">
              <button onClick={() => decide(e.employment_id, "approve")} aria-label="Approve" className="rounded bg-emerald-600/70 px-2 py-1 text-xs text-white hover:bg-emerald-600">✓</button>
              <button onClick={() => decide(e.employment_id, "reject")} aria-label="Reject" className="rounded bg-rose-600/70 px-2 py-1 text-xs text-white hover:bg-rose-600">✗</button>
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}
