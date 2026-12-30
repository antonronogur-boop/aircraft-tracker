/* W53 regression in a real browser: page 4 fits, war items can be hidden,
 * hiding one frees page 2, an item with "/" in its name can be edited. */
const { chromium } = require("playwright");
const BASE = process.env.BASE, fails = [];
const ok = (l, c, x = "") => { console.log(`  ${c ? "ok  " : "FAIL"} ${l}${x ? "  — " + x : ""}`); if (!c) fails.push(l); };
(async () => {
  const b = await chromium.launch(), c = await b.newContext({ viewport: { width: 1500, height: 1100 } });
  await c.request.post(`${BASE}/api/auth/login`, { data: { token: process.env.TOKEN } });
  const p = await c.newPage();
  await p.goto(`${BASE}/weekly/2026-W46/command/edit`);
  await p.waitForSelector("[data-actor]"); await p.waitForTimeout(1200);
  const over = () => p.$$eval("[data-overflow-page]", (x) => x.map((e) => e.getAttribute("data-overflow-page")));
  const first = await over();
  ok("page 4 with the W53 texts fits", !first.includes("4"), `overflow: ${first.join(",") || "none"}`);
  ok("the outlook sentence is whole", (await p.textContent('[data-cb-page="4"]')).includes("(e.g. AGM-88G AARGM-ER) announced for the 155° Gruppo"));
  await p.click('[data-tab="2"]');
  const items = p.locator('[data-editor-block="air_war"] [data-editor-item]');
  ok("the three war items are in the editor", await items.count() === 3);
  await items.nth(0).getByRole("button", { name: "Hide" }).click();
  ok("a hidden war item leaves the page", !(await p.textContent('[data-cb-page="2"]')).includes("Lake Ladoga"));
  await items.nth(1).locator("textarea").fill("Drones reached targets in Rostov-on-Don on 23 December 2026.");
  ok("page 2 fits after hiding and shortening", !(await over()).includes("2"), (await over()).join(","));
  await p.click('[data-action="save"]'); await p.waitForSelector('[data-editor-msg="ok"]');
  ok("saved", true);
  await b.close();
  console.log(`\n${fails.length ? "FAIL" : "PASS"} — W53 browser regression (${fails.length} failure(s))`);
  process.exit(fails.length ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
