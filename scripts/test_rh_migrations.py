# -*- coding: utf-8 -*-
"""Reliability Hardening migraciok ellenorzese valodi PostgreSQL-en.

Minden RH-migracio kulon, kis fajl (logikai egysegenkent). Erre mindegyikre:
  A. STATIKUS: additiv es idempotens (nincs drop / delete / truncate /
     rename / tipusvaltas / update); minden add column "if not exists";
     szerepel a supabase/migrations.txt-ben; beirja magat a naploba.
  B. FRISS adatbazis: a teljes sorrend ketszer egymas utan lefut.
  C. MEGLEVO adatbazis: az RH elotti allapot + adat, majd az RH-migracio
     ketszer — minden meglevo sor valtozatlan, az uj oszlopok NULL-ok.
  D. NAPLO: ac_schema_migrations pontosan egy sort tart fajlonkent.

Futtatas: python scripts/test_rh_migrations.py   (helyi postgres kell; ha
nincs, az SQL-szintu resz kimarad es ezt kiirja)
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_migrations as T  # noqa: E402  (a meglevo PostgreSQL-segedek)

ROOT = T.ROOT
# fajl -> (uj oszlopok az ac_events-en, tipus)
RH = {
    "add_rh_review_audit.sql": {"reviewed_by": "text",
                                "reviewed_at": "timestamp with time zone"},
    "add_rh_observability.sql": {},
    "add_rh_s1_fleet_applications.sql": {},
    "add_rh_s1_fleet_write_lock.sql": {},
}
# Az egyetlen engedelyezett "drop": a megosztott pipeline_runs whitelist-
# CHECK ujraepitese (CHECK nem modosithato helyben; ugyanaz a minta, mint az
# add_programme_layer.sql 7. pontjaban). Az engedelyezett halmaz csak bovul.
ALLOWED_DROP = {
    "add_rh_observability.sql": ["drop constraint if exists pipeline_runs_script_name_check"],
    # S1: the immutability trigger fires on update/delete (it REFUSES them),
    # and the write lock revokes those privileges — neither changes data.
    "add_rh_s1_fleet_applications.sql": ["before update or delete on ac_fleet_applications",
                                         "revoke insert, update, delete, truncate, references, trigger on ac_fleet_applications",
                                         "revoke insert, update, delete, truncate, references, trigger on ac_fleet_settings"],
    "add_rh_s1_fleet_write_lock.sql": ["revoke insert, update, delete, truncate on"],
}
# Function bodies ($fn$ ... $fn$) are runtime code, not migration DDL: the S1
# write functions update ac_fleets by design (logged, transactional). They are
# tested separately in scripts/test_s1_fleet_functions.py.
FN_BODY = re.compile(r"\$fn\$.*?\$fn\$", re.S)
check = T.check


def static(name):
    print("\nA. {} — additive, idempotent (static)".format(name))
    raw = (ROOT / "supabase" / name).read_text(encoding="utf-8")
    sql = FN_BODY.sub("", T.strip_comments(raw)).lower()
    for ok_stmt in ALLOWED_DROP.get(name, []):
        sql = sql.replace(ok_stmt, "")
    bad = re.findall(r"\b(drop|delete|truncate|rename|alter\s+column|"
                     r"update\s+\w+\s+set)\b", sql)
    check("no drop / delete / truncate / rename / type change / update",
          not bad, ", ".join(bad))
    adds = re.findall(r"add column (\w+ )?", sql)
    check("every add column is 'if not exists'",
          all(a.strip() == "if" for a in adds) and (bool(adds) or not RH[name]))
    check("every create table is 'if not exists'",
          all(m == "if" for m in re.findall(r"create table (\w+)", sql)))
    check("listed in supabase/migrations.txt (apply order)",
          name in T.manifest())
    check("records itself in ac_schema_migrations",
          "'{}'".format(name) in sql and "on conflict" in sql)


def sql_level():
    if not T.PGBIN:
        print("\n[skip] no local PostgreSQL — SQL-level checks skipped")
        return
    files = T.manifest()
    print("\nB. Fresh database: full migration order, twice")
    port, data = "5468", "/tmp/pg_rh_fresh"
    T.start_pg(port, data)
    try:
        T.base_tables(port)
        ok, err = T.apply(port, files)
        check("fresh: all {} migrations apply".format(len(files)), ok, err)
        ok, err = T.apply(port, files)
        check("idempotent: second full run succeeds", ok, err)
        for name, cols in RH.items():
            for col, typ in cols.items():
                _, got, _ = T.psql(port, "select data_type||'/'||is_nullable "
                                         "from information_schema.columns "
                                         "where table_name='ac_events' and "
                                         "column_name='{}';".format(col))
                check("ac_events.{} is {} and nullable".format(col, typ),
                      got == typ + "/YES", got)
            _, n, _ = T.psql(port, "select count(*) from ac_schema_migrations "
                                   "where name='{}';".format(name))
            check("ledger holds exactly one row for {}".format(name),
                  n == "1", n)
        _, pol, _ = T.psql(port, "select count(*) from pg_policies where "
                                 "tablename='ac_schema_migrations' and "
                                 "cmd='SELECT';")
        check("ledger has exactly one read policy and no write policy",
              pol == "1", pol)
        _, wpol, _ = T.psql(port, "select count(*) from pg_policies where "
                                  "tablename like 'ac\\_%' and cmd <> 'SELECT';")
        check("no ac_ table has an INSERT / UPDATE / DELETE policy "
              "(anon key cannot write)", wpol == "0", wpol)
    finally:
        T.stop_pg(data)

    print("\nC. Existing database: data in place, then the RH migrations")
    port, data = "5469", "/tmp/pg_rh_existing"
    T.start_pg(port, data)
    try:
        T.base_tables(port)
        ok, err = T.apply(port, files[:min(files.index(f) for f in RH)])
        check("existing: pre-RH migrations apply", ok, err)
        seed = [
            "insert into ac_countries(country_id,name,region) values "
            "('pol','Poland','Eastern Europe'),('srb','Serbia','Balkans');",
            "insert into ac_aircraft_types(type_id,name,category) values "
            "('fa-50','KAI FA-50','fighter'),('rafale','Dassault Rafale',"
            "'fighter');",
            "insert into ac_sources(source_id,source_name) values "
            "('ACS-0001','Defense News');",
            "insert into ac_articles(article_id,source_id,title,url,"
            "publish_date,dedupe_hash) values ('a1','ACS-0001','FA-50 duty',"
            "'https://x/1','2026-10-03','h1');",
            "insert into ac_events(article_id,event_type,country_id,type_id,"
            "quantity,event_date,summary,review_status) values "
            "('a1','delivery','pol','fa-50',12,'2026-10-02','FA-50 duty',"
            "'approved'),('a1','delivery','srb','rafale',2,'2026-11-05',"
            "'Rafale','pending'),('a1','order','pol','fa-50',36,"
            "'2026-09-01','FA-50 order','rejected');",
        ]
        for q in seed:
            ok, _, err = T.psql(port, q)
            if not ok:
                check("seed existing data", False, err[:200])
                return
        snap = ("select md5(string_agg(event_id::text||event_type||"
                "coalesce(country_id,'')||coalesce(quantity::text,'')||"
                "summary||review_status, ',' order by event_id)) from "
                "ac_events;")
        _, before, _ = T.psql(port, snap)
        for name, cols in RH.items():
            ok, err = T.apply(port, [name])
            check("{} applies on an existing database".format(name), ok, err)
            ok, err = T.apply(port, [name])
            check("… and again (idempotent)", ok, err)
            for col in cols:
                _, nulls, _ = T.psql(port, "select count(*) from ac_events "
                                           "where {} is not null;".format(col))
                check("no back-fill: {} is NULL on every existing row".format(
                    col), nulls == "0", nulls)
            _, n, _ = T.psql(port, "select count(*) from ac_schema_migrations "
                                   "where name='{}';".format(name))
            check("ledger: one row after two runs", n == "1", n)
        _, after, _ = T.psql(port, snap)
        _, cnt, _ = T.psql(port, "select count(*) from ac_events;")
        check("existing rows unchanged (count 3, content checksum)",
              before == after and bool(before) and cnt == "3", cnt)
        ok, _, err = T.psql(port, "update ac_events set reviewed_by='Test "
                                  "Reviewer', reviewed_at=now() where "
                                  "summary='Rafale';")
        check("the review audit columns are writable by the service role",
              ok, err[:120])
    finally:
        T.stop_pg(data)


def observability():
    """add_rh_observability.sql: a megosztott pipeline_runs CHECK bovitese."""
    if not T.PGBIN:
        return
    print("\nD. add_rh_observability.sql — shared pipeline_runs CHECK only grows")
    port, data = "5471", "/tmp/pg_rh_obs"
    T.start_pg(port, data)
    try:
        T.base_tables(port)
        ok, err = T.apply(port, [f for f in T.manifest() if f != "add_rh_observability.sql"])
        check("pre-RH-06 migrations apply", ok, err)
        # A megosztott tabla: mas projektek nevei + egy mar kibovitett CHECK.
        T.psql(port, "insert into pipeline_runs(script_name,status) values "
                     "('collect_rss','success'),('ac_process_articles','success'),"
                     "('bm_weekly_digest','success');")
        T.psql(port, "alter table pipeline_runs drop constraint if exists pipeline_runs_script_name_check; "
                     "insert into pipeline_runs(script_name,status) values ('zz_other_project','success'); "
                     "alter table pipeline_runs add constraint pipeline_runs_script_name_check "
                     "check (script_name in ('collect_rss','ac_process_articles','bm_weekly_digest',"
                     "'zz_other_project','zz_allowed_but_unused'));")
        _, before, _ = T.psql(port, "select md5(string_agg(run_id::text||script_name||status, ',' order by run_id)) from pipeline_runs;")
        ok, _, err = T.psql(port, "insert into pipeline_runs(script_name,status) values ('ac_validate_relevance_gate','running');")
        check("before: the new run name is rejected by the CHECK", not ok)
        for i in (1, 2):
            ok, err = T.apply(port, ["add_rh_observability.sql"])
            check("migration applies (run {})".format(i), ok, err)
        for name in ("ac_validate_relevance_gate", "ac_backfill_command_brief", "collect_rss",
                     "bm_weekly_digest", "zz_other_project", "zz_allowed_but_unused", "ac_weekly_report"):
            ok, _, err = T.psql(port, "begin; insert into pipeline_runs(script_name,status) values ('{}','x'); rollback;".format(name))
            check("after: '{}' allowed".format(name), ok, err[:100])
        ok, _, _ = T.psql(port, "begin; insert into pipeline_runs(script_name,status) values ('not_a_known_name','x'); rollback;")
        check("after: an unknown name is still rejected (constraint kept)", not ok)
        _, after, _ = T.psql(port, "select md5(string_agg(run_id::text||script_name||status, ',' order by run_id)) from pipeline_runs;")
        check("existing pipeline_runs rows unchanged", before == after and bool(before))
        _, n, _ = T.psql(port, "select count(*) from ac_schema_migrations where name='add_rh_observability.sql';")
        check("ledger: one row", n == "1", n)
    finally:
        T.stop_pg(data)
    port, data = "5472", "/tmp/pg_rh_obs2"
    T.start_pg(port, data)
    try:
        T.psql(port, "create table pipeline_runs (run_id bigint primary key, script_name text, status text);")
        ok, err = T.apply(port, T.manifest())
        check("empty pipeline_runs (as in a disposable restore DB): all migrations apply", ok, err)
    finally:
        T.stop_pg(data)


if __name__ == "__main__":
    for f in RH:
        static(f)
    sql_level()
    observability()
    print("\n{}".format("FAIL: " + "; ".join(T.FAILS) if T.FAILS
                        else "PASS — RH migrations"))
    sys.exit(1 if T.FAILS else 0)
