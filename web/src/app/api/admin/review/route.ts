import { NextRequest, NextResponse } from "next/server";
import { authenticate } from "@/lib/auth";
import { decideApply, type LegacyContext, type ApplyEvent } from "@/lib/fleetApply";

// Review decisions and the (separate) ORBAT apply step. Uses the service_role
// key — server-side only, never exposed to the browser.
//
// RH-01: an authenticated reviewer is REQUIRED (fail closed: 503 when the
// deployment has no reviewer configuration, 401 without a valid session or
// token). The decision is stored TOGETHER with the reviewer's name and the
// time (ac_events.reviewed_by / reviewed_at — supabase/add_rh_review_audit.sql);
// if the audit trail cannot be written, the decision is not written either.
//
// RH S1 (2026-11): APPROVE AND APPLY ARE SEPARATE.
//   approve / reject  — change ac_events only. Never touch ac_fleets.
//   apply_check       — read-only: the deterministic policy verdict for one
//                       approved event (lib/fleetApply.ts).
//   apply             — only when AT_FLEET_APPLY_ENABLED=1 on the deployment;
//                       the policy must say eligible, then the database
//                       function ac_fleet_apply_event() re-checks everything
//                       and writes fleet rows + log in ONE transaction.
//   revert_apply      — ac_fleet_revert(): exact undo of one change group.
//   approve_apply     — REMOVED (400). It booked expected deliveries, first
//                       flights and restated contracts as inventory (S0b).
// The browser never writes ac_fleets: every fleet change goes through the
// logged database functions (supabase/add_rh_s1_fleet_applications.sql).

const EVENT_COLS = "event_id,event_type,lifecycle_stage,review_status,country_id,type_id,quantity," +
  "event_date,created_at,reviewed_at,summary,variant_raw,article_id,originating_evidence_id";

function supa(supaUrl: string, key: string) {
  const headers = {
    apikey: key,
    Authorization: `Bearer ${key}`,
    "Content-Type": "application/json",
    Prefer: "return=minimal",
  };
  return {
    async get<T>(path: string): Promise<T[]> {
      const r = await fetch(`${supaUrl}/rest/v1/${path}`, { headers });
      return r.ok ? ((await r.json()) as T[]) : [];
    },
    /** Like get, but null when the read fails (callers fail closed). */
    async getOrNull<T>(path: string): Promise<T[] | null> {
      const r = await fetch(`${supaUrl}/rest/v1/${path}`, { headers }).catch(() => null);
      return r && r.ok ? ((await r.json()) as T[]) : null;
    },
    async patch(path: string, body: unknown): Promise<boolean> {
      const r = await fetch(`${supaUrl}/rest/v1/${path}`,
        { method: "PATCH", headers, body: JSON.stringify(body) });
      return r.ok;
    },
    /** A database function (PostgREST RPC). Returns the JSON result or the
     *  database error message (S1-xxx codes) — never throws. */
    async rpc(name: string, args: unknown): Promise<{ ok: boolean; data: unknown; error: string | null }> {
      const r = await fetch(`${supaUrl}/rest/v1/rpc/${name}`,
        { method: "POST", headers: { ...headers, Prefer: "return=representation" }, body: JSON.stringify(args) });
      const j = await r.json().catch(() => null) as { message?: string } | null;
      return r.ok ? { ok: true, data: j, error: null } : { ok: false, data: null, error: j?.message ?? `HTTP ${r.status}` };
    },
  };
}

const today = () => new Date().toISOString().slice(0, 10);
const applyEnabled = () => (process.env.AT_FLEET_APPLY_ENABLED ?? "").trim() === "1";
/** Read-only: the legacy boundary and the '[event]' (pre-S1, unlogged) fleet
 *  rows that concern this event. Unreadable → cutoff null → P-H00 (closed). */
async function legacyContext(db: ReturnType<typeof supa>, ev: ApplyEvent): Promise<LegacyContext> {
  type Row = LegacyContext["legacyRows"][number];
  const cols = "select=country_id,type_id,source_note";
  const like = "source_note=like." + encodeURIComponent("[event]*");
  const [cfg, onTarget, naming] = await Promise.all([
    db.getOrNull<{ value: string }>("ac_fleet_settings?key=eq.legacy_apply_end&select=value"),
    ev.country_id && ev.type_id
      ? db.getOrNull<Row>(`ac_fleets?country_id=eq.${encodeURIComponent(ev.country_id)}&type_id=eq.${encodeURIComponent(ev.type_id)}&${like}&${cols}`)
      : Promise.resolve([] as Row[]),
    db.getOrNull<Row>(`ac_fleets?${like}&source_note=like.${encodeURIComponent(`*#${ev.event_id}*`)}&${cols}`),
  ]);
  // Any unreadable part → no boundary → P-H00: never "no legacy rows" by accident.
  if (!cfg || !onTarget || !naming) return { cutoff: null, legacyRows: [] };
  return { cutoff: cfg[0]?.value ?? null, legacyRows: [...onTarget, ...naming] };
}

const ACTIONS = ["approve", "reject", "apply_check", "apply", "revert_apply"];
const s1code = (msg: string | null) => (/^(S1-[A-Z]\d\d)/.exec(msg ?? "") ?? [])[1] ?? null;
const UUID_RX = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export async function POST(req: NextRequest) {
  // Authentication FIRST — before configuration, input or any database call.
  const who = await authenticate(req);
  if (!who.ok) {
    return NextResponse.json({ error: who.error }, { status: who.status, headers: { "Cache-Control": "no-store" } });
  }
  const supaUrl = process.env.NEXT_PUBLIC_SUPABASE_URL;
  const serviceKey = process.env.SUPABASE_SERVICE_ROLE_KEY;
  if (!supaUrl || !serviceKey) {
    return NextResponse.json({ error: "server not configured" }, { status: 500 });
  }

  const body = await req.json().catch(() => null) as
    { event_id?: number; employment_id?: number; action?: string; apply_group?: string; reason?: string } | null;
  const action = body?.action ?? "";
  if (action === "approve_apply") {
    return NextResponse.json({
      error: "approve_apply was removed (RH S1): approve the event, then apply it to the ORBAT as a separate, checked step",
    }, { status: 400 });
  }
  if (!ACTIONS.includes(action)) {
    return NextResponse.json({ error: "bad request" }, { status: 400 });
  }
  const db = supa(supaUrl, serviceKey);

  if (action === "revert_apply") {
    const group = String(body?.apply_group ?? "");
    const reason = String(body?.reason ?? "").trim();
    if (!UUID_RX.test(group) || reason.length < 10 || reason.length > 500) {
      return NextResponse.json({ error: "bad request: apply_group (uuid) and a reason (10–500 characters) are required" }, { status: 400 });
    }
    if (!applyEnabled()) {
      return NextResponse.json({ error: "ORBAT writes are disabled on this deployment (AT_FLEET_APPLY_ENABLED)" }, { status: 409 });
    }
    const r = await db.rpc("ac_fleet_revert", { p_group: group, p_actor: who.name, p_reason: reason });
    if (!r.ok) return NextResponse.json({ error: r.error, code: s1code(r.error) }, { status: 409 });
    return NextResponse.json({ ok: true, result: r.data, by: who.name });
  }

  // P1.1: documented-use records have their own table and only two decisions.
  // The database refuses a decision without reviewer and time as well.
  if (body?.employment_id !== undefined) {
    const id = body.employment_id;
    if (!Number.isSafeInteger(id) || id <= 0 || body.event_id !== undefined || (action !== "approve" && action !== "reject")) {
      return NextResponse.json({ error: "bad request" }, { status: 400 });
    }
    const saved = await db.patch(`ac_employment?employment_id=eq.${id}`, {
      review_status: action === "reject" ? "rejected" : "approved", reviewed_by: who.name, reviewed_at: new Date().toISOString(),
    });
    return saved ? NextResponse.json({ ok: true, reviewed_by: who.name })
      : NextResponse.json({ error: "supabase update failed — no decision was stored" }, { status: 502 });
  }

  // The id goes into a PostgREST filter: only a positive integer is accepted,
  // so a crafted value can never widen the filter to other rows.
  const eventId = typeof body?.event_id === "number" ? body.event_id : NaN;
  if (!Number.isSafeInteger(eventId) || eventId <= 0) {
    return NextResponse.json({ error: "bad request" }, { status: 400 });
  }

  if (action === "apply_check" || action === "apply") {
    const rows = await db.get<ApplyEvent>(`ac_events?event_id=eq.${eventId}&select=${EVENT_COLS}`);
    if (!rows.length) return NextResponse.json({ error: "event not found" }, { status: 404 });
    const decision = decideApply(rows[0], today(), await legacyContext(db, rows[0]));
    if (action === "apply_check") {
      return NextResponse.json({ ok: true, decision, apply_enabled: applyEnabled() });
    }
    if (!applyEnabled()) {
      return NextResponse.json({ error: "ORBAT apply is disabled on this deployment (AT_FLEET_APPLY_ENABLED) — the event stays approved, the inventory is unchanged", decision }, { status: 409 });
    }
    if (!decision.eligible) {
      return NextResponse.json({ error: "not applicable to the inventory", decision }, { status: 422 });
    }
    const r = await db.rpc("ac_fleet_apply_event", {
      p_event_id: eventId, p_actor: who.name,
      p_decision: { variant_family: decision.variant_family, origin_key: decision.origin_key,
                    policy_version: decision.policy_version, reason: decision.reason },
    });
    if (!r.ok) return NextResponse.json({ error: r.error, code: s1code(r.error), decision }, { status: 409 });
    return NextResponse.json({ ok: true, result: r.data, decision, applied_by: who.name });
  }

  const newStatus = action === "reject" ? "rejected" : "approved";
  const target = `ac_events?event_id=eq.${eventId}`;
  // No decision without its audit trail: the reviewer and the time are
  // written in the SAME update as the status. If that cannot be stored the
  // decision is not stored either (fail closed) — the audit columns come from
  // supabase/add_rh_review_audit.sql.
  const ok = await db.patch(target, {
    review_status: newStatus, reviewed_by: who.name, reviewed_at: new Date().toISOString(),
  });
  if (!ok) {
    const probe = await fetch(`${supaUrl}/rest/v1/ac_events?select=reviewed_by&limit=1`,
      { headers: { apikey: serviceKey, Authorization: `Bearer ${serviceKey}` } }).catch(() => null);
    if (probe && probe.status === 400) {
      return NextResponse.json({
        error: "the review audit columns are missing — apply supabase/add_rh_review_audit.sql. No decision was stored.",
      }, { status: 503 });
    }
    return NextResponse.json({ error: "supabase update failed — no decision was stored" }, { status: 502 });
  }
  // S1: approving NEVER changes the inventory — that is the separate apply step.
  return NextResponse.json({ ok: true, fleet: null, reviewed_by: who.name });
}
