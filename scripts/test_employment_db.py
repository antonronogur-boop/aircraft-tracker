# -*- coding: utf-8 -*-
"""add_p1_employment.sql on a real throw-away PostgreSQL, and the pipeline
step that fills it. No production access.
  python scripts/test_employment_db.py"""
import os
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("SUPABASE_URL", "https://offline.invalid")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "offline-test-key")
import test_migrations as T  # noqa: E402
FAILS = []


def check(label, ok, extra=""):
    print("  {} {}{}".format("ok  " if ok else "FAIL", label, "" if ok else "  — " + str(extra)[:220]))
    if not ok:
        FAILS.append(label)


print("Pipeline step")
import process_articles as P  # noqa: E402
import employment_extract as X  # noqa: E402
stored, asked = [], []
P.fetch_fulltext = lambda u: "Poland scrambled fighters. " * 20
P.db.insert_ignore_duplicates = lambda t, rows, c: stored.append((t, len(rows), c))
rec = [{"record_kind": "employment", "context": "air_policing", "operator_country": "Poland", "role": "air_policing", "equipment": "fighter",
        "equipment_level": "category", "event_start": "2030-01-02", "issuer": "I", "side": "third", "summary": "Poland scrambled fighters."}]
X.call = lambda *a: asked.append(1) or rec
art = {"article_id": "a", "url": "u", "title": "t"}
idx = {"poland": "pol"}
st = {"on": True, "calls": 0, "records": 0, "failed": 0}
check("one air-domain article gives one pending record", P.store_employment(None, art, idx, {}, {}, st) == 1 and stored == [("ac_employment", 1, "record_hash")], stored)
check("off before the migration: no model call", P.store_employment(None, art, idx, {}, {}, {"on": False, "calls": 0}) == 0 and len(asked) == 1)
X.LIMIT = 1
check("the call ceiling per run holds", P.store_employment(None, art, idx, {}, {}, st) == 0 and len(asked) == 1)
X.LIMIT = 40


def boom(*a):
    raise ValueError("bad json")


X.call = boom
check("a failure is counted and never stops the fleet pipeline", P.store_employment(None, art, idx, {}, {}, st) == 0 and st["failed"] == 1)

if not T.PGBIN:
    print("[skip] no local PostgreSQL")
    sys.exit(1 if FAILS else 0)
PORT, D = "5496", "/tmp/pg_employment"


def q(sql):
    f = Path("/tmp/emp_q.sql")
    f.write_text(sql, encoding="utf-8")
    os.chmod(f, 0o644)
    return T.psql(PORT, f=f)


print("Database")
T.start_pg(PORT, D)
try:
    q("create role anon; create role authenticated; create role service_role bypassrls;")
    T.base_tables(PORT)
    files = T.manifest()
    before = files[:files.index("add_p1_employment.sql")]
    ok, err = T.apply(PORT, before)
    check("state before the migration", ok, err)
    q("insert into ac_articles(article_id, title, url, dedupe_hash) values ('a1','t','u','h1');"
      "insert into ac_events(article_id, event_type, summary) values ('a1','order','kept');")
    snap = lambda: q("select md5(string_agg(e::text, '|')) from ac_events e; select md5(string_agg(a::text, '|')) from ac_articles a;")[1]
    s0 = snap()
    for i in (1, 2):
        ok, _, err = T.psql(PORT, f=T.ROOT / "supabase" / "add_p1_employment.sql")
        check("migration run {}".format(i), ok, err)
    check("existing rows unchanged", snap() == s0 and s0)
    ins = "insert into ac_employment(article_id, record_kind, context, report_day, summary, record_hash{}) values ('a1','employment',{},'2030-01-02','s','{}'{});"
    check("a record without programme or catalogue type is accepted, pending", q(ins.format("", "'exercise'", "h1", ""))[0]
          and q("select review_status from ac_employment;")[1] == "pending")
    check("the same record twice is refused", not q(ins.format("", "'exercise'", "h1", ""))[0])
    check("a use without context is refused", not q(ins.format("", "null", "h2", ""))[0])
    check("a decision without a named reviewer is refused", not q("update ac_employment set review_status='approved';")[0])
    check("a named decision is stored", q("update ac_employment set review_status='approved', reviewed_by='Analyst A', reviewed_at=now();")[0])
    q("grant select, insert, update, delete on ac_employment to anon;")
    check("the public key reads and cannot write", q("set role anon; select count(*) from ac_employment;")[1].endswith("1")
          and not q("set role anon; " + ins.format("", "'exercise'", "h3", ""))[0]
          and q("set role anon; update ac_employment set summary='x'; reset role; select summary from ac_employment;")[1].endswith("s"))
    check("recorded in ac_schema_migrations", q("select count(*) from ac_schema_migrations where name='add_p1_employment.sql';")[1] == "1")
finally:
    T.stop_pg(D)
print("\n{} — employment database ({} failure(s))".format("FAIL" if FAILS else "PASS", len(FAILS)))
sys.exit(1 if FAILS else 0)
