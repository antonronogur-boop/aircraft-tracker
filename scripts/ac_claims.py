# -*- coding: utf-8 -*-
"""P0.1 — claim records: the unit of verification, approval and release.

One claim = one sentence of a development or one judgement. The claim id is
derived from what is said (kind + normalised text), so the same statement has
the same id in every week, item and product, whatever development carries it.

  Support is per sentence: only the event records that carry the statement
  are linked, and a figure found in none of them is listed.

  claim  -> many events -> many articles (sources)      supported_by
  source -> many claims                                  source_index()
  analysis / judgement -> the fact claims it rests on    premises

Decisions are per claim (released | withheld | needs_review). An analyst can
withhold a claim by id; everything that rests on it falls with it, wherever
it appears. Pure functions: no model, no database, no network.
"""
import hashlib
import re

VERSION = "claims-1"
FACT, ANALYSIS, JUDGEMENT = "fact", "analysis", "judgement"


def _sentences(text):
    return [s for s in re.split(r"(?<!\bU\.S\.)(?<!\bU\.K\.)(?<=[.!?])\s+", (text or "").strip()) if s]


def norm(text):
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def claim_id(kind, text):
    return "CL-" + hashlib.sha256("{}|{}".format(kind, norm(text)).encode("utf-8")).hexdigest()[:12]


def _ids(values):
    return [int(x) for x in values or [] if str(x).isdigit()]


def evidence_of(event_ids, events_by_id=None, articles_by_id=None):
    """The source records behind the events, one per article."""
    out, seen = [], set()
    for eid in event_ids:
        e = (events_by_id or {}).get(eid) or {}
        aid = e.get("article_id")
        if not aid or (eid, aid) in seen:
            continue
        seen.add((eid, aid))
        a = (articles_by_id or {}).get(aid) or {}
        out.append({"event_id": eid, "article_id": aid, "source_id": a.get("source_id"),
                    "url": a.get("url"), "published": a.get("publish_date"),
                    # the information owner, not the outlet; unknown stays unknown
                    "origin": e.get("originating_evidence_id")})
    return out


_NUM = re.compile(r"(?<![\w.\-])\d[\d,.]*\d|(?<![\w.\-])\d(?![\w\-])")
_WORDNUM = {w: str(i) for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve".split()) if i > 1}
_SMALL = {"this", "that", "with", "from", "have", "been", "were", "will", "under", "which", "their",
          "aircraft", "contract", "programme", "program", "event", "reported", "first"}


def numbers(text):
    """Figures a reader would quote; event-record ids and designators
    (F-16, MQ-9B) are not figures. Words up to twelve count as digits."""
    t = re.sub(r"\bevents?\s+[\d,\sand&#]+", " ", text or "", flags=re.I)
    out = {m.replace(",", "").rstrip(".") for m in _NUM.findall(t)}
    out |= {_WORDNUM[w] for w in re.findall(r"[a-z]+", t.lower()) if w in _WORDNUM}
    return {n[:-2] if n.endswith(".0") else n for n in out if n}


def _content(text):
    return {w for w in re.findall(r"[a-z0-9][a-z0-9\-]{3,}", (text or "").lower()) if w not in _SMALL}


def _event_text(e):
    vals = [e.get(k) for k in ("summary", "quantity", "quantity_claimed", "value_usd_m", "event_date",
                               "announcement_date", "expected_ioc_year", "delivery_start_year",
                               "delivery_end_year", "foc_year", "variant_raw")]
    v = e.get("value_usd_m")
    if v and float(v) >= 1000:
        vals.append("{:g}".format(float(v) / 1000))
    # 2026-06-17 -> 2026, 17 so a written-out date is recognised
    return " ".join(str(x).replace("-", " ") if re.match(r"^\d{4}-\d\d-\d\d$", str(x)) else str(x)
                    for x in vals if x is not None)


def support(sentence, event_ids, events_by_id):
    """(event ids whose record carries this statement, figures found in none
    of the item's records). No match -> ([], ...): not silently 'supported'."""
    evs = {i: (events_by_id or {}).get(i) for i in event_ids}
    evs = {i: _event_text(e) for i, e in evs.items() if e}
    want = _content(sentence)
    hit = [i for i, t in evs.items() if len(want & _content(t)) >= min(3, max(1, len(want) // 3))]
    have = set().union(*[numbers(t) for t in evs.values()] or [set()])
    have |= {str(int(n)) for n in have if n.isdigit()}
    return sorted(hit), sorted(n for n in numbers(sentence) if n not in have) if evs else []


def of_development(d, events_by_id=None, articles_by_id=None):
    """Claims of one development; analysis rests on the item's fact claims."""
    ids = _ids(d.get("event_ids"))
    ev = evidence_of(ids, events_by_id, articles_by_id)
    facts = []
    for s in _sentences(d.get("fact")):
        hit, odd = support(s, ids, events_by_id)
        facts.append({"claim_id": claim_id(FACT, s), "kind": FACT, "field": "fact", "text": s,
                      "event_ids": hit, "supported_by": [x for x in ev if x["event_id"] in hit],
                      "figures_not_in_evidence": odd, "premises": []})
    prem = [c["claim_id"] for c in facts]
    return facts + [{"claim_id": claim_id(ANALYSIS, s), "kind": ANALYSIS, "field": f, "text": s,
                     "event_ids": ids, "supported_by": [], "premises": prem}
                    for f in ("capability_delta", "so_what") for s in _sentences(d.get(f))]


def origins(claim):
    """(known independent origins, links with unknown origin). Unknown origin
    never counts as independent."""
    known = {x["origin"] for x in claim["supported_by"] if x.get("origin")}
    unknown = {x["article_id"] for x in claim["supported_by"] if not x.get("origin")}
    return len(known), len(unknown)


def ledger(before, after, judgements, premises_of, events_by_id=None, articles_by_id=None,
           reasons=None):
    """The claim register of one edition. `before` = developments as written,
    `after` = as released; a claim absent from the released text is withheld."""
    kept = set()
    for d in after or []:
        kept |= {c["claim_id"] for c in of_development(d)}
    recs = {}

    def add(c, ref, decision):
        r = recs.get(c["claim_id"])
        if r is None:
            r = recs[c["claim_id"]] = dict(c, appears_in=[], decision=decision,
                                           reason=(reasons or {}).get(c["claim_id"]))
            r["origins_known"], r["origins_unknown"] = origins(c)
        else:       # same statement elsewhere: merge its evidence
            r["event_ids"] = sorted(set(r["event_ids"]) | set(c["event_ids"]))
            for x in c["supported_by"]:
                if x not in r["supported_by"]:
                    r["supported_by"].append(x)
            r["premises"] = sorted(set(r["premises"]) | set(c["premises"]))
            r["origins_known"], r["origins_unknown"] = origins(r)
        r["appears_in"].append(ref)
    for d in before or []:
        for c in of_development(d, events_by_id, articles_by_id):
            add(c, "{}.{}".format((d.get("title") or "")[:80], c["field"]),
                "released" if c["claim_id"] in kept else "withheld")
    j = judgements or {}
    for key, dec in (("key_judgements", "released"), ("judgements_requiring_review", "needs_review")):
        for k in j.get(key) or []:
            t = k.get("judgement") or ""
            add({"claim_id": claim_id(JUDGEMENT, t), "kind": JUDGEMENT, "field": key, "text": t,
                 "event_ids": _ids(k.get("supporting_event_ids")), "supported_by": [],
                 "premises": sorted(premises_of(k, before))}, str(k.get("id")), dec)
    return {"version": VERSION, "claims": list(recs.values()),
            "counts": {d: sum(1 for r in recs.values() if r["decision"] == d)
                       for d in ("released", "withheld", "needs_review")}}


def source_index(led):
    """article_id -> the claims it supports (one source, many claims)."""
    out = {}
    for c in led["claims"]:
        for x in c["supported_by"]:
            out.setdefault(x["article_id"], set()).add(c["claim_id"])
    return {k: sorted(v) for k, v in out.items()}
