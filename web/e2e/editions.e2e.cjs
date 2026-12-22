/* P0 — immutable editions through the real release route and pages.
 * Release W52, change the stored report (a restatement), check that every
 * public product still shows edition 1, release again, compare. */
const { chromium } = require("playwright");
const fs = require("fs");
const { BASE, TOKEN, ROWS, DRAFTS } = process.env;
const W = "2026-W52", fails = [];
const ok = (l, c, e = "") => { console.log(`  ${c ? "ok  " : "FAIL"} ${l}${c ? "" : "  — " + e}`); if (!c) fails.push(l); };
(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext(), anonCtx = await b.newContext();
  const api = ctx.request, url = `${BASE}/api/command-brief/${W}/draft`;
  const H = { origin: BASE };
  await api.post(BASE + "/api/auth/login", { data: { token: TOKEN }, headers: H });
  const release = async () => {
    const step = async (ops, extra = {}) => {
      const s = await (await api.get(url)).json();
      const r = await api.post(url, { headers: H, data: { expected_revision: s.draft.revision, ops, ...extra } });
      return { status: r.status(), j: await r.json(), rev: s.draft.revision };
    };
    const s0 = await (await api.get(url)).json();
    const blk = (s0.gate?.blocking ?? []).map((f) => ({ type: "gate_override", finding_id: f.finding_id ?? f.id, reason: "test fixture, checked by hand" }));
    if (blk.length) await step(blk);
    if (s0.draft.status === "RELEASED") {
      const skip = await step([{ type: "status", to: "APPROVED" }]);
      ok("a released edition cannot be approved again without reopening it", skip.status === 400 || skip.status === 409, skip.status);
      await step([{ type: "status", to: "EDITING", note: "restatement" }]);
    }
    let r = await step([{ type: "status", to: "READY_FOR_APPROVAL" }]);
    const render = async () => {
      const s = await (await api.get(url)).json();
      return { render: { version: "r1", revision: s.draft.revision, measured_at: new Date().toISOString(), pages_measured: 5,
                         pages: [1, 2, 3, 4, 5].map((n) => ({ page: String(n), overflow_px: 0 })) } };
    };
    r = await step([{ type: "status", to: "APPROVED" }], await render());
    if (r.status !== 200) return r;
    return step([{ type: "release" }], await render());
  };
  const page = await anonCtx.newPage();
  const see = async (p) => { await page.goto(BASE + p, { waitUntil: "networkidle" }); return page.textContent("body"); };
  let r = await release();
  ok("release through the API succeeds", r.status === 200, JSON.stringify(r.j).slice(0, 400));
  const file = () => JSON.parse(fs.readFileSync(`${DRAFTS}/${W}.editions.json`, "utf-8"));
  ok("one edition archived", file().length === 1);
  const e1 = file()[0].edition_id, first = JSON.stringify(file()[0]);
  const t1 = await see(`/weekly/${W}`);
  ok("public report shows the edition id", t1.includes(e1));

  const rows = JSON.parse(fs.readFileSync(ROWS, "utf-8")), row = rows.find((x) => x.week_label === W);
  const old = row.payload.developments[0].title;
  row.payload.developments[0].title = "RESTATED TITLE AFTER RELEASE";
  row.payload.bottom_line = "RESTATED BOTTOM LINE.";
  row.generated_at = "2026-12-31T08:00:00+00:00";
  fs.writeFileSync(ROWS, JSON.stringify(rows));
  const t2 = await see(`/weekly/${W}`);
  ok("after a restatement the public still reads edition 1, not the draft", !t2.includes("RESTATED") && t2.includes(e1) && t2.includes(old), t2.slice(0, 200));
  ok("briefing: same edition", (await see(`/weekly/${W}/brief`)).includes(e1));
  ok("Command Brief: available, no restated text", !/RESTATED|awaiting release/.test(await see(`/weekly/${W}/command`)));
  const d = await anonCtx.request.get(`${BASE}/api/command-brief/${W}/docx`);
  ok("Word export of the released edition", d.status() === 200 && (await d.body()).length > 5000, d.status());

  r = await release();
  ok("the restated edition is released separately", r.status === 200 && file().length === 2, JSON.stringify(r.j).slice(0, 300));
  ok("edition 1 is byte-identical in the archive", JSON.stringify(file()[0]) === first);
  const t3 = await see(`/weekly/${W}`);
  ok("the public now reads edition 2", t3.includes("RESTATED TITLE") && t3.includes(file()[1].edition_id));
  const t4 = await see(`/weekly/${W}?edition=${e1}`);
  ok("edition 1 stays readable under its id", t4.includes(old) && !t4.includes("RESTATED TITLE"));
  ok("an unknown edition id shows nothing else instead", /not found/i.test(await see(`/weekly/${W}?edition=${W}-e9-00000000`)));
  await b.close();
  console.log(`\n${fails.length ? "FAIL" : "PASS"} — immutable editions (${fails.length} failure(s))`);
  process.exit(fails.length ? 1 : 0);
})();
