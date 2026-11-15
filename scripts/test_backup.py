# -*- coding: utf-8 -*-
"""RH-06 — MENTES ES VISSZAALLITAS tesztje valodi PostgreSQL-en (halozat es
eles adatbazis nelkul).

  python scripts/test_backup.py

  A. Jelszo: csak >= 32 bajt veletlen (hex); a hibauzenet nem tartalmazza.
  B2. A valodi PostgrestSource PostgREST-szemantikaval (szo szerinti szuro-
      ertek), es a vegtelen lapozas elleni vedelem (az elso eles futas hibaja).
  B. Export egy FORRAS-adatbazisbol (a migraciokbol epul, szintetikus,
     az eleshez hasonlo adattal; kulcs-alapu lapozas kis lapmerettel):
     csak titkositott fajl keletkezik, plaintext sehol (ideiglenes fajl sem),
     a fajl a repon belulre nem irhato.
  C. Titkositas: AES-256-GCM hitelesites — rossz jelszo, modositott adat es
     modositott fejlec egyarant elutasitva; plaintext-jelek a feltoltes
     elotti ellenorzesben.
  D. Visszaallitas egy MASIK, ures, eldobhato adatbazisba: migraciok →
     visszatoltes → tablak, kulcsok, sorszamok, lenyomatok, kritikus
     rekordok, a W46 sor helyreallitasi gyakorlata — PASS.
  E. Semaelteres: eles oszlop adattal a migraciokon kivul → HIBA; adat
     nelkul → figyelmeztetes.
  F. Naplo-szivargas: sem sikeres, sem hibas visszatoltes nem ir ki adatot
     (megjelolt ertekekkel ellenorizve).
  G. Biztonsag: nem helyi cel (pl. *.supabase.co) es nem ures cel-adatbazis
     elutasitva, kapcsolodas / iras elott.
Kilepesi kod 1 barmely hibanal; PostgreSQL nelkul a B–G kimarad (ezt kiirja).
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("SUPABASE_URL", "https://offline.invalid")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "offline-test-key")

import backup_export as B  # noqa: E402
import test_migrations as T  # noqa: E402

FAILS = []
PP = "3f9a1c7e5b2d8046a1e9c3f75b0d2e8a6c4f1b9d7e3a5c0f2b8d6e4a1c9f7b3e"
MARK = "LEAKMARK-7Q2Z"         # ennek soha nem szabad a kimenetben megjelennie
SCRATCH = Path(tempfile.mkdtemp(prefix="rh06_backup_test_"))


def check(label, ok, extra=""):
    print("  {} {}{}".format("ok  " if ok else "FAIL", label, "  — " + str(extra) if extra != "" else ""))
    if not ok:
        FAILS.append(label)


class PgSource(object):
    """Helyi PostgreSQL mint "PostgREST": ugyanaz az interfesz, csak olvas."""

    def __init__(self, port):
        self.port, self.url = port, "pg://localhost:{}".format(port)

    def q(self, sql):
        ok, out, err = T.psql(self.port, "set timezone='UTC'; " + sql)
        if not ok:
            raise RuntimeError(err[:200])
        return out.splitlines()[-1] if out else ""

    def discover(self):
        out = {}
        tabs = self.q("select string_agg(table_name, ',') from information_schema.tables where table_schema='public' "
                      "and (table_name like 'ac\\_%' or table_name='pipeline_runs');").split(",")
        for t in tabs:
            cols = json.loads(self.q("select json_agg(json_build_object('name', column_name, 'format', data_type) "
                                     "order by ordinal_position) from information_schema.columns where table_name='{}';".format(t)))
            pk = self.q("select string_agg(a.attname, ',') from pg_constraint c join pg_attribute a on a.attrelid=c.conrelid "
                        "and a.attnum=any(c.conkey) where c.conrelid='public.{}'::regclass and c.contype='p';".format(t))
            out[t] = {"pk": pk, "columns": cols}
        return out

    def _where(self, t):
        return " where script_name like 'ac\\_%'" if t == "pipeline_runs" else ""

    def count(self, t):
        return int(self.q("select count(*) from public.{}{};".format(t, self._where(t))))

    def fetch(self, t, pk, after, limit):
        w = self._where(t)
        if after is not None:
            lit = str(after) if isinstance(after, int) else "'" + str(after).replace("'", "''") + "'"
            w = (w + " and " if w else " where ") + "{} > {}".format(pk, lit)
        return json.loads(self.q("select coalesce(jsonb_agg(to_jsonb(x) order by x.{pk}), '[]') from "
                                 "(select * from public.{t}{w} order by {pk} limit {n}) x;".format(pk=pk, t=t, w=w, n=limit)))


class FakePostgrest(object):
    """A VALODI PostgrestSource tesztje: az urllib-hivast egy PostgREST-
    szemantikaju hamis szerver valaszolja meg a helyi PostgreSQL-bol.
    A szuro erteke SZO SZERINT ertendo (ahogy az eles PostgREST teszi —
    2026-11-15-en az eles API-n igazolva: 'gt."x"' NEM egyenlo 'gt.x'-szel).
    Szamolja a kereseket es leall, ha a lapozas nem halad (vegtelen ciklus)."""

    def __init__(self, src, max_requests=400):
        self.src, self.requests, self.max_requests = src, 0, max_requests

    def urlopen(self, req, timeout=None):
        import urllib.parse as up
        self.requests += 1
        if self.requests > self.max_requests:
            raise AssertionError("runaway pagination: more than {} requests".format(self.max_requests))
        if req.get_method() != "GET":
            raise AssertionError("PostgrestSource sent a non-GET request")
        u = up.urlsplit(req.full_url)
        path = u.path.split("/rest/v1/", 1)[-1].strip("/")
        q = dict(up.parse_qsl(u.query, keep_blank_values=True))
        hdr = {k.lower(): v for k, v in req.header_items()}
        if not path:
            defs = {}
            for t, d in self.src.discover().items():
                defs[t] = {"properties": {c["name"]: {"format": c["format"],
                                                      "description": "Note:\nThis is a Primary Key.<pk/>" if c["name"] == d["pk"] else ""}
                                          for c in d["columns"]}}
            return _Resp({"definitions": defs}, {})
        t = path
        where = []
        for col, expr in q.items():
            if col in ("select", "order", "limit"):
                continue
            op, _, val = expr.partition(".")
            lit = "'" + val.replace("'", "''") + "'"
            if op == "gt":
                where.append("{}::text > {}".format(col, lit) if not val.lstrip("-").isdigit() else "{} > {}".format(col, val))
            elif op == "like":
                where.append("{} like {}".format(col, lit.replace("*", "%")))
            else:
                raise AssertionError("unexpected filter " + expr)
        w = (" where " + " and ".join(where)) if where else ""
        if "count=exact" in (hdr.get("prefer") or ""):
            n = self.src.q("select count(*) from public.{}{};".format(t, w))
            return _Resp([], {"Content-Range": "0-0/{}".format(n)})
        col, _, _ = q.get("order", "").partition(".")
        rows = json.loads(self.src.q("select coalesce(jsonb_agg(to_jsonb(x) order by x.{c}), '[]') from "
                                     "(select * from public.{t}{w} order by {c} limit {n}) x;".format(
                                         c=col, t=t, w=w, n=int(q.get("limit", 1000)))))
        return _Resp(rows, {})


class _Resp(object):
    def __init__(self, body, headers):
        self._b, self.headers, self.status = json.dumps(body).encode(), headers, 200

    def read(self, *a):
        return self._b

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def section_b2(src_port):
    """A valodi PostgrestSource (URL-epites, szurok, lapozas) a PostgREST
    szemantikajaval; es a vegtelen lapozas elleni vedelem."""
    print("\nB2. The real PostgrestSource against PostgREST semantics (literal filter values)")
    import urllib.request as ur
    fake = FakePostgrest(PgSource(src_port))
    saved_open, saved_page = ur.urlopen, B.PAGE
    ur.urlopen, B.PAGE = fake.urlopen, 7
    try:
        src = B.PostgrestSource("https://example.invalid", "test-key")
        m = B.cmd_export(SCRATCH / "b2.atbk", source=src, env={"BACKUP_PASSPHRASE": PP}, log=lambda *a: None)
        check("text primary key (ac_articles): 31 rows in pages of 7, no repeat", m["tables"]["ac_articles"]["rows"] == 31)
        check("integer primary key (ac_events): 29 rows", m["tables"]["ac_events"]["rows"] == 29)
        check("shared table filter (like.ac_*) honoured: 12 pipeline runs", m["tables"]["pipeline_runs"]["rows"] == 12)
        check("request count is bounded ({} requests)".format(fake.requests), fake.requests < 120)

        # Regresszio: az elso eles futas hibaja (idezett kulcs) -> a lapozas
        # helyben jar. A vedelemnek le kell allitania, nem vegtelen ciklus.
        fake2 = FakePostgrest(PgSource(src_port))
        ur.urlopen = fake2.urlopen
        orig_fetch = B.PostgrestSource.fetch

        def quoted_fetch(self, table, pk, after, limit):
            if after is not None and not isinstance(after, int):
                after = '"{}"'.format(after)
            return orig_fetch(self, table, pk, after, limit)
        B.PostgrestSource.fetch = quoted_fetch
        try:
            B.cmd_export(SCRATCH / "b2bad.atbk", source=B.PostgrestSource("https://example.invalid", "k"),
                         env={"BACKUP_PASSPHRASE": PP}, log=lambda *a: None)
            check("old quoted filter: export must stop", False)
        except B.BackupError as e:
            check("old quoted filter: stopped by the progress guard, not a runaway loop",
                  "did not advance" in str(e) and fake2.requests < 60, "{} requests".format(fake2.requests))
        finally:
            B.PostgrestSource.fetch = orig_fetch
        check("nothing written when the export stops", not (SCRATCH / "b2bad.atbk").exists())
    finally:
        ur.urlopen, B.PAGE = saved_open, saved_page


SEED = [
    "create table pipeline_runs (run_id bigint generated by default as identity primary key, script_name text, status text, "
    "started_at timestamptz default now(), finished_at timestamptz, duration_seconds numeric, items_processed int, "
    "error_message text, details jsonb, created_at timestamptz default now());",
]
DATA = [
    "insert into ac_countries(country_id,name,region,aliases) select 'c'||i, 'Country '||i||' ŐÜ', 'Region', '[\"x\",\"y\"]'::jsonb "
    "from generate_series(1,23) i;",
    "update ac_countries set region='{}' where country_id='c7';".format(MARK),
    "insert into ac_aircraft_types(type_id,name,category,aliases) values ('gripen','Saab JAS 39 Gripen','fighter','[\"JAS 39\"]'),"
    "('f-16','F-16','fighter',null);",
    "insert into ac_sources(source_id,source_name,rss_url,enabled) values ('ACS-0001','Defense News','https://x/rss',true),"
    "('ACS-0009','Militarnyi','https://y/feed',true);",
    "insert into ac_articles(article_id,source_id,title,url,publish_date,dedupe_hash,short_summary) select 'rss-'||lpad(i::text,4,'0'), "
    "'ACS-0009', 'Title '||i||' — “quoted”', 'https://y/'||i, date '2026-11-01' + (i % 10), 'h'||i, 'summary $tag$ '||i "
    "from generate_series(1,31) i;",
    "update ac_articles set short_summary='{}' where article_id='rss-0005';".format(MARK),
    "insert into ac_events(article_id,event_type,country_id,type_id,quantity,value_usd_m,event_date,summary,confidence,review_status,"
    "triage,created_at) select 'rss-'||lpad(i::text,4,'0'), 'order', 'c'||(1 + i % 20), case when i % 2 = 0 then 'gripen' else 'f-16' end, "
    "i, 12.34 + i, date '2026-11-03', 'Event '||i, 0.85, 'approved', '{\"triage_class\":\"routine\",\"score\":0.1}'::jsonb, "
    "timestamptz '2026-11-11 12:05:31.683931+00' from generate_series(1,29) i;",
    "insert into ac_reports(week_label,period_start,period_end,generated_at,payload) values "
    "('2026-W45','2026-10-28','2026-11-03','2026-11-04 12:00:00+00','{\"x\":1}'),"
    "('2026-W46','2026-11-04','2026-11-10','2026-11-11 12:45:00+00','{\"key_judgements\":[{\"id\":\"KJ-03\",\"text\":\"Gripen ŐÜ\",\"conf\":0.6}],"
    "\"command_brief_draft\":{\"revision\":3,\"status\":\"RELEASED\"},\"n\":12345678901,\"f\":0.1}');",
    "insert into ac_report_metrics(week_label,period_start,period_end,events_published,metrics) values ('2026-W46','2026-11-04','2026-11-10',60,'{\"a\":1}');",
    "insert into ac_fleets(country_id,type_id,fleet_status,quantity) values ('c1','gripen','active',14),('c2','f-16','on_order',12);",
    "insert into pipeline_runs(script_name,status,details) select 'ac_process_articles','success','{\"usage\":{\"schema\":\"usage_v2\"}}'::jsonb "
    "from generate_series(1,12);",
    "insert into pipeline_runs(script_name,status,details) values ('collect_rss','success','{\"other\":\"project\"}');",
]


def make_source(port, data_dir, extra_sql=()):
    T.start_pg(port, data_dir)
    for q in SEED:
        T.psql(port, q)
    ok, err = T.apply(port, T.manifest())
    if not ok:
        raise RuntimeError(err)
    T.psql(port, "alter table pipeline_runs drop constraint if exists pipeline_runs_script_name_check;")
    for q in DATA + list(extra_sql):
        ok, _, err = T.psql(port, q)
        if not ok:
            raise RuntimeError(err[:300])


def run_restore(backup, port):
    env = dict(os.environ, BACKUP_PASSPHRASE=PP, PGPASSWORD="x")
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "restore_check.py"), "--in", str(backup),
                        "--pg-host", "/tmp", "--pg-port", port, "--pg-user", "postgres", "--pg-db", "postgres"],
                       capture_output=True, text=True, env=env)
    return r.returncode, r.stdout + r.stderr


def section_a():
    print("\nA. Passphrase policy")
    for bad, why in (("", "empty"), ("correct horse battery staple", "human password"), ("ab" * 31, "62 hex"),
                     ("0" * 64, "not random"), ("0123456789" * 7, "too few distinct")):
        try:
            B.check_passphrase(bad)
            check("rejected: {}".format(why), False)
        except B.BackupError as e:
            check("rejected: {} (message does not echo it)".format(why), not bad or bad not in str(e))
    try:
        B.check_passphrase(PP)
        check("accepted: 64 random hex characters", True)
    except B.BackupError as e:
        check("accepted: 64 random hex characters", False, e)


def section_b_to_g():
    if not T.PGBIN:
        print("\n[skip] no local PostgreSQL — B–G skipped")
        return
    src_port, dst_port = "5481", "5482"
    print("\nB. Export from a source database (read-only interface, small pages)")
    make_source(src_port, "/tmp/pg_bk_src")
    out_dir = SCRATCH / "out"
    backup = out_dir / "aircraft-tracker-test.atbk"
    try:
        saved_page, B.PAGE = B.PAGE, 7
        import tempfile as tf
        saved = (tf.NamedTemporaryFile, tf.mkstemp, tf.TemporaryFile)
        def boom(*a, **k):
            raise AssertionError("temporary file used during export")
        tf.NamedTemporaryFile = tf.mkstemp = tf.TemporaryFile = boom
        try:
            m = B.cmd_export(backup, source=PgSource(src_port), env={"BACKUP_PASSPHRASE": PP}, log=lambda *a: None)
        finally:
            tf.NamedTemporaryFile, tf.mkstemp, tf.TemporaryFile = saved
            B.PAGE = saved_page
        files = sorted(p.name for p in out_dir.iterdir())
        check("only the encrypted file exists in the output folder (no plaintext, no .partial)", files == [backup.name], files)
        blob = backup.read_bytes()
        check("file starts with the ATBK1 header and carries no plaintext marker", blob.startswith(B.MAGIC) and not B.plaintext_markers(blob))
        check("marker value is not readable in the file", MARK.encode() not in blob)
        check("no temporary file was used (export works with temp files disabled)", True)
        check("keyset pagination: 31 articles in pages of 7", m["tables"]["ac_articles"]["rows"] == 31)
        check("shared table: only ac_* pipeline runs exported (12 of 13)", m["tables"]["pipeline_runs"]["rows"] == 12)
        check("manifest: counts before/after = exported rows",
              all(t["count_before"] == t["count_after"] == t["rows"] for t in m["tables"].values()))
        check("manifest: critical records (W46, max event id, ledger)",
              "2026-W46" in m["critical"]["report_weeks"] and m["critical"]["max_event_id"] == 29
              and "add_rh_review_audit.sql" in m["critical"]["migrations"])
        try:
            B.cmd_export(ROOT / "backup.atbk", source=PgSource(src_port), env={"BACKUP_PASSPHRASE": PP}, log=lambda *a: None)
            check("refuses to write inside the (public) repository", False)
        except B.BackupError:
            check("refuses to write inside the (public) repository", not (ROOT / "backup.atbk").exists())
        try:
            B.cmd_export(SCRATCH / "x.atbk", source=PgSource(src_port), env={"BACKUP_PASSPHRASE": "short"}, log=lambda *a: None)
            check("weak passphrase: export stops before reading anything", False)
        except B.BackupError:
            check("weak passphrase: export stops before reading anything, no file", not (SCRATCH / "x.atbk").exists())

        section_b2(src_port)

        print("\nC. Authenticated encryption")
        env_ok = {"BACKUP_PASSPHRASE": PP}
        check("check: encrypted, authenticated, self-consistent", B.cmd_check(backup, env_ok, log=lambda *a: None) is not None)
        for label, mutate in (("one ciphertext byte changed", lambda b: b[:-20] + bytes([b[-20] ^ 1]) + b[-19:]),
                              ("header (salt) changed", lambda b: b.replace(b'"salt":"', b'"salt":"A', 1)),
                              ("wrong passphrase", None)):
            bad = SCRATCH / "bad.atbk"
            bad.write_bytes(mutate(blob) if mutate else blob)
            try:
                B.cmd_check(bad, env_ok if mutate else {"BACKUP_PASSPHRASE": PP[::-1]}, log=lambda *a: None)
                check("rejected: {}".format(label), False)
            except B.BackupError:
                check("rejected: {}".format(label), True)
        plain = SCRATCH / "plain.atbk"
        plain.write_bytes(B.MAGIC + b'{"cipher":"AES-256-GCM","kdf":"scrypt"}\n' + B.pack({"x": 1}, {"ac_events": []}))
        check("pre-upload guard flags an unencrypted container", bool(B.plaintext_markers(plain.read_bytes())))

        print("\nD. Restore into an empty disposable PostgreSQL")
        T.start_pg(dst_port, "/tmp/pg_bk_dst")
        rc, out = run_restore(backup, dst_port)
        print("\n".join("     | " + l for l in out.splitlines() if l.startswith(("  FAIL", "  warn")) or "PASS" in l or "FAIL —" in l))
        check("restore_check PASS (migrations → restore → integrity → W46 drill)", rc == 0 and "PASS —" in out)
        for needle in ("W46 row identical to the backup again", "drill: the row was damaged",
                       "content digest matches", "no data-bearing column outside the migrations", "every weekly report present"):
            check("restore output includes: {}".format(needle), needle in out)
        check("F. no data value in the restore log (successful run)", MARK not in out and "Gripen" not in out)
        T.stop_pg("/tmp/pg_bk_dst")

        print("\nE. Schema drift detection")
        T.stop_pg("/tmp/pg_bk_src")
        make_source(src_port, "/tmp/pg_bk_src", extra_sql=[
            "alter table ac_events add column prod_only_note text;",
            "update ac_events set prod_only_note='note' where event_id=3;",
            "alter table ac_events add column prod_only_empty text;"])
        drift = SCRATCH / "drift.atbk"
        B.cmd_export(drift, source=PgSource(src_port), env={"BACKUP_PASSPHRASE": PP}, log=lambda *a: None)
        T.start_pg(dst_port, "/tmp/pg_bk_dst2")
        rc, out = run_restore(drift, dst_port)
        check("production column WITH data missing from migrations → FAIL", rc == 1 and "ac_events.prod_only_note" in out and "FAIL" in out)
        check("production column WITHOUT data → warning only", "warn ac_events.prod_only_empty" in out)
        check("restore still completed so the drift is the only failure",
              "all tables restored" in out and "W46 row identical to the backup again" in out)
        T.stop_pg("/tmp/pg_bk_dst2")

        print("\nF. Failing restore leaks nothing")
        T.stop_pg("/tmp/pg_bk_src")
        make_source(src_port, "/tmp/pg_bk_src", extra_sql=[
            "alter table ac_countries alter column name drop not null;",
            "update ac_countries set name=null, aliases='[\"{}\"]' where country_id='c3';".format(MARK)])
        leak = SCRATCH / "leak.atbk"
        B.cmd_export(leak, source=PgSource(src_port), env={"BACKUP_PASSPHRASE": PP}, log=lambda *a: None)
        T.start_pg(dst_port, "/tmp/pg_bk_dst3")
        rc, out = run_restore(leak, dst_port)
        check("a row violating a NOT NULL constraint makes the restore FAIL", rc == 1 and "all tables restored" in out)
        check("the error line is kept, the row content is not", "not-null" in out.lower() or "null value" in out.lower(), "")
        check("no data value in the restore log (failed run)", MARK not in out and "Country 3" not in out)

        print("\nG. Safety: never production, never a non-empty database")
        import restore_check as R
        for host in ("db.abcdefgh.supabase.co", "10.0.0.5", "aircraft.example.com"):
            try:
                R.Pg(host, "5432", "postgres", "postgres")
                check("refused non-local target {}".format(host), False)
            except B.BackupError:
                check("refused non-local target {}".format(host), True)
        rc, out = run_restore(backup, dst_port)   # dst3 is not empty any more
        check("refused a non-empty target database before restoring", rc == 1 and "not empty" in out)
        T.stop_pg("/tmp/pg_bk_dst3")

        sql = B.row_restore_sql(*B.load(backup, env_ok)[1:], "ac_reports", "week_label", "2026-W46")
        check("emit-row-sql: one upsert for ac_reports week_label=2026-W46",
              sql.startswith("insert into public.ac_reports") and "on conflict (week_label) do update" in sql)
    finally:
        T.stop_pg("/tmp/pg_bk_src")


if __name__ == "__main__":
    section_a()
    section_b_to_g()
    print("\n{}".format("FAIL: " + "; ".join(FAILS) if FAILS else "PASS — backup and restore"))
    sys.exit(1 if FAILS else 0)
