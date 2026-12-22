// Heti jelentesek betoltese — Supabase-bol, vagy (CSAK teszthez) fixture-bol.
//
// AC_REPORT_FIXTURE=/path/rows.json  -> a rows.json egy ReportRow tomb. Ez
// teszi lehetove, hogy a Command Brief bongeszos / PDF E2E tesztje adatbazis
// nelkul fusson. Elesben az env nincs beallitva, es minden a regi uton megy.
import { fetchTable } from "@/lib/db";
import type { ReportPayload } from "@/components/WeeklyReportView";

export interface ReportRow {
  report_id: number;
  week_label: string;
  period_start: string;
  period_end: string;
  generated_at: string;
  payload: ReportPayload;
}

async function fixtureRows(): Promise<ReportRow[] | null> {
  const path = process.env.AC_REPORT_FIXTURE;
  if (!path) return null;
  const { readFile } = await import("fs/promises");
  const rows = JSON.parse(await readFile(path, "utf-8")) as ReportRow[];
  return [...rows].sort((a, b) => (b.period_end ?? "").localeCompare(a.period_end ?? ""));
}

export async function loadReports(limit = 30): Promise<ReportRow[]> {
  const fx = await fixtureRows();
  if (fx) return fx.slice(0, limit);
  return fetchTable<ReportRow>("ac_reports", `select=*&order=period_end.desc&limit=${limit}`);
}

export type ReportHead = Omit<ReportRow, "payload"> & { publication?: unknown };

/** The archive list without the report bodies (HF-02): the page used to
 *  download every full report on each visit just to print the week labels. */
export async function loadReportHeads(limit = 30): Promise<ReportHead[]> {
  const fx = await fixtureRows();
  if (fx) {
    return fx.slice(0, limit).map(({ payload, ...h }) =>
      ({ ...h, publication: (payload as unknown as Record<string, unknown>)?.publication ?? null }));
  }
  return fetchTable<ReportHead>("ac_reports",
    `select=report_id,week_label,period_start,period_end,generated_at,publication:payload->publication&order=period_end.desc&limit=${limit}`);
}

/** Weeks the public may open: editions from before the release rule, and
 *  weeks with an archived edition. `pending`: the newest week, if it is not
 *  among them or its current content is not the released one. */
export async function loadPublicHeads(limit = 30): Promise<{ heads: ReportHead[]; pending: ReportHead | null }> {
  const all = await loadReportHeads(limit + 10);
  const released = await weeksWithEditions(all.filter((h) => h.publication).map((h) => h.week_label));
  const heads = all.filter((h) => !h.publication || released.has(h.week_label));
  let pending: ReportHead | null = null;
  if (all[0]?.publication) {
    const row = await loadReport(all[0].week_label);
    if (row && !isPublic((await editionState(row)).state)) pending = all[0];
  }
  return { heads: heads.slice(0, limit), pending };
}

/** week = "2026-W46" vagy "latest" */
export async function loadReport(week: string): Promise<ReportRow | undefined> {
  const fx = await fixtureRows();
  if (fx) return week === "latest" ? fx[0] : fx.find((r) => r.week_label === week);
  const query = week === "latest"
    ? "select=*&order=period_end.desc&limit=1"
    : `select=*&week_label=eq.${encodeURIComponent(week)}&limit=1`;
  const rows = await fetchTable<ReportRow>("ac_reports", query);
  return rows[0];
}

// ---- P0: edition publication (see lib/publication.ts) ----
import { editionState, isPublic, reviewerFromCookies, type EditionState } from "@/lib/publication";
import { listEditions, loadEdition, weeksWithEditions, type EditionMeta } from "@/lib/editions";

/** Reports the public may see, newest first, with their bodies. A week whose
 *  current content is not released shows its newest archived edition. */
export async function loadPublicReports(limit = 1): Promise<ReportRow[]> {
  const { heads } = await loadPublicHeads(limit);
  const out: ReportRow[] = [];
  for (const h of heads) {
    const row = await loadReport(h.week_label);
    if (row && isPublic((await editionState(row)).state)) out.push(row);
    else {
      const e = await loadEdition(h.week_label);
      if (e) out.push(e.report_row);
    }
  }
  return out;
}

export interface LoadedReport { row?: ReportRow; state: EditionState; edition?: EditionMeta }

/** A week (or "latest" = the newest PUBLIC edition) with its edition state.
 *  With `edition` the archived edition is returned exactly as released. A
 *  viewer who is not signed in never gets an unreleased text: the newest
 *  archived edition stands in, under its own date. */
export async function loadReportWithState(week: string, edition?: string): Promise<LoadedReport> {
  if (edition) {
    const e = await loadEdition(week, edition);
    if (!e) return { state: "legacy" };
    const { report_row, ...meta } = e;
    return { row: report_row, state: "released", edition: meta };
  }
  const row = week === "latest" ? (await loadPublicReports(1))[0] : await loadReport(week);
  const state = row ? (await editionState(row)).state : "legacy";
  if (row && !isPublic(state) && !(await reviewerFromCookies())) {
    const e = await loadEdition(row.week_label);
    if (e) {
      const { report_row, ...meta } = e;
      return { row: report_row, state: "released", edition: meta };
    }
  }
  if (row && state === "released") {
    const m = (await listEditions(row.week_label))[0];
    return { row, state, edition: m };
  }
  return { row, state };
}

/** The Command Brief of a week with its draft layer, from the same edition
 *  the report and the briefing show. */
export async function loadBriefWithState(week: string, reviewer: boolean, edition?: string) {
  const { loadDraftRow } = await import("@/lib/draftStore");
  const fromEdition = (e: { report_row: ReportRow; edition_id: string }) => ({
    row: e.report_row, state: "released" as EditionState, edition_id: e.edition_id,
    draft: ((e.report_row.payload as unknown as Record<string, unknown>).command_brief_draft ?? null) as import("@/lib/briefDraft").BriefDraft | null });
  if (edition) {
    const e = await loadEdition(week, edition);
    return e ? fromEdition(e) : null;
  }
  const s = await loadDraftRow(week);
  if (!s) return null;
  const { state } = await editionState(s.row, s.draft as never);
  if (!isPublic(state) && !reviewer) {
    const e = await loadEdition(s.row.week_label);
    if (e) return fromEdition(e);
  }
  return { ...s, state, edition_id: undefined as string | undefined };
}
