// P0 (PM review 1, item 2) — one release for the whole edition.
//
// Until now only the Command Brief had a release step; the full weekly report
// and the 4-slide briefing became public the moment the generator wrote them,
// even when the report said "analyst review required".
//
// Rule from generator p0-1 on (payload.publication present):
//   * generation is NOT publication — a new edition is a draft;
//   * the edition (report + Command Brief + briefing) is public only after
//     the Command Brief release, and only while the payload is EXACTLY the one
//     that was released (edition_sha256 in the release record). A later
//     regeneration or restatement makes it a draft again → new release needed;
//   * while a newer edition is a draft, the public pages show the previous
//     released edition under its own date;
//   * a draft is visible only to a signed-in reviewer, marked DRAFT.
// Reports generated before the rule (no payload.publication) stay public in
// their published form — no silent rewrite of what was already released.
import { cookies } from "next/headers";
import { authConfig, readSession, SESSION_COOKIE } from "@/lib/auth";
import type { ReportRow } from "@/lib/reports";

export type EditionState = "legacy" | "draft" | "released" | "changed_since_release";

interface ReleaseLite { release_no: number; released_utc: string; edition_sha256?: string }
interface DraftLite { status?: string; releases?: ReleaseLite[] }

/** Stable JSON (sorted keys) of the edition content: everything the three
 *  products are built from, without the draft layer and the publication tag. */
export function editionCanonical(payload: Record<string, unknown>): string {
  const strip = (o: unknown): unknown => {
    if (Array.isArray(o)) return o.map(strip);
    if (o && typeof o === "object") {
      const out: Record<string, unknown> = {};
      for (const k of Object.keys(o as Record<string, unknown>).sort()) {
        if (k === "command_brief_draft" || k === "publication") continue;
        out[k] = strip((o as Record<string, unknown>)[k]);
      }
      return out;
    }
    return o;
  };
  return JSON.stringify(strip(payload));
}

export async function editionSha256(payload: Record<string, unknown>): Promise<string> {
  const data = new TextEncoder().encode(editionCanonical(payload));
  const h = await crypto.subtle.digest("SHA-256", data);
  return [...new Uint8Array(h)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

export async function editionState(row: ReportRow | undefined | null, draft?: DraftLite | null): Promise<{ state: EditionState; release?: ReleaseLite }> {
  const p = (row?.payload ?? {}) as unknown as Record<string, unknown>;
  if (!row || !p.publication) return { state: "legacy" };
  let d = draft ?? (p.command_brief_draft as DraftLite | undefined);
  if (!d && (process.env.AC_DRAFT_STORE ?? "").startsWith("file:")) {
    // test store: the draft lives next to the fixture rows, not in the payload
    const { loadDraftRow } = await import("@/lib/draftStore");
    d = ((await loadDraftRow(row.week_label))?.draft as DraftLite | null) ?? undefined;
  }
  const rel = d?.releases?.at(-1);
  if (!rel) return { state: "draft" };
  if (!rel.edition_sha256) return { state: "changed_since_release", release: rel };
  return (await editionSha256(p)) === rel.edition_sha256
    ? { state: "released", release: rel }
    : { state: "changed_since_release", release: rel };
}

export const isPublic = (s: EditionState) => s === "legacy" || s === "released";

/** The signed-in reviewer (cookie session), or null. Server components only. */
export async function reviewerFromCookies(): Promise<string | null> {
  const cfg = authConfig();
  if (!cfg) return null;
  try {
    return await readSession(cookies().get(SESSION_COOKIE)?.value, cfg);
  } catch {
    return null;
  }
}

/** What a viewer may see of a week's Command Brief.
 *  "any"          — legacy or released edition: as before (draft view too);
 *  "release_only" — only stored release snapshots (with their own date);
 *  "deny"         — nothing (unreleased draft, viewer not signed in). */
export function briefAccess(state: EditionState, hasRelease: boolean, reviewer: boolean):
  "any" | "release_only" | "deny" {
  if (reviewer || state === "legacy") return "any";
  if (state === "released") return "release_only";
  return hasRelease ? "release_only" : "deny";
}
