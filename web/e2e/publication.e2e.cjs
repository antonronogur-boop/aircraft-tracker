/* P0 — edition publication in the browser (pages, not only the API).
 * BASE, TOKEN; the server runs on a fixture with W46 (legacy, released form)
 * and W52 (p0-1 draft). */
const { chromium } = require("playwright");
const BASE = process.env.BASE, TOKEN = process.env.TOKEN;
const fails = [];
const ok = (l, c, e = "") => { console.log(`  ${c ? "ok  " : "FAIL"} ${l}${e ? "  — " + e : ""}`); if (!c) fails.push(l); };
(async () => {
  const b = await chromium.launch();
  const anon = await b.newPage();
  console.log("A. Anonymous visitor");
  for (const p of ["/weekly/2026-W52", "/weekly/2026-W52/brief", "/weekly/2026-W52/command"]) {
    await anon.goto(BASE + p, { waitUntil: "networkidle" });
    const held = await anon.$("[data-edition-withheld]");
    const text = await anon.textContent("body");
    ok(`${p}: withheld ('awaiting release'), no draft content`, !!held && /awaiting release/.test(text) && !/DRAFT — NOT RELEASED/.test(text));
  }
  await anon.goto(BASE + "/weekly", { waitUntil: "networkidle" });
  ok("/weekly shows the latest RELEASED edition and names the pending one",
     !!(await anon.$("[data-edition-pending='2026-W52']")) && /2026-W46/.test(await anon.textContent("body")));
  await anon.goto(BASE + "/weekly/command-brief", { waitUntil: "networkidle" });
  ok("/weekly/command-brief (latest) falls back to the released W46", /2026-W46/.test(await anon.textContent("h1, h2, body")));
  await anon.goto(BASE + "/weekly/2026-W46/brief", { waitUntil: "networkidle" });
  ok("legacy W46 briefing unchanged (public, no banner)", !(await anon.$("[data-edition-withheld]")) && !(await anon.$("[data-draft-banner]")));
  console.log("\nB. Signed-in reviewer");
  const rv = await b.newPage();
  await rv.goto(BASE + "/login?next=/weekly/2026-W52", { waitUntil: "networkidle" });
  await rv.fill("[data-login-token]", TOKEN);
  await Promise.all([rv.waitForURL(/\/weekly\/2026-W52/), rv.keyboard.press("Enter")]);
  await rv.waitForLoadState("networkidle");
  for (const p of ["/weekly/2026-W52", "/weekly/2026-W52/brief"]) {
    await rv.goto(BASE + p, { waitUntil: "networkidle" }).catch(async () => rv.goto(BASE + p, { waitUntil: "networkidle" }));
    ok(`${p}: draft visible with DRAFT — NOT RELEASED banner`, !!(await rv.$("[data-draft-banner]")));
  }
  await rv.goto(BASE + "/weekly/2026-W52/command", { waitUntil: "networkidle" });
  ok("/weekly/2026-W52/command: reviewer sees the working draft", !(await rv.$("[data-edition-withheld]")));
  await b.close();
  console.log(`\n${fails.length ? "FAIL" : "PASS"} — edition publication in the browser (${fails.length} failure(s))`);
  process.exit(fails.length ? 1 : 0);
})();
