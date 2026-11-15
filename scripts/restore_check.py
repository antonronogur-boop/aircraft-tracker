# -*- coding: utf-8 -*-
"""VISSZAALLITASI PROBA (RH-06): migraciok → ures, eldobhato PostgreSQL →
visszatoltes → integritas-ellenorzes.

  BACKUP_PASSPHRASE=… PGPASSWORD=… python scripts/restore_check.py --in <fajl.atbk> \\
      --pg-host 127.0.0.1 --pg-port 5432 --pg-user postgres [--pg-db postgres]

SOHA NEM IR AZ ELES ADATBAZISBA: csak helyi cel fogadhato el (127.0.0.1,
localhost, ::1 vagy Unix-socket konyvtar), es a cel-adatbazisnak URESNEK kell
lennie (nincs tabla a public semaban). Minden mas eseten a proba elindulas
elott leall.

SOHA NEM IRJA KI AZ ADATOT: csak tablanev, sorszam, lenyomat-elotag es
ellenorzes-nev kerul a kimenetre. A psql hibauzeneteibol csak az elso
(adatmentes) sor marad meg; a DETAIL / "Failing row contains" / idezett
ertekek el vannak tavolitva. Az adat a psql-nek stdin-en megy — nincs
ideiglenes plaintext fajl.

ELLENORZESEK
  1. a mentes hitelessege es onmagaval valo egyezese (manifest-lenyomat,
     tablak kulcs- es tartalom-lenyomata);
  2. a repoban levo migraciok lefutnak az ures adatbazison;
  3. SEMAELTERES: az eles oszlopok (a mentesbol) es a migraciokbol epult sema
     osszevetese — eles oszlop, amely a migraciokbol hianyzik es adatot tart:
     HIBA (visszaallitaskor adat veszne el); adat nelkul: figyelmeztetes;
     csak a migraciokban levo oszlop: figyelmeztetes;
  4. visszatoltes minden tablaba, egy tranzakcioban;
  5. tablak, oszlopok, elsodleges es egyedi kulcsok megleteje;
  6. sorok szama = manifest;
  7. kulcs-lenyomat es tartalom-lenyomat = manifest (soronkent osszevetve);
  8. kritikus rekordok: minden heti jelentes, a legnagyobb esemeny-azonosito,
     a migracios naplo;
  9. A W46 JELENTES EGYETLEN SORANAK HELYREALLITASA: a sor szandekos
     elrontasa az eldobhato adatbazisban, majd visszaallitasa a mentesbol
     ugyanazzal az SQL-lel, amelyet a `backup_export.py emit-row-sql` ad —
     es a lenyomat ujra egyezik.
Kilepesi kod: 0 = minden PASS, 1 = barmely HIBA.
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import backup_export as B  # noqa: E402

LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
# Visszatoltesi sorrend (idegen kulcsok); ami nincs a listaban, a vegere kerul.
ORDER = ["ac_countries", "ac_aircraft_types", "ac_sources", "ac_articles",
         "ac_programmes", "ac_events", "ac_event_evidence", "ac_fleets",
         "ac_reports", "ac_report_metrics", "ac_schema_migrations", "pipeline_runs"]
TYPE_OK = re.compile(r"^(bigint|integer|smallint|text|boolean|date|jsonb|json|numeric|real|"
                     r"double precision|uuid|character varying|timestamp with time zone|"
                     r"timestamp without time zone|time without time zone)(\[\])?$")
FAILS, WARNS = [], []


def check(label, ok, extra=""):
    print("  {} {}{}".format("ok  " if ok else "FAIL", label, "  — " + str(extra) if extra != "" else ""))
    if not ok:
        FAILS.append(label)
    return ok


def warn(label):
    print("  warn " + label)
    WARNS.append(label)


def sanitize(stderr):
    """psql-hiba adatmentesen: csak az ERROR-sor, idezett ertekek nelkul."""
    out = []
    for line in (stderr or "").splitlines():
        if "ERROR" not in line:
            continue
        line = line.split("ERROR:", 1)[-1].strip()
        line = re.sub(r'"[^"]*"', '"…"', line) if "invalid input" in line else line
        line = re.sub(r"Failing row contains.*", "", line)
        out.append(line[:160])
        break
    return out[0] if out else "(error text withheld)"


class Pg(object):
    def __init__(self, host, port, user, db):
        if not (host in LOCAL_HOSTS or str(host).startswith("/")) or "supabase" in str(host).lower():
            raise B.BackupError("refusing: the restore target must be a local disposable PostgreSQL "
                                "(127.0.0.1 / localhost / ::1 / a Unix socket), never production")
        self.base = ["psql", "-X", "-q", "-v", "ON_ERROR_STOP=1", "-v", "VERBOSITY=terse",
                     "-h", str(host), "-p", str(port), "-U", user, "-d", db]

    def run(self, sql=None, file=None):
        cmd = self.base + (["-f", str(file)] if file else ["-f", "-"])
        r = subprocess.run(cmd, input=None if file else ("\\set VERBOSITY terse\n" + sql).encode("utf-8"),
                           capture_output=True)
        ok = r.returncode == 0
        return ok, r.stdout.decode("utf-8", "replace"), "" if ok else sanitize(r.stderr.decode("utf-8", "replace"))

    def value(self, sql):
        ok, out, err = self.run("\\pset tuples_only on\n\\pset format unaligned\n" + sql)
        if not ok:
            raise B.BackupError("query failed: " + err)
        return out.strip()


def pg_type(col):
    fmt = (col.get("format") or "").strip()
    if TYPE_OK.match(fmt):
        return fmt
    return {"integer": "bigint", "number": "numeric", "boolean": "boolean",
            "array": "jsonb", "object": "jsonb"}.get(col.get("type"), "text")


def restored_rows(pg, table, pk, cols):
    sel = ", ".join('"{}"'.format(c) for c in cols)
    txt = pg.value("set timezone='UTC'; select coalesce(jsonb_agg(to_jsonb(t) order by t.\"{pk}\"), '[]'::jsonb) "
                   "from (select {sel} from public.{t}) t;".format(pk=pk, sel=sel, t=table))
    return json.loads(txt.splitlines()[-1] if txt else "[]")


def main(argv):
    def arg(name, default=None):
        return argv[argv.index(name) + 1] if name in argv else default
    try:
        pg = Pg(arg("--pg-host", "127.0.0.1"), arg("--pg-port", "5432"),
                arg("--pg-user", "postgres"), arg("--pg-db", "postgres"))
        print("1. Backup authenticity and self-consistency")
        blob, manifest, data = B.load(arg("--in"))
        check("decrypted and authenticated (AES-256-GCM)", True)
        check("ciphertext carries no plaintext marker", not B.plaintext_markers(blob))
        probs = B.verify_container(manifest, data)
        check("manifest hash and every table digest match the data", not probs, "; ".join(probs))
        tables = manifest["tables"]
        order = [t for t in ORDER if t in tables] + sorted(t for t in tables if t not in ORDER)

        print("\n2. Migrations on an empty disposable PostgreSQL")
        n = pg.value("select count(*) from information_schema.tables where table_schema='public';")
        if n != "0":
            raise B.BackupError("refusing: the target database is not empty ({} table(s))".format(n))
        check("target database is empty", True)
        # A pipeline_runs nem a migraciokbol jon (kozos tabla): a mentes oszlopaibol.
        if "pipeline_runs" in tables:
            m = tables["pipeline_runs"]
            cols = ", ".join('"{}" {}{}'.format(c["name"], pg_type(c), " primary key" if c["name"] == m["pk"] else "")
                             for c in m["columns"])
            ok, _, err = pg.run("create table public.pipeline_runs ({});".format(cols))
            check("pipeline_runs created from the backup's column list (shared table)", ok, err)
        manifest_files = [l.strip() for l in (ROOT / "supabase" / "migrations.txt").read_text(encoding="utf-8").splitlines()
                          if l.strip() and not l.strip().startswith("#")]
        for f in manifest_files:
            ok, _, err = pg.run(file=ROOT / "supabase" / f)
            check("migration {}".format(f), ok, err)
        # A megosztott tabla nev-whitelistje (mas projektek nevei) nem resze az ac_ semanak.
        pg.run("alter table public.pipeline_runs drop constraint if exists pipeline_runs_script_name_check;")

        print("\n3. Schema drift: production columns (backup) vs migrations")
        drift_fail = []
        for t in order:
            got = pg.value("select string_agg(column_name||':'||data_type, ',') from information_schema.columns "
                           "where table_schema='public' and table_name='{}';".format(t))
            if not got:
                check("table {} exists after the migrations".format(t), False)
                drift_fail.append(t)
                continue
            have = dict(x.split(":", 1) for x in got.split(","))
            prod = [c["name"] for c in tables[t]["columns"]]
            missing = [c for c in prod if c not in have]
            extra = [c for c in have if c not in prod]
            for c in missing:
                used = any(r.get(c) is not None for r in data.get(t) or [])
                if used:
                    check("{}.{}: production column with data is missing from the migrations".format(t, c), False)
                    drift_fail.append("{}.{}".format(t, c))
                else:
                    warn("{}.{}: production column (no data) missing from the migrations".format(t, c))
                col = next(x for x in tables[t]["columns"] if x["name"] == c)
                pg.run('alter table public.{} add column if not exists "{}" {};'.format(t, c, pg_type(col)))
            for c in extra:
                warn("{}.{}: in the migrations but not in production (migration not applied there?)".format(t, c))
        check("no data-bearing column outside the migrations", not drift_fail, ", ".join(drift_fail))
        for t in sorted(set(pg.value("select string_agg(table_name, ',') from information_schema.tables "
                                     "where table_schema='public' and table_name like 'ac\\_%';").split(",")) - set(tables)):
            if t:
                warn("{}: created by the migrations, not present in production".format(t))

        print("\n4. Restore (one transaction, data via stdin, nothing printed)")
        # A migraciok maguk is irhatnak sorokat (pl. a migracios naplo). Ezeket
        # a mentes tartalma valtja fel — csak az eldobhato adatbazisban.
        for t in order:
            pre = int(pg.value("select count(*) from public.{};".format(t)))
            if pre:
                pg.run("set session_replication_role = replica; delete from public.{};".format(t))
                print("  info {}: {} row(s) written by the migrations replaced by the backup".format(t, pre))
        parts = ["set client_min_messages = warning;", "set session_replication_role = replica;", "begin;"]
        for t in order:
            cols = [c["name"] for c in tables[t]["columns"]]
            sel = ", ".join('"{}"'.format(c) for c in cols)
            parts.append("insert into public.{t} ({sel}) overriding system value select {sel} "
                         "from jsonb_populate_recordset(null::public.{t}, {lit});".format(
                             t=t, sel=sel, lit=B.sql_literal_json(data.get(t) or [])))
        parts.append("commit;")
        ok, _, err = pg.run("\n".join(parts))
        if not check("all tables restored", ok, err):
            raise B.BackupError("restore failed")
        for t in order:
            for col in pg.value("select string_agg(column_name, ',') from information_schema.columns where table_schema='public' "
                                "and table_name='{}' and is_identity='YES';".format(t)).split(","):
                if col:
                    pg.run("select setval(pg_get_serial_sequence('public.{t}', '{c}'), "
                           "coalesce((select max({c}) from public.{t}), 1));".format(t=t, c=col))

        print("\n5–7. Integrity: tables, keys, row counts, key and content digests")
        for t in order:
            m = tables[t]
            cols = [c["name"] for c in m["columns"]]
            pk_cols = pg.value("select string_agg(a.attname, ',') from pg_constraint c join pg_attribute a "
                               "on a.attrelid = c.conrelid and a.attnum = any(c.conkey) where c.conrelid = 'public.{}'::regclass "
                               "and c.contype = 'p';".format(t))
            uniq = pg.value("select count(*) from pg_indexes where schemaname='public' and tablename='{}' "
                            "and indexdef ilike 'create unique%';".format(t))
            check("{}: primary key on {}".format(t, m["pk"]), pk_cols == m["pk"], pk_cols)
            n = pg.value("select count(*) from public.{};".format(t))
            check("{}: {} rows (manifest {})".format(t, n, m["rows"]), int(n) == m["rows"])
            got = restored_rows(pg, t, m["pk"], cols)
            d = B.table_digest(got, m["pk"], cols)
            diff = sum(1 for k, h in m["row_sha256"].items() if d["row_sha256"].get(k) != h)
            check("{}: key digest matches".format(t), d["pk_sha256"] == m["pk_sha256"])
            check("{}: content digest matches ({} unique index(es))".format(t, uniq),
                  d["content_sha256"] == m["content_sha256"], "{} row(s) differ".format(diff) if diff else "")

        print("\n8. Critical records")
        crit = manifest["critical"]
        weeks = pg.value("select string_agg(week_label, ',' order by week_label) from public.ac_reports;")
        check("every weekly report present ({})".format(len(crit["report_weeks"])),
              sorted(weeks.split(",")) == crit["report_weeks"] if weeks else not crit["report_weeks"])
        if crit.get("max_event_id") is not None:
            mx = pg.value("select max(event_id) from public.ac_events;")
            check("max event_id {}".format(crit["max_event_id"]), str(crit["max_event_id"]) == mx, mx)
        mig = pg.value("select string_agg(name, ',' order by name) from public.ac_schema_migrations;")
        check("production migration ledger entries restored",
              set(crit["migrations"]) <= set(mig.split(",")) if crit["migrations"] else True)

        print("\n9. Single-record recovery: {}".format(crit["critical_week"]))
        wk = crit["critical_week"]
        rows = [r for r in data.get("ac_reports") or [] if r.get("week_label") == wk]
        if check("{} is in the backup".format(wk), len(rows) == 1):
            cols = [c["name"] for c in tables["ac_reports"]["columns"]]
            pkv = str(rows[0][tables["ac_reports"]["pk"]])
            want = tables["ac_reports"]["row_sha256"][pkv]
            pg.run("update public.ac_reports set payload = '{\"corrupted\": true}'::jsonb, generated_at = now() "
                   "where week_label = '" + wk.replace("'", "''") + "';")
            now = B.table_digest(restored_rows(pg, "ac_reports", tables["ac_reports"]["pk"], cols),
                                 tables["ac_reports"]["pk"], cols)["row_sha256"].get(pkv)
            check("drill: the row was damaged in the disposable database", now != want)
            ok, _, err = pg.run(B.row_restore_sql(manifest, data, "ac_reports", "week_label", wk))
            check("row-restore SQL (same as emit-row-sql) applied", ok, err)
            now = B.table_digest(restored_rows(pg, "ac_reports", tables["ac_reports"]["pk"], cols),
                                 tables["ac_reports"]["pk"], cols)["row_sha256"].get(pkv)
            check("{} row identical to the backup again (sha256 {}…)".format(wk, want[:12]), now == want)
            n = pg.value("select count(*) from public.ac_reports;")
            check("no other report row touched", int(n) == tables["ac_reports"]["rows"])
    except B.BackupError as e:
        check(str(e), False)
    print("\n{} — {} failure(s), {} warning(s)".format("FAIL" if FAILS else "PASS", len(FAILS), len(WARNS)))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
