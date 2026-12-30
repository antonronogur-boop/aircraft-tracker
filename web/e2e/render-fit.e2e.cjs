/* G5R — the rendered page fit, measured in a real browser (Chromium).
 *
 * Runs the built app on a fixture (default: the real W47 row, no analyst
 * draft) and checks, for the public brief view AND the editor:
 *   1. every fixed A4 page (1–4) is measured; the per-page overflow the
 *      editor reports equals what this test measures independently;
 *   2. if a page overflows, the editor shows it, Approve / Release are
 *      disabled, and an approval POST carrying the measurement is refused by
 *      the server with a non-overridable G5R finding;
 *   3. a PDF printed from the same view keeps the page count (no spill page).
 *
 *   BASE=http://localhost:3312 WEEK=2026-W47 TOKEN=<reviewer token> node e2e/render-fit.e2e.cjs
 */
const { chromium, request } = require("playwright");

const BASE = process.env.BASE || "http://localhost:3312";
const WEEK = process.env.WEEK || "2026-W47";
const TOKEN = process.env.TOKEN;
const fails = [];
const ok = (label, cond, extra = "") => {
  console.log(`  ${cond ? "ok  " : "FAIL"} ${label}${extra ? "  — " + extra : ""}`);
  if (!cond) fails.push(label);
};

async function measure(page) {
  return page.$$eval(".cb-page", (els) => {
    // same as the editor: full size, not the reduced preview
    document.querySelector(".cb-preview")?.classList.add("cb-measuring");
    const out = els.map((e) => {
    const body = e.querySelector(".cb-body");
    const b = body.getBoundingClientRect();
    let down = body.scrollHeight - body.clientHeight, right = body.scrollWidth - body.clientWidth;
    body.querySelectorAll("*").forEach((c) => {
      const r = c.getBoundingClientRect();
      down = Math.max(down, r.bottom - b.bottom);
      right = Math.max(right, r.right - b.right);
    });
    return { n: e.getAttribute("data-cb-page"), flow: e.classList.contains("cb-flow"),
             down: Math.round(down), right: Math.round(right) };
    });
    document.querySelector(".cb-preview")?.classList.remove("cb-measuring");
    return out;
  });
}

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1400, height: 1000 } });

  console.log(`A. Public view ${WEEK}`);
  await page.goto(`${BASE}/weekly/${WEEK}/command`, { waitUntil: "networkidle" });
  const pub = await measure(page);
  const fixed = pub.filter((p) => !p.flow && Number(p.n) <= 4);
  ok("4 fixed executive pages rendered", fixed.length === 4, pub.map((p) => p.n).join(","));
  for (const p of pub) console.log(`     page ${p.n}${p.flow ? " (flow)" : ""}: ${p.down} px below, ${p.right} px right of the A4 box`);
  const overPub = fixed.filter((p) => Math.max(p.down, p.right) > 2);
  console.log(`     → ${overPub.length ? "OVERFLOW on page " + overPub.map((p) => p.n).join(", ") : "all fixed pages fit"}`);
  const pdf = await page.pdf({ format: "A4", printBackground: true, preferCSSPageSize: true });
  const pdfPages = (pdf.toString("latin1").match(/\/Type\s*\/Page[^s]/g) || []).length;
  ok("printed PDF keeps one sheet per page (no spill page)", pdfPages === pub.length, `${pdfPages} PDF pages for ${pub.length} view pages`);
  if (overPub.length) console.log("     note: the PDF page count is unchanged although page " + overPub.map((p) => p.n).join(", ") + " overflows — the excess is CLIPPED, not moved: a page count or text check alone cannot see it");

  if (!TOKEN) {
    console.log("  skip editor checks: TOKEN not set");
  } else {
    console.log(`\nB. Editor ${WEEK} (signed in)`);
    const api = await request.newContext({ baseURL: BASE });
    const login = await api.post(`${BASE}/api/auth/login`, { data: { token: TOKEN } });
    ok("reviewer signed in", login.ok());
    await page.goto(`${BASE}/login?next=${encodeURIComponent(`/weekly/${WEEK}/command/edit`)}`, { waitUntil: "networkidle" });
    await page.fill("[data-login-token]", TOKEN);
    await Promise.all([page.waitForURL(/\/command\/edit/), page.keyboard.press("Enter")]);
    await page.waitForSelector("[data-render-fit]");
    const fit = await page.getAttribute("[data-render-fit]", "data-render-fit");
    const flagged = await page.$$eval("[data-overflow-page]", (els) => els.map((e) => e.getAttribute("data-overflow-page")));
    const ed = await measure(page);
    const overEd = ed.filter((p) => !p.flow && Math.max(p.down, p.right) > 2).map((p) => p.n);
    console.log(`     editor: data-render-fit=${fit}; flagged page(s): ${flagged.join(",") || "none"}; independently measured: ${overEd.join(",") || "none"}`);
    ok("the editor flags exactly the pages that overflow", flagged.sort().join(",") === overEd.sort().join(","));
    if (overEd.length) {
      ok("…render-fit state = overflow", fit === "overflow");
      const approveDisabled = await page.$("[data-action='approve']") ? await page.isDisabled("[data-action='approve']") : true;
      ok("…Approve is not available while a page overflows", approveDisabled);
      // the server decides, not the button: send the editor's measurement
      const d = await (await api.get(`${BASE}/api/command-brief/${WEEK}/draft`)).json();
      let rev = d.draft.revision;
      if (d.draft.status === "GENERATED" || d.draft.status === "EDITING") {
        const s = await api.post(`${BASE}/api/command-brief/${WEEK}/draft`, { data: { expected_revision: rev, ops: [{ type: "status", to: "READY_FOR_APPROVAL" }] } });
        rev = (await s.json()).draft.revision;
      }
      const pages = ed.filter((p) => !p.flow).map((p) => ({ page: p.n, overflow_px: Math.max(p.down, p.right) })).filter((p) => p.overflow_px > 2);
      const r = await api.post(`${BASE}/api/command-brief/${WEEK}/draft`, { data: { expected_revision: rev,
        ops: [{ type: "status", to: "APPROVED" }],
        render: { version: "r1", revision: rev, measured_at: new Date().toISOString(), pages_measured: ed.filter((p) => !p.flow).length, pages } } });
      const j = await r.json();
      const g = (j.gate?.blocking ?? []).filter((f) => f.code === "G5R");
      ok("server refuses the approval with a non-overridable G5R finding per overflowing page",
         r.status() === 409 && g.length === overEd.length && g.every((f) => !f.overridable), `${r.status()}: ${g.map((f) => f.item).join(", ")}`);
    } else {
      ok("…render-fit state = fits", fit === "fits");
    }
    await api.dispose();
  }
  await browser.close();
  console.log(`\n${fails.length ? "FAIL" : "PASS"} — render fit ${WEEK} (${fails.length} failure(s))`);
  process.exit(fails.length ? 1 : 0);
})();
