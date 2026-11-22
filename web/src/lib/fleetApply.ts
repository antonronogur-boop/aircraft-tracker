// RH S1 — ORBAT write policy: may this APPROVED event change the inventory?
//
// Deterministic, no model call. It is the FIRST filter; the database function
// ac_fleet_apply_event() re-checks every invariant it can know (approval,
// dates, lifecycle, duplicates, variants, quantities) inside one transaction,
// so a policy bug can make the system refuse more, never write more.
//
// Every rule below comes from a failure found in the S0b audit (2026-11-22):
//   * expected / announced deliveries booked as delivered     (UKR Gripen C/D, BEL→UKR F-16)
//   * first flights / roll-outs / production milestones as deliveries
//                                                             (CAN F-35 ×88, TUR Hürjet, GBR H-47ER)
//   * planned procurement as delivery                         (USA T-7A FY2027 ×23)
//   * restated old contracts as new orders                    (IND Rafale M, DEU CH-47, ITA F-35 plan)
//   * plans, roadmaps, LOIs as orders                         (UKR Rafale)
//   * planned retirements as completed                        (USA F-22 ×186, GBR Chinook HC6A)
//   * cumulative loss totals subtracted again and again       (USA MQ-9 "at least 45")
//   * variant generations merged                              (Gripen C/D vs E/F)
// A past event date alone never proves a delivery: a delivery needs an
// explicit completion statement in the event's own evidence text.

export const POLICY_VERSION = "s1-2";

export interface ApplyEvent {
  event_id: number;
  event_type: string;
  lifecycle_stage: string | null;
  review_status: string;
  country_id: string | null;
  type_id: string | null;
  quantity: number | null;
  event_date: string | null;
  created_at: string;
  summary: string | null;
  variant_raw: string | null;
  article_id: string | null;
  originating_evidence_id: string | null;
  reviewed_at?: string | null;
}

/** The legacy boundary (RH S1). Before it, approve_apply wrote ac_fleets
 *  WITHOUT a log, and later applies overwrote the note of earlier ones — so
 *  the absence of a log row does not prove an event was never applied.
 *  Mirrors S1-H00…H05 in ac_fleet_apply_event(); the database stays the
 *  authority, this gives the reviewer the same answer before the call. */
export interface LegacyContext {
  /** ac_fleet_settings.legacy_apply_end; null = unreadable → refuse. */
  cutoff: string | null;
  /** '[event] …' fleet rows on the event's country/type or naming its id. */
  legacyRows: { country_id: string; type_id: string; source_note: string | null }[];
}

export function legacyRefusals(ev: ApplyEvent, ctx: LegacyContext): Refusal[] {
  const out: Refusal[] = [];
  const cut = ctx.cutoff ? Date.parse(ctx.cutoff) : NaN;
  if (!Number.isFinite(cut)) {
    return [{ code: "P-H00", text: "the legacy boundary could not be read — refused (fail closed)" }];
  }
  const cutDay = new Date(cut).toISOString().slice(0, 10);
  const ed = day(ev.event_date);
  if (ed && ed < cutDay) out.push({ code: "P-H01", text: `dated ${ed}, before the logged era (${cutDay}) — pre-S1 inventory is reconciled by analyst correction, never by event apply` });
  const created = Date.parse(ev.created_at ?? "");
  const reviewed = Date.parse(ev.reviewed_at ?? "");
  if (!Number.isFinite(created) || created < cut || !Number.isFinite(reviewed) || reviewed < cut) {
    out.push({ code: "P-H02", text: "created or approved before the logged era (or no audited approval) — an unlogged apply may already have used it" });
  }
  const idRx = new RegExp(`#${ev.event_id}(?![0-9])`);
  const legacy = ctx.legacyRows.filter((r) => (r.source_note ?? "").startsWith("[event]"));
  if (legacy.some((r) => idRx.test(r.source_note ?? ""))) {
    out.push({ code: "P-H03", text: "already changed the inventory before S1 (legacy apply recorded in a fleet row)" });
  }
  if (legacy.some((r) => r.country_id === ev.country_id && r.type_id === ev.type_id)) {
    out.push({ code: "P-H05", text: `${ev.country_id} ${ev.type_id} is still a legacy, unverified fleet value — reconcile it by analyst correction (with source) first` });
  }
  return out;
}

export interface Refusal { code: string; text: string }

export interface ApplyDecision {
  eligible: boolean;
  refusals: Refusal[];
  moves: { status: "active" | "on_order"; delta: number }[];
  variant_family: string | null;
  origin_key: string | null;
  policy_version: string;
  reason: string;
}

const FLEET_EVENTS = ["order", "delivery", "retirement", "incident"];
const STAGE_FOR: Record<string, string[]> = {
  delivery: ["delivery", "ioc", "foc"],
  order: ["contract_signed"],
  retirement: ["retirement"],
  incident: ["loss"],
};

// Expectation, plan or condition — the change has not happened (yet).
export const EXPECT_RX = new RegExp(
  "\\b(expect(?:s|ed|ing)?|anticipat\\w*|plan(?:s|ned|ning)?|will|would|could|may|intend(?:s|ed)?|aims?|" +
  "set to|scheduled|slated|due to|awaiting|to be (?:delivered|retired|withdrawn|replaced|handed over)|" +
  "by (?:the )?end of|is to|are to|proposed|pending|subject to|conditional|roadmap)\\b", "i");
// An explicit, completed delivery.
export const DELIVERED_RX = new RegExp(
  "\\b(received|took delivery|has taken delivery|delivered (?:to|at|on)|were delivered|was delivered|have been delivered|" +
  "accepted|formally accepted|arrived|handed over|inducted|ferried|landed at)\\b", "i");
// Production / test milestones that are NOT a delivery.
export const MILESTONE_RX = new RegExp(
  "\\b(maiden flight|first flight|test flight|roll(?:ed)?[- ]?out|rolled out|unveil\\w*|completed (?:its|their) first|" +
  "production milestone|entered (?:low-rate )?(?:initial )?production|lrip|assembly|critical design review)\\b", "i");
// Not a firm order: intent instruments are never orders; weaker plan words
// only count when the evidence has no firm-award statement at all.
export const PLAN_ORDER_STRONG_RX = new RegExp(
  "\\b(letter of intent|\\bloi\\b|memorandum|\\bmou\\b|roadmap|framework agreement|" +
  "plan(?:s|ned)? to (?:buy|order|procure|acquire|purchase)|intends? to|intent)\\b", "i");
export const PLAN_ORDER_WEAK_RX = new RegExp(
  "\\b(plan(?:s|ned)?|intended|approved plans|request(?:ed|s)? (?:funding|approval)|budget request|proposal|" +
  "seeks?|seeking|considering|up to|options? for|negotiat\\w*|selected|selection|would|could|potential)\\b", "i");
export const FIRM_ORDER_RX = new RegExp(
  "\\b(awarded|signed (?:a |the )?(?:\\$?[\\d.,]+ ?\\w* )?(?:contract|deal|order)|contract (?:was |has been )?signed|" +
  "placed (?:an |a firm )?order|definiti[sz]ed|firm order)\\b", "i");
// A cumulative status ("eight based in Poland by August") — not one delivery batch.
export const CUMULATIVE_STATE_RX = new RegExp(
  "\\b(by (?:early |mid-|late )?(?:january|february|march|april|may|june|july|august|september|october|november|december)\\b(?! 20\\d\\d,? [a-z]* ?(?:is|are) expected)|" +
  "to date|so far|in total|cumulative(?:ly)?|has now received|have now received)", "i");
export const EXACT_DAY_RX = /\bon \d{1,2} (?:january|february|march|april|may|june|july|august|september|october|november|december) 20\d\d\b|\bon (?:january|february|march|april|may|june|july|august|september|october|november|december) \d{1,2},? 20\d\d\b/i;
/** A delivery reported this many days after it happened is most likely
 *  already in the baseline — it is corrected by an analyst, not applied. */
export const LATE_REPORT_DAYS = 90;
// A completed retirement / withdrawal.
export const RETIRED_RX = new RegExp(
  "\\b(retired|withdrawn from service|decommissioned|final flight|last flight|left service|stood down|struck off)\\b", "i");
// Cumulative / approximate loss totals — not a single, new loss event.
export const CUMULATIVE_RX = new RegExp(
  "\\b(at least|since|so far|to date|total of|in total|roughly|approximately|about|around|some|a quarter|cumulative|more than)\\b", "i");

// Variant families that must never share one family-level fleet row.
// Only generations with materially different capability are listed; for any
// other type the family is the type itself (null).
const VARIANT_FAMILIES: Record<string, { family: string; rx: RegExp }[]> = {
  gripen: [
    { family: "gripen-cd", rx: /\b(C\/D|JAS[- ]?39\s?[CD]\b|Gripen\s?[CD]\b)/i },
    { family: "gripen-ef", rx: /\b(E\/F|JAS[- ]?39\s?[EF]\b|Gripen\s?[EF]\b|F-39[EF]?)/i },
  ],
  "f-16": [
    { family: "f-16-ab", rx: /\bF-16\s?(A|B|AM|BM|A\/B|AM\/BM)\b/i },
    { family: "f-16-cd", rx: /\bF-16\s?(C|D|C\/D)\b/i },
    { family: "f-16-v", rx: /\b(F-16\s?V|Block\s?70|Block\s?72|Viper)\b/i },
  ],
  "f-15": [
    { family: "f-15-legacy", rx: /\bF-15\s?(C|D|C\/D|E)\b/i },
    { family: "f-15-ex", rx: /\bF-15\s?(EX|IA|QA|SA)\b|Eagle II/i },
  ],
  "fa-50": [
    { family: "fa-50-gf", rx: /\bFA-50\s?GF\b|gap filler/i },
    { family: "fa-50-pl", rx: /\bFA-50\s?PL\b/i },
  ],
  "ch-47": [
    { family: "ch-47-er", rx: /\b(H-47\s?ER|CH-47\s?ER|Extended Range)\b/i },
    { family: "ch-47-std", rx: /\b(CH-47\s?F|HC6A?|HC5|HC4)\b/i },
  ],
  "mirage-2000": [
    { family: "mirage-2000-5", rx: /\bMirage\s?2000-?5/i },
    { family: "mirage-2000-d", rx: /\bMirage\s?2000\s?D\b/i },
  ],
  "ah-64": [
    { family: "ah-64-d", rx: /\bAH-64\s?D\b/i },
    { family: "ah-64-e", rx: /\bAH-64\s?E\b/i },
  ],
};

/** The variant family an event speaks about, or null (family-level).
 *  Throws-free: two different families in one event return "ambiguous". */
export function variantFamily(typeId: string | null, ...texts: (string | null | undefined)[]): string | null {
  const fams = VARIANT_FAMILIES[typeId ?? ""];
  if (!fams) return null;
  const text = texts.filter(Boolean).join(" ");
  const hit = fams.filter((f) => f.rx.test(text)).map((f) => f.family);
  if (hit.length > 1) return "ambiguous";
  return hit[0] ?? null;
}

const day = (s: string | null | undefined) => (s ?? "").slice(0, 10);
const daysBetween = (a: string, b: string) =>
  Math.round((Date.parse(b + "T00:00:00Z") - Date.parse(a + "T00:00:00Z")) / 86400000);

/** The decision for one event. `today` is an ISO date (UTC). */
export function decideApply(ev: ApplyEvent, today: string, legacy?: LegacyContext): ApplyDecision {
  const refusals: Refusal[] = [];
  const no = (code: string, text: string) => refusals.push({ code, text });
  const text = `${ev.summary ?? ""}`;
  const stage = ev.lifecycle_stage ?? "";
  const q = ev.quantity ?? 0;

  if (ev.review_status !== "approved") no("P-E02", `the event is ${ev.review_status} — only an approved event can be applied`);
  if (!ev.country_id || !ev.type_id) no("P-E08", "country or aircraft type is unresolved");
  if (!(q > 0)) no("P-E03", "no positive quantity");
  if (!FLEET_EVENTS.includes(ev.event_type)) no("P-E04", `event type "${ev.event_type}" has no fleet effect`);
  const ed = day(ev.event_date);
  if (!ed) no("P-E05", "no event date — an undated claim cannot change the inventory");
  else if (ed > today) no("P-E06", `dated ${ed}, in the future — an expected change cannot change the inventory`);
  const okStages = STAGE_FOR[ev.event_type];
  if (okStages && !okStages.includes(stage)) {
    no("P-E07", `a ${ev.event_type} with lifecycle stage "${stage || "none"}" is not an executed fleet change`);
  }

  if (ev.event_type === "delivery") {
    if (MILESTONE_RX.test(text)) no("P-T03", "the evidence describes a production / test milestone (first flight, roll-out, production), not a delivery");
    if (CUMULATIVE_STATE_RX.test(text) && !EXACT_DAY_RX.test(text)) {
      no("P-T09", "a cumulative fleet status (\"… by August\", \"to date\"), not one delivery batch");
    }
    if (ed && daysBetween(ed, day(ev.created_at)) > LATE_REPORT_DAYS) {
      no("P-T08", `a delivery dated ${ed} reported ${daysBetween(ed, day(ev.created_at))} days later — most likely already in the baseline; fixed by an analyst correction`);
    }
    if (!DELIVERED_RX.test(text)) no("P-T02", "the evidence contains no completed-delivery statement (received / accepted / arrived / handed over) — a past date alone is not proof");
    else if (EXPECT_RX.test(text) && !/\b(received|accepted|arrived|handed over|took delivery)\b[^.]*\b\d+\b/i.test(text)) {
      no("P-T01", "the evidence mixes a delivery with expectation language and does not tie the quantity to a completed delivery");
    }
  }
  if (ev.event_type === "order") {
    if (ed && daysBetween(ed, day(ev.created_at)) > 120) {
      no("P-T04", `restatement of an earlier contract (dated ${ed}) — not a new order; a baseline error is fixed by an analyst correction`);
    }
    if (PLAN_ORDER_STRONG_RX.test(text) || (PLAN_ORDER_WEAK_RX.test(text) && !FIRM_ORDER_RX.test(text))) {
      no("P-T05", "plan / intent / LOI / framework language without a firm award — not a firm order");
    }
  }
  if (ev.event_type === "retirement") {
    if (!RETIRED_RX.test(text) || EXPECT_RX.test(text)) no("P-T06", "a planned or announced retirement, not a completed one");
  }
  if (ev.event_type === "incident") {
    if (CUMULATIVE_RX.test(text) || q > 4) no("P-T07", "an aggregate / cumulative loss figure — losses are corrected by an analyst, not applied repeatedly");
  }

  if (legacy) refusals.push(...legacyRefusals(ev, legacy));

  const fam = variantFamily(ev.type_id, ev.variant_raw, text);
  if (fam === "ambiguous") no("P-V02", "the evidence names more than one variant family — the change cannot be placed on one row");

  const moves: ApplyDecision["moves"] =
    ev.event_type === "order" ? [{ status: "on_order", delta: q }]
      : ev.event_type === "delivery" ? [{ status: "active", delta: q }, { status: "on_order", delta: -q }]
        : ev.event_type === "retirement" || ev.event_type === "incident" ? [{ status: "active", delta: -q }] : [];
  const origin = (ev.originating_evidence_id ?? "").trim().toLowerCase() || null;
  return {
    eligible: refusals.length === 0,
    refusals,
    moves,
    variant_family: fam === "ambiguous" ? null : fam,
    origin_key: origin,
    policy_version: POLICY_VERSION,
    reason: refusals.length ? refusals.map((r) => r.code).join(",")
      : `${ev.event_type} ×${q} on ${ed} (policy ${POLICY_VERSION})`,
  };
}
