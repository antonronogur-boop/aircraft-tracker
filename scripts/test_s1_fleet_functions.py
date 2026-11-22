# -*- coding: utf-8 -*-
"""RH S1 — the ORBAT write functions on a real, disposable PostgreSQL.

Every refusal the S0b audit showed to be necessary is exercised against the
real plpgsql functions (supabase/add_rh_s1_fleet_applications.sql) and the
write lock (supabase/add_rh_s1_fleet_write_lock.sql):

  E  invariants   future-dated, pending, undated, first flight / production
                  milestone, order without a contract stage
  D  duplicates   same event, same fact within 45 days, same source statement,
                  same article
  V  variants     a family-level row never mixes variant families (Gripen C/D
                  vs E/F)
  Q  quantities   a delivery needs an outstanding order; a loss / retirement
                  never silently floors at zero
  T  atomicity    a failure half-way leaves NOTHING behind
  R  revert       exact restore; refuses after a later change; once only
  C  correction   reason + source URL mandatory; optimistic value check
  L  log          append-only, immutable
  W  write lock   service_role / anon cannot write ac_fleets directly; only the
                  server role may execute the functions

Run: python scripts/test_s1_fleet_functions.py   (needs a local PostgreSQL;
skips with a notice when there is none). Never touches any real database.
"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_migrations as T  # noqa: E402

check = T.check
PORT, DATA = "5481", "/tmp/pg_s1_fleet"


def run(sql):
    """Run SQL from a file (no shell quoting); returns (ok, stdout, stderr)."""
    with tempfile.NamedTemporaryFile("w", suffix=".sql", delete=False, dir="/tmp") as fh:
        fh.write(sql)
        name = fh.name
    T.sh("chmod 644 {}".format(name))
    return T.psql(PORT, f=name)


def val(sql):
    ok, out, err = run(sql)
    return out if ok else "ERR:" + err.strip()[:300]


def refused(label, sql, code):
    ok, _, err = run(sql)
    check(label, (not ok) and code in err, err.strip().splitlines()[-1][:160] if err.strip() else "accepted")


def apply_ev(eid, decision='{"variant_family": null}'):
    return "select ac_fleet_apply_event({}, 'Test Analyst', '{}'::jsonb);".format(eid, decision)


SEED = """
insert into ac_countries(country_id,name,region) values
 ('ukr','Ukraine','Eastern Europe'),('aus','Australia','Oceania'),('can','Canada','North America'),
 ('pol','Poland','Eastern Europe'),('usa','United States','North America');
insert into ac_aircraft_types(type_id,name,category) values
 ('gripen','Saab JAS 39 Gripen','fighter'),('ah-64','AH-64 Apache','helicopter'),
 ('f-35','F-35','fighter'),('fa-50','FA-50','fighter'),('f-22','F-22','fighter');
insert into ac_sources(source_id,source_name) values ('ACS-T','Test source');
insert into ac_articles(article_id,source_id,title,url,publish_date,dedupe_hash) values
 ('a1','ACS-T','t1','https://x/1','2026-11-01','h1'),('a2','ACS-T','t2','https://x/2','2026-11-02','h2'),
 ('a3','ACS-T','t3','https://x/3','2026-11-03','h3'),('a4','ACS-T','t4','https://x/4','2026-11-04','h4'),
 ('a5','ACS-T','t5','https://x/5','2026-11-05','h5');
insert into ac_fleets(country_id,type_id,fleet_status,quantity,source_note,as_of) values
 ('aus','ah-64','active',6,'[baseline] verified','2026-08-02'),('aus','ah-64','on_order',23,'[baseline] verified','2026-08-02'),
 ('ukr','gripen','on_order',16,'[baseline]','2026-07-01'),
 ('can','f-35','on_order',16,'[baseline]','2026-07-01'),
 ('usa','f-22','active',185,'[baseline]','2026-07-01'),
 ('pol','fa-50','active',12,'[baseline]','2026-07-01'),('pol','fa-50','on_order',36,'[baseline]','2026-07-01');
-- event_id is identity: insert in a fixed order and read the ids back by summary
insert into ac_events(article_id,event_type,country_id,type_id,quantity,event_date,summary,review_status,lifecycle_stage) values
 ('a1','delivery','ukr','gripen',16,'2027-01-01','E1 expected C/D delivery Jan 2027','approved','delivery'),
 ('a1','delivery','aus','ah-64',2,'2026-11-02','E2 pending delivery','pending','delivery'),
 ('a2','delivery','can','f-35',88,'2026-09-23','E3 first flight booked as delivery','approved','production'),
 ('a2','order','pol','fa-50',36,'2022-01-01','E4 order without contract stage','approved','selection'),
 ('a3','delivery','aus','ah-64',2,'2026-11-02','E5 AUS 7th and 8th AH-64E received','approved','delivery'),
 ('a4','delivery','aus','ah-64',2,'2026-11-10','E6 same delivery reported again','approved','delivery'),
 ('a3','delivery','aus','ah-64',3,'2026-10-01','E7 same article other qty','approved','delivery'),
 ('a5','delivery','can','f-35',20,'2026-10-16','E8 delivery larger than the order','approved','delivery'),
 ('a5','retirement','usa','f-22',186,'2026-10-21','E9 F-22 retirement larger than fleet','approved','retirement'),
 ('a4','delivery','ukr','gripen',16,null,'E10 undated delivery','approved','delivery'),
 ('a1','order','ukr','gripen',4,'2026-10-01','E11 Gripen E/F order (variant ef)','approved','contract_signed'),
 ('a2','delivery','ukr','gripen',4,'2026-11-01','E12 Gripen C/D delivery (variant cd)','approved','delivery'),
 ('a5','delivery','pol','fa-50',2,'2026-11-05','E13 FA-50PL delivery','approved','delivery'),
 ('a4','order','can','f-35',10,'2026-10-20','E14 order, origin X','approved','contract_signed'),
 ('a3','order','can','f-35',12,'2026-10-25','E15 other order, same origin X','approved','contract_signed');
"""


def eid(tag):
    return val("select event_id from ac_events where summary like '{} %';".format(tag))


def main():
    if not T.PGBIN:
        print("[skip] no local PostgreSQL — S1 fleet-function tests skipped")
        return 0
    T.start_pg(PORT, DATA)
    try:
        T.base_tables(PORT)
        # Supabase roles first, so the grants / revokes of the migrations apply.
        run("create role anon nologin; create role authenticated nologin; create role service_role nologin bypassrls;")
        ok, err = T.apply(PORT, T.manifest())
        check("all migrations apply (incl. S1 log + write lock)", ok, err)
        ok, err = T.apply(PORT, T.manifest())
        check("idempotent: second full run succeeds", ok, err)
        run("grant usage on schema public to anon, authenticated, service_role; "
            "grant select on all tables in schema public to anon, authenticated, service_role;")
        ok, _, err = run(SEED)
        check("seed", ok, err[:200])
        snap = "select string_agg(country_id||'/'||type_id||'/'||fleet_status||'='||quantity, ' ' order by fleet_id) from ac_fleets;"
        base = val(snap)

        print("\nE. invariants — nothing that has not happened can change the inventory")
        refused("future-dated expected delivery (UKR Gripen C/D 2027) refused", apply_ev(eid("E1")), "S1-E06")
        refused("pending event refused", apply_ev(eid("E2")), "S1-E02")
        refused("production milestone / first flight booked as delivery refused", apply_ev(eid("E3")), "S1-E07")
        refused("order whose stage is not contract_signed refused", apply_ev(eid("E4")), "S1-E07")
        refused("undated delivery refused", apply_ev(eid("E10")), "S1-E05")
        check("no refused call changed any fleet row", val(snap) == base)
        check("no refused call wrote a log row", val("select count(*) from ac_fleet_applications;") == "0")

        print("\nQ. quantities")
        refused("delivery larger than the outstanding order refused", apply_ev(eid("E8")), "S1-Q01")
        refused("retirement larger than the active fleet refused (no floor at 0)", apply_ev(eid("E9")), "S1-Q02")

        print("\nApply — a real, executed delivery")
        out = val(apply_ev(eid("E5")))
        check("valid delivery applied", out.startswith("{") and '"ok": true' in out, out[:160])
        check("AUS AH-64: active 6 -> 8, on order 23 -> 21",
              val("select string_agg(fleet_status||'='||quantity, ',' order by fleet_status) from ac_fleets where country_id='aus' and type_id='ah-64';")
              == "active=8,on_order=21")
        log = val("select string_agg(fleet_status||':'||quantity_before||'->'||quantity_after||':'||actor||':'||event_id, ' ' order by fleet_status) "
                  "from ac_fleet_applications where kind='event_apply';")
        check("log: before / after / actor / event for both rows", "active:6->8:Test Analyst" in log and "on_order:23->21:Test Analyst" in log, log)
        check("log: both rows in one change group",
              val("select count(distinct apply_group) from ac_fleet_applications where kind='event_apply';") == "1")
        check("fleet row carries the change group in its source note",
              val("select count(*) from ac_fleets where country_id='aus' and source_note like '[S1 apply %';") == "2")

        print("\nD. duplicates — the same real-world change cannot be applied twice")
        refused("same event again refused", apply_ev(eid("E5")), "S1-D01")
        refused("same fact from another article (same qty, 8 days later) refused", apply_ev(eid("E6")), "S1-D02")
        refused("same article, different quantity refused", apply_ev(eid("E7")), "S1-D04")
        out = val(apply_ev(eid("E14"), '{"variant_family": null, "origin_key": "rcaf-statement-2026-10-20"}'))
        check("order with an origin key applied", '"ok": true' in out, out[:120])
        refused("another event with the same source statement refused",
                apply_ev(eid("E15"), '{"variant_family": null, "origin_key": "rcaf-statement-2026-10-20"}'), "S1-D03")

        print("\nV. variants — Gripen E/F and C/D never merge on a family-level row")
        out = val(apply_ev(eid("E11"), '{"variant_family": "gripen-ef"}'))
        check("Gripen E/F order applied with its variant family", '"ok": true' in out, out[:120])
        refused("Gripen C/D delivery on the same family-level rows refused",
                apply_ev(eid("E12"), '{"variant_family": "gripen-cd"}'), "S1-V01")
        refused("a variant-less change on a row that already carries a variant refused",
                apply_ev(eid("E12"), '{"variant_family": null}'), "S1-V01")

        print("\nT. atomicity — a failure half-way leaves nothing behind")
        run("create or replace function t_fail() returns trigger language plpgsql as $f$ begin "
            "if new.fleet_status = 'on_order' and new.country_id = 'pol' then raise exception 'injected failure'; end if; "
            "return new; end $f$; create trigger t_fail before update on ac_fleets for each row execute function t_fail();")
        before = val(snap)
        nlog = val("select count(*) from ac_fleet_applications;")
        ok, _, err = run(apply_ev(eid("E13")))
        check("injected failure on the second row aborts the call", (not ok) and "injected failure" in err)
        check("…the first row (active) is unchanged", val(snap) == before)
        check("…and no log row was written", val("select count(*) from ac_fleet_applications;") == nlog)
        run("drop trigger t_fail on ac_fleets;")

        print("\nR. revert")
        grp = val("select apply_group from ac_fleet_applications where kind='event_apply' and country_id='aus' limit 1;")
        refused("revert without a reason refused", "select ac_fleet_revert('{}', 'Test Analyst', 'x');".format(grp), "S1-R03")
        out = val("select ac_fleet_revert('{}', 'Test Analyst', 'test: undo the AH-64 delivery');".format(grp))
        check("revert applied", '"ok": true' in out, out[:120])
        check("AUS AH-64 back to exactly 6 / 23 with the old source note",
              val("select string_agg(fleet_status||'='||quantity||'|'||source_note, ',' order by fleet_status) from ac_fleets "
                  "where country_id='aus' and type_id='ah-64';") == "active=6|[baseline] verified,on_order=23|[baseline] verified")
        check("originals marked reverted, revert rows logged",
              val("select count(*) from ac_fleet_applications where apply_group='{}' and reverted_at is not null;".format(grp)) == "2"
              and val("select count(*) from ac_fleet_applications where kind='revert' and reverts_group='{}';".format(grp)) == "2")
        refused("second revert of the same group refused", "select ac_fleet_revert('{}', 'Test Analyst', 'test: undo again please');".format(grp), "S1-R01")
        out = val(apply_ev(eid("E5")))
        check("after a revert the event can be applied again (deliberately)", '"ok": true' in out, out[:120])
        grp2 = val("select apply_group from ac_fleet_applications where kind='event_apply' and country_id='aus' and reverted_at is null limit 1;")
        run("alter table ac_fleets disable trigger all; update ac_fleets set quantity = 9 where country_id='aus' and fleet_status='active'; "
            "alter table ac_fleets enable trigger all;")
        refused("revert refused when the row changed afterwards", "select ac_fleet_revert('{}', 'Test Analyst', 'test: later change exists');".format(grp2), "S1-R02")

        print("\nC. correction (C2 / C3 path)")
        refused("correction without a source URL refused",
                "select ac_fleet_correct('usa','f-22','active',185,183,'Test Analyst','test correction without a source url','{}'::jsonb);", "S1-C01")
        refused("correction with a stale expected value refused",
                "select ac_fleet_correct('usa','f-22','active',100,183,'Test Analyst','test correction with stale value', "
                "'{\"sources\":[{\"url\":\"https://example.org/f22\"}]}'::jsonb);", "S1-C03")
        out = val("select ac_fleet_correct('ukr','gripen','active',null,0,'Test Analyst','S0b: expected C/D delivery had been booked as active', "
                  "'{\"sources\":[{\"url\":\"https://example.org/riksdag-fiu47\"}]}'::jsonb);")
        check("correction creates a missing row with an explicit value", '"ok": true' in out, out[:120])
        out = val("select ac_fleet_correct('usa','f-22','active',185,183,'Test Analyst','test: corrected per USAF fact sheet', "
                  "'{\"sources\":[{\"url\":\"https://example.org/f22\"}]}'::jsonb);")
        check("correction with reason + source applied", '"ok": true' in out and val(
            "select quantity from ac_fleets where country_id='usa' and type_id='f-22' and fleet_status='active';") == "183")
        cg = val("select apply_group from ac_fleet_applications where kind='correction' and type_id='f-22';")
        out = val("select ac_fleet_revert('{}', 'Test Analyst', 'test: undo the correction');".format(cg))
        check("a correction is revertible", '"ok": true' in out and val(
            "select quantity from ac_fleets where country_id='usa' and type_id='f-22' and fleet_status='active';") == "185")

        print("\nL. log is append-only")
        refused("deleting a log row refused", "delete from ac_fleet_applications where application_id = 1;", "S1-L01")
        refused("editing a log row refused", "update ac_fleet_applications set reason = 'x' where application_id = 1;", "S1-L02")

        print("\nW. write lock")
        refused("service_role cannot UPDATE ac_fleets directly",
                "set role service_role; update ac_fleets set quantity = 1 where country_id='usa';", "permission denied")
        refused("service_role cannot INSERT ac_fleets directly",
                "set role service_role; insert into ac_fleets(country_id,type_id,fleet_status,quantity) values ('usa','f-35','retired',1);",
                "permission denied")
        refused("service_role cannot DELETE ac_fleets directly",
                "set role service_role; delete from ac_fleets where country_id='usa';", "permission denied")
        refused("service_role cannot write the log directly",
                "set role service_role; insert into ac_fleet_applications(apply_group,kind,fleet_id,country_id,type_id,fleet_status,"
                "quantity_before,quantity_after,reason,actor) values (gen_random_uuid(),'correction',1,'x','y','active',0,1,'r','a');",
                "permission denied")
        refused("anon cannot execute the write functions",
                "set role anon; " + apply_ev(eid("E13")), "permission denied")
        ok, out, err = run("set role service_role; select ac_fleet_correct('pol','fa-50','active',12,12,'Test Analyst',"
                           "'service role path check, no value change', '{\"sources\":[{\"url\":\"https://example.org/x\"}]}'::jsonb);")
        check("service_role CAN change fleets through the logged function", ok and '"ok": true' in out, err[:160])
        check("reads still work for anon",
              val("set role anon; select count(*) > 0 from ac_fleets;") == "t")
    finally:
        T.stop_pg(DATA)
    print("\n{} failure(s)".format(len(T.FAILS)))
    return 1 if T.FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
