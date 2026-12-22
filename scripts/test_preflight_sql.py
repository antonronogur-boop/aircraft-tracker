# -*- coding: utf-8 -*-
"""The read-only production preflight (scripts/sql/preflight_security_readonly.sql)
is tested on a local PostgreSQL that emulates Supabase's roles and default
privileges, with every migration applied — and with deliberately planted
faults, to prove the preflight SEES them:
  * a table without RLS that anon can write  → CRITICAL
  * a SECURITY DEFINER function anon can run → CRITICAL
and that the S1 functions are reported OK (service_role only, fixed path).
It also checks the preflight writes nothing (row/size counts unchanged)."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_migrations as T  # noqa: E402

PORT, DATA = "5492", "/tmp/pg_preflight"
SQL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sql", "preflight_security_readonly.sql")
FAILS = []


def check(label, ok, extra=""):
    print("  {} {}{}".format("ok  " if ok else "FAIL", label, "  — " + str(extra)[:200] if extra else ""))
    if not ok:
        FAILS.append(label)


def run(sql):
    with tempfile.NamedTemporaryFile("w", suffix=".sql", delete=False, dir="/tmp") as fh:
        fh.write(sql)
        name = fh.name
    T.sh("chmod 644 {}".format(name))
    return T.psql(PORT, f=name)


def rows(out):
    return [tuple(l.split("|")) for l in out.splitlines() if l.count("|") == 3]


def main():
    if not T.PGBIN:
        print("[skip] no local PostgreSQL")
        return 0
    T.start_pg(PORT, DATA)
    try:
        T.base_tables(PORT)
        run("create role anon nologin; create role authenticated nologin; create role service_role nologin bypassrls; "
            "grant usage on schema public to anon, authenticated, service_role; "
            "alter default privileges in schema public grant all on tables to anon, authenticated, service_role; "
            "alter default privileges in schema public grant all on functions to anon, authenticated, service_role; "
            "alter default privileges in schema public grant all on sequences to anon, authenticated, service_role;")
        leg = open(os.path.join(os.path.dirname(SQL), "preflight_s1_legacy_readonly.sql")).read()
        ok, err = T.apply(PORT, [f for f in T.manifest() if "rh_s1" not in f])
        check("migrations up to (not incl.) S1 apply", ok, err)
        ok, out, err = run(leg)
        check("legacy preflight BEFORE migration 1 runs (the table does not exist yet)",
              ok and out.strip().endswith("migration 1 not applied"), out or err)
        ok, out, err = run(open(SQL).read())
        check("security preflight BEFORE migration 1 runs", ok, err)
        ok, err = T.apply(PORT, T.manifest())
        check("all migrations apply", ok, err)

        print("\nclean state (repository migrations only)")
        sql = open(SQL).read()
        ok, out, err = run(sql)
        check("preflight runs", ok, err)
        r = rows(out)
        crit = [x for x in r if x[3] == "CRITICAL"]
        check("no CRITICAL finding for the repository schema", not crit, crit)
        s1 = [x for x in r if x[0] == "C function" and x[1].startswith(("ac_fleet_apply_event", "ac_fleet_revert", "ac_fleet_correct"))]
        check("the three S1 functions are listed, OK, executable by service_role only",
              len(s1) == 3 and all(x[3] == "OK" and x[2].endswith("execute: service_role") for x in s1), s1)
        check("TRUNCATE by the API roles is reported (RLS does not cover it)", any(x[0] == "B truncate" for x in r))
        check("a table without RLS (pipeline_runs here) is reported", any(x[0] == "G rls off" and x[1] == "pipeline_runs" for x in r))

        ok, out, err = run(leg)
        check("the legacy preflight AFTER migration 1 reads the boundary", ok and out.count("|") == 6 and "T" in out.split("|")[-1], out or err)

        print("\nplanted faults")
        before = run("select count(*), sum(n_tup_ins + n_tup_upd + n_tup_del) from pg_stat_user_tables;")[1]
        run("create table zz_open(id int); "
            "create function zz_definer() returns void language plpgsql security definer as $$ begin end $$;")
        ok, out, err = run(sql)
        r = rows(out)
        check("anon-writable table without RLS → CRITICAL",
              any(x[0] == "A table write" and x[1] == "zz_open" and x[3] == "CRITICAL" and x[2].startswith("anon") for x in r))
        check("SECURITY DEFINER callable by anon → CRITICAL",
              any(x[0] == "C function" and x[1].startswith("zz_definer") and x[3] == "CRITICAL" for x in r))
        check("CRITICAL rows are sorted first", r and r[0][3] == "CRITICAL")
        run("create policy zz_ins on ac_events for insert to anon with check (true);")
        ok, out, err = run(sql)
        check("an RLS policy that lets anon INSERT → CRITICAL",
              any(x[1] == "ac_events" and x[3] == "CRITICAL" and "zz_ins" in x[2] for x in rows(out)))
        after = run("select count(*), sum(n_tup_ins + n_tup_upd + n_tup_del) from pg_stat_user_tables;")[1]
        check("the preflight itself wrote nothing (only the planted DDL changed the catalogue)",
              before.split("|")[1] == after.split("|")[1], "{} → {}".format(before, after))
        import re
        code = re.sub(r"'(?:[^']|'')*'", "''", T.strip_comments(sql)).lower()
        stmts = [x for x in code.split(";") if x.strip()]
        check("the preflight is ONE statement, a WITH … SELECT, with no DML / DDL keyword outside strings and comments",
              len(stmts) == 1 and stmts[0].strip().startswith("with ")
              and not re.search(r"\b(insert|update|delete|drop|alter|create|grant|revoke|truncate|copy|call|do)\b", code), stmts[0][:80] if stmts else "")
    finally:
        T.stop_pg(DATA)
    print("\n{} — production preflight SQL ({} failure(s))".format("PASS" if not FAILS else "FAIL", len(FAILS)))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
