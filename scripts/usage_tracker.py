# -*- coding: utf-8 -*-
"""
usage_tracker.py — MINDEN MODELLHIVAS ELSZAMOLASA (RH-06, usage_v2)

Minden Anthropic API-hivas egy KONYVELESI SORT kap: ido, futas (workflow /
run / script), modell, cel (purpose), bemeneti / kimeneti / cache-tokenek,
szamitott koltseg, siker / hiba, es az ujraprobalkozasi kapcsolat (melyik
logikai hivas hanyadik kiserlete).

HASZNALAT:

    import usage_tracker as usage
    client = usage.client()                 # meres + HTTP-szintu kiserletek
    with usage.call_group("extract"):       # egy LOGIKAI hivas, cimkevel
        for attempt in range(3):            #   ... a sajat retry-ciklussal
            msg = client.messages.create(...)
    ...
    usage.report()
    db.finish_run(run, "success", n, details={"usage": usage.summary()})

MIT MER:
  * messages.create  — a valasz usage-mezoje;
  * messages.stream  — a get_final_message() usage-e; ha a stream megszakad,
    a reszleges pillanatkep usage-e ("error_partial"), es ha a hivo
    get_final_message() nelkul lep ki, akkor is ("incomplete");
  * ALKALMAZAS-SZINTU RETRY: minden tenyleges API-hivas KULON sor, ugyanazzal
    a group-azonositoval es novekvo attempt-szammal. Ami penzbe kerult
    (valasz erkezett), az mind szamolodik; ami nem (kivetel, valasz nelkul),
    az 0 tokennel, "error" statusszal szerepel. Kettos konyveles nincs:
    egy valasz pontosan egyszer kerul rogzitesre.
  * SDK-SZINTU RETRY: a usage.client() altal epitett kliens HTTP-horgai
    megszamoljak a /v1/messages kereseket es a valaszkodokat. Az SDK csak
    hibavalaszra (429 / 5xx / kapcsolat) probalkozik ujra; ezek nem kerulnek
    tokenbe, de a sorban latszanak (http_attempts, http_statuses).
  * NEM MERHETO UTAK: messages.batches, with_raw_response,
    with_streaming_response, client.beta, with_options — ezek megkerulnek a
    merest. Hasznalatuk nem szakitja meg a futast, de "untracked_paths"
    bejegyzest hagy, es a tesztek (scripts/test_usage_tracker.py) tiltjak.

SOSEM DOB KIVETELT a meres miatt: a meres a futas megfigyelese, nem a resze.
A hivo kivetele valtozatlanul tovabbmegy.

ARAK: config/model_prices.json (USD / millio token). Ismeretlen modellre
nincs kitalalt ar: a koltseg None, es a riport ezt kiirja.
"""
import contextlib
import contextvars
import itertools
import json
import os
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

__all__ = ["client", "wrap", "call_group", "purpose", "record", "summary",
           "report", "reset", "self_test", "SCHEMA"]

SCHEMA = "usage_v2"
BATCH_SUFFIX = " (batch)"
TOKEN_FIELDS = ("input", "output", "cache_write", "cache_read")

# Ezek a messages-attributumok megkerulnek a merest. A count_tokens ingyenes
# (nem general), ezert az atengedheto.
_UNTRACKED_MESSAGE_ATTRS = ("batches", "with_raw_response",
                            "with_streaming_response", "parse")
_UNTRACKED_CLIENT_ATTRS = ("beta", "completions", "with_options",
                           "with_raw_response", "with_streaming_response")

# Termek-kategoriak a cel (purpose) es a script alapjan — a koltsegriport
# ezek szerint bont: napi feldolgozas, heti jelentes, Command Brief, egyeb.
PRODUCT_BY_PURPOSE = {
    "gate": "daily_processing",
    "extract": "daily_processing",
    "weekly_developments": "weekly_report",
    "weekly_key_judgements": "weekly_report",
    "weekly_rewrite": "weekly_report",
    "weekly_bottom_line": "weekly_report",
    "command_brief_synthesis": "command_brief",
}


def _price_table():
    """A `config/model_prices.json` tartalma, vagy ures dict."""
    here = Path(__file__).resolve().parent
    for parent in [here] + list(here.parents)[:4]:
        candidate = parent / "config" / "model_prices.json"
        if candidate.is_file():
            try:
                with open(candidate, "r", encoding="utf-8") as fh:
                    return json.load(fh), str(candidate)
            except (OSError, ValueError):
                return {}, None
    return {}, None


def _now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _run_context():
    env = os.environ
    return {
        "script": Path(sys.argv[0]).name if sys.argv and sys.argv[0] else None,
        "workflow": env.get("GITHUB_WORKFLOW"),
        "run_id": env.get("GITHUB_RUN_ID"),
        "run_attempt": env.get("GITHUB_RUN_ATTEMPT"),
        "job": env.get("GITHUB_JOB"),
        "sha": (env.get("GITHUB_SHA") or "")[:12] or None,
        "event": env.get("GITHUB_EVENT_NAME"),
    }


def price_call(prices, model, row):
    """Egy konyvelesi sor koltsege USD-ben, vagy None, ha nincs ar."""
    is_batch = (model or "").endswith(BATCH_SUFFIX)
    base = model[: -len(BATCH_SUFFIX)] if is_batch else model
    p = prices.get(base) if isinstance(prices, dict) else None
    if not isinstance(p, dict) or p.get("input") is None:
        return None
    p = {k: (v or 0) for k, v in p.items() if isinstance(v, (int, float))}
    usd = (row.get("input", 0) * p.get("input", 0)
           + row.get("output", 0) * p.get("output", 0)
           + row.get("cache_write", 0) * p.get("cache_write", p.get("input", 0))
           + row.get("cache_read", 0) * p.get("cache_read", 0)) / 1_000_000.0
    if is_batch:
        usd = usd / 2.0   # Batch API: a szokasos ar fele
    return round(usd, 6)


def _usage_of(msg):
    """(tokens dict, ok) egy valasz-objektumbol; sosem dob."""
    try:
        u = getattr(msg, "usage", None)
        if u is None:
            return None
        return {
            "input": int(getattr(u, "input_tokens", 0) or 0),
            "output": int(getattr(u, "output_tokens", 0) or 0),
            "cache_write": int(getattr(u, "cache_creation_input_tokens", 0) or 0),
            "cache_read": int(getattr(u, "cache_read_input_tokens", 0) or 0),
        }
    except Exception:  # noqa: BLE001
        return None


# ── kontextus: logikai hivas (group), cel, HTTP-kiserletek ─────────────────

class _Group(object):
    __slots__ = ("id", "purpose", "attempts")

    def __init__(self, gid, purpose):
        self.id = gid
        self.purpose = purpose
        self.attempts = 0


_ctx_group = contextvars.ContextVar("usage_group", default=None)
_ctx_purpose = contextvars.ContextVar("usage_purpose", default=None)
_ctx_http = contextvars.ContextVar("usage_http", default=None)


class Tracker(object):
    """Konyvelesi sorok + modellenkenti osszesites."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.by_model = defaultdict(lambda: dict(
            calls=0, input=0, output=0, cache_write=0, cache_read=0))
        self.calls = []
        self.failed_calls = 0          # valasz jott, de a usage nem olvashato
        self.untracked_paths = []      # merest megkerulo API-ut hasznalata
        self._group_seq = itertools.count(1)
        self._call_seq = itertools.count(1)

    def new_group(self, purpose_name):
        return _Group("g{}".format(next(self._group_seq)), purpose_name)

    # -- egy tenyleges API-hivas rogzitese ---------------------------------
    def record_call(self, model, msg=None, status="ok", group=None,
                    attempt=None, purpose_name=None, method="create",
                    started=None, duration_ms=None, error=None, http=None,
                    tokens=None):
        try:
            if group is None:
                group = self.new_group(purpose_name or _ctx_purpose.get()
                                       or "unlabelled")
                group.attempts += 1
                attempt = group.attempts
            tok = tokens if tokens is not None else (
                _usage_of(msg) if msg is not None else None)
            if msg is not None and tok is None and status == "ok":
                # Valasz jott (es penzbe kerult), de a token-adat nem
                # olvashato: ez ISMERT, MERETLEN hivas.
                self.failed_calls += 1
                status = "ok_no_usage"
            key = model or getattr(msg, "model", None) or "(unknown)"
            if getattr(msg, "batch_priced", False):
                key = key + BATCH_SUFFIX
            row = {
                "seq": next(self._call_seq),
                "at": started or _now_iso(),
                "duration_ms": duration_ms,
                "model": key,
                "method": method,
                "purpose": group.purpose,
                "group": group.id,
                "attempt": attempt,
                "status": status,
                "stop_reason": getattr(msg, "stop_reason", None) if msg is not None else None,
                "error": (error or None) and str(error)[:160],
                "input": 0, "output": 0, "cache_write": 0, "cache_read": 0,
                "http_attempts": (http or {}).get("attempts"),
                "http_statuses": (http or {}).get("statuses"),
            }
            if tok:
                row.update(tok)
                agg = self.by_model[key]
                agg["calls"] += 1
                for f in TOKEN_FIELDS:
                    agg[f] += tok[f]
            self.calls.append(row)
        except Exception:  # noqa: BLE001 — a meres nem allithatja meg a futast
            self.failed_calls += 1

    def record(self, model, msg):
        """Visszafele kompatibilis: egy valasz, cimke nelkul."""
        self.record_call(model, msg)

    def flag_untracked(self, path):
        try:
            if path not in self.untracked_paths:
                self.untracked_paths.append(path)
            print("  [usage] WARNING: '{}' bypasses cost accounting".format(path))
        except Exception:  # noqa: BLE001
            pass

    # -- kimenet ------------------------------------------------------------
    def totals(self):
        out = dict(calls=0, input=0, output=0, cache_write=0, cache_read=0)
        for row in self.by_model.values():
            for k in out:
                out[k] += row[k]
        return out

    def cost(self, prices):
        return {m: price_call(prices, m, r) for m, r in self.by_model.items()}

    def summary(self):
        """A `pipeline_runs.details.usage` jsonb mezobe szant alak."""
        prices, price_path = _price_table()
        costs = self.cost(prices)
        known = [c for c in costs.values() if c is not None]
        by_purpose, by_product = {}, {}
        calls = []
        for c in self.calls:
            c = dict(c)
            c["usd"] = price_call(prices, c["model"], c) if any(
                c[f] for f in TOKEN_FIELDS) else 0.0
            calls.append(c)
            bp = by_purpose.setdefault(c["purpose"], dict(
                calls=0, errors=0, retries=0, input=0, output=0,
                cache_write=0, cache_read=0, usd=0.0, unpriced=0))
            bp["calls"] += 1
            if c["status"] not in ("ok",):
                bp["errors"] += 1
            if (c["attempt"] or 1) > 1:
                bp["retries"] += 1
            for f in TOKEN_FIELDS:
                bp[f] += c[f]
            if c["usd"] is None:
                bp["unpriced"] += 1
            else:
                bp["usd"] = round(bp["usd"] + c["usd"], 6)
        for p, v in by_purpose.items():
            prod = PRODUCT_BY_PURPOSE.get(p, "other")
            by_product[prod] = round(by_product.get(prod, 0.0) + v["usd"], 6)
        statuses = defaultdict(int)
        for c in calls:
            statuses[c["status"]] += 1
        return {
            "schema": SCHEMA,
            "run": _run_context(),
            "price_table": Path(price_path).name if price_path else None,
            "tokens_by_model": {m: dict(r) for m, r in self.by_model.items()},
            "tokens_total": self.totals(),
            "estimated_usd_by_model": costs,
            "estimated_usd_total": round(sum(known), 6) if known else None,
            "unrecorded_calls": self.failed_calls,
            "untracked_paths": list(self.untracked_paths),
            "api_calls": len(calls),
            "logical_calls": len({c["group"] for c in calls}),
            "status_counts": dict(statuses),
            "by_purpose": by_purpose,
            "usd_by_product": by_product,
            "calls": calls,
        }

    def report(self, title="TOKEN-FOGYASZTAS"):
        s = self.summary()
        print("\n" + title)
        print("-" * 72)
        if not s["calls"]:
            print("  (egyetlen modellhivas sem tortent)")
            return
        for p, v in sorted(s["by_purpose"].items()):
            print("  {:<26} hivas {:>4}  hiba {:>2}  retry {:>2}  in {:>9,}  out {:>8,}  "
                  "cache r/w {:>8,}/{:>7,}  ${:.4f}".format(
                      p, v["calls"], v["errors"], v["retries"], v["input"],
                      v["output"], v["cache_read"], v["cache_write"], v["usd"]))
        t = s["tokens_total"]
        print("  " + "-" * 70)
        print("  OSSZESEN: {} API-hivas ({} logikai), {:,} bemeneti + {:,} kimeneti token".format(
            s["api_calls"], s["logical_calls"],
            t["input"] + t["cache_write"] + t["cache_read"], t["output"]))
        if s["estimated_usd_total"] is not None:
            print("  SZAMITOTT KOLTSEG: ${:.4f}  termekenkent: {}".format(
                s["estimated_usd_total"], json.dumps(s["usd_by_product"])))
        else:
            print("  Koltseg nem szamolhato: hianyzik a config/model_prices.json")
        if s["unrecorded_calls"]:
            print("  [!] {} valasz token-adata nem volt kiolvashato".format(s["unrecorded_calls"]))
        if s["untracked_paths"]:
            print("  [!] merest megkerulo API-ut: {}".format(", ".join(s["untracked_paths"])))
        unl = s["by_purpose"].get("unlabelled")
        if unl:
            print("  [!] {} hivas cel-cimke nelkul".format(unl["calls"]))


# ── modul-szintu alapertelmezett tracker ────────────────────────────────

_default = Tracker()


def reset():
    _default.reset()


def save_local(script_name, root=None):
    """Tartalek, ha a futasnaplo nem irhato (pl. hianyzo migracio): a usage
    helyi JSON-fajlba kerul, hogy egyetlen hivas se maradjon nyom nelkul."""
    try:
        base = Path(root) if root else Path(__file__).resolve().parent.parent / "data"
        base.mkdir(parents=True, exist_ok=True)
        out = base / "usage_{}_{}.json".format(
            script_name, datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
        out.write_text(json.dumps(summary(), indent=1), encoding="utf-8")
        return out
    except Exception:  # noqa: BLE001
        return None


def record(model, msg):
    _default.record(model, msg)


def summary():
    return _default.summary()


def report(title="TOKEN-FOGYASZTAS"):
    _default.report(title)


@contextlib.contextmanager
def call_group(purpose_name, tracker=None):
    """Egy LOGIKAI modellhivas (a sajat retry-ciklusaval) — minden benne
    tortent API-hivas ugyanazt a group-azonositot es cimket kapja."""
    g = (tracker or _default).new_group(purpose_name)
    token = _ctx_group.set(g)
    try:
        yield g
    finally:
        _ctx_group.reset(token)


@contextlib.contextmanager
def purpose(purpose_name):
    """Cimke a group nelkuli hivasokhoz (minden hivas sajat group)."""
    token = _ctx_purpose.set(purpose_name)
    try:
        yield
    finally:
        _ctx_purpose.reset(token)


def _begin(tracker):
    """Egy API-hivas kezdete: group / attempt / HTTP-szamlalo."""
    g = _ctx_group.get()
    if g is None:
        g = tracker.new_group(_ctx_purpose.get() or "unlabelled")
    g.attempts += 1
    http = {"attempts": 0, "statuses": []}
    token = _ctx_http.set(http)
    return g, g.attempts, http, token, _now_iso(), time.time()


def _http_view(http, hooked):
    return http if hooked else None


# ── atlatszo burkolat ───────────────────────────────────────────────────

class _StreamProxy(object):
    def __init__(self, mgr, stream):
        self._mgr = mgr
        self._stream = stream

    def get_final_message(self):
        try:
            msg = self._stream.get_final_message()
        except Exception as exc:
            self._mgr._finish(status="error_partial", error=type(exc).__name__)
            raise
        self._mgr._finish(msg=msg, status="ok")
        return msg

    def __iter__(self):
        return iter(self._stream)

    def __getattr__(self, name):
        return getattr(self._stream, name)


class _StreamManager(object):
    def __init__(self, tracker, inner_mgr, kwargs, hooked):
        self._t = tracker
        self._inner = inner_mgr
        self._kw = kwargs
        self._hooked = hooked
        self._stream = None
        self._done = False
        self._state = None

    def __enter__(self):
        self._state = _begin(self._t)
        try:
            self._stream = self._inner.__enter__()
        except Exception as exc:
            self._finish(status="error", error=type(exc).__name__)
            raise
        return _StreamProxy(self, self._stream)

    def _finish(self, msg=None, status="ok", error=None):
        if self._done:
            return
        self._done = True
        g, attempt, http, token, started, t0 = self._state
        tokens = None
        if msg is None and self._stream is not None:
            # Megszakadt vagy le nem zart stream: a mar elszamolt tokenek a
            # pillanatkepben vannak.
            try:
                snap = getattr(self._stream, "current_message_snapshot", None)
                tokens = _usage_of(snap) if snap is not None else None
            except Exception:  # noqa: BLE001
                tokens = None
        self._t.record_call(
            self._kw.get("model"), msg, status=status, group=g, attempt=attempt,
            method="stream", started=started,
            duration_ms=int((time.time() - t0) * 1000), error=error,
            http=_http_view(http, self._hooked), tokens=tokens)
        try:
            _ctx_http.reset(token)
        except Exception:  # noqa: BLE001
            pass

    def __exit__(self, et, ev, tb):
        try:
            return self._inner.__exit__(et, ev, tb)
        finally:
            if not self._done:
                self._finish(status="error_partial" if et else "incomplete",
                             error=et.__name__ if et else None)


class _Messages(object):
    def __init__(self, inner, tracker, hooked):
        self._inner = inner
        self._tracker = tracker
        self._hooked = hooked

    def create(self, *args, **kwargs):
        g, attempt, http, token, started, t0 = _begin(self._tracker)
        try:
            msg = self._inner.create(*args, **kwargs)
        except Exception as exc:
            self._tracker.record_call(
                kwargs.get("model"), None, status="error", group=g,
                attempt=attempt, method="create", started=started,
                duration_ms=int((time.time() - t0) * 1000),
                error=type(exc).__name__, http=_http_view(http, self._hooked))
            _ctx_http.reset(token)
            raise
        if kwargs.get("stream"):
            # create(stream=True) nyers esemenyfolyamot ad, usage nelkul:
            # ezt az utat nem hasznaljuk, es nem merheto.
            self._tracker.flag_untracked("messages.create(stream=True)")
        self._tracker.record_call(
            kwargs.get("model"), msg, status="ok", group=g, attempt=attempt,
            method="create", started=started,
            duration_ms=int((time.time() - t0) * 1000),
            http=_http_view(http, self._hooked))
        _ctx_http.reset(token)
        return msg

    def stream(self, *args, **kwargs):
        return _StreamManager(self._tracker, self._inner.stream(*args, **kwargs),
                              kwargs, self._hooked)

    def __getattr__(self, name):
        if name in _UNTRACKED_MESSAGE_ATTRS:
            self._tracker.flag_untracked("messages." + name)
        return getattr(self._inner, name)


class _Client(object):
    def __init__(self, inner, tracker, hooked=False):
        self._inner = inner
        self._usage_hooked = hooked
        self.messages = _Messages(inner.messages, tracker, hooked)
        self._tracker = tracker

    def __getattr__(self, name):
        if name in _UNTRACKED_CLIENT_ATTRS:
            self._tracker.flag_untracked("client." + name)
        return getattr(self._inner, name)


def wrap(client, tracker=None, hooked=False):
    """Burkolt kliens, amely minden API-hivast elszamol. Ha a burkolas
    barmiert nem sikerul, az EREDETI klienst adja vissza."""
    try:
        if isinstance(client, _Client):
            return client
        return _Client(client, tracker or _default, hooked)
    except Exception:  # noqa: BLE001
        return client


def _on_request(request):
    try:
        if str(request.url.path).endswith("/v1/messages"):
            h = _ctx_http.get()
            if h is not None:
                h["attempts"] += 1
    except Exception:  # noqa: BLE001
        pass


def _on_response(response):
    try:
        if str(response.request.url.path).endswith("/v1/messages"):
            h = _ctx_http.get()
            if h is not None:
                h["statuses"].append(int(response.status_code))
    except Exception:  # noqa: BLE001
        pass


def client(tracker=None, http_transport=None, **kwargs):
    """Merest vegzo Anthropic-kliens. Az SDK sajat ujraprobalkozasait a
    HTTP-horgok lathatova teszik (http_attempts / http_statuses).
    `http_transport` csak tesztekhez (httpx.MockTransport)."""
    import anthropic  # lusta import: a modul anthropic nelkul is betoltheto
    try:
        extra = {"transport": http_transport} if http_transport is not None else {}
        http_client = anthropic.DefaultHttpxClient(
            event_hooks={"request": [_on_request], "response": [_on_response]},
            **extra)
        inner = anthropic.Anthropic(http_client=http_client, **kwargs)
        hooked = True
    except Exception:  # noqa: BLE001 — regi SDK: horgok nelkul
        inner = anthropic.Anthropic(**kwargs)
        hooked = False
    return wrap(inner, tracker, hooked)


# ── self-test (reszletes tesztek: scripts/test_usage_tracker.py) ─────────

class _FakeUsage(object):
    def __init__(self, i, o, cw=0, cr=0):
        self.input_tokens = i
        self.output_tokens = o
        self.cache_creation_input_tokens = cw
        self.cache_read_input_tokens = cr


class _FakeMsg(object):
    def __init__(self, usage, stop_reason="end_turn"):
        self.usage = usage
        self.stop_reason = stop_reason


class _FakeInnerMessages(object):
    def __init__(self):
        self.calls = 0

    def create(self, **kwargs):
        self.calls += 1
        return _FakeMsg(_FakeUsage(1000, 200, cw=500, cr=1500))


class _FakeInnerClient(object):
    def __init__(self):
        self.messages = _FakeInnerMessages()


def self_test():
    ok = [True]

    def check(label, cond):
        print("  {} {}".format("OK  " if cond else "BUKO", label))
        if not cond:
            ok[0] = False

    t = Tracker()
    inner = _FakeInnerClient()
    c = wrap(inner, t)
    with call_group("extract", t):
        c.messages.create(model="claude-sonnet-4-6", max_tokens=10)
    c.messages.create(model="claude-sonnet-4-6", max_tokens=10)
    c.messages.create(model="claude-haiku-4-5-20251001", max_tokens=10)
    check("a burkolat tovabbhivja az eredetit", inner.messages.calls == 3)
    check("modellenkent kulon szamol", t.by_model["claude-sonnet-4-6"]["calls"] == 2)
    check("cache-mezok kulon", t.by_model["claude-sonnet-4-6"]["cache_read"] == 3000)
    usd = price_call({"claude-sonnet-4-6": {"input": 3.0, "output": 15.0,
                                            "cache_write": 3.75, "cache_read": 0.30}},
                     "claude-sonnet-4-6", t.by_model["claude-sonnet-4-6"])
    check("a koltsegszamitas helyes", abs(usd - 0.01665) < 1e-6)
    s = t.summary()
    check("a summary jsonb-be irhato", bool(json.dumps(s)) and s["schema"] == SCHEMA)
    check("cel-cimke rogzitve", s["calls"][0]["purpose"] == "extract")
    print("\nSELF-TEST: {}".format("MINDEN RENDBEN" if ok[0] else "VAN BUKOTT ELLENORZES"))
    return 0 if ok[0] else 1


if __name__ == "__main__":
    sys.exit(self_test())
