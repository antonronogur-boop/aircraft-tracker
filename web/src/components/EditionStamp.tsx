// P0 — which edition is on the page: id, release date, reviewer. Printed too,
// so a paper copy can be traced to the archived edition.
import Link from "next/link";
import { listEditions, type EditionMeta } from "@/lib/editions";

const day = (s?: string) => (s ?? "").slice(0, 16).replace("T", " ");

export async function EditionStamp({ week, edition, path = "" }: { week: string; edition?: EditionMeta; path?: string }) {
  const all = await listEditions(week);
  if (!edition && !all.length) return null;
  return (
    <div className="edition-stamp mb-3 text-[11px] text-slate-400 print:text-black" data-edition-id={edition?.edition_id ?? ""}>
      {edition && <>Edition {edition.edition_id} · released {day(edition.released_at)} UTC by {edition.released_by}</>}
      {all.length > 1 && (
        <span className="ml-2 print:hidden">
          All editions:{" "}
          {all.map((e) => (
            <Link key={e.edition_id} className="mr-2 text-cyan-400 hover:text-cyan-300"
                  href={`/weekly/${week}${path}?edition=${e.edition_id}`}>e{e.edition_no} ({day(e.released_at).slice(0, 10)})</Link>
          ))}
        </span>
      )}
    </div>
  );
}
