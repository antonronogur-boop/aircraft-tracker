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
ok("G6: event #1178 rejected after generation → regenerate", has(r, "G6", "event #1178"));
ok("s1-3: events #1162 #1183 #1184 only APPROVED after generation → no finding (W53 dead end)",
   ["event #1162", "event #1183", "event #1184"].every((i) => !has(r, "G6", i) && !has(r, "G1", i)));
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

console.log("\nE. P0.1 — a withheld judgement cannot come back through a development or a restating line");
{
  const p = JSON.parse(JSON.stringify(fx.payload));
  p.release_manifest = { version: "p0-1" };   // a report from the p0-1 generator
  const t = G.evaluateGate({ payload: p, brief: fbrief, generatedAt: fx.generated_at, events: clean, now: NOW });
  ok("p0-1 report: D-03 (built on withheld KJ-05's evidence) found in the brief → blocking G2, not overridable",
     t.blocking.some((f) => f.code === "G2" && f.item === "D-03" && !f.overridable), t.blocking.map((f) => f.id).join(" | "));
  const b2 = JSON.parse(JSON.stringify(fbrief));
  b2.page4.priority_watch.unshift({ question: "Russia counter-air effectiveness", why: "Russia demonstrated effective counter-air capability against Ukrainian F-16 operations, events 103 and 113.", next_observable: "x" });
  const t2 = G.evaluateGate({ payload: fx.payload, brief: b2, generatedAt: fx.generated_at, events: clean, now: NOW });
  ok("older report: the published D-03 fact row is not re-judged (no G2 on D-03)",
     !t2.blocking.some((f) => f.item === "D-03"));
  ok("a watch line put back by hand that restates withheld KJ-05 → blocking G2",
     t2.blocking.some((f) => f.code === "G2" && /withheld judgement KJ-05/.test(f.text)), t2.blocking.map((f) => f.id).join(" | "));
}

console.log("\nF. W53 — every blocking finding has a way out");
{
  const gen = Date.parse(fx.generated_at), late = new Date(gen + 6 * 3600e3).toISOString();
  const go = (payload, br = fbrief, ev = clean, overrides = []) => G.evaluateGate({ payload, brief: br, generatedAt: fx.generated_at, events: ev, now: NOW, overrides });
  const pend = new Map(clean); pend.set(ids[0], { ...clean.get(ids[0]), review_status: "pending", reviewed_at: null });
  const p1 = go(fx.payload, fbrief, pend);
  ok("pending event → G1 with 'review page' as the next step, and the items that use it",
     p1.blocking.length === 1 && G.fixFor(p1.blocking[0]).action === "review" && /used in /.test(p1.blocking[0].text));
  pend.set(ids[0], { ...clean.get(ids[0]), reviewed_at: late });
  ok("…approved after generation → the release is free", go(fx.payload, fbrief, pend).blocking.length === 0);
  pend.set(ids[0], { ...clean.get(ids[0]), review_status: "rejected", reviewed_at: late });
  const rj = go(fx.payload, fbrief, pend);
  ok("…rejected after generation → still blocked, never overridable, next step: regenerate",
     rj.blocking.length > 0 && rj.blocking.every((f) => !f.overridable && G.fixFor(f).action === "regenerate"));
  const withChecks = (c, mod) => { const p = JSON.parse(JSON.stringify(fx.payload)); p.self_checks = [...(p.self_checks ?? []), ...c]; mod?.(p); return p; };
  const kj = fx.payload.key_judgements.find((k) => G.briefRefs(fbrief).has(k.id));
  const stale = withChecks([{ check: "effect timing contradicts the supporting development (1-3 years vs <12 months)", item: `${kj.id} / label` }]);
  ok("stale timing finding (the record agrees by now) → no finding", !go(stale).findings.some((f) => /effect timing/.test(f.text)));
  const real = withChecks([{ check: "effect timing contradicts the supporting development (1-3 years vs <12 months)", item: `${kj.id} / label` }],
    (p) => { p.key_judgements.find((k) => k.id === kj.id).effect_timing = "never"; });
  ok("a real timing contradiction still blocks, not overridable", go(real).blocking.some((f) => /effect timing/.test(f.text) && !f.overridable));
  const dev = fx.payload.developments.find((d) => d.display_label && JSON.stringify(fbrief).includes(d.display_label));
  const des = (code) => ({ check: `designation not present in this period's source reporting (${code}) — verify the entity — unresolved after rewrite; analyst review required`, item: dev.display_label });
  ok("a designation that stands nowhere any more → no finding", go(withChecks([des("ZZ-999")])).blocking.length === 0);
  const put = withChecks([des("ZZ-999")], (p) => { p.developments[0].so_what = "It replaces the ZZ-999."; });
  const t1 = go(put);
  ok("a designation that is in the report → blocking, cleared by the analyst's reason", t1.blocking.length === 1 && t1.blocking[0].overridable
     && go(put, fbrief, clean, [{ finding_id: t1.blocking[0].id, reason: "Checked: the source article names the ZZ-999.", ...by }]).blocking.length === 0);
  ok("'analyst review required' alone adds no extra finding when the checks are listed",
     !go(withChecks([des("ZZ-999")], (p) => { p.report_meta = { ...p.report_meta, status: "analyst review required" }; })).findings.some((f) => f.item === "report"));
  ok("an alliance error stays not overridable", go(withChecks([{ check: "FACT ERROR: X is a NATO member, described as 'partner'", item: dev.display_label }])).blocking.some((f) => !f.overridable));
  ok("an unknown check stays blocking and not overridable", go(withChecks([{ check: "something new", item: "x" }])).blocking.some((f) => !f.overridable));
  ok("every finding of W47 has a next step in words", r.findings.every((f) => G.fixFor(f).text.length > 20));
  ok("an access key is refused as a reason; words are accepted", /access key/.test(D.reasonProblem("ab12".repeat(16)) ?? "") && D.reasonProblem("aaaaaaaaaaaaaaaaaaaaaaaa") !== null
     && D.reasonProblem("Checked against the source article.") === null);
  ok("item names with a slash are read whole", JSON.stringify(D.splitFieldId("change_table/F-35 Block 4 / ODIN upgrade/delta")) === JSON.stringify(["change_table", "F-35 Block 4 / ODIN upgrade", "delta"]));
}

console.log("\nC2. G5R — rendered page fit is checked separately from the content checks");
{
  const base = { payload: fx.payload, brief: fbrief, generatedAt: fx.generated_at, events: clean, now: NOW, revision: 7 };
  const g5r = (t) => t.findings.filter((f) => f.code === "G5R");
  const pre = G.evaluateGate({ ...base });
  ok("preview (no approval in the request): render not checked, no G5R finding", pre.render === "not-checked" && g5r(pre).length === 0);
  const fits = G.evaluateGate({ ...base, render: { version: "r1", revision: 7, measured_at: NOW, pages_measured: 4, pages: [] } });
  ok("measured, every fixed page fits → no G5R, gate passes", fits.render === "measured" && g5r(fits).length === 0 && fits.blocking.length === 0);
  const over = G.evaluateGate({ ...base, render: { version: "r1", revision: 7, measured_at: NOW, pages_measured: 4, pages: [{ page: "3", overflow_px: 148 }] } });
  ok("page 3 overflows by 148 px (the W47 cut table) → blocking G5R, NOT overridable",
     g5r(over).length === 1 && g5r(over)[0].item === "page 3" && !g5r(over)[0].overridable && over.blocking.length === 1);
  const overOv = G.evaluateGate({ ...base, render: { version: "r1", revision: 7, measured_at: NOW, pages_measured: 4, pages: [{ page: "3", overflow_px: 148 }] },
    overrides: [{ finding_id: g5r(over)[0].id, reason: "Looks fine to me in the printed copy, release.", by: "X", at: NOW }] });
  ok("…an override of a real overflow is ignored", overOv.blocking.length === 1);
  const tol = G.evaluateGate({ ...base, render: { version: "r1", revision: 7, measured_at: NOW, pages_measured: 4, pages: [{ page: "2", overflow_px: 2 }] } });
  ok("2 px (sub-line rounding) is within tolerance", g5r(tol).length === 0);
  const none = G.evaluateGate({ ...base, render: null });
  ok("approval without a measurement → blocking G5R 'missing' (fail closed)", none.render === "missing" && g5r(none).length === 1 && none.blocking.length === 1);
  const stale = G.evaluateGate({ ...base, render: { version: "r1", revision: 6, measured_at: NOW, pages_measured: 4, pages: [] } });
  ok("a measurement of an older revision is not accepted", stale.render === "missing" && /revision 6, not 7/.test(g5r(stale)[0].text));
  const zero = G.evaluateGate({ ...base, render: { version: "r1", revision: 7, measured_at: NOW, pages_measured: 0, pages: [] } });
  ok("zero pages measured is not a measurement", zero.render === "missing");
  const att = G.evaluateGate({ ...base, render: null,
    overrides: [{ finding_id: g5r(none)[0].id, reason: "Manual check of final PDF: pages 1-4 complete, p.3 table all rows legible.", by: "Duty Officer", at: NOW }] });
  ok("a missing measurement can be replaced ONLY by a documented manual PDF check (override with reason)", att.blocking.length === 0 && att.overridden.length === 1);
  const S = jiti("../src/lib/gateServer.ts");
  ok("malformed render reports are treated as no measurement",
     S.parseRender({ version: "r1", revision: 1, pages_measured: 4, pages: [{ page: "3", overflow_px: "lots" }] }) === null
     && S.parseRender({ version: "r0", revision: 1, pages_measured: 4, pages: [] }) === null && S.parseRender("x") === null);
}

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
  const fit = (rev) => ({ version: "r1", revision: rev, measured_at: NOW, pages_measured: 4, pages: [] });
  const call = async (week, ops, rev, render = "fit") => {
    const res = await route.POST(new NextRequest(`https://tracker.example/api/command-brief/${week}/draft`, { method: "POST",
      headers: { authorization: "Bearer " + TOKEN, "content-type": "application/json" },
      body: JSON.stringify({ expected_revision: rev, ops, ...(render === undefined ? {} : { render: render === "fit" ? fit(rev) : render }) }) }), { params: { week } });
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
  let y = await call("2026-W46", [{ type: "status", to: "APPROVED" }], x.j.draft.revision, null);
  ok("approval WITHOUT a page-fit measurement → 409 (G5R missing)", y.status === 409 && y.j.gate.blocking.some((f) => f.code === "G5R" && f.item === "render"), y.j.error);
  y = await call("2026-W46", [{ type: "status", to: "APPROVED" }], x.j.draft.revision,
                 { version: "r1", revision: x.j.draft.revision, measured_at: NOW, pages_measured: 4, pages: [{ page: "3", overflow_px: 60 }] });
  ok("approval with a measured overflow → 409 (G5R page 3, not overridable)", y.status === 409 && y.j.gate.blocking.some((f) => f.code === "G5R" && f.item === "page 3" && !f.overridable));
  x = await call("2026-W46", [{ type: "status", to: "APPROVED" }], x.j.draft.revision);
  ok("clean week approved", x.status === 200 && x.j.draft.status === "APPROVED", x.j.error);
  x = await call("2026-W46", [{ type: "release" }], x.j.draft.revision);
  ok("clean week released, the release record carries the gate result",
     x.status === 200 && x.j.draft.status === "RELEASED" && x.j.draft.releases.at(-1).gate && x.j.draft.releases.at(-1).gate.blocking.length === 0
     && x.j.draft.releases.at(-1).gate.render === "measured");
  fs.writeFileSync(statesFile, JSON.stringify([...W47.event_states, ...[...clean.values()].map((e, i) => i === 0 ? { ...e, review_status: "rejected" } : e)]));
  x = await call("2026-W46", [{ type: "status", to: "EDITING" }], x.j.draft.revision);
  x = await call("2026-W46", [{ type: "status", to: "READY_FOR_APPROVAL" }], x.j.draft.revision);
  x = await call("2026-W46", [{ type: "status", to: "APPROVED" }], x.j.draft.revision);
  ok("a supporting event rejected later → re-approval refused (G1)", x.status === 409 && x.j.gate.blocking.some((f) => f.code === "G1"));
  fs.rmSync(tmp, { recursive: true, force: true });

  console.log(`\n${fails.length ? "FAIL" : "PASS"} — release gate (${fails.length} failure(s))`);
  process.exit(fails.length ? 1 : 0);
})();
