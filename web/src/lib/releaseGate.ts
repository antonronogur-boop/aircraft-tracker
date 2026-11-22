// RH S1 — RELEASE GATE (G1–G6) for the Command Brief.
//
// Pure and deterministic: no model call, no network. The draft API gathers
// the inputs (the report payload, the brief AS IT WOULD BE PUBLISHED, the
// CURRENT review state of every referenced event) and refuses APPROVED and
// RELEASE while a blocking finding is open. It prevents a faulty release; it
// does not merely warn.
//
//   G1  a referenced event is not approved NOW (pending / rejected / missing)
//                                                         — never overridable
//   G2  mandatory QA not passed (withheld judgement in the product,
//       unresolved QA finding on a published item, report flagged for review)
//                                     — only the advisory checks are overridable
//   G3  the same analytic record shows different confidence / lifecycle /
//       lineage / horizon in different outputs           — never overridable
//   G4  a critical statement cannot be traced to an approved event and a
//       source                                            — never overridable
//   G5  generation / rendering error (truncation marker, empty mandatory
//       section, report generator error)                  — overridable
//   G6  a referenced event changed AFTER the report was generated
//       (status decided, content updated) — re-check and regenerate
//                                                         — never overridable
// Overrides (D6, 2026-11-22): only findings marked overridable; each needs a
// documented reason (≥ 20 characters), is logged with reviewer and time, and
// travels with the release record. A real data contradiction or missing
// evidence can never be overridden.

import type { CommandBriefV2 } from "@/lib/briefTypes";

export const GATE_VERSION = "s1-2";

export type GateCode = "G1" | "G2" | "G3" | "G4" | "G5" | "G5R" | "G6";

/** G5R — the RENDERED layout, measured where it is rendered: the editor's
 *  fixed A4 pages are the DOM the PDF prints. The editor measures every
 *  fixed page (content height vs. the A4 box) and sends the measurement with
 *  the approval / release. The server cannot render, so it checks that a
 *  measurement exists, belongs to the revision being approved, and shows no
 *  overflow. Overflow = text cut in the PDF → blocking, never overridable.
 *  No (or a stale / incomplete) measurement → blocking; only a documented
 *  manual check of the final PDF (override reason) can stand in for it. */
export interface RenderReport {
  version: string;          // "r1"
  revision: number;         // the draft revision the preview showed
  measured_at: string;
  pages_measured: number;   // fixed pages measured
  pages: { page: string; overflow_px: number }[];  // pages with overflow > tolerance
}
export const RENDER_TOLERANCE_PX = 2;

export interface GateFinding {
  id: string;            // stable: code|item|detail-key — the override key
  code: GateCode;
  item: string;          // KJ-xx / D-xx / XS-xx / bottom-line / event #n
  text: string;
  overridable: boolean;
}

export interface EventState {
  event_id: number;
  review_status: string;
  reviewed_at?: string | null;
  updated_at?: string | null;
  assessment_updated_at?: string | null;
  article_id?: string | null;
}

export interface GateOverride { finding_id: string; reason: string; by: string; at: string }

export interface GateResult {
  version: string;
  checked_at: string;
  generated_at: string | null;
  events_checked: number;
  findings: GateFinding[];
  overridden: GateOverride[];
  blocking: GateFinding[];
  /** what the render check saw: "not-checked" (preview — no approval in
   *  this request), "measured", "missing" */
  render: "not-checked" | "measured" | "missing";
  render_report?: RenderReport | null;
}

// A report payload, as written by scripts/generate_weekly_report.py — only
// the parts the gate reads are typed.
export interface GatePayload {
  report_meta?: { status?: string } | null;
  developments?: { ref?: string; title?: string; event_ids?: number[]; confidence?: string;
                   lifecycle_stage?: string; effect_timing?: string; independent_lineages?: number;
                   lineage_basis?: string; display_label?: string }[];
  key_judgements?: { id?: string; confidence?: string; effect_timing?: string;
                     supporting_event_ids?: number[]; judgement?: string }[];
  judgements_requiring_review?: { id?: string; supporting_event_ids?: number[] }[];
  self_checks?: { check?: string; item?: string }[];
  generation_errors?: string[];
}

const CONF_RANK: Record<string, number> = { low: 0, moderate: 1, high: 2 };
const EXECUTED = ["contract_signed", "production", "delivery", "ioc", "foc", "upgrade_programme"];
// Words that state a signed contract. A lifecycle below "contract_signed"
// must never be described with them.
export const CONTRACT_WORD_RX = /\b(contracts|contracted|contract for|signed (?:a |the )?contract|awarded (?:a |the )?contract|has ordered|ordered)\b/i;
const TRUNCATION_RX = /…|\.\.\.(?!\w)/;
const CHAINS_RX = /across (\d+) independent source chain/i;

// QA checks from the report's own self_checks (ac_intel.py). Classified, not
// guessed: a check that is not listed is blocking and NOT overridable.
const QA_RULES: { rx: RegExp; blocking: boolean; overridable: boolean; needsPresence: boolean }[] = [
  { rx: /withheld judgement reappears/i, blocking: true, overridable: false, needsPresence: false },
  // Wording rules: the analyst can fix the published copy in the editor and
  // document it — overridable with a reason.
  { rx: /trend claim|present-tense capability verb|superlative|capability overreach/i, blocking: true, overridable: true, needsPresence: true },
  { rx: /unresolved after rewrite|analyst review required/i, blocking: true, overridable: false, needsPresence: true },
  { rx: /without a capability effect horizon|without a capability effect date/i, blocking: true, overridable: true, needsPresence: true },
  { rx: /same event used in multiple developments/i, blocking: true, overridable: true, needsPresence: true },
  { rx: /ORBAT stage downgraded|variant-level action has no variant-level baseline/i, blocking: false, overridable: true, needsPresence: false },
];

const norm = (s: unknown) => String(s ?? "").toLowerCase();

type Dev = NonNullable<GatePayload["developments"]>[number];
/** Developments by ref. Older payloads carry no ref: the brief builder
 *  numbers them D-01… in payload order (ac_command_brief._ref), so do we. */
function devMap(payload: GatePayload): Map<string, Dev> {
  return new Map((payload.developments ?? []).map((d, i) => [d.ref ?? `D-${String(i + 1).padStart(2, "0")}`, { ...d, ref: d.ref ?? `D-${String(i + 1).padStart(2, "0")}` }]));
}

/** Every analytic ref the PUBLISHED brief relies on, with the place it appears. */
export function briefRefs(brief: CommandBriefV2): Map<string, string[]> {
  const where = new Map<string, string[]>();
  const add = (ref: string, place: string) => {
    if (!ref) return;
    where.set(ref, [...(where.get(ref) ?? []), place]);
  };
  for (const k of brief.page1?.primary ?? []) { add(k.id, "p1 primary"); (k.refs ?? []).forEach((r) => add(r, `p1 primary ${k.id}`)); }
  for (const s of brief.page1?.secondary_watch ?? []) { add(s.id, "p1 secondary"); (s.refs ?? []).forEach((r) => add(r, `p1 secondary ${s.id}`)); }
  (brief.page1?.bottom_line?.sentences ?? []).forEach((s, i) => (s.items ?? []).forEach((r) => add(r, `bottom line #${i + 1}`)));
  for (const r of brief.page2?.rows ?? []) add(r.ref, "p2 row");
  for (const sec of brief.page3?.sections ?? []) for (const it of sec.items ?? []) add(it.ref, `p3 ${sec.key}`);
  for (const it of brief.page4?.global?.items ?? []) add(it.ref, "p4 global");
  return where;
}

export function evaluateGate(input: {
  payload: GatePayload;
  brief: CommandBriefV2;
  generatedAt: string | null;
  events: Map<number, EventState> | null;   // null = could not be read → fail closed
  overrides?: GateOverride[];
  now: string;
  /** undefined = not an approval/release request (no render check);
   *  null = an approval/release WITHOUT a measurement. */
  render?: RenderReport | null;
  /** the draft revision being approved (to reject a stale measurement) */
  revision?: number;
}): GateResult {
  const { payload, brief, generatedAt, events, now } = input;
  const findings: GateFinding[] = [];
  const seen = new Set<string>();
  const add = (code: GateCode, item: string, key: string, text: string, overridable: boolean) => {
    const id = `${code}|${item}|${key}`;
    if (seen.has(id)) return;
    seen.add(id);
    findings.push({ id, code, item, text, overridable });
  };

  const devs = devMap(payload);
  const kjs = new Map((payload.key_judgements ?? []).filter((k) => k.id).map((k) => [k.id as string, k]));
  const refs = briefRefs(brief);
  const eventsOf = (ref: string): number[] =>
    kjs.get(ref)?.supporting_event_ids ?? devs.get(ref)?.event_ids ?? [];

  // ---- G1 / G6 / G4(event) — every event behind the published content ----
  const ids = new Set<number>();
  for (const ref of refs.keys()) eventsOf(ref).forEach((i) => ids.add(i));
  if (events === null) {
    add("G1", "events", "unavailable", "the current review state of the referenced events could not be read — the gate fails closed", false);
  } else {
    const gen = generatedAt ? Date.parse(generatedAt) : NaN;
    for (const id of [...ids].sort((a, b) => a - b)) {
      const ev = events.get(id);
      if (!ev) { add("G1", `event #${id}`, "missing", `event #${id} no longer exists`, false); continue; }
      if (ev.review_status !== "approved") {
        add("G1", `event #${id}`, ev.review_status, `event #${id} is ${ev.review_status} — a judgement built on it cannot be released`, false);
      }
      if (!Number.isNaN(gen)) {
        const later = [["decided", ev.reviewed_at], ["updated", ev.updated_at], ["re-assessed", ev.assessment_updated_at]]
          .filter(([, t]) => t && Date.parse(String(t)) > gen + 1000).map(([w]) => w);
        if (later.length) {
          add("G6", `event #${id}`, later.join("+"),
              `event #${id} was ${later.join(" and ")} after the report was generated (${generatedAt}) — regenerate before release`, false);
        }
      }
      if (!ev.article_id) add("G4", `event #${id}`, "no-article", `event #${id} has no source article`, false);
    }
  }

  // ---- G2 — mandatory QA ----
  const published = JSON.stringify(brief).toLowerCase();
  for (const j of payload.judgements_requiring_review ?? []) {
    if (j.id && refs.has(j.id)) add("G2", j.id, "withheld", `${j.id} is withheld for analyst review but appears in the brief`, false);
  }
  for (const c of payload.self_checks ?? []) {
    const rule = QA_RULES.find((r) => r.rx.test(c.check ?? ""));
    const item = String(c.item ?? "");
    if (rule && !rule.blocking) continue;
    if (rule?.needsPresence) {
      const present = refs.has(item) || (item.length > 3 && published.includes(item.toLowerCase()))
        || [...devs.values()].some((d) => (d.display_label ?? d.title ?? "").toLowerCase().includes(item.toLowerCase()) && d.ref && refs.has(d.ref));
      if (!present) continue;
    }
    add("G2", item || "report", norm(c.check).slice(0, 60), `QA: ${c.check} — ${item}`, rule ? rule.overridable : false);
  }
  if (/review required|error|failed/i.test(payload.report_meta?.status ?? "")) {
    add("G2", "report", "status", `the report generator flagged the report: "${payload.report_meta?.status}"`, true);
  }

  // ---- G3 — one record, one truth ----
  const minDevConf = (refList: string[]) => {
    const cs = refList.map((r) => devs.get(r)?.confidence).filter((c): c is string => !!c && c in CONF_RANK);
    return cs.length ? cs.reduce((a, b) => (CONF_RANK[a] <= CONF_RANK[b] ? a : b)) : null;
  };
  for (const [id, k] of kjs) {
    if (!refs.has(id)) continue;
    const supporting = [...devs.values()].filter((d) => (d.event_ids ?? []).some((e) => (k.supporting_event_ids ?? []).includes(e)));
    const m = minDevConf(supporting.map((d) => d.ref as string));
    if (m && k.confidence && k.confidence !== m) {
      add("G3", id, "confidence", `${id} confidence ${k.confidence} ≠ ${m} on its supporting development(s) ${supporting.map((d) => d.ref).join(", ")}`, false);
    }
  }
  const checkItem = (itemId: string, refList: string[], conf: string | undefined | null, horizon: string | undefined | null, where: string) => {
    const src = kjs.get(itemId) ?? devs.get(itemId) ?? (refList.length === 1 ? devs.get(refList[0]) : undefined);
    if (!src) return;
    if (conf && src.confidence && conf !== src.confidence) {
      add("G3", itemId, `confidence@${where}`, `${itemId} shows confidence ${conf} in ${where}, the record says ${src.confidence}`, false);
    }
    if (horizon && src.effect_timing && horizon !== src.effect_timing) {
      add("G3", itemId, `horizon@${where}`, `${itemId} shows horizon ${horizon} in ${where}, the record says ${src.effect_timing}`, false);
    }
  };
  for (const k of brief.page1?.primary ?? []) checkItem(k.id, k.refs ?? [], k.confidence, k.horizon, "p1 primary");
  for (const s of brief.page1?.secondary_watch ?? []) checkItem(s.id, s.refs ?? [], s.confidence, s.horizon, "p1 secondary");
  for (const r of brief.page2?.rows ?? []) checkItem(r.ref, [r.ref], r.confidence, r.horizon, "p2");
  for (const sec of brief.page3?.sections ?? []) for (const it of sec.items ?? []) checkItem(it.ref, [it.ref], it.confidence, it.horizon, `p3 ${sec.key}`);
  for (const it of brief.page4?.global?.items ?? []) checkItem(it.ref, [it.ref], it.confidence, it.horizon, "p4");
  // Cross-output confidence of one subject: a KJ and its own development.
  for (const [id] of kjs) {
    if (!refs.has(id)) continue;
    const kjConf = kjs.get(id)?.confidence;
    for (const [ref, places] of refs) {
      const d = devs.get(ref);
      if (!d || !kjConf || !d.confidence || d.confidence === kjConf) continue;
      const linked = (d.event_ids ?? []).some((e) => (kjs.get(id)?.supporting_event_ids ?? []).includes(e));
      if (linked) add("G3", `${id}/${ref}`, "confidence-cross",
        `${id} (confidence ${kjConf}) and ${ref} (confidence ${d.confidence}) describe the same events and both appear (${places.join(", ")})`, false);
    }
  }
  // Lifecycle wording: no "contract" language for a record below contract.
  const lifecycleOf = (r: string) => devs.get(r)?.lifecycle_stage
    ?? (kjs.get(r) ? [...devs.values()].find((d) => (d.event_ids ?? []).some((e) => (kjs.get(r)?.supporting_event_ids ?? []).includes(e)))?.lifecycle_stage : undefined);
  const wording = (text: string, refList: string[], where: string) => {
    if (!CONTRACT_WORD_RX.test(text)) return;
    for (const r of refList) {
      const st = lifecycleOf(r);
      if (st && !EXECUTED.includes(st)) {
        add("G3", r, `lifecycle@${where}`, `${where} says "${(CONTRACT_WORD_RX.exec(text) ?? [""])[0]}" but ${r} is at lifecycle stage "${st}"`, false);
      }
    }
  };
  (brief.page1?.bottom_line?.sentences ?? []).forEach((s, i) => wording(s.text, s.items ?? [], `bottom line #${i + 1}`));
  for (const k of brief.page1?.primary ?? []) wording(`${k.statement} ${k.headline ?? ""} ${k.what_changed}`, k.refs ?? [], `p1 ${k.id}`);
  for (const s of brief.page1?.secondary_watch ?? []) wording(s.line, s.refs ?? [], `p1 secondary ${s.id}`);
  for (const r of brief.page2?.rows ?? []) wording(`${r.what_changed} ${r.effect}`, [r.ref], `p2 ${r.ref}`);
  for (const [ref] of refs) {
    const d = devs.get(ref);
    if (d) wording(`${d.title ?? ""} ${d.display_label ?? ""}`, [ref], `${ref} title`);
  }
  // Lineage: the count shown must equal the count stated in its own basis.
  for (const [ref] of refs) {
    const d = devs.get(ref);
    const m = d ? CHAINS_RX.exec(d.lineage_basis ?? "") : null;
    if (d && m && d.independent_lineages != null && Number(m[1]) !== d.independent_lineages) {
      add("G3", ref, "lineage", `${ref} is labelled ${d.independent_lineages} lineage(s) but its basis states ${m[1]} independent source chain(s)`, false);
    }
  }

  // ---- G4 — traceability of the critical statements ----
  for (const k of brief.page1?.primary ?? []) {
    if (!(k.sources ?? []).length) add("G4", k.id, "no-source", `${k.id} (primary) has no source`, false);
    if (!(k.refs ?? []).some((r) => eventsOf(r).length)) add("G4", k.id, "no-event", `${k.id} (primary) traces to no event`, false);
  }
  for (const s of brief.page1?.secondary_watch ?? []) {
    if (!(s.sources ?? []).length) add("G4", s.id, "no-source", `${s.id} (secondary watch) has no source`, false);
  }
  (brief.page1?.bottom_line?.sentences ?? []).forEach((s, i) => {
    if (!(s.items ?? []).length && /\d/.test(s.text) && !/^(of|none of) \d+ material/i.test(s.text)) {
      add("G4", `bottom line #${i + 1}`, "uncited", `bottom-line sentence ${i + 1} states figures without a cited item`, false);
    }
  });

  // ---- G5 — generation / rendering errors ----
  for (const e of payload.generation_errors ?? []) add("G5", "report", `gen:${e.slice(0, 40)}`, `generator error: ${e}`, true);
  if (!(brief.page1?.primary ?? []).length && !brief.page1?.primary_empty) add("G5", "page1", "empty", "page 1 has neither a primary judgement nor an explicit 'none' statement", true);
  if (!(brief.page1?.bottom_line?.sentences ?? []).length) add("G5", "bottom line", "empty", "the bottom line is empty", true);
  const texts: [string, string][] = [];
  for (const k of brief.page1?.primary ?? []) texts.push([k.id, [k.statement, k.what_changed, k.assessment, k.why_hungary, k.next_observable, k.alternative_explanation].join(" ")]);
  (brief.page1?.bottom_line?.sentences ?? []).forEach((s, i) => texts.push([`bottom line #${i + 1}`, s.text]));
  for (const r of brief.page2?.rows ?? []) texts.push([r.ref, `${r.what_changed} ${r.effect}`]);
  for (const [item, t] of texts) if (TRUNCATION_RX.test(t)) add("G5", item, "truncated", `${item}: truncated text (ellipsis) in the published copy`, true);

  // ---- G5R — rendered page fit (separate from the content checks above) ----
  let renderState: GateResult["render"] = "not-checked";
  if (input.render !== undefined) {
    const r = input.render;
    const usable = r && r.version === "r1" && Number.isInteger(r.pages_measured) && r.pages_measured > 0
      && Array.isArray(r.pages) && (input.revision === undefined || r.revision === input.revision);
    if (!usable) {
      renderState = "missing";
      const why = !r ? "no page-fit measurement was sent" : r.revision !== input.revision
        ? `the measurement is of revision ${r.revision}, not ${input.revision}` : "the measurement is incomplete";
      add("G5R", "render", "missing", `${why} — release needs the editor's page-fit check, or a documented manual check of every page of the final PDF (override reason)`, true);
    } else {
      renderState = "measured";
      for (const pg of r.pages) {
        if (Number(pg.overflow_px) > RENDER_TOLERANCE_PX) {
          add("G5R", `page ${pg.page}`, "overflow",
              `page ${pg.page}: the content is ${Math.round(Number(pg.overflow_px))} px taller than the fixed A4 page — it would be cut in the PDF; shorten or hide items`, false);
        }
      }
    }
  }

  // ---- overrides (D6) ----
  const valid = (input.overrides ?? []).filter((o) => {
    const f = findings.find((x) => x.id === o.finding_id);
    return f && f.overridable && (o.reason ?? "").trim().length >= 20 && o.by && o.at;
  });
  const done = new Set(valid.map((o) => o.finding_id));
  const blocking = findings.filter((f) => !done.has(f.id) && !(f.code === "G2" && QA_RULES.some((r) => !r.blocking && r.rx.test(f.text))));
  return {
    version: GATE_VERSION, checked_at: now, generated_at: generatedAt,
    events_checked: ids.size, findings, overridden: valid, blocking,
    render: renderState, render_report: input.render,
  };
}

/** Event ids the gate needs the live state of (for the API to fetch). */
export function referencedEventIds(payload: GatePayload, brief: CommandBriefV2): number[] {
  const devs = devMap(payload);
  const kjs = new Map((payload.key_judgements ?? []).filter((k) => k.id).map((k) => [k.id as string, k]));
  const ids = new Set<number>();
  for (const ref of briefRefs(brief).keys()) {
    (kjs.get(ref)?.supporting_event_ids ?? devs.get(ref)?.event_ids ?? []).forEach((i) => ids.add(i));
  }
  return [...ids].sort((a, b) => a - b);
}
