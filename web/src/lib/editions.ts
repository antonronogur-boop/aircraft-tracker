// P0 — the archive of released editions (supabase/add_p0_report_editions.sql).
// Append-only: every released edition stays readable exactly as released,
// under its own id and its original date.
import { fetchTable } from "@/lib/db";
import type { ReportRow } from "@/lib/reports";

export interface Edition {
  edition_id: string; week_label: string; edition_no: number;
  content_sha256: string; released_by: string; released_at: string; report_row: ReportRow;
}
export type EditionMeta = Omit<Edition, "report_row">;

function fileDir(): string | null {
  const v = process.env.AC_DRAFT_STORE ?? "";
  return v.startsWith("file:") ? v.slice(5) : null;
}

async function fileEditions(week: string): Promise<Edition[]> {
  const { readFile } = await import("fs/promises");
  try {
    return JSON.parse(await readFile(`${fileDir()}/${week}.editions.json`, "utf-8")) as Edition[];
  } catch { return []; }
}

const META = "edition_id,week_label,edition_no,content_sha256,released_by,released_at";

/** Editions of a week, newest first. Empty before the migration is applied. */
export async function listEditions(week: string): Promise<EditionMeta[]> {
  if (!/^\d{4}-W\d{2}$/.test(week)) return [];
  if (fileDir()) return (await fileEditions(week)).map(({ report_row: _r, ...m }) => m).reverse();
  return fetchTable<EditionMeta>("ac_report_editions", `select=${META}&week_label=eq.${week}&order=edition_no.desc`);
}

/** Which of these weeks have at least one released edition. */
export async function weeksWithEditions(weeks: string[]): Promise<Set<string>> {
  const ok = weeks.filter((w) => /^\d{4}-W\d{2}$/.test(w));
  if (!ok.length) return new Set();
  if (fileDir()) {
    const has = await Promise.all(ok.map(async (w) => (await fileEditions(w)).length > 0));
    return new Set(ok.filter((_w, i) => has[i]));
  }
  const rows = await fetchTable<{ week_label: string }>("ac_report_editions", `select=week_label&week_label=in.(${ok.join(",")})`);
  return new Set(rows.map((r) => r.week_label));
}

/** One edition by id, or the newest of a week when id is omitted. */
export async function loadEdition(week: string, id?: string): Promise<Edition | undefined> {
  if (!/^\d{4}-W\d{2}$/.test(week) || (id && !/^[\w-]{8,40}$/.test(id))) return undefined;
  if (fileDir()) {
    const all = await fileEditions(week);
    return id ? all.find((e) => e.edition_id === id) : all.at(-1);
  }
  const q = id ? `edition_id=eq.${id}&week_label=eq.${week}` : `week_label=eq.${week}&order=edition_no.desc`;
  return (await fetchTable<Edition>("ac_report_editions", `select=*&${q}&limit=1`))[0];
}

/** Test store only: append, refuse to overwrite. */
export async function appendFileEdition(row: ReportRow, sha: string, by: string, at: string): Promise<EditionMeta> {
  const all = await fileEditions(row.week_label);
  const n = all.length + 1;
  const e: Edition = { edition_id: `${row.week_label}-e${n}-${sha.slice(0, 8)}`, week_label: row.week_label, edition_no: n,
                       content_sha256: sha, released_by: by, released_at: at, report_row: JSON.parse(JSON.stringify(row)) };
  const { writeFile } = await import("fs/promises");
  await writeFile(`${fileDir()}/${row.week_label}.editions.json`, JSON.stringify([...all, e]), "utf-8");
  const { report_row: _r, ...meta } = e;
  return meta;
}
