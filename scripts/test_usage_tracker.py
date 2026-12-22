# -*- coding: utf-8 -*-
"""RH-06 — KOLTSEG-ELSZAMOLAS: minden modellhivas merve van-e?

  python scripts/test_usage_tracker.py

  A. Konyvelesi sor minden hivasrol (create): mezok, cel, koltseg.
  B. Stream: siker, megszakadt stream (reszleges usage), lezaratlan stream,
     sikertelen inditas — mindegyik pontosan EGY sor.
  C. Retry: alkalmazas-szintu kiserletek egy group alatt, novekvo attempt;
     ami penzbe kerult, mind szamolodik; kettos konyveles nincs.
  D. A VALODI anthropic SDK-val (httpx MockTransport, halozat nelkul):
     create + stream + az SDK sajat ujraprobalkozasa (HTTP-horgok);
     ac_intel._call() a heti jelentes cimkejevel; max_tokens-retry.
  E. A valodi hivasi utak: process_articles extract + gate cimkeje,
     a Command Brief szintezis cimkeje.
  F. Merest megkerulo API-utak jelzese (batches, with_raw_response, beta…).
  G. LELTAR (statikus): a scripts/ alatt nincs merest megkerulo kliens,
     minden modellhivasi hely ismert es cimkezett; a web/ nem hiv modellt;
     docs/LLM_CALL_INVENTORY.md minden celt felsorol.
Halozat, adatbazis es API-kulcs nem kell. Kilepesi kod 1 barmely hibanal.
"""
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("SUPABASE_URL", "https://offline.invalid")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "offline-test-key")

import usage_tracker as U  # noqa: E402

FAILS = []
PRICES = {"claude-sonnet-4-6": {"input": 3.0, "output": 15.0, "cache_write": 3.75, "cache_read": 0.30},
          "claude-haiku-4-5-20251001": {"input": 1.0, "output": 5.0, "cache_write": 1.25, "cache_read": 0.10}}


def check(label, ok, extra=""):
    print("  {} {}{}".format("ok  " if ok else "FAIL", label, "  — " + str(extra) if extra != "" else ""))
    if not ok:
        FAILS.append(label)


# ── hamis SDK-objektumok ─────────────────────────────────────────────────
class Usage(object):
    def __init__(self, i, o, cw=0, cr=0):
        self.input_tokens, self.output_tokens = i, o
        self.cache_creation_input_tokens, self.cache_read_input_tokens = cw, cr


class Msg(object):
    def __init__(self, usage, stop="end_turn", text="{}"):
        self.usage, self.stop_reason = usage, stop
        self.content = [type("B", (), {"type": "text", "text": text})()]


class RateLimitError(Exception):
    pass


class FakeStream(object):
    def __init__(self, msg=None, fail=False, snap=None):
        self._msg, self._fail, self.current_message_snapshot = msg, fail, snap

    def get_final_message(self):
        if self._fail:
            raise ConnectionError("stream dropped")
        return self._msg

    def __iter__(self):
        return iter([])


class FakeMgr(object):
    def __init__(self, stream=None, enter_fail=False):
        self.stream, self.enter_fail = stream, enter_fail

    def __enter__(self):
        if self.enter_fail:
            raise TimeoutError("connect timeout")
        return self.stream

    def __exit__(self, *a):
        return False


class FakeMessages(object):
    def __init__(self, script):
        self.script = list(script)
        self.calls = 0

    def _next(self):
        self.calls += 1
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def create(self, **kw):
        return self._next()

    def stream(self, **kw):
        return self._next()


class FakeClient(object):
    def __init__(self, script):
        self.messages = FakeMessages(script)
        self.beta = object()


def section_a():
    print("\nA. One ledger row per call (messages.create)")
    t = U.Tracker()
    c = U.wrap(FakeClient([Msg(Usage(1000, 200, 500, 1500)), Msg(Usage(300, 1))]), t)
    with U.call_group("extract", t):
        c.messages.create(model="claude-sonnet-4-6", max_tokens=10)
    with U.call_group("gate", t):
        c.messages.create(model="claude-haiku-4-5-20251001", max_tokens=5)
    calls = t.calls
    check("two calls → two ledger rows", len(calls) == 2)
    need = {"at", "model", "purpose", "group", "attempt", "status", "input", "output",
            "cache_write", "cache_read", "duration_ms", "method", "http_attempts"}
    check("every row carries timestamp, model, purpose, tokens, status, retry fields",
          all(need <= set(r) for r in calls))
    check("purpose labels kept", [r["purpose"] for r in calls] == ["extract", "gate"])
    check("cache tokens kept separately", calls[0]["cache_write"] == 500 and calls[0]["cache_read"] == 1500)
    usd = U.price_call(PRICES, "claude-sonnet-4-6", calls[0])
    check("cost per call: 1000×3 + 200×15 + 500×3.75 + 1500×0.30 = $0.00833",
          abs(usd - 0.008325) < 1e-9, usd)
    s = t.summary()
    check("summary: schema usage_v2 + run context + per-call costs",
          s["schema"] == "usage_v2" and "run" in s and all("usd" in r for r in s["calls"]))
    check("summary: JSON-serialisable (pipeline_runs.details)", bool(json.dumps(s)))
    check("summary: legacy keys kept (tokens_by_model, estimated_usd_total, unrecorded_calls)",
          {"tokens_by_model", "tokens_total", "estimated_usd_total", "unrecorded_calls"} <= set(s))
    check("product split: extract+gate → daily_processing", set(s["usd_by_product"]) == {"daily_processing"})


def section_b():
    print("\nB. messages.stream — success, dropped, not finalised, failed start")
    t = U.Tracker()
    script = [
        FakeMgr(FakeStream(Msg(Usage(5000, 800, 0, 4000)))),
        FakeMgr(FakeStream(fail=True, snap=Msg(Usage(5000, 120)))),
        FakeMgr(FakeStream(Msg(Usage(10, 1)), snap=Msg(Usage(4000, 60)))),
        FakeMgr(enter_fail=True),
    ]
    c = U.wrap(FakeClient(script), t)
    with U.call_group("weekly_developments", t):
        with c.messages.stream(model="claude-sonnet-4-6", max_tokens=10) as st:
            st.get_final_message()
    with U.call_group("weekly_key_judgements", t):
        try:
            with c.messages.stream(model="claude-sonnet-4-6", max_tokens=10) as st:
                st.get_final_message()
        except ConnectionError:
            pass
    with U.call_group("weekly_rewrite", t):
        with c.messages.stream(model="claude-sonnet-4-6", max_tokens=10) as st:
            pass  # kilepes get_final_message nelkul
    with U.call_group("weekly_bottom_line", t):
        try:
            with c.messages.stream(model="claude-sonnet-4-6", max_tokens=10) as st:
                pass
        except TimeoutError:
            pass
    st_ = [(r["purpose"], r["status"], r["input"], r["output"]) for r in t.calls]
    check("four stream calls → exactly four rows", len(t.calls) == 4, st_)
    check("successful stream: final usage booked", st_[0] == ("weekly_developments", "ok", 5000, 800))
    check("dropped stream: partial usage from the snapshot booked as error_partial",
          st_[1] == ("weekly_key_judgements", "error_partial", 5000, 120))
    check("stream left without get_final_message: snapshot booked as incomplete",
          st_[2] == ("weekly_rewrite", "incomplete", 4000, 60))
    check("stream that never started: error row with 0 tokens",
          st_[3] == ("weekly_bottom_line", "error", 0, 0))
    check("all stream rows are method=stream", all(r["method"] == "stream" for r in t.calls))


def section_c():
    print("\nC. Application-level retry — related rows, no double booking")
    t = U.Tracker()
    c = U.wrap(FakeClient([RateLimitError("429"), RateLimitError("429"),
                           Msg(Usage(2000, 300))]), t)
    with U.call_group("extract", t) as g:
        for attempt in range(3):
            try:
                c.messages.create(model="claude-sonnet-4-6", max_tokens=10)
                break
            except RateLimitError:
                continue
    rows = t.calls
    check("three attempts → three rows", len(rows) == 3)
    check("same group id on every attempt", len({r["group"] for r in rows}) == 1 and rows[0]["group"] == g.id)
    check("attempt numbers 1, 2, 3", [r["attempt"] for r in rows] == [1, 2, 3])
    check("failed attempts: status error, 0 tokens, error class kept",
          all(r["status"] == "error" and r["input"] == 0 and r["error"] == "RateLimitError" for r in rows[:2]))
    check("successful attempt booked once", rows[2]["status"] == "ok" and rows[2]["input"] == 2000)
    s = t.summary()
    check("totals = the one billed response (no double booking)",
          s["tokens_total"]["input"] == 2000 and s["tokens_total"]["calls"] == 1)
    check("logical calls 1, API calls 3, retries 2",
          s["logical_calls"] == 1 and s["api_calls"] == 3 and s["by_purpose"]["extract"]["retries"] == 2)
    t2 = U.Tracker()
    c2 = U.wrap(FakeClient([Msg(Usage(100, 3000), stop="max_tokens"), Msg(Usage(100, 3500))]), t2)
    with U.call_group("weekly_developments", t2):
        for _ in range(2):
            m = c2.messages.create(model="claude-sonnet-4-6", max_tokens=3000)
            if m.stop_reason != "max_tokens":
                break
    check("a truncated (max_tokens) response was billed: both attempts counted",
          t2.summary()["tokens_total"]["output"] == 6500 and t2.calls[0]["stop_reason"] == "max_tokens")


def section_d():
    print("\nD. The real anthropic SDK (httpx MockTransport, no network)")
    try:
        import anthropic
        # Az SDK a sajat HTTP-konyvtarat hasznalja (anthropic 2.x: httpx2);
        # a teszt-transport ugyanabbol a konyvtarbol kell jojjon.
        base_mod = anthropic.DefaultHttpxClient.__mro__[1].__module__.split(".")[0]
        httpx = __import__(base_mod)
    except ImportError as e:
        check("anthropic SDK installed", False, e)
        return
    import ac_intel
    sse = lambda stop, out: "".join("event: {}\ndata: {}\n\n".format(e, json.dumps(d)) for e, d in [
        ("message_start", {"type": "message_start", "message": {"id": "msg_1", "type": "message", "role": "assistant",
         "model": "claude-sonnet-4-6", "content": [], "stop_reason": None, "stop_sequence": None,
         "usage": {"input_tokens": 1200, "output_tokens": 1, "cache_creation_input_tokens": 300, "cache_read_input_tokens": 50}}}),
        ("content_block_start", {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}}),
        ("content_block_delta", {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "{\"ok\": 1}"}}),
        ("content_block_stop", {"type": "content_block_stop", "index": 0}),
        ("message_delta", {"type": "message_delta", "delta": {"stop_reason": stop, "stop_sequence": None}, "usage": {"output_tokens": out}}),
        ("message_stop", {"type": "message_stop"})])
    plan = []

    def handler(request):
        kind = plan.pop(0)
        if kind == "529":
            return httpx.Response(529, json={"type": "error", "error": {"type": "overloaded_error", "message": "x"}})
        if kind.startswith("sse"):
            stop = "max_tokens" if kind == "sse_trunc" else "end_turn"
            return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=sse(stop, 40))
        return httpx.Response(200, json={"id": "msg_2", "type": "message", "role": "assistant", "model": "claude-haiku-4-5-20251001",
                                         "content": [{"type": "text", "text": "YES"}], "stop_reason": "end_turn", "stop_sequence": None,
                                         "usage": {"input_tokens": 400, "output_tokens": 2}})
    U.reset()
    cl = U.client(api_key="test-key", base_url="http://anthropic.test", max_retries=2,
                  http_transport=httpx.MockTransport(handler))
    check("usage.client() builds a hooked, wrapped client", getattr(cl, "_usage_hooked", False) is True)
    if not getattr(cl, "_usage_hooked", False):
        return  # horgok nelkul a kliens a valodi halozatot hivna — nem folytatjuk
    plan[:] = ["529", "json"]
    with U.call_group("gate"):
        cl.messages.create(model="claude-haiku-4-5-20251001", max_tokens=5,
                           messages=[{"role": "user", "content": "x"}])
    r = U._default.calls[-1]
    check("SDK-internal retry visible: 2 HTTP attempts (529 then 200) in one ledger row",
          r["http_attempts"] == 2 and r["http_statuses"] == [529, 200] and r["input"] == 400, (r["http_attempts"], r["http_statuses"]))
    plan[:] = ["sse"]
    out = ac_intel._call(cl, ac_intel.DEV_PROMPT, {"events": []}, 100)
    r = U._default.calls[-1]
    check("ac_intel._call (stream): result parsed", out == {"ok": 1}, out)
    check("weekly report call labelled weekly_developments, method stream",
          r["purpose"] == "weekly_developments" and r["method"] == "stream")
    check("stream tokens incl. cache from the real SDK message",
          (r["input"], r["output"], r["cache_write"], r["cache_read"]) == (1200, 40, 300, 50), r)
    plan[:] = ["sse_trunc", "sse"]
    ac_intel._call(cl, ac_intel.KJ_PROMPT, {"x": 1}, 100)
    rows = [c for c in U._default.calls if c["purpose"] == "weekly_key_judgements"]
    check("max_tokens retry inside _call: 2 rows, one group, attempts 1 and 2, both billed",
          len(rows) == 2 and rows[0]["group"] == rows[1]["group"] and [x["attempt"] for x in rows] == [1, 2]
          and rows[0]["stop_reason"] == "max_tokens" and all(x["input"] == 1200 for x in rows))
    s = U.summary()
    check("weekly report cost measurable separately", s["usd_by_product"].get("weekly_report", 0) > 0)
    U.reset()


def section_e():
    print("\nE. Real call paths carry their labels")
    import ac_intel
    import ac_command_brief
    for prompt, want in ((ac_intel.DEV_PROMPT, "weekly_developments"), (ac_intel.KJ_PROMPT, "weekly_key_judgements"),
                         (ac_intel.REWRITE_PROMPT, "weekly_rewrite"), (ac_intel.BOTTOM_LINE_PROMPT, "weekly_bottom_line")):
        check("weekly prompt → {}".format(want), ac_intel.purpose_of(prompt) == want)
    ac_command_brief._register_synthesis_purpose()
    check("Command Brief synthesis → command_brief_synthesis",
          ac_intel.purpose_of(ac_command_brief.SYNTHESIS_PROMPT) == "command_brief_synthesis")
    check("an unknown prompt is 'unlabelled' (and would fail inventory checks)",
          ac_intel.purpose_of("something new") == "unlabelled")
    import process_articles as P
    t = U.Tracker()
    saved = U._default
    U._default = t
    try:
        c = U.wrap(FakeClient([RateLimitError("x"), Msg(Usage(900, 50), text='{"relevant": false, "events": []}'),
                               Msg(Usage(300, 1), text="NO")]), t)
        P.time.sleep = lambda s: None
        P.fetch_fulltext = lambda url: "Body text"
        P.call_claude(c, {"title": "T", "url": "u", "short_summary": "s"})
        P.cheap_relevance_gate(c, {"title": "T", "short_summary": "s"})
    finally:
        U._default = saved
    labels = [(r["purpose"], r["attempt"], r["status"]) for r in t.calls]
    check("process_articles.call_claude: retry rows labelled extract, attempts 1→2",
          labels[:2] == [("extract", 1, "error"), ("extract", 2, "ok")], labels)
    check("process_articles.cheap_relevance_gate: labelled gate", labels[2:] == [("gate", 1, "ok")], labels)


def section_f():
    print("\nF. Paths that bypass accounting are flagged")
    t = U.Tracker()
    c = U.wrap(FakeClient([]), t)
    for name in ("batches", "with_raw_response"):
        try:
            getattr(c.messages, name)
        except AttributeError:
            pass
    _ = c.beta
    check("messages.batches / with_raw_response / client.beta recorded as untracked",
          set(t.untracked_paths) == {"messages.batches", "messages.with_raw_response", "client.beta"}, t.untracked_paths)
    check("untracked paths appear in the summary", t.summary()["untracked_paths"] == t.untracked_paths)
    t2 = U.Tracker()
    t2.record_call("claude-sonnet-4-6", object())
    check("a response without readable usage is counted (unrecorded_calls) — never silent",
          t2.summary()["unrecorded_calls"] == 1 and t2.calls[0]["status"] == "ok_no_usage")


CALL_SITES = {  # fajl -> modellhivasi helyek szama (leltar: docs/LLM_CALL_INVENTORY.md)
    "process_articles.py": {"messages.create": 2},
    "employment_extract.py": {"messages.create": 1},
    "ac_intel.py": {"messages.stream": 1},
}


def section_g():
    print("\nG. Inventory (static): every model call path is known and instrumented")
    files = sorted(p for p in (ROOT / "scripts").glob("*.py")
                   if not p.name.startswith("test_") and p.name != "usage_tracker.py")
    raw_clients, sites, bypass = [], {}, []
    for p in files:
        src = p.read_text(encoding="utf-8")
        code = "\n".join(l for l in src.splitlines() if not l.lstrip().startswith("#"))
        if re.search(r"\bAnthropic\s*\(", code):
            raw_clients.append(p.name)
        for kind in ("messages.create", "messages.stream"):
            n = len(re.findall(r"\." + kind.replace(".", r"\.") + r"\s*\(", code))
            if n:
                sites.setdefault(p.name, {})[kind] = n
        if re.search(r"\.(batches|with_raw_response|with_streaming_response|beta)\b", code):
            bypass.append(p.name)
    check("no raw Anthropic() client outside usage_tracker (all via usage.client())", not raw_clients, raw_clients)
    check("model call sites match the inventory exactly", sites == CALL_SITES, sites)
    check("no accounting-bypassing API path in scripts/", not bypass, bypass)
    pa = (ROOT / "scripts" / "process_articles.py").read_text(encoding="utf-8")
    for m in re.finditer(r"\.messages\.create\s*\(", pa):
        before = pa[max(0, pa.rfind("\ndef ", 0, m.start())):m.start()]
        check("process_articles call at offset {} sits inside usage.call_group(...)".format(m.start()),
              "with usage.call_group(" in before)
    ai = (ROOT / "scripts" / "ac_intel.py").read_text(encoding="utf-8")
    check("ac_intel: the stream call is reachable only through _call() → call_group",
          len(re.findall(r"\b_call_attempts\s*\(", ai)) == 2 and "with usage.call_group(purpose_of(system)):" in ai)
    used = set(re.findall(r"_call\(\s*client\s*,\s*([A-Z_]+_PROMPT)", ai))
    cb = (ROOT / "scripts" / "ac_command_brief.py").read_text(encoding="utf-8")
    used |= set(re.findall(r"ac_intel\._call\(\s*client\s*,\s*([A-Z_]+_PROMPT)", cb))
    registered = set(re.findall(r"register_purpose\(\s*([A-Z_]+_PROMPT)", ai + cb))
    check("every prompt passed to _call() has a registered purpose", used and used <= registered, (used, registered))
    web = [p for p in (ROOT / "web" / "src").rglob("*.ts*") if "anthropic" in p.read_text(encoding="utf-8").lower()]
    check("web/ makes no model calls", not web, [str(p) for p in web])
    inv = ROOT / "docs" / "LLM_CALL_INVENTORY.md"
    doc = inv.read_text(encoding="utf-8") if inv.exists() else ""
    purposes = ["gate", "extract", "weekly_developments", "weekly_key_judgements", "weekly_rewrite",
                "weekly_bottom_line", "command_brief_synthesis"]
    check("docs/LLM_CALL_INVENTORY.md lists every purpose", inv.exists() and all("`{}`".format(p) in doc for p in purposes))


def section_h():
    print("\nH. cost_report: v2 per-call rows, v1 legacy totals, unmeasured runs, reconciliation")
    import cost_report as C
    from datetime import date
    t = U.Tracker()
    c = U.wrap(FakeClient([Msg(Usage(1000, 100)), Msg(Usage(2000, 500))]), t)
    with U.call_group("extract", t):
        c.messages.create(model="claude-sonnet-4-6", max_tokens=1)
    with U.call_group("command_brief_synthesis", t):
        c.messages.create(model="claude-sonnet-4-6", max_tokens=1)
    v2 = t.summary()
    for x in v2["calls"]:
        x["at"] = "2026-11-18T12:00:00Z"
    runs = [
        {"run_id": 1, "script_name": "ac_process_articles", "status": "success", "started_at": "2026-11-17T12:00:00+00:00",
         "details": {"usage": {"tokens_total": {"input": 10, "output": 1}, "estimated_usd_total": 0.25, "unrecorded_calls": 0}}},
        {"run_id": 2, "script_name": "ac_weekly_report", "status": "success", "started_at": "2026-11-17T13:00:00+00:00", "details": None},
        {"run_id": 3, "script_name": "ac_weekly_report", "status": "success", "started_at": "2026-11-18T12:00:00+00:00", "details": {"usage": v2}},
        {"run_id": 4, "script_name": "ac_collect_rss", "status": "success", "started_at": "2026-11-18T11:00:00+00:00", "details": {}},
    ]
    since, until = date(2026, 11, 17), date(2026, 11, 18)
    rows, unmeasured, flags = C.ledger(runs, since, until)
    agg, total = C.aggregate(rows)
    v2usd = sum(x["usd"] for x in v2["calls"])
    check("legacy v1 total + v2 per-call rows both counted", abs(total["usd"] - (0.25 + v2usd)) < 1e-9, total)
    check("a model-calling run without usage is reported as unmeasured (not as $0)",
          [u["run_id"] for u in unmeasured] == [2])
    check("a run that never calls the model is not flagged", 4 not in [u["run_id"] for u in unmeasured])
    check("product split: daily_processing / command_brief", set(agg["product"]) == {"daily_processing", "command_brief"}, agg["product"].keys())
    rec = C.reconcile(rows, unmeasured, total, total["usd"] * 1.10, since, until)
    check("reconciliation: >2% difference is reported with causes, not as a failure",
          rec["within_threshold"] is False and len(rec["causes"]) >= 6 and rec["diff_pct"] > 2)
    rec2 = C.reconcile(rows, unmeasured, total, total["usd"] * 1.01, since, until)
    check("reconciliation: ≤2% difference is consistent", rec2["within_threshold"] is True)
    s7 = C.summarise(days=2, select=lambda table, params: runs, now=datetime(2026, 11, 18, 20, tzinfo=timezone.utc))
    check("summarise() for ops_status / digest", s7["unmeasured_runs"] == 1 and s7["by_product"].get("command_brief", 0) > 0)


if __name__ == "__main__":
    section_a(); section_b(); section_c(); section_d(); section_e(); section_f(); section_g(); section_h()
    print("\n{}".format("FAIL: " + "; ".join(FAILS) if FAILS else "PASS — cost accounting"))
    sys.exit(1 if FAILS else 0)
