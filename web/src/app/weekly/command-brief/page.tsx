import { loadDraftRow } from "@/lib/draftStore";
import { CommandBriefPage, type BriefView } from "@/components/CommandBriefPage";
import { briefAccess, editionState, reviewerFromCookies } from "@/lib/publication";
import { loadPublicReports } from "@/lib/reports";

export const dynamic = "force-dynamic";

/* /weekly/command-brief — a legfrissebb heti Command Brief.
 * P0: a nyilvanossag a legfrissebb KIADOTT kiadast latja. */
export default async function LatestCommandBrief({ searchParams }: { searchParams: BriefView }) {
  const reviewer = !!(await reviewerFromCookies());
  let s = await loadDraftRow("latest");
  let { state } = await editionState(s?.row);
  let access = briefAccess(state, !!s?.draft?.releases?.length, reviewer);
  if (access === "deny") {
    const last = (await loadPublicReports(1))[0];
    s = last ? await loadDraftRow(last.week_label) : null;
    state = (await editionState(s?.row)).state;
    access = briefAccess(state, !!s?.draft?.releases?.length, reviewer);
  }
  const q: BriefView = access === "release_only" && s?.draft?.releases?.length
    ? { release: searchParams.release ?? String(s.draft.releases.at(-1)!.release_no) }
    : searchParams;
  return <CommandBriefPage report={s?.row} draft={s?.draft} q={q} />;
}
