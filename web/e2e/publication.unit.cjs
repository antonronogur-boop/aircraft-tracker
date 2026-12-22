/* P0 (PM review 1, item 2) — one release for the whole edition.
 * A p0-1 edition (payload.publication present) is a draft after generation:
 * not public, its working draft only for reviewers; the Command Brief release
 * releases the edition for EXACTLY that payload; a later change makes it a
 * draft again; legacy editions keep their published form. */
const fs = require("fs"), os = require("os"), path = require("path"), crypto = require("crypto");
const SRC = path.join(__dirname, "..", "src");
const jiti = require("jiti")(__filename, { alias: { "@": SRC }, interopDefault: true });
const fails = [];
const ok = (label, cond, extra = "") => { console.log(`  ${cond ? "ok  " : "FAIL"} ${label}${extra ? "  — " + extra : ""}`); if (!cond) fails.push(label); };

(async () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "pub-"));
  const sha = (s) => crypto.createHash("sha256").update(s, "utf8").digest("hex");
  const TOKEN = "d".repeat(64);
  process.env.AT_SESSION_SECRET = "publication-unit-secret-0123456789abcdef";
  process.env.AT_REVIEWERS = JSON.stringify({ "Test Reviewer": sha(TOKEN) });
  const rows = require("./fixture_rows.json");
  const legacy = rows.find((r) => r.week_label === "2026-W46");
  const fresh = JSON.parse(JSON.stringify(legacy));
  fresh.week_label = "2026-W52"; fresh.period_start = "2026-12-23"; fresh.period_end = "2026-12-29"; fresh.report_id = 99;
  fresh.payload.week_label = "2026-W52"; fresh.payload.report_meta.week_label = "2026-W52";
  if (fresh.payload.command_brief) { fresh.payload.command_brief.week_label = "2026-W52"; fresh.payload.command_brief.meta.week_label = "2026-W52"; }
  fresh.payload.publication = { status: "draft", rule: "p0-1" };
  const rowsFile = path.join(tmp, "rows.json");
  const write = (r) => fs.writeFileSync(rowsFile, JSON.stringify([r, legacy]));
  write(fresh);
  process.env.AC_REPORT_FIXTURE = rowsFile;
  process.env.AC_DRAFT_STORE = "file:" + path.join(tmp, "drafts");
  fs.mkdirSync(path.join(tmp, "drafts"));
  process.env.AC_EVENT_STATUS_FIXTURE = path.join(__dirname, "fixture_event_states.json");
  delete process.env.NEXT_PUBLIC_SUPABASE_URL; delete process.env.SUPABASE_SERVICE_ROLE_KEY;
  const P = jiti("../src/lib/publication.ts");
  const R = jiti("../src/lib/reports.ts");
  const route = jiti("../src/app/api/command-brief/[week]/draft/route.ts");
  const docx = jiti("../src/app/api/command-brief/[week]/docx/route.ts");
  const { NextRequest } = require("next/server");
  const auth = { authorization: "Bearer " + TOKEN };
  const get = async (week, h = {}) => { const res = await route.GET(new Request("https://x/api", { headers: h }), { params: { week } }); return { status: res.status, j: await res.json() }; };
  const post = async (week, ops, rev) => {
    const res = await route.POST(new NextRequest(`https://tracker.example/api/command-brief/${week}/draft`, { method: "POST",
      headers: { ...auth, "content-type": "application/json" },
      body: JSON.stringify({ expected_revision: rev, ops, render: { version: "r1", revision: rev, measured_at: "2026-12-30T10:00:00Z", pages_measured: 4, pages: [] } }) }), { params: { week } });
    return { status: res.status, j: await res.json() };
  };

  console.log("A. Generation is not publication");
  ok("legacy edition (W46, no publication tag) stays public as published", (await P.editionState(legacy)).state === "legacy");
  ok("new edition (W52) after generation: draft", (await P.editionState(fresh)).state === "draft");
  let pub = await R.loadPublicReports(5);
  ok("public list skips the draft W52, newest public = W46", pub[0]?.week_label === "2026-W46", pub.map((r) => r.week_label).join(","));
  ok("'latest' for the public = latest RELEASED edition (W46)", (await R.loadReportWithState("latest")).row?.week_label === "2026-W46");
  ok("briefAccess: anonymous on a draft without release → deny", P.briefAccess("draft", false, false) === "deny");
  ok("briefAccess: reviewer → any", P.briefAccess("draft", false, true) === "any");
  let g = await get("2026-W52");
  ok("draft API GET without sign-in → 401 (working draft not public)", g.status === 401, g.status);
  g = await get("2026-W52", auth);
  ok("…with a reviewer token → 200", g.status === 200, g.status);
  const d0 = await docx.GET(new Request("https://x/api/command-brief/2026-W52/docx"), { params: { week: "2026-W52" } });
  ok("Word export of the unreleased edition without sign-in → 403", d0.status === 403, d0.status);

  console.log("\nB. One release for the whole edition");
  let x = await post("2026-W52", [{ type: "status", to: "READY_FOR_APPROVAL" }], g.j.draft.revision);
  x = await post("2026-W52", [{ type: "status", to: "APPROVED" }], x.j.draft.revision);
  ok("approved", x.status === 200 && x.j.draft.status === "APPROVED", x.j.error);
  x = await post("2026-W52", [{ type: "release" }], x.j.draft.revision);
  const rel = x.j.draft?.releases?.at(-1);
  ok("released; the release record carries the edition hash", x.status === 200 && /^[0-9a-f]{64}$/.test(rel?.edition_sha256 ?? ""), rel?.edition_sha256);
  ok("…which is the hash of the payload the three products were built from", rel?.edition_sha256 === await P.editionSha256(fresh.payload));
  ok("edition state after release: released", (await P.editionState(fresh)).state === "released");
  pub = await R.loadPublicReports(5);
  ok("public list now starts with W52", pub[0]?.week_label === "2026-W52", pub.map((r) => r.week_label).join(","));
  g = await get("2026-W52");
  ok("draft API GET is public again after release", g.status === 200);
  ok("briefAccess for the public on a released edition: release snapshot only", P.briefAccess("released", true, false) === "release_only");

  console.log("\nC. A change after release needs a new release");
  const changed = JSON.parse(JSON.stringify(fresh));
  changed.payload.bottom_line = changed.payload.bottom_line + " Restated after release.";
  write(changed);
  ok("regenerated / restated payload → changed_since_release (not public)", (await P.editionState(changed)).state === "changed_since_release");
  ok("…the public sees the stored release snapshot only, with its own date", P.briefAccess("changed_since_release", true, false) === "release_only");
  pub = await R.loadPublicReports(5);
  ok("…and the public list keeps W52 as RELEASED (archived edition 1), without the restated text",
     pub[0]?.week_label === "2026-W52" && !String(pub[0].payload.bottom_line).includes("Restated after release")
     && pub[0].payload.bottom_line === fresh.payload.bottom_line, pub.map((r) => r.week_label).join(","));
  ok("the publication tag itself is not part of the edition hash",
     await P.editionSha256({ ...fresh.payload, publication: { status: "x" } }) === await P.editionSha256(fresh.payload));
  ok("key order does not change the hash (stable canonical JSON)",
     await P.editionSha256({ b: 1, a: { d: 2, c: 3 } }) === await P.editionSha256({ a: { c: 3, d: 2 }, b: 1 }));

  console.log(`\n${fails.length ? "FAIL" : "PASS"} — edition publication (${fails.length} failure(s))`);
  process.exit(fails.length ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
