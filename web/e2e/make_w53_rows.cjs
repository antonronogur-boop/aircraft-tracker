/* The W53 page 4 on the synthetic W46 week: node e2e/make_w53_rows.cjs <out.json> */
const fs = require("fs"), path = require("path");
const f = require("./fixtures/w53_page4.json");
const row = JSON.parse(JSON.stringify(require("./fixture_rows.json").find((r) => r.week_label === "2026-W46")));
const b = row.payload.command_brief, S = [b.page5.sources[0].id, b.page5.sources[1].id];
const card = b.page4.global.items[0] ?? b.page3.sections.flatMap((s) => s.items ?? [])[0];
b.page4.global = { items: f.global.map(([country, domain, what_changed, assessment], i) => ({ ...card, ref: card.ref, country, domain, what_changed, assessment, _i: i })), empty: null };
b.page4.priority_watch = f.watch.map(([question, why, next_observable]) => ({ question, why, next_observable, horizon: "quarters", impact: "medium", hu_relevance: "MINIMAL" }));
b.page4.intelligence_gaps = f.gaps.map((text, i) => ({ text, origin: i === 4 ? "coverage_audit" : "report" }));
b.page4.outlook = f.outlook.map(([subject, country, expected_observable]) => ({ subject, country, expected_observable, hu_relevance: "HIGH", sources: S }));
b.page2.air_war = { state: "partial", text: [], text_rus: [], why: null, limits: ["Daily reporting was not complete for both sides, so no statement is made about the week as a whole."],
  daily: [], total: null, prior: null, sources: [], prior_sources: { sources: [] }, rus: { sources: [] },
  items: f.air_war_items.map(([country, text], i) => ({ id: `use-${i}`, day: "2026-12-23", country, text, limit: null, sources: S })) };
fs.writeFileSync(process.argv[2], JSON.stringify([row]));
