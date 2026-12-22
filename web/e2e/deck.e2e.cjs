/* AT-26 / AT-27 - the 4-slide briefing as printed: four landscape pages, no
 * blank page, no page header, nothing cut off, readable text size.
 * BASE, WEEKS (comma separated). */
const { chromium } = require("playwright");
const fails = [];
const ok = (l, c, e = "") => { console.log(`  ${c ? "ok  " : "FAIL"} ${l}${c ? "" : "  — " + e}`); if (!c) fails.push(l); };
(async () => {
  const b = await chromium.launch();
  const p = await b.newPage({ viewport: { width: 1123, height: 794 } });
  await p.emulateMedia({ media: "print" });
  for (const w of process.env.WEEKS.split(",")) {
    await p.goto(`${process.env.BASE}/weekly/${w}/brief`, { waitUntil: "networkidle" });
    const pdf = (await p.pdf({ preferCSSPageSize: true, printBackground: true })).toString("latin1");
    const boxes = [...pdf.matchAll(/\/MediaBox\s*\[\s*0 0 ([\d.]+) ([\d.]+)/g)].map((m) => [+m[1], +m[2]]);
    ok(`${w}: exactly four landscape pages`, boxes.length === 4 && boxes.every(([x, y]) => x > y), JSON.stringify(boxes));
    const s = await p.$$eval(".brief-slide", (els) => els.map((e) => {
      const body = e.querySelector(".slide-body"), foot = e.querySelector(".slide-foot").getBoundingClientRect();
      const last = Math.max(...[...body.querySelectorAll("p,li,td,span")].map((x) => x.getBoundingClientRect().bottom));
      return { over: Math.round(last - foot.top), text: body.innerText.trim().length,
               min: Math.min(...[...body.querySelectorAll("p,li,td")].filter((x) => x.innerText.trim()).map((x) => parseFloat(getComputedStyle(x).fontSize))) };
    }));
    ok(`${w}: nothing runs into the footer`, s.every((x) => x.over <= 0), JSON.stringify(s));
    ok(`${w}: no empty slide, text size readable`, s.length === 4 && s.every((x) => x.text > 40 && x.min >= (process.env.LEGACY ? 12 : 16)), JSON.stringify(s));
    ok(`${w}: no page header or web address printed`, !(await p.evaluate(() => [...document.querySelectorAll(".deck-screen, nav, footer")].some((e) => e.offsetParent !== null))));
  }
  await b.close();
  console.log(`\n${fails.length ? "FAIL" : "PASS"} — printed deck (${fails.length} failure(s))`);
  process.exit(fails.length ? 1 : 0);
})();
