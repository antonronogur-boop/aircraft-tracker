"use client";

// RH S1 — ORBAT apply: the separate, checked step after approval.
// Lists recently APPROVED events that could change a fleet row, shows the
// deterministic policy verdict (lib/fleetApply.ts, server-side) and — only
// when the deployment enables it — applies an eligible event through the
// logged database function. Every change is listed with before / after
// values and can be reverted exactly.

import { useEffect, useState } from "react";
import { EventBadge } from "@/components/ui";

interface Ev {
  event_id: number; event_type: string; lifecycle_stage: string | null; country_id: string | null;
  type_id: string | null; quantity: number | null; event_date: string | null; summary: string; reviewed_by: string | null;
}
interface Change {
  application_id: number; apply_group: string; kind: string; country_id: string; type_id: string; fleet_status: string;
  quantity_before: number; quantity_after: number; event_id: number | null; reason: string; actor: string; at: string;
  reverted_at: string | null;
}
interface Verdict { eligible: boolean; refusals: { code: string; text: string }[]; reason: string; variant_family: string | null }

const SUPA_URL = process.env.NEXT_PUBLIC_SUPABASE_URL ?? "";
const ANON_KEY = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY ?? "";
const H = { apikey: ANON_KEY, Authorization: `Bearer ${ANON_KEY}` };

export default function OrbatApplyPage() {
  const [events, setEvents] = useState<Ev[]>([]);
  const [changes, setChanges] = useState<Change[] | null>(null);
  const [verdicts, setVerdicts] = useState<Record<number, Verdict>>({});
  const [enabled, setEnabled] = useState<boolean | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function load() {
    const since = new Date(Date.now() - 60 * 86400000).toISOString().slice(0, 10);
    const r = await fetch(`${SUPA_URL}/rest/v1/ac_events?review_status=eq.approved&event_type=in.(order,delivery,retirement,incident)` +
      `&created_at=gte.${since}&order=created_at.desc&limit=300&select=event_id,event_type,lifecycle_stage,country_id,type_id,quantity,event_date,summary,reviewed_by`,
      { headers: H }).catch(() => null);
    setEvents(r && r.ok ? await r.json() : []);
    const c = await fetch(`${SUPA_URL}/rest/v1/ac_fleet_applications?order=application_id.desc&limit=100`, { headers: H }).catch(() => null);
    setChanges(c && c.ok ? await c.json() : null);
  }
  useEffect(() => { void load(); }, []);

  async function call(body: Record<string, unknown>) {
    setBusy(true);
    try {
      const r = await fetch("/api/admin/review", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      const j = await r.json().catch(() => ({}));
      if (r.status === 401 || r.status === 403) setMsg("Sign in at /login first.");
      return { status: r.status, j };
    } finally { setBusy(false); }
  }
  async function check(id: number) {
    const { status, j } = await call({ event_id: id, action: "apply_check" });
    if (status === 200) { setVerdicts((v) => ({ ...v, [id]: j.decision })); setEnabled(Boolean(j.apply_enabled)); }
  }
  async function apply(id: number) {
    const { status, j } = await call({ event_id: id, action: "apply" });
    setMsg(status === 200 ? `Event #${id} applied — see the change log below.` : `Event #${id} not applied: ${j.error ?? status}`);
    await load();
  }
  async function revert(group: string) {
    const reason = window.prompt("Reason for the revert (at least 10 characters):") ?? "";
    if (reason.trim().length < 10) return;
    const { status, j } = await call({ action: "revert_apply", apply_group: group, reason: reason.trim() });
    setMsg(status === 200 ? "Reverted." : `Not reverted: ${j.error ?? status}`);
    await load();
  }

  return (
    <div>
      <header className="mb-4">
        <h1 className="text-xl font-semibold text-slate-100">ORBAT apply</h1>
        <p className="mt-1 text-sm text-slate-500">
          Approval does not change the inventory. An approved event changes a fleet row only if it passes the
          deterministic checks (executed, dated, not a plan / first flight / restatement / duplicate, one variant family)
          and the database re-checks it in one logged transaction.
          {enabled === false && <b className="text-amber-300"> Applying is disabled on this deployment.</b>}
        </p>
      </header>
      {msg && <p className="mb-3 text-sm text-sky-300" data-orbat-msg>{msg}</p>}

      <h2 className="mb-2 text-sm font-semibold text-slate-300">Approved events with a possible fleet effect (60 days)</h2>
      <div className="space-y-2">
        {events.map((e) => {
          const v = verdicts[e.event_id];
          return (
            <div key={e.event_id} className="rounded-lg border border-slate-800 bg-slate-900/40 p-3" data-orbat-event={e.event_id}>
              <div className="flex flex-wrap items-center gap-2 text-xs text-slate-400">
                <EventBadge type={e.event_type} />
                <span>#{e.event_id} · {e.country_id ?? "?"} · {e.type_id ?? "?"} · × {e.quantity ?? "?"} · {e.event_date ?? "undated"} · stage {e.lifecycle_stage ?? "—"}</span>
                <span className="ml-auto flex gap-1.5">
                  <button disabled={busy} onClick={() => check(e.event_id)}
                          className="rounded border border-slate-600 px-2 py-0.5 text-slate-200 hover:border-slate-400">Check</button>
                  {v?.eligible && enabled && (
                    <button disabled={busy} onClick={() => apply(e.event_id)}
                            className="rounded bg-cyan-600/70 px-2 py-0.5 text-white hover:bg-cyan-600">Apply to ORBAT</button>
                  )}
                </span>
              </div>
              <p className="mt-1 text-sm text-slate-300">{e.summary}</p>
              {v && (
                <p className={`mt-1 text-xs ${v.eligible ? "text-emerald-300" : "text-amber-300"}`} data-orbat-verdict={v.eligible ? "eligible" : "refused"}>
                  {v.eligible ? `Eligible (${v.reason}${v.variant_family ? ", variant " + v.variant_family : ""})`
                    : v.refusals.map((r) => `${r.code}: ${r.text}`).join(" · ")}
                </p>
              )}
            </div>
          );
        })}
        {events.length === 0 && <p className="text-sm text-slate-600">No approved fleet-relevant events in the last 60 days.</p>}
      </div>

      <h2 className="mb-2 mt-6 text-sm font-semibold text-slate-300">Fleet change log</h2>
      {changes === null ? <p className="text-sm text-slate-600">The change log is not available on this database yet (migration add_rh_s1_fleet_applications.sql).</p> : (
        <table className="w-full text-xs text-slate-300">
          <thead><tr className="text-left text-slate-500"><th>#</th><th>kind</th><th>fleet</th><th>before → after</th><th>event</th><th>by / at</th><th>reason</th><th /></tr></thead>
          <tbody>
            {changes.map((c) => (
              <tr key={c.application_id} className="border-t border-slate-800 align-top">
                <td>{c.application_id}</td><td>{c.kind}{c.reverted_at ? " (reverted)" : ""}</td>
                <td>{c.country_id} {c.type_id} {c.fleet_status}</td><td>{c.quantity_before} → {c.quantity_after}</td>
                <td>{c.event_id ? `#${c.event_id}` : "—"}</td><td>{c.actor} · {c.at.slice(0, 16)}</td><td>{c.reason}</td>
                <td>{!c.reverted_at && c.kind !== "revert" && enabled && (
                  <button disabled={busy} onClick={() => revert(c.apply_group)} className="text-rose-300 hover:underline">revert</button>)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
