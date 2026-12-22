# -*- coding: utf-8 -*-
"""Immutable editions on a real throw-away PostgreSQL (AT-13, AT-28, AT-30).
  python scripts/test_editions.py"""
import os
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_migrations as T  # noqa: E402
FAILS = []


def check(label, ok, extra=""):
    print("  {} {}{}".format("ok  " if ok else "FAIL", label, "" if ok else "  — " + str(extra)[:200]))
    if not ok:
        FAILS.append(label)


if not T.PGBIN:
    print("[skip] no local PostgreSQL")
    sys.exit(0)
P, D = "5495", "/tmp/pg_editions"
SHA = "a" * 64
SHB = "b" * 64


def q(sql):
    f = Path("/tmp/ed_q.sql")
    f.write_text(sql, encoding="utf-8")
    os.chmod(f, 0o644)
    return T.psql(P, f=f)


def rel(rev, new_rev, by="Anton", sha=SHA, gen="2026-12-16T16:00:00+00:00", body='"developments":[{"title":"A"}]', role="service_role"):
    return q("set role {}; select edition_id from ac_release_edition('2026-W51','{}',{},'{{{},\"command_brief_draft\":{{\"revision\":{}}}}}'::jsonb,"
             "'{}','{}',null);".format(role, gen, rev, body, new_rev, sha, by))


T.start_pg(P, D)
try:
    q("create role anon; create role authenticated; create role service_role bypassrls;")
    T.base_tables(P)
    files = T.manifest()
    ok, err = T.apply(P, files)
    check("full migration order applies", ok, err)
    ok, err = T.apply(P, files)
    check("second run is a no-op", ok, err)
    q("grant select, insert, update, delete on ac_reports to service_role; grant select on ac_report_editions to anon, service_role;")
    q("insert into ac_reports(week_label, period_start, period_end, generated_at, payload) values "
      "('2026-W51','2026-12-09','2026-12-15','2026-12-16T16:00:00+00:00','{\"developments\":[{\"title\":\"A\"}],\"command_brief_draft\":{\"revision\":3}}');")
    before = q("select payload from ac_reports;")[1]
    for label, kw, code in (("stale draft revision", dict(rev=2, new_rev=4), "P0-E05"),
                            ("another generation of the report", dict(rev=3, new_rev=4, gen="2026-12-17T00:00:00+00:00"), "P0-E05"),
                            ("changed content (a figure rewritten after approval)", dict(rev=3, new_rev=4, body='"developments":[{"title":"B"}]'), "P0-E06"),
                            ("no reviewer name", dict(rev=3, new_rev=4, by=" "), "P0-E02")):
        ok, _, err = rel(**kw)
        check("AT-13 refused: " + label, not ok and code in err, err)
    check("AT-28 a refused release leaves nothing behind", q("select payload from ac_reports;")[1] == before and q("select count(*) from ac_report_editions;")[1] == "0")
    check("anon cannot release", not rel(3, 4, role="anon")[0])
    ok, e1, err = rel(3, 4)
    check("AT-13 the correctly approved version is released", ok and e1 == "2026-W51-e1-aaaaaaaa", (e1, err))
    snap = q("select report_row::text, released_at from ac_report_editions where edition_no=1;")[1]
    # interrupted transaction
    q("begin; update ac_reports set payload='{}'; rollback;")
    # restatement: the row is overwritten by a new generation
    q("update ac_reports set generated_at='2026-12-18T00:00:00+00:00', payload='{\"developments\":[{\"title\":\"C\"}],\"command_brief_draft\":{\"revision\":5}}';")
    ok, e2, err = rel(5, 6, sha=SHB, gen="2026-12-18T00:00:00+00:00", body='"developments":[{"title":"C"}]')
    check("a restatement becomes edition 2", ok and e2 == "2026-W51-e2-bbbbbbbb", err)
    check("edition 1 is unchanged, with its original date", q("select report_row::text, released_at from ac_report_editions where edition_no=1;")[1] == snap)
    for role in ("service_role", "postgres"):
        for sql in ("update ac_report_editions set note='x'", "delete from ac_report_editions", "truncate ac_report_editions"):
            check("immutable for {}: {}".format(role, sql.split()[0]), not q("set role {}; {};".format(role, sql))[0])
    check("a second release of the same revision is refused (double click)", not rel(5, 6, sha=SHB, gen="2026-12-18T00:00:00+00:00", body='"developments":[{"title":"C"}]')[0])
    check("anon can read the archive", q("set role anon; select count(*) from ac_report_editions;")[1] == "2")
    # AT-30: rollback of the code + function while collection goes on
    q("insert into ac_articles(article_id, dedupe_hash, status) values ('rss-n','n','raw');")
    q("drop function ac_release_edition(text, text, int, jsonb, text, text, text);")
    check("AT-30 rollback: function gone, editions, report and new articles stay",
          q("select (select count(*) from ac_report_editions)||'/'||(select count(*) from ac_reports)||'/'||(select count(*) from ac_articles);")[1] == "2/1/1")
    ok, err = T.apply(P, ["add_p0_report_editions.sql"])
    check("AT-30 the migration can be applied again without loss", ok and q("select count(*) from ac_report_editions;")[1] == "2", err)
finally:
    T.stop_pg(D)
print("\n{} — editions ({} failure(s))".format("PASS" if not FAILS else "FAIL", len(FAILS)))
sys.exit(1 if FAILS else 0)
