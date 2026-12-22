import { loadReportWithState } from "@/lib/reports";
import { EditionGate } from "@/components/EditionGate";
import { EditionStamp } from "@/components/EditionStamp";
import { PageHeader } from "@/components/ui";
import { BriefingView } from "@/components/BriefingView";
import { PrintButton } from "@/components/PrintButton";
import Link from "next/link";
import type { ReportRow } from "../../page";

export const dynamic = "force-dynamic";

/* A 4 slide-os briefing nezet egy adott hetre.
 *
 * A teljes jelentes marad a reference product; ez az, amibol elo lehet adni.
 * A "latest" kulcsszo a legfrissebb jelentest hozza, hogy a nezet linkelhetó
 * legyen anelkul, hogy a hetcimket tudni kellene:  /weekly/latest/brief
 */
export default async function BriefingPage({
  params, searchParams,
}: {
  params: { week: string }; searchParams: { edition?: string };
}) {
  const loaded = await loadReportWithState(params.week, searchParams?.edition);
  const { state, edition } = loaded;
  const report = loaded.row as ReportRow | undefined;

  if (!report) {
    return (
      <div>
        <PageHeader title="Briefing not found" />
        <Link href="/weekly" className="text-sm text-cyan-400 hover:text-cyan-300">
          ← Back to latest report
        </Link>
      </div>
    );
  }

  const briefing = report.payload?.briefing;

  return (
    <EditionGate week={report.week_label} state={state}>
    <div>
      <div className="deck-screen flex flex-wrap items-start justify-between gap-3">
        <PageHeader
          title={`Briefing — ${report.week_label}`}
          description="Four slides for a 5–8 minute spoken brief. The full weekly report remains the reference product."
        />
        <div className="flex items-center gap-2 print:hidden">
          <Link href={`/weekly/${report.week_label}`}
                className="text-xs text-slate-400 hover:text-slate-200">
            Full report →
          </Link>
          <PrintButton />
        </div>
      </div>

      <EditionStamp week={report.week_label} edition={edition} path="/brief" />
      {!briefing ? (
        <p className="text-sm text-slate-500">
          This report predates the briefing view (added in v3.0). The next generated report will
          include it — see the{" "}
          <Link href={`/weekly/${report.week_label}`} className="text-cyan-400 hover:text-cyan-300">
            full report
          </Link>{" "}
          for this period.
        </p>
      ) : (
        <BriefingView
          briefing={briefing}
          weekLabel={report.week_label}
          periodStart={report.period_start}
          periodEnd={report.period_end}
        />
      )}
    </div>
    </EditionGate>
  );
}
