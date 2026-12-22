// P0 — the edition is public only after its release (lib/publication.ts).
import Link from "next/link";
import type { ReactNode } from "react";
import { isPublic, reviewerFromCookies, type EditionState } from "@/lib/publication";
import { loadPublicReports } from "@/lib/reports";

const WHY: Record<EditionState, string> = {
  legacy: "",
  released: "",
  draft: "This edition has been generated but not yet released by an analyst.",
  changed_since_release: "This edition was changed after its release; the changed version awaits a new release.",
};

export async function EditionGate({ week, state, children }: { week: string; state: EditionState; children: ReactNode }) {
  if (isPublic(state)) return <>{children}</>;
  const reviewer = await reviewerFromCookies();
  if (reviewer) {
    return (
      <div data-edition-state={state}>
        <p className="mb-3 rounded border border-amber-500 bg-amber-500/15 px-3 py-2 text-xs font-semibold text-amber-200 print:border-black print:text-black"
           data-draft-banner>
          DRAFT — NOT RELEASED · {WHY[state]} Visible to signed-in reviewers only ({reviewer}).
        </p>
        {children}
      </div>
    );
  }
  const last = (await loadPublicReports(1))[0];
  return (
    <div data-edition-state={state} data-edition-withheld className="space-y-2">
      <h1 className="text-lg font-semibold text-slate-100">{week} — awaiting release</h1>
      <p className="text-sm text-slate-400">{WHY[state]}</p>
      {last && (
        <p className="text-sm">
          Latest released edition:{" "}
          <Link className="text-cyan-400 hover:text-cyan-300" href={`/weekly/${last.week_label}`}>
            {last.week_label} (generated {last.generated_at?.slice(0, 10)})
          </Link>
        </p>
      )}
    </div>
  );
}
