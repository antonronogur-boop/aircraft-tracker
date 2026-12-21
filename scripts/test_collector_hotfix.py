# -*- coding: utf-8 -*-
"""HF-01 — gyujtoi adatvesztes-javitas tesztje (halozat es eles adatbazis
nelkul).

  python scripts/test_collector_hotfix.py

  A. Valos feed-pillanatkep (2026-12-21 18:08 UTC, 278 bejegyzes, 13 feed):
     minden bejegyzesbol sor lesz; a feldolgozasra kerulo (raw) halmaz
     PONTOSAN ugyanaz, mint a regi szuronal (nincs uj modellkoltseg); a regi
     szuro altal eldobott 112 tetel tarolodik prefilter_out /
     potentially_relevant statusszal es okkal; a kezzel cimkezett flotta- es
     legtartomany-tetelek kozul egy sem vesz el.
  B. collect_source(): hamis feeddel es hamis adatbazissal — egyetlen
     insert, link nelkuli bejegyzes kimarad, MAX_PER_FEED=50, feed-hiba nem
     dob kivetelt.
  C. main(): items_processed jelentese valtozatlan (feldolgozasra kerulo
     sorok), a details uj mezoi kitoltve.
  D. Elkulonitett, eldobhato PostgreSQL (schema.sql): az uj statuszokat a
     tabla elfogadja (nincs CHECK-megkotes), ON CONFLICT (article_id) DO
     NOTHING — ismetelt futas nem duplikal, meglevo raw sort nem ir felul,
     kotegen beluli duplikatum nem hiba; a feldolgozo (status=raw) es a
     forras-szabaly (raw -> irrelevant) a tarolt-csak sorokat nem erinti.
  E. source_waste_report: a tarolt-csak sorok nem szamitanak "modell altal
     latott" cikknek.
"""
import io
import json
import os
import sys
import types
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("SUPABASE_URL", "https://offline.invalid")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "offline-test-key")

import collect_rss as C  # noqa: E402
import test_migrations as T  # noqa: E402

FX = ROOT / "scripts" / "fixtures" / "hf01"
FAILS = []


def check(label, ok, extra=""):
    print("  {} {}{}".format("ok  " if ok else "FAIL", label,
                            "  — " + str(extra) if extra else ""))
    if not ok:
        FAILS.append(label)


def keywords(types_):
    kw = set()
    for t in types_:
        for v in [t.get("name"), t.get("designation")] + list(t.get("aliases") or []):
            if v and len(v) >= 3:
                kw.add(v.lower())
    return kw


def old_is_relevant(title, summary, kw):
    """A master (9b958a7) szuroje, szo szerint."""
    text = " ".join([title or "", summary or ""]).lower()
    if any(k in text for k in kw):
        return True
    return any(k in text for k in C.GENERIC_KEYWORDS)


class Entry(dict):
    published_parsed = None


def section_a():
    print("\nA. Real feed snapshot 2026-12-21 (278 entries, 13 feeds)")
    snap = json.loads((FX / "feed_snapshot_2026-12-21.json").read_text("utf-8"))
    kw = keywords(json.loads((FX / "types_catalogue_2026-12-21.json").read_text("utf-8")))
    labels = {e["url"]: e["label"] for e in json.loads(
        (FX / "feed_drops_labels_2026-12-21.json").read_text("utf-8"))["entries"]}
    rows, old_pass, old_drop = [], set(), set()
    for e in snap:
        english = (e.get("language") or "en").lower().startswith("en")
        src = {"source_id": e["source_id"], "language": e.get("language")}
        row = C.classify_row(C.article_row(Entry(link=e["url"], title=e["title"],
                                                  summary=e["summary"]), src),
                             e["title"], e["summary"], english, kw)
        rows.append(row)
        if english and not old_is_relevant(e["title"], e["summary"], kw):
            old_drop.add(row["article_id"])
        else:
            old_pass.add(row["article_id"])
    st = {}
    for r in rows:
        st[r["status"]] = st.get(r["status"], 0) + 1
    check("every feed entry becomes a stored row ({} of {})".format(len(rows), len(snap)),
          len(rows) == len(snap) == 278)
    raw = {r["article_id"] for r in rows if r["status"] == "raw"}
    check("processing set identical to the old filter ({} raw) — no new model cost"
          .format(len(raw)), raw == old_pass, len(raw ^ old_pass))
    check("the 112 entries the old filter dropped are stored, not lost",
          len(old_drop) == 112 and all(
              r["status"] in ("prefilter_out", "potentially_relevant")
              for r in rows if r["article_id"] in old_drop), st)
    check("every stored-only row carries a reason",
          all(r.get("failure_reason", "").startswith("prefilter:")
              for r in rows if r["status"] != "raw"))
    by_url = {r["url"]: r for r in rows}
    lost = [u for u, l in labels.items() if l in ("F", "N", "P") and u not in by_url]
    check("no labelled fleet / air-domain entry is lost (F+N+P = {})".format(
        sum(1 for l in labels.values() if l in "FNP")), not lost, lost[:3])
    np_tagged = sum(1 for u, l in labels.items() if l in ("N", "P")
                    and by_url[u]["status"] == "potentially_relevant")
    n_np = sum(1 for l in labels.values() if l in ("N", "P"))
    print("     info: N+P labelled tagged potentially_relevant: {}/{}; status mix {}"
          .format(np_tagged, n_np, st))
    check("most air-domain (N+P) entries are tagged potentially_relevant (>= 80%)",
          np_tagged >= 0.8 * n_np, "{}/{}".format(np_tagged, n_np))
    non_en = [r for r, e in zip(rows, snap) if not (e.get("language") or "en").startswith("en")]
    check("non-English sources unchanged: all raw, the Haiku gate decides ({})".format(len(non_en)),
          all(r["status"] == "raw" for r in non_en))
    check("article_id / dedupe_hash still sha16(url) (dedupe key unchanged)",
          all(r["article_id"] == "rss-" + C.sha16(r["url"]) and
              r["dedupe_hash"] == C.sha16(r["url"]) for r in rows))


class FakeDB:
    def __init__(self, fail=False):
        self.inserts, self.fail, self.finished = [], fail, None

    def insert_ignore_duplicates(self, table, rows, col):
        self.inserts.append((table, list(rows), col))

    def select(self, table, params):
        if table == "ac_sources":
            return [{"source_id": "S1", "source_name": "Feed one", "rss_url": "x",
                     "language": "en"},
                    {"source_id": "S2", "source_name": "Feed two", "rss_url": "y",
                     "language": "uk"},
                    {"source_id": "S3", "source_name": "Broken", "rss_url": "z",
                     "language": "en"}]
        if table == "ac_aircraft_types":
            return [{"type_id": "f-16", "name": "F-16 Fighting Falcon",
                     "designation": "F-16", "aliases": []}]
        return []

    def update(self, *a, **k):
        raise AssertionError("collector must not update in this test")

    def start_run(self, name):
        return 1

    def finish_run(self, run, status, items_processed=0, error_message=None, details=None):
        self.finished = (status, items_processed, details)


def fake_feed(n):
    entries = []
    for i in range(n):
        if i % 3 == 0:
            t = "Air force receives F-16 #{}".format(i)          # fleet -> raw
        elif i % 3 == 1:
            t = "Shahed drones hit city #{}".format(i)            # air-domain
        else:
            t = "Ministry holds budget hearing #{}".format(i)      # other
        entries.append(Entry(link="https://ex.test/{}".format(i), title=t, summary=""))
    entries.append(Entry(link="", title="no link F-16", summary=""))
    return types.SimpleNamespace(entries=entries)


def section_b_c():
    print("\nB. collect_source() with a fake feed and a fake database")
    saved = (C.db, C.fetch_feed, C.time.sleep)
    fdb = FakeDB()
    C.db = fdb

    def fetch(url):
        if url == "z":
            raise ValueError("boom")
        return fake_feed(60)
    C.fetch_feed = fetch
    C.time.sleep = lambda s: None
    try:
        n, sk, st = C.collect_source({"source_id": "S1", "rss_url": "x", "language": "en"},
                                     {"f-16"})
        check("MAX_PER_FEED is 50", C.MAX_PER_FEED == 50)
        check("50 of 61 entries considered, all 50 stored in ONE insert",
              n == 50 and len(fdb.inserts) == 1 and len(fdb.inserts[0][1]) == 50,
              (n, len(fdb.inserts)))
        rows = fdb.inserts[0][1]
        stc = {}
        for r in rows:
            stc[r["status"]] = stc.get(r["status"], 0) + 1
        check("17 raw / 17 potentially_relevant / 16 prefilter_out",
              stc == {"raw": 17, "potentially_relevant": 17, "prefilter_out": 16}, stc)
        check("returned stored-only count = 33; to_process = 17",
              sk == 33 and st["to_process"] == 17 and st["stored_only"] == 33, st)
        check("insert uses on_conflict article_id (ignore duplicates)",
              fdb.inserts[0][0] == "ac_articles" and fdb.inserts[0][2] == "article_id")
        n2, sk2, st2 = C.collect_source({"source_id": "S3", "rss_url": "z", "language": "en"}, {"f-16"})
        check("a failing feed returns an error status, no exception",
              (n2, sk2, st2["ok"]) == (0, 0, False) and "boom" in st2["error"])

        print("\nC. main(): items_processed keeps its meaning")
        fdb2 = FakeDB()
        C.db = fdb2
        buf = io.StringIO()
        with redirect_stdout(buf):
            C.main()
        status, items, det = fdb2.finished
        # S1: 17 raw of 50; S2 non-English: 50 raw; S3 fails.
        check("run status success, items_processed = rows to process (67)",
              status == "success" and items == 67, (status, items))
        check("details: stored_total 100, stored_not_processed 33, rule HF-01",
              det["stored_total"] == 100 and det["stored_not_processed"] == 33
              and det["skipped_irrelevant"] == 33 and det["collector_rule"] == "HF-01",
              {k: det[k] for k in ("stored_total", "stored_not_processed")})
        check("failed source listed", det["sources_failed"] == ["S3"])
    finally:
        C.db, C.fetch_feed, C.time.sleep = saved


def section_d():
    print("\nD. Isolated throw-away PostgreSQL (schema.sql) — DB compatibility")
    if not T.PGBIN:
        print("  [skip] no local PostgreSQL")
        return
    port, data = "5491", "/tmp/pg_hf01"
    T.start_pg(port, data)
    try:
        ok, _, err = T.psql(port, f=ROOT / "supabase" / "schema.sql")
        check("schema.sql applies", ok, err[:200])
        _, n, _ = T.psql(port, "select count(*) from pg_constraint c join pg_class t on "
                               "t.oid=c.conrelid where t.relname='ac_articles' and c.contype='c';")
        check("ac_articles has no CHECK constraint (status is free text)", n == "0", n)
        T.psql(port, "insert into ac_sources(source_id, source_name) values ('S1','s1');")
        # an already-collected relevant article (status raw, then processed)
        T.psql(port, "insert into ac_articles(article_id,source_id,url,dedupe_hash,status) "
                     "values ('rss-aaaa','S1','https://a','aaaa','processed');")

        def ins(rows):
            vals = ",".join("('{}','S1','{}','{}','{}',{})".format(
                a, u, a[4:], s, "'r'" if s != "raw" else "null") for a, u, s in rows)
            return T.psql(port, "insert into ac_articles(article_id,source_id,url,dedupe_hash,"
                                "status,failure_reason) values {} on conflict (article_id) "
                                "do nothing;".format(vals))
        batch = [("rss-aaaa", "https://a", "prefilter_out"),          # existing
                 ("rss-bbbb", "https://b", "prefilter_out"),
                 ("rss-cccc", "https://c", "potentially_relevant"),
                 ("rss-dddd", "https://d", "raw"),
                 ("rss-bbbb", "https://b", "prefilter_out")]          # in-batch dup
        ok, _, err = ins(batch)
        check("batch with new statuses and an in-batch duplicate inserts", ok, err[:200])
        ok2, _, err2 = ins(batch)
        check("second identical run succeeds", ok2, err2[:200])
        _, n, _ = T.psql(port, "select count(*) from ac_articles;")
        check("no duplicates: 4 rows after two runs", n == "4", n)
        _, s, _ = T.psql(port, "select status from ac_articles where article_id='rss-aaaa';")
        check("existing processed row is not overwritten", s == "processed", s)
        _, r, _ = T.psql(port, "select string_agg(article_id, ',' order by article_id) "
                               "from ac_articles where status='raw';")
        check("process_articles selection (status=raw) sees only the raw row", r == "rss-dddd", r)
        T.psql(port, "update ac_articles set status='irrelevant' where source_id='S1' and status='raw';")
        _, k, _ = T.psql(port, "select count(*) from ac_articles where status in "
                               "('prefilter_out','potentially_relevant');")
        check("apply_source_policy (raw -> irrelevant) leaves stored-only rows alone", k == "2", k)
        # rollback rehearsal: code revert leaves rows readable; optional
        # cleanup statement is scoped to the two new statuses only
        ok, cnt, err = T.psql(port, "with d as (delete from ac_articles where status in "
                                    "('prefilter_out','potentially_relevant') and "
                                    "failure_reason is not null and article_id not in "
                                    "(select article_id from ac_events where article_id is not null) "
                                    "returning 1) select count(*) from d;")
        check("rollback cleanup (optional) removes exactly the 2 stored-only rows", ok and cnt == "2",
              cnt or err[:200])
        _, n, _ = T.psql(port, "select count(*) from ac_articles;")
        check("after cleanup the pre-hotfix rows remain (2)", n == "2", n)
    finally:
        T.stop_pg(data)


def section_e():
    print("\nE. source_waste_report ignores stored-only rows")
    fake = types.ModuleType("supabase_client")
    arts = ([{"source_id": "S1", "status": "irrelevant"}] * 3 +
            [{"source_id": "S1", "status": "processed"}] * 3 +
            [{"source_id": "S1", "status": "prefilter_out"}] * 40 +
            [{"source_id": "S1", "status": "potentially_relevant"}] * 10)
    fake.select = lambda t, p: (arts if t == "ac_articles" else
                                [{"source_id": "S1", "source_name": "S one", "enabled": True}])
    saved = sys.modules.get("supabase_client")
    sys.modules["supabase_client"] = fake
    try:
        sys.modules.pop("source_waste_report", None)
        import source_waste_report as W
        buf = io.StringIO()
        with redirect_stdout(buf):
            try:
                W.main()
            except SystemExit:
                pass
        out = buf.getvalue()
        seen = next((l for l in out.splitlines() if "modell altal latott" in l), "")
        irr = next((l for l in out.splitlines() if "ebbol irrelevans" in l), "")
        check("model-seen = 6, irrelevant 3 (50%) — the 50 stored-only rows not counted",
              seen.split()[-1] == "6" and "3 (50%)" in irr, (seen.strip(), irr.strip()))
    finally:
        if saved is not None:
            sys.modules["supabase_client"] = saved


if __name__ == "__main__":
    section_a()
    section_b_c()
    section_d()
    section_e()
    print("\n{} — collector hotfix HF-01 ({} failure(s))".format(
        "PASS" if not FAILS else "FAIL", len(FAILS)))
    sys.exit(1 if FAILS else 0)
