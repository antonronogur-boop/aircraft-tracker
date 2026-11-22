// RH S1 — server-side release-gate evaluation (draft API + editor page).
import { applyDraft, type BriefDraft } from "@/lib/briefDraft";
import type { CommandBriefV2 } from "@/lib/briefTypes";
import type { ReportRow } from "@/lib/reports";
import { evaluateGate, referencedEventIds, type EventState, type GateOverride, type GatePayload } from "@/lib/releaseGate";

// RH S1 — the CURRENT review state of the events behind the brief. Read at
// approval / release time (never trusted from the generated payload). Test
// runs without a database read AC_EVENT_STATUS_FIXTURE. Any failure → null,
// and the gate fails closed.
export async function eventStates(ids: number[]): Promise<Map<number, EventState> | null> {
  if (!ids.length) return new Map();
  const fixture = process.env.AC_EVENT_STATUS_FIXTURE;
  if (fixture) {
    try {
      const { readFile } = await import("fs/promises");
      const rows = JSON.parse(await readFile(fixture, "utf-8")) as EventState[];
      return new Map(rows.filter((r) => ids.includes(r.event_id)).map((r) => [r.event_id, r]));
    } catch { return null; }
  }
  const url = process.env.NEXT_PUBLIC_SUPABASE_URL;
  // Least privilege: the review state is public (RLS select) — the anon key suffices.
  const key = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY;
  if (!url || !key) return null;
  try {
    const r = await fetch(`${url}/rest/v1/ac_events?event_id=in.(${ids.join(",")})` +
      "&select=event_id,review_status,reviewed_at,updated_at,assessment_updated_at,article_id",
      { headers: { apikey: key, Authorization: `Bearer ${key}` }, cache: "no-store" });
    if (!r.ok) return null;
    const rows = (await r.json()) as EventState[];
    return new Map(rows.map((x) => [x.event_id, x]));
  } catch { return null; }
}

export async function gateFor(row: ReportRow, brief: CommandBriefV2,
                       draft: BriefDraft, extra: GateOverride[], now: string) {
  const payload = row.payload as unknown as GatePayload;
  const published = applyDraft(brief, draft);
  const events = await eventStates(referencedEventIds(payload, published));
  return evaluateGate({ payload, brief: published, generatedAt: row.generated_at ?? null, events,
                        overrides: [...(draft.gate_overrides ?? []), ...extra], now });
}

