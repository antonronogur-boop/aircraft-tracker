/* RH S1 — ORBAT write policy + the separate Approve / Apply API.
 *   node e2e/fleet-apply.unit.cjs
 *
 * A. The deterministic policy (lib/fleetApply.ts) on REAL event texts from the
 *    S0b audit (e2e/fixtures/s1_apply_events.json, export of 2026-11-22):
 *    every event that corrupted the inventory must be refused with the right
 *    reason; correct, executed changes must stay applicable.
 * B. The review API (app/api/admin/review/route.ts) with global fetch replaced
 *    by a recorder — no database, no network:
 *    approve never touches fleets; approve_apply is gone; apply is off unless
 *    AT_FLEET_APPLY_ENABLED=1; an ineligible event never reaches the database;
 *    an eligible one goes ONLY through the logged database function.
 * Exit code 1 on any failure. */
const path = require("path");
const crypto = require("crypto");
const SRC = path.join(__dirname, "..", "src");
const jiti = require("jiti")(__filename, { alias: { "@": SRC }, interopDefault: true });
const F = jiti("../src/lib/fleetApply.ts");
const { NextRequest } = require("next/server");

const fails = [];
const ok = (label, cond, extra = "") => {
  console.log(`  ${cond ? "ok  " : "FAIL"} ${label}${extra ? "  — " + extra : ""}`);
  if (!cond) fails.push(label);
};
const TODAY = "2026-11-22";
const fx = require("./fixtures/s1_apply_events.json").events;
const byId = Object.fromEntries(fx.map((e) => [e.event_id, e]));
const decide = (id) => F.decideApply(byId[id], TODAY);
const codes = (d) => d.refusals.map((r) => r.code);

// [event id, expected: "ELIGIBLE" or a refusal code that must be present, why]
const CASES = [
  [1086, "P-E06", "UKR Gripen C/D: delivery EXPECTED Jan–Feb 2027 (booked as active 32)"],
  [1060, "P-E06", "UKR Gripen C/D: same expected delivery, other article"],
  [1079, "P-E06", "UKR Gripen C/D: same expected delivery, third article"],
  [1144, "P-E07", "USA T-7A: FY2027 PLANNED procurement of 23 booked as delivered"],
  [637, "P-E07", "CAN F-35: first flight booked as delivery of the whole 88 programme"],
  [652, "P-T03", "CAN F-35: maiden flight is not a delivery"],
  [683, "P-T03", "CAN F-35: maiden flight with lifecycle 'delivery' still refused"],
  [638, "P-T04", "CAN F-35: 2023 agreement restated as a new order"],
  [909, "P-T04", "CAN F-35: the same 2023 agreement again"],
  [1094, "P-T04", "ITA F-35: 115-aircraft plan restated as an order"],
  [963, "P-T04", "IND Rafale M: April 2025 IGA restated as an order"],
  [880, "P-T06", "USA F-22: PLANNED retirement (2035 force structure)"],
  [883, "P-T06", "USA F-22: same plan, other article"],
  [325, "P-T07", "USA MQ-9: cumulative loss total"],
  [205, "P-T07", "USA MQ-9: 'roughly 30' lost — aggregate"],
  [533, "P-E07", "USA MQ-9: loss total filed as a retirement"],
  [1188, "P-T03", "GBR H-47ER: first flight booked as delivery of 14"],
  [123, "P-T06", "GBR Chinook HC6A: retirement planned for 2030"],
  [185, "P-T06", "GBR Chinook HC6A: same plan again"],
  [399, "P-T03", "TUR Hürjet: first flight of a production-representative jet"],
  [481, "P-E07", "POL AH-64E: 'awaiting delivery' of 96"],
  [274, "P-T04", "POL AH-64E: 2024 contract restated"],
  [898, "P-T09", "POL F-35: cumulative status 'eight based in Poland by August'"],
  [445, "P-T08", "POL F-35: May delivery reported in September — already in baseline"],
  [480, "P-T08", "POL F-35: 'first of 32 arrived in May' reported in September"],
  [829, "P-T08", "POL FA-50GF: 2023 delivery restated"],
  [830, "P-T04", "POL FA-50PL: 2022 contract restated"],
  [945, "P-E05", "POL FA-50: FOC statement, no delivery date"],
  [720, "P-E05", "BEL→UKR F-16: 'will transfer by end of year'"],
  [1154, "P-T08", "FRA→UKR Mirage 2000: 2025 delivery restated in November 2026"],
  [1177, "P-E05", "FRA→UKR Mirage 2000-5F: 'will deliver by end of 2026'"],
  [796, "P-T05", "UKR Rafale: roadmap / plan to buy"],
  [1183, "P-T05", "UKR Gripen E/F: 17 Nov trilateral LOI — intent, not an order"],
  [1061, "P-T04", "UKR Gripen E: 30 June agreement restated in November"],
  [786, "P-E05", "ROU H225M: undated duplicate report of the July contract"],
  [138, "P-T08", "AUS AH-64E: Oct 2025 first delivery restated"],
  [705, "P-T04", "AUS AH-64E: 2022 order restated"],
  [617, "P-T03", "DEU F-35: roll-out is not a delivery"],
  [468, "P-T03", "DEU F-35: maiden flight is not a delivery"],
  [779, "P-E05", "HUN L-39NG: order of 12 restated without a date"],
  [1150, "P-E08", "ROU IAR-99 SM: aircraft type unresolved"],
  [1151, "P-E08", "MLI Il-76: country unresolved"],
  // Correct, executed changes must remain applicable (requirement 10).
  [1083, "ELIGIBLE", "AUS AH-64E: 7th and 8th received on 2 Nov 2026"],
  [935, "ELIGIBLE", "CAN F-35A: two formally accepted on 16 Oct 2026"],
  [444, "ELIGIBLE", "POL F-35A: five received at Łask on 28 Aug 2026"],
  [1202, "ELIGIBLE", "AUS MH-60R: first two of 13 received"],
  [843, "ELIGIBLE", "ROU H225M: contract signed 17 July 2026 (EU SAFE financing)"],
];

console.log("A. Policy on real S0b event texts");
for (const [id, want, why] of CASES) {
  if (!byId[id]) { ok(`#${id} present in the fixture`, false); continue; }
  const d = decide(id);
  if (want === "ELIGIBLE") ok(`#${id} eligible — ${why}`, d.eligible, codes(d).join(",") || "");
  else ok(`#${id} refused ${want} — ${why}`, !d.eligible && codes(d).includes(want), codes(d).join(",") || "ELIGIBLE");
}
const refusedAll = CASES.filter(([, w]) => w !== "ELIGIBLE").every(([id]) => !decide(id).eligible);
ok("not one inventory-corrupting event of the S0b audit is applicable", refusedAll);

console.log("\nA2. Variants");
ok("Gripen C/D recognised", F.variantFamily("gripen", "JAS 39 Gripen C/D") === "gripen-cd");
ok("Gripen E/F recognised", F.variantFamily("gripen", "JAS 39 Gripen E/F") === "gripen-ef");
ok("'Gripen E' and 'JAS 39E' are the same family", F.variantFamily("gripen", "Gripen E") === "gripen-ef" && F.variantFamily("gripen", "JAS 39E") === "gripen-ef");
ok("an event naming both C/D and E/F is ambiguous (refused P-V02)",
   F.variantFamily("gripen", "16 Gripen C/D now, Gripen E/F from 2029") === "ambiguous");
ok("UKR #1086 carries family gripen-cd, #1080 gripen-ef — never the same row",
   decide(1086).variant_family === "gripen-cd" && decide(1080).variant_family === "gripen-ef");
ok("a type without variant families stays family-level", F.variantFamily("c-390", "KC-390") === null);

console.log("\nA3. Synthetic edge cases");
const base = { event_id: 1, event_type: "delivery", lifecycle_stage: "delivery", review_status: "approved",
  country_id: "aus", type_id: "ah-64", quantity: 2, event_date: "2026-11-02", created_at: "2026-11-05T10:00:00Z",
  summary: "The Army received two AH-64E on 2 November 2026.", variant_raw: "AH-64E", article_id: "a", originating_evidence_id: null };
const D = (p) => F.decideApply({ ...base, ...p }, TODAY);
ok("clean, dated, completed delivery is eligible", D({}).eligible);
ok("pending event refused", codes(D({ review_status: "pending" })).includes("P-E02"));
ok("a past date without a completion statement is refused (requirement 2)",
   codes(D({ summary: "Two AH-64E are part of the programme." })).includes("P-T02"));
ok("completed retirement is eligible", F.decideApply({ ...base, event_type: "retirement", lifecycle_stage: "retirement",
   summary: "The last two aircraft were officially retired on 2 November 2026." }, TODAY).eligible);
ok("a single dated loss is eligible", F.decideApply({ ...base, event_type: "incident", lifecycle_stage: "loss", quantity: 1,
   summary: "One AH-64E crashed during training on 2 November 2026; the crew survived." }, TODAY).eligible);
ok("fresh, firm order is eligible", F.decideApply({ ...base, event_type: "order", lifecycle_stage: "contract_signed", quantity: 6,
   summary: "The ministry signed a contract for six more AH-64E on 2 November 2026." }, TODAY).eligible);
ok("moves: a delivery is +active / −on_order", JSON.stringify(D({}).moves) === JSON.stringify([{ status: "active", delta: 2 }, { status: "on_order", delta: -2 }]));

// --------------------------------------------------- H. legacy era ----
console.log("\nH. legacy boundary — every real pre-S1 event is refused, whatever its content");
{
  const ctx = { cutoff: "2026-11-25T00:00:00Z", legacyRows: [] };
  const all = Object.values(byId);
  const refusedAll = all.every((e) => F.decideApply({ ...e, reviewed_at: e.reviewed_at ?? null }, TODAY, ctx)
    .refusals.some((r) => r.code === "P-H02"));
  ok(`all ${all.length} S0b events (created and approved before the boundary) → P-H02`, refusedAll);
  const fresh = { ...base, created_at: "2026-11-26T08:00:00Z", reviewed_at: "2026-11-26T09:00:00Z", event_date: "2026-11-25" };
  ok("an event created and approved after the boundary is unaffected by H",
     F.legacyRefusals(fresh, ctx).length === 0, JSON.stringify(F.legacyRefusals(fresh, ctx)));
  ok("…re-approved later but created before → P-H02",
     F.legacyRefusals({ ...fresh, created_at: "2026-11-02T08:00:00Z" }, ctx).some((r) => r.code === "P-H02"));
  ok("…dated before the boundary → P-H01",
     F.legacyRefusals({ ...fresh, event_date: "2026-11-20" }, ctx).some((r) => r.code === "P-H01"));
  ok("…no audited approval time → P-H02",
     F.legacyRefusals({ ...fresh, reviewed_at: null }, ctx).some((r) => r.code === "P-H02"));
  ok("no decideApply context = content policy only (unit use); the API always passes one", F.decideApply(fresh, TODAY).refusals.every((r) => !r.code.startsWith("P-H")));
}

// ---------------------------------------------------------------- API ----
(async () => {
  console.log("\nB. Review API — Approve and Apply are separate");
  const sha = (s) => crypto.createHash("sha256").update(s, "utf8").digest("hex");
  const TOKEN = "a".repeat(64);
  process.env.AT_SESSION_SECRET = "fleet-apply-unit-secret-0123456789abcdef";
  process.env.AT_REVIEWERS = JSON.stringify({ "Test Reviewer": sha(TOKEN) });
  process.env.NEXT_PUBLIC_SUPABASE_URL = "https://db.example";
  process.env.SUPABASE_SERVICE_ROLE_KEY = "service-test-key";
  const route = jiti("../src/app/api/admin/review/route.ts");
  let sent = [];
  let eventRow = byId[1086];
  let rpcAnswer = { status: 200, body: { ok: true } };
  // the test's logged era began 2026-10-01; the S0b events get an audited
  // approval inside it (the real ones predate the boundary — section H)
  let cutoffRows = [{ value: "2026-10-01T00:00:00Z" }];
  let legacyFleet = [];
  const inEra = (r) => ({ ...r, created_at: r.created_at < "2026-10-01" ? "2026-11-20T09:00:00Z" : r.created_at,
                          reviewed_at: "2026-11-21T10:00:00Z" });
  global.fetch = async (url, init = {}) => {
    const u = String(url);
    sent.push({ url: u, method: init.method ?? "GET", body: init.body ? JSON.parse(init.body) : null });
    if (u.includes("/rest/v1/ac_events?event_id=eq.") && (init.method ?? "GET") === "GET") {
      return new Response(JSON.stringify([inEra(eventRow)]), { status: 200 });
    }
    if (u.includes("/rest/v1/ac_fleet_settings?")) {
      return cutoffRows ? new Response(JSON.stringify(cutoffRows), { status: 200 }) : new Response("{}", { status: 500 });
    }
    if (u.includes("/rest/v1/ac_fleets?") && (init.method ?? "GET") === "GET") {
      const d = decodeURIComponent(u);
      const id = (/like\.\*#(\d+)\*/.exec(d) || [])[1];
      const c = (/country_id=eq\.([^&]+)/.exec(d) || [])[1], t = (/type_id=eq\.([^&]+)/.exec(d) || [])[1];
      const rows = legacyFleet.filter((r) => id ? r.source_note.includes("#" + id) : r.country_id === c && r.type_id === t);
      return new Response(JSON.stringify(rows), { status: 200 });
    }
    if (u.includes("/rest/v1/rpc/")) return new Response(JSON.stringify(rpcAnswer.body), { status: rpcAnswer.status });
    return new Response(null, { status: 204 });
  };
  const post = (b) => new NextRequest("https://tracker.example/api/admin/review", { method: "POST",
    headers: { authorization: "Bearer " + TOKEN, "content-type": "application/json" }, body: JSON.stringify(b) });
  // a WRITE to the fleet table or any call of a fleet function (reading the
  // legacy rows for the H checks is allowed)
  const fleetTouched = () => sent.some((x) => (/ac_fleets/.test(x.url) && x.method !== "GET") || /rpc\/ac_fleet/.test(x.url));

  sent = [];
  let res = await route.POST(post({ event_id: 1086, action: "approve" }));
  ok("approve: 200, the event is updated", res.status === 200 && sent.some((x) => x.method === "PATCH" && /ac_events\?event_id=eq\.1086$/.test(x.url)));
  ok("approve: NOTHING touches ac_fleets or a fleet function (requirement 1)", !fleetTouched(), sent.map((x) => x.method + " " + x.url).join(" | "));

  sent = [];
  // P1.1: documented-use records, same reviewer rule, own table
  res = await route.POST(post({ employment_id: 7, action: "approve" }));
  ok("employment approve: only ac_employment is updated, with the reviewer", res.status === 200 && sent.length === 1
    && /ac_employment\?employment_id=eq\.7$/.test(sent[0].url) && /reviewed_by/.test(String(sent[0].body ? JSON.stringify(sent[0].body) : "reviewed_by")), JSON.stringify(sent));
  for (const b of [{ employment_id: 0, action: "approve" }, { employment_id: "7", action: "approve" }, { employment_id: 7, action: "apply" },
    { employment_id: 7, event_id: 1, action: "approve" }, { employment_id: null, action: "approve" }]) {
    sent.length = 0;
    res = await route.POST(post(b));
    ok(`employment refused: ${JSON.stringify(b)}`, res.status === 400 && sent.length === 0);
  }
  sent.length = 0;
  res = await route.POST(post({ event_id: 1086, action: "approve_apply" }));
  ok("approve_apply: removed → 400, nothing sent", res.status === 400 && sent.length === 0);

  delete process.env.AT_FLEET_APPLY_ENABLED;
  sent = [];
  eventRow = byId[1083];
  res = await route.POST(post({ event_id: 1083, action: "apply" }));
  ok("apply while AT_FLEET_APPLY_ENABLED is off → 409, no fleet write", res.status === 409 && !fleetTouched());

  sent = [];
  res = await route.POST(post({ event_id: 1083, action: "apply_check" }));
  let j = await res.json();
  ok("apply_check is read-only and returns the verdict", res.status === 200 && j.decision.eligible === true && !fleetTouched());

  process.env.AT_FLEET_APPLY_ENABLED = "1";
  sent = [];
  eventRow = byId[1086];
  res = await route.POST(post({ event_id: 1086, action: "apply" }));
  j = await res.json();
  ok("apply of the expected UKR Gripen C/D delivery → 422, the database is never called",
     res.status === 422 && !fleetTouched() && j.decision.refusals.some((r) => r.code === "P-E06"));

  sent = [];
  eventRow = byId[1083];
  res = await route.POST(post({ event_id: 1083, action: "apply" }));
  const rpc = sent.find((x) => x.url.endsWith("/rest/v1/rpc/ac_fleet_apply_event"));
  ok("eligible apply goes ONLY through ac_fleet_apply_event()", res.status === 200 && rpc
     && !sent.some((x) => /\/rest\/v1\/ac_fleets/.test(x.url) && x.method !== "GET"));
  ok("…with the authenticated reviewer as actor and the policy verdict",
     rpc && rpc.body.p_actor === "Test Reviewer" && rpc.body.p_event_id === 1083 && rpc.body.p_decision.variant_family === "ah-64-e");

  sent = [];
  rpcAnswer = { status: 400, body: { message: "S1-D02: the same change (delivery ah-64 × 2, within 45 days) was already applied from event 1083" } };
  res = await route.POST(post({ event_id: 1083, action: "apply" }));
  j = await res.json();
  ok("a database refusal (duplicate) is returned as 409 with its code", res.status === 409 && j.code === "S1-D02");

  console.log("\nH. legacy boundary in the API (mirror of S1-H00…H05; the database re-checks)");
  rpcAnswer = { status: 200, body: { ok: true } };
  legacyFleet = [{ country_id: "aus", type_id: "ah-64", source_note: "[event] auto-applied from event #1083 by Legacy" }];
  sent = [];
  res = await route.POST(post({ event_id: 1083, action: "apply" }));
  j = await res.json();
  ok("an event recorded in a legacy fleet note → 422 P-H03 (+P-H05), the database is never called",
     res.status === 422 && !fleetTouched() && ["P-H03", "P-H05"].every((c) => j.decision.refusals.some((r) => r.code === c)));
  legacyFleet = [{ country_id: "aus", type_id: "ah-64", source_note: "[event] auto-applied from event #10830" }];
  res = await route.POST(post({ event_id: 1083, action: "apply_check" }));
  j = await res.json();
  ok("…#10830 is not #1083 (no H03), but the row pair is still quarantined (H05)",
     !j.decision.refusals.some((r) => r.code === "P-H03") && j.decision.refusals.some((r) => r.code === "P-H05"));
  legacyFleet = [];
  cutoffRows = null;
  res = await route.POST(post({ event_id: 1083, action: "apply_check" }));
  j = await res.json();
  ok("boundary unreadable → P-H00 (fail closed)", j.decision.eligible === false && j.decision.refusals.some((r) => r.code === "P-H00"));
  cutoffRows = [];
  res = await route.POST(post({ event_id: 1083, action: "apply_check" }));
  j = await res.json();
  ok("boundary missing → P-H00", j.decision.refusals.some((r) => r.code === "P-H00"));
  cutoffRows = [{ value: "2026-10-01T00:00:00Z" }];

  sent = [];
  res = await route.POST(post({ action: "revert_apply", apply_group: "not-a-uuid", reason: "x" }));
  ok("revert_apply with a bad group / no reason → 400, nothing sent", res.status === 400 && sent.length === 0);
  rpcAnswer = { status: 200, body: { ok: true } };
  sent = [];
  res = await route.POST(post({ action: "revert_apply", apply_group: "0f1e2d3c-4b5a-4987-8a6b-5c4d3e2f1a00", reason: "undo the test delivery" }));
  ok("revert_apply goes only through ac_fleet_revert()", res.status === 200 && sent.length === 1 && sent[0].url.endsWith("/rpc/ac_fleet_revert"));

  sent = [];
  res = await route.POST(new NextRequest("https://tracker.example/api/admin/review", { method: "POST",
    headers: { "content-type": "application/json" }, body: JSON.stringify({ event_id: 1083, action: "apply" }) }));
  ok("apply without credentials → 401, nothing sent", res.status === 401 && sent.length === 0);

  console.log(`\n${fails.length ? "FAIL" : "PASS"} — fleet apply policy + API (${fails.length} failure(s))`);
  process.exit(fails.length ? 1 : 0);
})();
