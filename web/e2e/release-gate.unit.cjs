/* RH S1 — RELEASE GATE (G1–G6) on the real W47 week and through the draft API.
 *   node e2e/release-gate.unit.cjs
 *
 * A. lib/releaseGate.ts on the 2026-W47 report as it was generated, with the
 *    review state of its events on 2026-11-22 (e2e/fixtures/w47_release_gate.json).
 *    Every error the W47 audit proved must be a blocking finding.
 * B. Override rules (D6): only overridable findings, only with a reason.
 * C. Fail closed: no event state → no release; a change after generation → G6.
 * D. The draft API (real route, file draft store, event-state fixture): W47
 *    cannot be approved; the clean synthetic week can, and its release record
 *    carries the gate result.
 * No database, no network. Exit code 1 on any failure. */
const fs = require("fs");
const os = require("os");
const path = require("path");
const crypto = require("crypto");
const SRC = path.join(__dirname, "..", "src");
const jiti = require("jiti")(__filename, { alias: { "@": SRC }, interopDefault: true });
const G = jiti("../src/lib/releaseGate.ts");
const D = jiti("../src/lib/briefDraft.ts");

const fails = [];
const ok = (label, cond, extra = "") => {
  console.log(`  ${cond ? "ok  " : "FAIL"} ${label}${extra ? "  — " + extra : ""}`);
  if (!cond) fails.push(label);
};
const NOW = "2026-11-22T10:00:00Z";
const W47 = require("./fixtures/w47_release_gate.json");
const row = W47.row;
const states = new Map(W47.event_states.map((e) => [e.event_id, e]));
const brief = D.applyDraft(row.payload.command_brief, null);
const run = (over = {}) => G.evaluateGate({ payload: row.payload, brief, generatedAt: row.generated_at, events: states, now: NOW, ...over });
const has = (res, code, item, rx) => res.findings.some((f) => f.code === code && (!item || f.item === item) && (!rx || rx.test(f.text)));

console.log("A. W47 — every proven error is a blocking finding");
const r = run();
console.log(`     ${r.findings.length} findings, ${r.blocking.length} blocking, ${r.events_checked} events checked`);
ok("G1: event #1178 was REJECTED, KJ-02 still relies on it", has(r, "G1", "event #1178", /rejected/));
ok("G6: events #1162 #1183 #1184 #1178 decided after generation → regenerate",
   ["event #1162", "event #1183", "event #1184", "event #1178"].every((i) => has(r, "G6", i)));
ok("G2: withheld KJ-04 reappears in the bottom line", has(r, "G2", "KJ-04", /withheld judgement reappears/));
ok("G2: MERKÜT designation unresolved and published", has(r, "G2", "PAK MERKÜT / ALPİN UAS"));
ok("G3: ARRW — KJ-03 low vs D-03 moderate", has(r, "G3", "KJ-03", /low ≠ moderate/) && has(r, "G3", "KJ-03/D-03"));
ok("G3: Poland A330 MRTT — 'contract' wording at lifecycle 'selection' (title)", has(r, "G3", "D-06", /title says "contracts".*selection/));
ok("G3: Poland A330 MRTT — 'contract' wording in the bottom line", has(r, "G3", "D-06", /bottom line #4/));
ok("G3: Gripen lineage 2 vs 4 independent chains", has(r, "G3", "D-02", /2 lineage\(s\).*4 independent/));
ok("no G3 / G1 / G6 / G4 finding is overridable",
   r.findings.filter((f) => ["G1", "G3", "G4", "G6"].includes(f.code)).every((f) => !f.overridable));
ok("W47 is blocked", r.blocking.length > 0);

console.log("\nA2. W47 as it stood at generation time (pending events)");
const atGen = new Map(W47.event_states.map((e) => [e.event_id,
  e.reviewed_at && Date.parse(e.reviewed_at) > Date.parse(row.generated_at) ? { ...e, review_status: "pending", reviewed_at: null } : e]));
const rg = run({ events: atGen });
ok("pending events behind KJ-02 / ARRW are G1 at release time",
   ["event #1162", "event #1178", "event #1183", "event #1184"].every((i) => has(rg, "G1", i, /pending/)));

console.log("\nB. Overrides (D6)");
const g1 = r.findings.find((f) => f.code === "G1");
const g3 = r.findings.find((f) => f.code === "G3");
const adv = r.findings.find((f) => f.overridable);
const by = { by: "Test Reviewer", at: NOW };
let o = run({ overrides: [{ finding_id: g1.id, reason: "I have checked this and accept it fully.", ...by }] });
ok("a G1 finding cannot be overridden", o.blocking.some((f) => f.id === g1.id) && !o.overridden.length);
o = run({ overrides: [{ finding_id: g3.id, reason: "Accepting the contradiction for this week only.", ...by }] });
ok("a G3 data contradiction cannot be overridden", o.blocking.some((f) => f.id === g3.id));
o = run({ overrides: [{ finding_id: adv.id, reason: "too short", ...by }] });
ok("an override needs ≥ 20 characters of reason", o.blocking.some((f) => f.id === adv.id));
o = run({ overrides: [{ finding_id: adv.id, reason: "Horizon unknown is stated explicitly in the item text.", ...by }] });
ok("an overridable finding with a documented reason is cleared — and recorded",
   !o.blocking.some((f) => f.id === adv.id) && o.overridden.length === 1 && o.overridden[0].by === "Test Reviewer");

console.log("\nC. Fail closed and post-generation changes");
const nul = run({ events: null });
ok("event state unavailable → G1, blocking", has(nul, "G1", "events", /fails closed/) && nul.blocking.length > 0);
const fx = require("./fixture_rows.json").find((x) => x.week_label === "2026-W46");
const fbrief = D.applyDraft(fx.payload.command_brief, null);
const ids = G.referencedEventIds(fx.payload, fbrief);
const clean = new Map(ids.map((i) => [i, { event_id: i, review_status: "approved", reviewed_at: "2026-11-10T00:00:00Z", article_id: "a" + i }]));
const c0 = G.evaluateGate({ payload: fx.payload, brief: fbrief, generatedAt: fx.generated_at, events: clean, now: NOW });
ok("clean synthetic week: 0 findings → passes", c0.findings.length === 0 && c0.blocking.length === 0, c0.findings.map((f) => f.id).join(" | "));
const changed = new Map(clean); changed.set(ids[0], { ...clean.get(ids[0]), updated_at: "2026-11-21T09:00:00Z" });
const c1 = G.evaluateGate({ payload: fx.payload, brief: fbrief, generatedAt: fx.generated_at, events: changed, now: NOW });
ok("an event updated after generation → G6, not overridable", has(c1, "G6", `event #${ids[0]}`, /updated/) && c1.blocking.length === 1 && !c1.blocking[0].overridable);
const rej = new Map(clean); rej.set(ids[1], { ...clean.get(ids[1]), review_status: "rejected" });
ok("a rejected supporting event → G1", has(G.evaluateGate({ payload: fx.payload, brief: fbrief, generatedAt: fx.generated_at, events: rej, now: NOW }), "G1", `event #${ids[1]}`, /rejected/));
const noSrc = JSON.parse(JSON.stringify(fbrief)); noSrc.page1.primary[0].sources = [];
ok("a primary judgement without a source → G4", has(G.evaluateGate({ payload: fx.payload, brief: noSrc, generatedAt: fx.generated_at, events: clean, now: NOW }), "G4", noSrc.page1.primary[0].id));
const trunc = JSON.parse(JSON.stringify(fbrief)); trunc.page1.primary[0].assessment = "The capability will grow …";
ok("a truncated published text → G5 (overridable)", (() => { const t = G.evaluateGate({ payload: fx.payload, brief: trunc, generatedAt: fx.generated_at, events: clean, now: NOW }); return has(t, "G5", trunc.page1.primary[0].id) && t.blocking.every((f) => f.overridable); })());
const lie = JSON.parse(JSON.stringify(fbrief)); lie.page1.primary[0].confidence = lie.page1.primary[0].confidence === "high" ? "low" : "high";
ok("a confidence changed in the brief only → G3", has(G.evaluateGate({ payload: fx.payload, brief: lie, generatedAt: fx.generated_at, events: clean, now: NOW }), "G3", lie.page1.primary[0].id));

(async () => {
  console.log("\nD. Draft API — approval and release refused by the gate");
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "s1gate-"));
  const sha = (s) => crypto.createHash("sha256").update(s, "utf8").digest("hex");
  const TOKEN = "c".repeat(64);
  process.env.AT_SESSION_SECRET = "release-gate-unit-secret-0123456789abcdef";
  process.env.AT_REVIEWERS = JSON.stringify({ "Test Reviewer": sha(TOKEN) });
  const rowsFile = path.join(tmp, "rows.json");
  fs.writeFileSync(rowsFile, JSON.stringify([row, fx]));
  const statesFile = path.join(tmp, "states.json");
  fs.writeFileSync(statesFile, JSON.stringify([...W47.event_states, ...[...clean.values()]]));
  process.env.AC_REPORT_FIXTURE = rowsFile;
  process.env.AC_DRAFT_STORE = "file:" + path.join(tmp, "drafts");
  process.env.AC_EVENT_STATUS_FIXTURE = statesFile;
  delete process.env.NEXT_PUBLIC_SUPABASE_URL; delete process.env.SUPABASE_SERVICE_ROLE_KEY;
  const route = jiti("../src/app/api/command-brief/[week]/draft/route.ts");
  const { NextRequest } = require("next/server");
  const call = async (week, ops, rev) => {
    const res = await route.POST(new NextRequest(`https://tracker.example/api/command-brief/${week}/draft`, { method: "POST",
      headers: { authorization: "Bearer " + TOKEN, "content-type": "application/json" },
      body: JSON.stringify({ expected_revision: rev, ops }) }), { params: { week } });
    return { status: res.status, j: await res.json() };
  };
  const get = async (week) => (await route.GET(new Request("https://x"), { params: { week } })).json();

  let st = await get("2026-W47");
  ok("GET returns the gate with the W47 findings", st.gate && st.gate.blocking.length === r.blocking.length, `${st.gate?.blocking.length} vs ${r.blocking.length}`);
  let x = await call("2026-W47", [{ type: "status", to: "READY_FOR_APPROVAL" }], st.draft.revision);
  ok("W47 can still be submitted for approval", x.status === 200);
  x = await call("2026-W47", [{ type: "status", to: "APPROVED" }], x.j.draft.revision);
  ok("W47 approval → 409, refused by the release gate", x.status === 409 && /release gate/.test(x.j.error) && x.j.gate.blocking.length > 0, x.j.error);
  st = await get("2026-W47");
  ok("…and the draft is NOT approved", st.draft.status === "READY_FOR_APPROVAL" && !st.draft.approval);
  x = await call("2026-W47", [{ type: "gate_override", finding_id: g1.id, reason: "Overriding a rejected event should not be possible." }], st.draft.revision);
  ok("overriding G1 through the API → refused", x.status !== 200 && /cannot be overridden/.test(x.j.error), x.j.error);
  x = await call("2026-W47", [{ type: "gate_override", finding_id: adv.id, reason: "Horizon unknown is stated explicitly in the item text." }], st.draft.revision);
  ok("an overridable finding can be overridden with a reason (logged in the audit)", x.status === 200
     && x.j.draft.gate_overrides.length === 1 && x.j.draft.audit.some((a) => a.action === "gate_override" && a.actor === "Test Reviewer"));
  ok("…but W47 stays blocked (data contradictions, rejected event)", x.j.gate.blocking.length > 0);

  st = await get("2026-W46");
  ok("clean synthetic week: gate passes", st.gate && st.gate.blocking.length === 0);
  x = await call("2026-W46", [{ type: "status", to: "READY_FOR_APPROVAL" }], st.draft.revision);
  x = await call("2026-W46", [{ type: "status", to: "APPROVED" }], x.j.draft.revision);
  ok("clean week approved", x.status === 200 && x.j.draft.status === "APPROVED", x.j.error);
  x = await call("2026-W46", [{ type: "release" }], x.j.draft.revision);
  ok("clean week released, the release record carries the gate result",
     x.status === 200 && x.j.draft.status === "RELEASED" && x.j.draft.releases.at(-1).gate && x.j.draft.releases.at(-1).gate.blocking.length === 0);
  fs.writeFileSync(statesFile, JSON.stringify([...W47.event_states, ...[...clean.values()].map((e, i) => i === 0 ? { ...e, review_status: "rejected" } : e)]));
  x = await call("2026-W46", [{ type: "status", to: "EDITING" }], x.j.draft.revision);
  x = await call("2026-W46", [{ type: "status", to: "READY_FOR_APPROVAL" }], x.j.draft.revision);
  x = await call("2026-W46", [{ type: "status", to: "APPROVED" }], x.j.draft.revision);
  ok("a supporting event rejected later → re-approval refused (G1)", x.status === 409 && x.j.gate.blocking.some((f) => f.code === "G1"));
  fs.rmSync(tmp, { recursive: true, force: true });

  console.log(`\n${fails.length ? "FAIL" : "PASS"} — release gate (${fails.length} failure(s))`);
  process.exit(fails.length ? 1 : 0);
})();
