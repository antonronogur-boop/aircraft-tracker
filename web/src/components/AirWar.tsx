/** P1.1 / P1.2 — the Russia-Ukraine air war: one data block, three views.
 *  All words and figures come from scripts/ac_employment.py; nothing is
 *  computed here except the drawing. */

export interface AirWarDay {
  day: string; launched?: number | null; launched_jet?: number | null; neutralised_combined?: number | null;
}
export interface AirWarItem {
  id: string; day?: string | null; country?: string | null; context_label?: string; label?: string;
  summary?: string; text?: string; limit?: string | null; change?: string | null; article_ids?: string[]; sources?: string[];
}
type Total = Partial<Record<"launched" | "launched_jet" | "neutralised_combined" | "hit_locations", number>>;
export interface AirWarChapterData {
  state: string; text?: string[]; text_rus?: string[]; why?: string | null; limits?: string[];
  log?: { day: string; ukr: string; rus: string; uses: number }[];
  ukr?: { daily?: AirWarDay[]; total?: Total; prior?: { total?: Total } | null };
  theatre?: AirWarItem[]; neighbours?: AirWarItem[]; losses?: AirWarItem[]; other_uses?: AirWarItem[];
  article_ids_ukr?: string[]; article_ids_rus?: string[]; article_ids_prior?: string[];
  sources?: { article_id: string; url?: string; title?: string; publish_date?: string; source_name?: string }[];
}
export interface AirWarBrief {
  state: string; text: string[]; text_rus: string[]; why?: string | null; limits: string[];
  daily: AirWarDay[]; total?: Total | null; prior?: Total | null;
  sources: string[]; prior_sources: { sources: string[] }; rus: { sources: string[] }; items: AirWarItem[];
}

const hostOf = (u?: string) => { try { return new URL(u ?? "").hostname.replace(/^www\./, ""); } catch { return "source"; } };
const JET = "#eb6834", OTHER = "#2a78d6";
const dm = (iso: string) => `${Number(iso.slice(8, 10))} ${["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][Number(iso.slice(5, 7)) - 1]}`;

/** Drones reported launched per night: jet-powered part and the rest. A day
 *  without a report is drawn as missing, never as zero. */
export function AirWarBars({ daily, height = 150 }: { daily: AirWarDay[]; height?: number }) {
  const W = 520, H = height, base = H - 22, top = 42;
  const max = Math.max(1, ...daily.map((d) => d.launched ?? 0));
  const step = W / Math.max(1, daily.length), bw = Math.min(40, step * 0.56);
  const y = (v: number) => ((base - top) * v) / max;
  return (
    <svg viewBox={`0 0 ${W} ${H}`} role="img" className="aw-chart block w-full" preserveAspectRatio="xMidYMid meet"
         aria-label={`Drones reported launched at Ukraine per night: ${daily.map((d) => `${dm(d.day)} ${d.launched ?? "no report"}${d.launched_jet != null ? `, ${d.launched_jet} jet-powered` : ""}`).join("; ")}`}>
      <g fontSize="12">
        <rect x="0" y="3" width="11" height="11" rx="2" fill={JET} /><text x="16" y="13" fill="currentColor">jet-powered</text>
        <rect x="104" y="3" width="11" height="11" rx="2" fill={OTHER} /><text x="120" y="13" fill="currentColor">propeller-driven and other</text>
      </g>
      <line x1="0" x2={W} y1={base} y2={base} stroke="currentColor" strokeOpacity="0.35" />
      {daily.map((d, i) => {
        const x = i * step + (step - bw) / 2, cx = x + bw / 2;
        const label = <text x={cx} y={H - 7} textAnchor="middle" fontSize="12" fill="currentColor">{dm(d.day)}</text>;
        if (d.launched == null) return <g key={d.day}><text x={cx} y={base - 6} textAnchor="middle" fontSize="11" fill="currentColor">no report</text>{label}</g>;
        const jet = d.launched_jet ?? 0, hJ = y(jet), hO = y(Math.max(0, d.launched - jet)), gap = hJ && hO > 3 ? 2 : 0;
        return (
          <g key={d.day}>
            <title>{`${dm(d.day)}: ${d.launched} launched, ${jet} jet-powered${d.neutralised_combined != null ? `, ${d.neutralised_combined} shot down or suppressed` : ""}`}</title>
            <rect x={x} y={base - hJ} width={bw} height={hJ} fill={JET} />
            {hO > 0 && <rect x={x} y={base - hJ - hO} width={bw} height={Math.max(1, hO - gap)} rx="3" fill={OTHER} />}
            <text x={cx} y={base - hJ - hO - 5} textAnchor="middle" fontSize="13" fontWeight="600" fill="currentColor">{d.launched}</text>
            {hJ > 18 && <text x={cx} y={base - 6} textAnchor="middle" fontSize="11" fill="#ffffff">{jet}</text>}
            {label}
          </g>
        );
      })}
    </svg>
  );
}

/** Full report chapter. */
export function AirWarChapter({ data }: { data: AirWarChapterData }) {
  const daily = data.ukr?.daily ?? [];
  const groups: [string, AirWarItem[]][] = [
    ["Losses", data.losses ?? []], ["Documented use in the theatre", data.theatre ?? []],
    ["Neighbouring countries", data.neighbours ?? []], ["Other documented use this week", data.other_uses ?? []]];
  if (!data.text?.length && groups.every(([, g]) => g.length === 0)) return null;
  const src = new Map((data.sources ?? []).map((s) => [s.article_id, s]));
  const links = (ids?: string[]) => (ids ?? []).map((a) => src.get(a)).filter((s): s is NonNullable<typeof s> => !!s?.url);
  const list = (ids?: string[]) => links(ids).map((s, i) => (
    <span key={s.article_id}>{i ? ", " : ""}<a href={s.url} className="text-sky-300 hover:underline" title={s.title}>{s.source_name ?? hostOf(s.url)}{s.publish_date ? ` (${dm(s.publish_date)})` : ""}</a></span>));
  return (
    <section className="print-card mb-8 rounded-xl border border-slate-700 bg-slate-900/40 p-5 print:border-slate-300" data-air-war={data.state}>
      <h2 className="text-sm font-semibold text-slate-100">Russia–Ukraine air war</h2>
      {(data.text ?? []).length > 0 && (
        <div className="mt-2 grid gap-5 md:grid-cols-2">
          <div className="space-y-2 text-sm text-slate-300">
            <p>{data.text!.join(" ")}</p>
            {(data.text_rus ?? []).length > 0 && <p>{data.text_rus!.join(" ")}</p>}
            {data.why && <p>{data.why}</p>}
          </div>
          {daily.length > 0 && (
            <figure className="text-slate-300">
              <figcaption className="mb-1 text-xs text-slate-400">Drones reported launched at Ukraine, per night</figcaption>
              <AirWarBars daily={daily} height={170} />
            </figure>
          )}
        </div>
      )}
      {groups.map(([title, g]) => g.length > 0 && (
        <div key={title} className="mt-4">
          <h3 className="text-xs font-semibold text-slate-200">{title}</h3>
          <ul className="mt-1 space-y-2">
            {g.map((v) => (
              <li key={v.id} className="border-l-2 border-slate-600 pl-3 text-sm text-slate-300">
                <span className="font-medium text-slate-100">{v.country}{v.day ? `, ${dm(v.day)}` : ""}. </span>{v.summary}
                {v.limit && <span className="block text-xs text-slate-400">{v.limit}</span>}
                {links(v.article_ids).length > 0 && <span className="block text-xs text-slate-500">Source: {list(v.article_ids)}</span>}
              </li>
            ))}
          </ul>
        </div>
      ))}
      {(data.limits ?? []).length > 0 && <p className="mt-4 text-xs text-slate-400">{data.limits!.join(" ")}</p>}
      {links(data.article_ids_ukr).length > 0 && (
        <p className="mt-2 text-xs text-slate-500">
          Ukrainian Air Force reports: {list(data.article_ids_ukr)}.
          {links(data.article_ids_rus).length > 0 && <> Russian Defence Ministry claims: {list(data.article_ids_rus)}.</>}
          {links(data.article_ids_prior).length > 0 && <> Week before: {list(data.article_ids_prior)}.</>}
        </p>
      )}
    </section>
  );
}
