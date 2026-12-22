// GET /api/command-brief/<week|latest>/docx — szerkesztheto Word MUNKAPELDANY.
//
// Ugyanaz a nezet, mint a web/PDF oldalon: alapertelmezes a legutobbi kiadas
// (ha van), kulonben a draft; ?view=draft -> munkapeldany, ?release=N -> adott
// kiadas. A tarolt jelentest nem modositja. Bármely statuszbol keszulhet
// (working copy) — a kanonikus termek a kiadott PDF.
import { loadBriefWithState } from "@/lib/reports";
import { buildCommandBriefDocx } from "@/lib/commandBriefDocx";
import { publishedView } from "@/lib/briefDraft";
import { svg2png } from "@/lib/svg2png";
import type { CommandBriefV2 } from "@/lib/briefTypes";
import { briefAccess } from "@/lib/publication";
import { authenticate } from "@/lib/auth";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

export async function GET(req: Request, { params }: { params: { week: string } }) {
  const u = new URL(req.url);
  const reviewer = (await authenticate(req)).ok;
  const s = await loadBriefWithState(params.week, reviewer, u.searchParams.get("edition") ?? undefined);
  const base = s?.row.payload?.command_brief as unknown as CommandBriefV2 | undefined;
  if (!s || !base || base.schema !== "command_brief_v2") {
    return Response.json(
      { error: "No v2 Command Brief for this week. Rebuild it with scripts/backfill_command_brief.py." },
      { status: 404 });
  }
  // P0: an unreleased p0-1+ edition is exported only to a signed-in reviewer
  const access = briefAccess(s.state, !!s.draft?.releases?.length, reviewer);
  if (access === "deny") return Response.json({ error: "this edition is awaiting release" }, { status: 403 });
  if (access === "release_only" && !u.searchParams.get("release")) {
    u.searchParams.set("release", String(s.draft!.releases!.at(-1)!.release_no));
  }
  const relNo = Number(u.searchParams.get("release") ?? "") || null;
  const rel = relNo ? s.draft?.releases?.find((r) => r.release_no === relNo) : undefined;
  const brief = rel
    ? publishedView(base, { ...s.draft!, releases: [rel] }, "release").brief
    : publishedView(base, s.draft, u.searchParams.get("view") === "draft" ? "draft" : "auto").brief;
  const buf = await buildCommandBriefDocx(brief, svg2png);
  const d = brief.meta.draft;
  const tag = d?.release_no ? `_R${d.release_no}` : d && !d.canonical ? "_WORKING_COPY" : "";
  const name = `Command_Brief_${s.row.week_label}${tag}.docx`;
  return new Response(new Uint8Array(buf), {
    headers: {
      "Content-Type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
      "Content-Disposition": `attachment; filename="${name}"`,
      "Cache-Control": "no-store",
    },
  });
}
