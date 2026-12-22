import { loadBriefWithState } from "@/lib/reports";
import { CommandBriefPage, type BriefView } from "@/components/CommandBriefPage";
import { EditionGate } from "@/components/EditionGate";
import { briefAccess, reviewerFromCookies } from "@/lib/publication";

export const dynamic = "force-dynamic";

/* /weekly/2026-W46/command — egy adott het Command Briefje ("latest" is jo).
 * ?view=draft  -> munkapeldany · ?release=N -> adott kiadas
 * P0: a p0-1+ kiadas draftja csak bejelentkezett elemzonek latszik; a
 * nyilvanossag csak kiadott (release) pillanatkepet lat. */
export default async function WeekCommandBrief({ params, searchParams }: {
  params: { week: string }; searchParams: BriefView & { edition?: string };
}) {
  const reviewer = !!(await reviewerFromCookies());
  const s = await loadBriefWithState(params.week, reviewer, searchParams.edition);
  const state = s?.state ?? "legacy";
  const access = briefAccess(state, !!s?.draft?.releases?.length, reviewer);
  if (access === "deny") {
    return <EditionGate week={s?.row?.week_label ?? params.week} state={state}><span /></EditionGate>;
  }
  const q: BriefView = access === "release_only"
    ? { release: searchParams.release ?? String(s!.draft!.releases!.at(-1)!.release_no) }
    : searchParams;
  return <CommandBriefPage report={s?.row} draft={s?.draft} q={q} />;
}
