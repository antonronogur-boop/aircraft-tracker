// /api/command-brief/<week|latest>/draft — a publikacios reteg (draft).
//
// GET  -> generalt brief + draft allapot (stale mezok, jovahagyas ervenye)
// POST -> { expected_revision, ops: DraftOp[] } — hitelesitett reviewer kell
//         (RH-01); az audit-naplo "actor" mezoje a HITELESITETT nev, nem a
//         keresben kuldott szabad szoveg.
//
// Csak a presentation schema "copy" mezoi modosithatok; minden mas
// (forras, lineage, HU, SIG, CONF, datumok, esemeny, ertekeles) kontrollalt
// — a keres 400-at kap. Az elemzoi reteget ez a vegpont nem irja.
import { NextRequest } from "next/server";
import { loadDraftRow, saveDraft, sha256 } from "@/lib/draftStore";
import { authenticate } from "@/lib/auth";
import { applyOps, draftState, normalizeBrief, DraftError, type DraftOp } from "@/lib/briefDraft";
import type { CommandBriefV2 } from "@/lib/briefTypes";
import { TEMPLATE_VERSION } from "@/lib/presentation";
import type { GateOverride } from "@/lib/releaseGate";
import { gateFor, parseRender } from "@/lib/gateServer";
import { editionSha256, editionState, isPublic } from "@/lib/publication";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const nowIso = () => new Date().toISOString().replace(/\.\d{3}Z$/, "Z");

async function load(week: string) {
  const stored = await loadDraftRow(week);
  const brief = stored?.row.payload?.command_brief as unknown as CommandBriefV2 | undefined;
  if (!stored || !brief || brief.schema !== "command_brief_v2") return null;
  return { stored, brief };
}

function body(stored: NonNullable<Awaited<ReturnType<typeof load>>>["stored"], brief: CommandBriefV2,
              state: ReturnType<typeof draftState>) {
  return {
    week_label: stored.row.week_label, generated_at: stored.row.generated_at,
    template_version: TEMPLATE_VERSION, brief: normalizeBrief(brief), ...state,
  };
}

export async function GET(req: Request, { params }: { params: { week: string } }) {
  const x = await load(params.week);
  if (!x) return Response.json({ error: "No v2 Command Brief for this week." }, { status: 404 });
  // P0: the working draft of an unreleased p0-1+ edition is for reviewers only
  if (!isPublic((await editionState(x.stored.row)).state) && !(await authenticate(req)).ok) {
    return Response.json({ error: "this edition is awaiting release — sign in to see the draft" },
                         { status: 401, headers: { "Cache-Control": "no-store" } });
  }
  const now = nowIso();
  const state = draftState(x.stored.draft, x.brief, sha256, now);
  const gate = await gateFor(x.stored.row, x.brief, state.draft, [], now);
  return Response.json({ ...body(x.stored, x.brief, state), gate }, { headers: { "Cache-Control": "no-store" } });
}

export async function POST(req: NextRequest, { params }: { params: { week: string } }) {
  // Authentication FIRST — before input, the report or any database call.
  const who = await authenticate(req);
  if (!who.ok) {
    return Response.json({ error: who.error }, { status: who.status, headers: { "Cache-Control": "no-store" } });
  }
  const inp = (await req.json().catch(() => null)) as
    { expected_revision?: number; ops?: DraftOp[]; render?: unknown } | null;
  if (!inp || !Array.isArray(inp.ops) || !inp.ops.length || inp.ops.length > 200) {
    return Response.json({ error: "bad request: ops[] required" }, { status: 400 });
  }
  const x = await load(params.week);
  if (!x) return Response.json({ error: "No v2 Command Brief for this week." }, { status: 404 });
  const now = nowIso();
  const state = draftState(x.stored.draft, x.brief, sha256, now);
  if (typeof inp.expected_revision === "number" && inp.expected_revision !== state.draft.revision) {
    return Response.json({ error: `draft is at revision ${state.draft.revision}, you edited revision ${inp.expected_revision} — reload`,
                           conflict: true }, { status: 409 });
  }
  // RH S1: approval, release and gate overrides are decided against the
  // release gate, evaluated NOW on the brief as it would be published.
  const needsGate = inp.ops.some((o) => o.type === "release" || o.type === "gate_override"
    || (o.type === "status" && o.to === "APPROVED"));
  const batchOverrides: GateOverride[] = inp.ops.filter((o) => o.type === "gate_override")
    .map((o) => ({ finding_id: String((o as { finding_id: string }).finding_id), reason: String((o as { reason: string }).reason ?? "").trim(), by: who.name, at: now }));
  // G5R: approval and release need the page-fit measurement of THIS revision
  // (the editor sends it); a gate_override alone is checked without it.
  const decides = inp.ops.some((o) => o.type === "release" || (o.type === "status" && o.to === "APPROVED"));
  const overridesRender = batchOverrides.some((o) => o.finding_id.startsWith("G5R|render|"));
  const gate = needsGate
    ? await gateFor(x.stored.row, x.brief, state.draft, batchOverrides, now,
                    decides ? parseRender(inp.render) : overridesRender ? null : undefined)
    : null;
  let next;
  try {
    next = applyOps(state, x.brief, inp.ops, who.name, now, sha256, gate);
  } catch (e) {
    if (e instanceof DraftError) return Response.json({ error: e.message, gate }, { status: gate && gate.blocking.length ? 409 : 400 });
    throw e;
  }
  if (next.revision === state.draft.revision) {
    return Response.json({ ...body(x.stored, x.brief, state), unchanged: true });
  }
  // P0: the release covers the whole edition — the exact payload the report,
  // the briefing and this brief were built from (lib/publication.ts).
  let release: { sha: string; by: string; at: string } | undefined;
  if (inp.ops.some((o) => o.type === "release") && next.releases?.length) {
    const sha = await editionSha256(x.stored.row.payload as unknown as Record<string, unknown>);
    next.releases[next.releases.length - 1].edition_sha256 = sha;
    // editions generated before the rule keep their old, archive-free path
    if ((x.stored.row.payload as unknown as Record<string, unknown>).publication) release = { sha, by: who.name, at: now };
  }
  const saved = await saveDraft(x.stored, next, release);
  if (!saved.ok) {
    return Response.json({ error: saved.error, conflict: saved.conflict }, { status: saved.conflict ? 409 : 502 });
  }
  const after = draftState(next, x.brief, sha256, now);
  return Response.json({ ...body(x.stored, x.brief, after), gate: await gateFor(x.stored.row, x.brief, after.draft, [], now) });
}
