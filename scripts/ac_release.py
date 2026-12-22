# -*- coding: utf-8 -*-
"""P0.1 — one release basis for all three products.

A key judgement that fails analytical QA is withheld (ac_intel.gate_key_
judgements). Until now only the KJ itself was removed: the development it
was built on, and watch items / gaps / outlook lines that restate it, still
reached the 4-slide briefing (slide 1 and the deep dive) and the Command
Brief (secondary watch, p.3, p.4). W47 KJ-04 and W51 KJ-01 are the proven
cases (acceptance test AT-01).

This module decides ONCE, before any product is built, what may be released:

* claim level: every sentence of a development that restates a withheld
  judgement is removed; the facts the judgement was built on stay when they
  stand on their own. A development whose title, fact or capability
  statement is emptied this way is held back whole.
* any watch item, intelligence gap, outlook line or bottom-line sentence is
  dropped when it names a withheld event id or restates the withheld
  judgement (keyword overlap, the rule ac_command_brief already uses for its
  own bottom line).
* bottom-line sentences that talk about the QA process itself ("one item is
  held for analyst review") are dropped: the count is stated once, from the
  manifest, by the renderer — never by generated prose (AT-02).

The full set stays in the payload for the analyst view
(payload["withheld_developments"], payload["release_manifest"]); the
products read only the released set. Pure functions, no I/O, no model call.
"""
import copy
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ac_claims  # noqa: E402
import ac_state  # noqa: E402

RELEASE_VERSION = "p0-1"      # rule family; claim model: ac_claims.VERSION

# Same tokeniser and threshold as ac_command_brief.validate_sentence.
_STOP = {
    "this", "that", "with", "from", "into", "which", "would", "could",
    "their", "there", "these", "those", "have", "been", "were", "will",
    "than", "then", "when", "what", "where", "while", "about", "after",
    "before", "under", "over", "between", "through", "such", "also", "only",
    "more", "most", "some", "other", "they", "them", "does", "being", "each",
    "first", "available", "indication", "indicates", "provides", "though",
    "remains", "programme", "program", "reporting", "capability",
    # generic analytical / procurement vocabulary: shared by almost every item
    "near", "term", "early", "late", "scale", "change", "changes", "stated",
    "introduce", "introduces", "production", "development", "decision",
    "contract", "aircraft", "delivery", "deliveries", "fighter", "fighters",
    "operation", "operations", "programmes", "taken", "level", "limited",
}
ECHO_MIN_SHARED = 4
_EVENT_REF_RX = re.compile(r"\bevents?\s+((?:#?\d{2,6}(?:\s*(?:,|and|&)\s*)?)+)",
                           re.I)
_PROCESS_RX = re.compile(r"\b(withheld|held for analyst review|analyst review|"
                         r"QA[- ]passed|analytical threshold)\b", re.I)


# Capitalised, but naming nobody: offices, service words, months.
_NOT_A_NAME = {"force", "forces", "secretary", "minister", "ministry", "defence", "defense", "army", "navy",
               "department", "chief", "staff", "january", "february", "march", "april", "june", "july",
               "august", "september", "october", "november", "december"}


def distinctive(text):
    """Names and designators: tokens that carry a digit AND a letter
    (YFQ-44A, F-35I, AH-64E, MQ-9B), acronyms (USAF, CCA, NYX) and
    capitalised words that do not open a sentence (Anduril, Taiwan, Apache).
    Years, bare numbers and generic hyphenated words (near-term) never
    count."""
    out = set()
    for s in sentences(text):
        for i, t in enumerate(re.findall(r"[A-Za-z0-9][A-Za-z0-9\-]{1,}", s)):
            has_d = any(c.isdigit() for c in t)
            has_a = any(c.isalpha() for c in t)
            if ((has_d and has_a and not re.fullmatch(r"\d+-[a-z]+", t))
                    or (t.isupper() and has_a and len(t) >= 3)
                    or (i > 0 and t[0].isupper() and len(t) >= 4
                        and not t[1:].isupper() and "-" not in t)):
                out.add(t.lower())
    return out - _NOT_A_NAME


def _norm(w):
    return w[:-1] if len(w) > 4 and w.endswith("s") and not w.endswith("ss") else w


def kw(text):
    out = set()
    for w in re.findall(r"[a-z0-9\-]{4,}", (text or "").lower()):
        if w in _STOP:
            continue
        out.add(_norm(w))
        if "-" in w:
            out |= {_norm(p) for p in w.split("-") if len(p) >= 4 and p not in _STOP}
    return out


def sentences(text):
    return [s for s in re.split(r"(?<!\bU\.S\.)(?<!\bU\.K\.)(?<=[.!?])\s+", (text or "").strip()) if s]


def event_ids_in(text):
    out = set()
    for m in _EVENT_REF_RX.finditer(text or ""):
        out |= {int(x) for x in re.findall(r"\d{2,6}", m.group(1))}
    return out


COMMON_NAME_SHARE = 0.3


def withheld_basis(judgements, developments=None):
    """[(id, supporting_event_ids, (words, names, claim words))].

    "claim words" = what the judgement ADDS to its evidence: its content
    words minus those of the facts it was built on (the `fact` field of the
    developments that share its events). Restating the evidence is allowed —
    it is the released fact; restating the inference is not."""
    devs = list(developments if developments is not None
                else (judgements or {}).get("_developments") or [])
    # An actor named in a large share of the week's items (USAF in a US-heavy
    # week) identifies nothing: only the rarer names and designators do.
    common = set()
    if len(devs) >= 4:
        df = {}
        for d in devs:
            for n in distinctive("{}. {}".format(d.get("title") or "", d.get("fact") or "")):
                df[n] = df.get(n, 0) + 1
        common = {n for n, c in df.items() if c / len(devs) > COMMON_NAME_SHARE}
    out = []
    for j in (judgements or {}).get("judgements_requiring_review") or []:
        ids = set()
        for x in j.get("supporting_event_ids") or []:
            try:
                ids.add(int(x))
            except (TypeError, ValueError):
                continue
        t = j.get("judgement") or ""
        facts = set()
        for d in devs:
            ev = {int(x) for x in d.get("event_ids") or [] if str(x).isdigit()}
            if ev & ids:
                facts |= kw(d.get("fact")) | kw(d.get("title"))
        words, names = kw(t), distinctive(t) - common
        # names are matched separately; a country or designator is never an
        # "inference word" (United States, NYX, 2030)
        name_words = set()
        for n in names:
            name_words |= kw(n)
        # a word two or more items outside this evidence also use says nothing
        # about THIS inference ("reporting", "fifth-generation" in a week with
        # two F-35 stories)
        others = [kw(" ".join(str(d.get(k) or "") for k in ("title", "fact", "capability_delta", "so_what")))
                  for d in devs if not ({int(x) for x in d.get("event_ids") or [] if str(x).isdigit()} & ids)]
        generic = {w for w in words if sum(w in o for o in others) >= 2}
        out.append((j.get("id"), ids, (words, names, words - facts - name_words - generic)))
    return out


ECHO_MIN_CLAIM = 2
_SERVICES = {"usaf", "raf", "usmc", "usn", "centcom", "nato", "vks", "raaf", "united", "states", "russia", "ukraine", "russian", "ukrainian"}


def _count(words):
    """Distinct ideas: "fifth-generation" and its parts are one, not three."""
    parts = {p for w in words if "-" in w for p in (_norm(x) for x in w.split("-"))}
    return len([w for w in words if w not in parts])



def echoes(text, basis):
    """The withheld judgement a text restates (id), or None.

    It restates the judgement when it names one of the judgement's events,
    or shares a name/designator with it AND at least two of the words the
    judgement adds to its evidence (its inference, not its facts)."""
    named = event_ids_in(text)
    toks, names = kw(text), distinctive(text)
    for jid, ids, (words, jnames, claim) in basis:
        if named & ids:
            return jid
        shared = names & jnames
        # a service or a command names a whole force, not a subject: alone it
        # needs twice the shared inference
        need = ECHO_MIN_CLAIM if shared - _SERVICES else 2 * ECHO_MIN_CLAIM
        if shared and _count(toks & claim) >= need:
            return jid
    return None


def echoes_shared(text, basis):
    """For analysis that shares a SOURCE with a withheld judgement without
    being its premise: one word of the withheld inference is enough."""
    named, toks = event_ids_in(text), kw(text)
    for jid, ids, (_words, _names, claim) in basis:
        if named & ids or toks & claim:
            return jid
    return None


def is_premise(d, judgement):
    """Does the judgement rest on this item's fact claim(s)? Sharing a source
    is not enough: one article supports many claims (AT-01.d).

    Explicit premise ids decide when the judgement carries them. Otherwise
    (older reports) inferred, on the safe side: the item covers at least half
    of the judgement's evidence, or its fact says what the judgement says."""
    ids = {int(x) for x in judgement.get("supporting_event_ids") or [] if str(x).isdigit()}
    ev = {int(x) for x in d.get("event_ids") or [] if str(x).isdigit()}
    explicit = judgement.get("premise_claim_ids")
    if explicit:
        return bool(set(explicit) & {ac_claims.claim_id(ac_claims.FACT, s_)
                                     for s_ in sentences(d.get("fact"))})
    if not ev & ids:
        return False
    text = judgement.get("judgement") or ""
    names = set().union(*[kw(n) for n in distinctive(text)] or [set()])
    said = (kw(d.get("fact")) | kw(d.get("title"))) & (kw(text) - names)
    return 2 * len(ev & ids) >= len(ids) or len(said) >= 3


def premises_of(judgement, developments):
    """Fact-claim ids a judgement rests on."""
    return {ac_claims.claim_id(ac_claims.FACT, s_) for d in developments or []
            if is_premise(d, judgement) for s_ in sentences(d.get("fact"))}


def _analyst_withhold(developments, j, barred_claims, dropped):
    """An analyst's decision on a claim id: the sentence goes wherever it
    stands, and what rests on it goes with it — the item's analysis and every
    key judgement built on it (moved to review)."""
    if not barred_claims:
        return
    for k in list(j.get("key_judgements") or []):
        own = ac_claims.claim_id(ac_claims.JUDGEMENT, k.get("judgement"))
        if own in barred_claims or premises_of(k, developments) & barred_claims:
            j["key_judgements"].remove(k)
            k["review_reasons"] = (k.get("review_reasons") or []) + [
                "claim withheld by the analyst" if own in barred_claims
                else "rests on a claim withheld by the analyst"]
            j.setdefault("judgements_requiring_review", []).append(k)
    for d in developments or []:
        lost = False
        for f, kind in (("fact", ac_claims.FACT), ("capability_delta", ac_claims.ANALYSIS),
                        ("so_what", ac_claims.ANALYSIS)):
            kept = []
            for s_ in sentences(d.get(f)):
                hit = ac_claims.claim_id(kind, s_) in barred_claims
                if hit or (lost and f != "fact"):
                    dropped.append({"field": "development." + f, "item": d.get("title"), "text": s_[:240],
                                    "reason": "claim withheld by the analyst" if hit
                                    else "rests on a claim withheld by the analyst"})
                    lost |= hit and f == "fact"
                else:
                    kept.append(s_)
            if d.get(f):
                d[f] = " ".join(kept)
        if lost and not d.get("fact"):
            d["_no_fact"] = True


# Statements about our own database, not about the world: never a "fact".
INTERNAL_RX = re.compile(
    r"canonical quantity|\bprogramme[- ]of[- ]record (?:records|carries|holds|canonical)|fleet baseline|"
    r"confidence is (?:assessed|rated)|scale year is|programme_id|"
    r"restates the existing programme|no programme delta|same programme of record", re.I)
_IDS = r"#?\d{3,5}(?:(?:,? and |, |/| & )#?\d{3,5})*"
# sentences about our own records: which record restates which other one
_RECORD_TALK = re.compile(r"^(?:Context )?Events? " + _IDS + r"(?:\s*\([^)]*\))?,? (?:is|are|remains?|has|have|restates?|both|all|"
                          r"derives?|confirms? the same|reports? the same|and same)\b", re.I)


def clean_refs(text):
    """Remove database record numbers from published wording. The reader sees
    sources in the source register, never "event 1473"."""
    out = []
    for s_ in sentences(text):
        if _RECORD_TALK.match(s_):
            continue
        s_ = re.sub(r"\s*\([^()]*\bevents?\s" + _IDS + r"[^()]*\)", "", s_, flags=re.I)
        s_ = re.sub(r"(\bevents?)\s*\(\s*" + _IDS + r"\s*\)", r"\1", s_, flags=re.I)
        s_ = re.sub(r"^(?:Context )?Events? " + _IDS + r"(?:\s*\([^)]*\))?:\s*(\w)", lambda m: m.group(1).upper(), s_)
        s_ = re.sub(r"^(?:Context )?Events? " + _IDS + r"\s+(notes?|confirms?|states?|records?|identif(?:y|ies)|reports?|describes?|values?|provides?)\b",
                    lambda m: "Reporting " + _VERB3.get(m.group(1).lower(), m.group(1)), s_)
        s_ = re.sub(r"\bper (?:context )?events? " + _IDS, "according to reporting", s_, flags=re.I)
        s_ = re.sub(r"\b(?:in|by|from) (?:context )?events? " + _IDS, "in reporting", s_, flags=re.I)
        s_ = re.sub(r"\b(?:context )?events? " + _IDS, "reporting", s_, flags=re.I)
        s_ = re.sub(r"\s+([,.;:])", r"\1", re.sub(r"\s{2,}", " ", s_)).strip()
        if s_:
            out.append(s_[0].upper() + s_[1:] if s_.startswith("reporting") else s_)
    return " ".join(out)


_VERB3 = {"note": "notes", "confirm": "confirms", "state": "states", "record": "records", "value": "values",
          "identify": "identifies", "report": "reports", "describe": "describes", "provide": "provides"}
_VERB3["reports"] = _VERB3["report"] = "describes"      # never "Reporting reports"
_ITEM_TEXT = ("fact", "capability_delta", "so_what", "lineage_note", "effect_timing_basis")

# One incident shows that it happened - not that procedures or a force failed.
OVERREACH_RX = re.compile(
    r"\b(?:breakdown in|systemic failure|(?:procedural|systemic) (?:or \w+ )?(?:failure|breakdown|warning|weakness)|"
    r"not (?:being )?(?:reliably|consistently|adequately) (?:maintained|applied|followed))\b", re.I)


_COUNT_TALK = re.compile(r"\b(?:all|the|of the) \d+ (?:in-period )?events\b|\bbaseline (?:aircraft )?quantit|\bevent records?\b", re.I)


def complete_bottom_line(j, developments, least=2):
    """An opening paragraph of one sentence is not a week. When the checks took
    the others out, the released items speak for themselves (their own
    sentence, no new wording)."""
    if not isinstance(j, dict):
        return
    text = " ".join(s for s in sentences(j.get("bottom_line") or "") if not _COUNT_TALK.search(s))
    have = sentences(text)
    if len(have) < least:
        used = distinctive(text)
        for d in sorted(leadership(developments), key=lambda d: -(d.get("significance") or 0)):
            s = ac_state.news_sentence(d)
            ids = distinctive("X " + str(d.get("title") or ""))
            if not s or len(s) > 340 or (ids and ids <= used):
                continue
            have.append(s if s.endswith((".", "!", "?")) else s + ".")
            used |= ids
            if len(have) >= 3:
                break
        # most important first: the items lead, the surviving summary follows
        n = len(sentences(text))
        have = have[n:] + have[:n]
        j["bottom_line_completed"] = True
    j["bottom_line"] = " ".join(have)


def drop_overreach(text, dropped, where):
    kept = []
    for s_ in sentences(text):
        if OVERREACH_RX.search(s_):
            dropped.append({"field": where, "text": s_[:240], "reason": "standing deficiency inferred from a single incident"})
        else:
            kept.append(s_)
    return " ".join(kept)


def strip_internal(d, dropped):
    """Remove database statements and event-record numbers from an item."""
    for f in ("fact", "capability_delta", "so_what"):
        kept = []
        for s_ in sentences(d.get(f)):
            if INTERNAL_RX.search(s_):
                dropped.append({"field": "development." + f, "item": d.get("title"), "text": s_[:240],
                                "reason": "statement about the internal database, not a sourced fact"})
                continue
            kept.append(s_)
        if d.get(f):
            d[f] = " ".join(kept)


def _dev_text(d):
    return " ".join(str(d.get(k) or "") for k in (
        "title", "fact", "capability_delta", "so_what"))


def _filter_list(items, basis, field, texts_of, dropped):
    kept = []
    for x in items or []:
        jid = echoes(texts_of(x), basis)
        if jid:
            dropped.append({"field": field, "text": texts_of(x)[:240],
                            "reason": "restates withheld judgement {}".format(jid)})
        else:
            kept.append(x)
    return kept


def filter_bottom_line(text, basis, dropped):
    kept = []
    for s in sentences(text):
        jid = echoes(s, basis) if basis else None
        if jid:
            dropped.append({"field": "bottom_line", "text": s[:240],
                            "reason": "restates withheld judgement {}".format(jid)})
        elif _PROCESS_RX.search(s):
            dropped.append({"field": "bottom_line", "text": s[:240],
                            "reason": "QA-process statement in generated prose "
                                      "(the count is rendered from the manifest)"})
        else:
            kept.append(s)
    return " ".join(kept)


DEV_FIELDS = ("title", "fact", "capability_delta", "so_what")


def _redact(text, basis):
    """(kept text, [(sentence, judgement id)]) — sentence-level."""
    kept, cut = [], []
    for s_ in sentences(text):
        jid = echoes(s_, basis)
        if jid:
            cut.append((s_, jid))
        else:
            kept.append(s_)
    return " ".join(kept), cut


ANALYSIS_FIELDS = ("capability_delta", "so_what")


def clean_items(items):
    """Record numbers out of every reader-visible field of development-like
    items (developments and the background list)."""
    for d in items or []:
        for f in _ITEM_TEXT:
            if d.get(f):
                d[f] = clean_refs(str(d[f]))
        if d.get("indicators_to_watch"):
            d["indicators_to_watch"] = [clean_refs(str(x)) for x in d["indicators_to_watch"]]


def _drop_named(developments, j, dropped):
    """A sentence that names a record of a withheld judgement goes before the
    record numbers are cleaned out of the wording (cleaning must not hide it)."""
    barred = {}
    for k in j.get("judgements_requiring_review") or []:
        for x in k.get("supporting_event_ids") or []:
            if str(x).isdigit():
                barred[int(x)] = k.get("id")
    if not barred:
        return
    for d in developments or []:
        own = {int(x) for x in d.get("event_ids") or [] if str(x).isdigit()}
        for f in ("fact",) + tuple(ANALYSIS_FIELDS):
            if f == "fact" and own & set(barred):
                continue                 # its own reported fact stands
            kept = []
            for s_ in sentences(d.get(f)):
                hit = event_ids_in(s_) & set(barred)
                if hit:
                    jid = barred[sorted(hit)[0]]
                    dropped.append({"field": "development.{}".format(f), "item": d.get("title"), "text": s_[:240],
                                    "reason": "names the evidence of withheld judgement {}".format(jid)})
                    d["_named_withheld"] = jid
                else:
                    kept.append(s_)
            if d.get(f):
                d[f] = " ".join(kept)


def apply(developments, judgements, analyst_withheld=None, events_by_id=None,
          articles_by_id=None):
    """Split the developments and filter the judgement layer IN PLACE.

    Claim level, not item level (P0.1 rule 2):
    * a development built on the SAME evidence as a withheld judgement keeps
      its reported fact (attributed, as fact) and loses its analysis — the
      capability statement and "why it matters" were drawn from the same
      evidence by the same reasoning that failed QA. Such a "fact only" item
      stays in the full report; it is not material for the leadership
      products (Command Brief, briefing), which need an assessment.
    * any other development loses only the sentences that restate a
      withheld judgement; if its title or fact is emptied it is held whole.

    Returns (released_developments, withheld_developments, manifest).
    `judgements` (dict) is modified: priority_watch, intelligence_gaps and
    bottom_line keep only releasable content.
    """
    j = judgements if isinstance(judgements, dict) else {}
    released, withheld, dropped, checks = [], [], [], []
    _drop_named(developments, j, dropped)
    clean_items(developments)            # wording only, before claims get their ids
    before = copy.deepcopy(developments or [])
    for d in developments or []:
        strip_internal(d, dropped)
        if d.get("lifecycle_stage") == "loss":
            for f in ("capability_delta", "so_what"):
                d[f] = drop_overreach(d.get(f), dropped, "development." + f)
    _analyst_withhold(developments, j, set(analyst_withheld or []), dropped)
    # The basis is computed on distinct items: a repeated item must not turn
    # the judgement's own names into "common" ones (AT-01.b).
    uniq = list({ac_claims.norm(d.get("fact")): d for d in reversed(developments or [])}.values())
    basis = withheld_basis(j, uniq)
    barred = set().union(*[ids for _, ids, _ in basis]) if basis else set()
    review = {k.get("id"): k for k in j.get("judgements_requiring_review") or []}
    for d in developments or []:
        if d.pop("_no_fact", None):
            d["release_status"] = "withheld_basis"
            d["release_reason"] = "its fact claim is withheld by the analyst"
            withheld.append(d)
            continue
        named = d.pop("_named_withheld", None)
        if named and not str(d.get("fact") or "").strip():
            d["release_status"] = "withheld_basis"
            d["release_reason"] = "restates withheld judgement {}".format(named)
            withheld.append(d)
            continue
        ev = {int(x) for x in d.get("event_ids") or [] if str(x).isdigit()}
        shared = [jid for jid, ids, _ in basis if ev & ids]
        if shared:
            # Claim level (AT-01.d/.e): analysis falls with the judgement when
            # the judgement rests on this item's fact. An item that merely
            # shares a source keeps its analysis, sentence by sentence.
            prem = [jid for jid in shared if is_premise(d, review.get(jid) or {})]
            sb = [b_ for b_ in basis if b_[0] in shared]
            for f in ANALYSIS_FIELDS:
                kept = []
                for s_ in sentences(d.get(f)):
                    jid = prem[0] if prem else echoes_shared(s_, sb)
                    if jid:
                        dropped.append({"field": "development.{}".format(f), "item": d.get("title"),
                                        "text": s_[:240], "reason": (
                                            "analysis on the premise of withheld judgement {}" if prem
                                            else "carries the inference of withheld judgement {}").format(jid)})
                    else:
                        kept.append(s_)
                if d.get(f):
                    d[f] = " ".join(kept)
            checks.append({"item": d.get("title"), "shares_source_with": shared, "premise_of": prem})
            full = all(d.get(f) or not o.get(f) for f in ANALYSIS_FIELDS
                       for o in [next((x for x in before if x.get("title") == d.get("title")
                                       and x.get("event_ids") == d.get("event_ids")), {})])
            d["release_status"] = "fact_only" if prem or not full else "released"
            d["release_reason"] = "{} {}".format(
                "fact stands; analysis withheld with judgement" if d["release_status"] == "fact_only"
                else "own claim; shares only a source with withheld judgement",
                ", ".join(map(str, prem or shared)))
            released.append(d)
            continue
        cuts = {}
        for f in DEV_FIELDS:
            if basis and d.get(f):
                kept, cut = _redact(str(d[f]), basis)
                if cut:
                    cuts[f] = (kept, cut)
        if not cuts:
            d["release_status"] = "released"
            released.append(d)
            continue
        jids = sorted({jid for _, c in cuts.values() for _, jid in c}, key=str)
        if any(f in ("title", "fact") and not kept.strip()
               for f, (kept, _) in cuts.items()):
            d["release_status"] = "withheld_basis"
            d["release_reason"] = "restates withheld judgement {}".format(
                ", ".join(map(str, jids)))
            withheld.append(d)
            continue
        for f, (kept, cut) in cuts.items():
            d[f] = kept
            for s_, jid in cut:
                dropped.append({"field": "development.{}".format(f),
                                "item": d.get("title"), "text": s_[:240],
                                "reason": "restates withheld judgement {}".format(jid)})
        d["release_status"] = "released_redacted"
        d["redacted_fields"] = sorted(cuts)
        released.append(d)

    if j:
        j["priority_watch"] = _filter_list(
            j.get("priority_watch"), basis, "priority_watch",
            lambda w: " ".join(str(w.get(k) or "") for k in (
                "issue", "why_it_matters", "next_observable")), dropped)
        j["intelligence_gaps"] = _filter_list(
            j.get("intelligence_gaps"), basis, "intelligence_gaps",
            lambda g: str(g or ""), dropped)
        j["bottom_line"] = filter_bottom_line(j.get("bottom_line") or "",
                                              basis, dropped)

    if j:       # after the checks above, which read the record numbers
        for k in (j.get("key_judgements") or []) + (j.get("judgements_requiring_review") or []):
            for f in ("judgement", "basis", "assessment", "alternative_explanation"):
                if k.get(f):
                    k[f] = clean_refs(str(k[f]))
        for w in j.get("priority_watch") or []:
            for f in ("issue", "why_it_matters", "next_observable"):
                if w.get(f):
                    w[f] = clean_refs(str(w[f]))
            w["why_it_matters"] = drop_overreach(w.get("why_it_matters"), dropped, "priority_watch")
        j["intelligence_gaps"] = [clean_refs(str(g)) for g in j.get("intelligence_gaps") or []]
        j["bottom_line"] = drop_overreach(clean_refs(j.get("bottom_line") or ""), dropped, "bottom_line")

    manifest = {
        "version": RELEASE_VERSION,
        "fact_only_developments": [d.get("title") for d in released
                                   if d.get("release_status") == "fact_only"],
        "withheld_judgements": [jid for jid, _, _ in basis],
        "withheld_event_ids": sorted(barred),
        "released_developments": len(released),
        "withheld_developments": [{
            "title": d.get("title"), "event_ids": d.get("event_ids") or [],
            "reason": d.get("release_reason")} for d in withheld],
        "dropped": dropped,
        "shared_evidence_checks": checks,
    }
    manifest["claims"] = ac_claims.ledger(before, released, j, premises_of,
                                          events_by_id, articles_by_id)
    return released, withheld, manifest


def leaks(product_texts, manifest, judgements_withheld, developments=None):
    """Post-build check (all products): every text that restates a withheld
    judgement or names a withheld event id. [] = clean."""
    basis = withheld_basis({"judgements_requiring_review": judgements_withheld},
                           developments or [])
    out = []
    for where, text in product_texts:
        jid = echoes(text, basis) if basis else None
        if jid:
            out.append({"where": where, "judgement": jid, "text": (text or "")[:200]})
    return out


def _walk(obj, path, out):
    if isinstance(obj, str):
        if len(obj) >= 24:
            out.append((path, obj))
    elif isinstance(obj, dict):
        # One item = one text: a watch line's issue, why and next observable
        # restate a judgement TOGETHER, rarely field by field.
        skip = ("micro_legend", "legend", "traceability", "dropped",
                "dropped_by_validation", "withheld_judgements_excluded")
        own = " ".join(v for k, v in obj.items()
                       if isinstance(v, str) and k not in skip)
        if len(own) >= 24:
            out.append((path, own))
        for k, v in obj.items():
            if k in skip or isinstance(v, str):
                continue
            _walk(v, "{}.{}".format(path, k), out)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            _walk(v, "{}[{}]".format(path, i), out)


def product_texts(payload):
    """Every published text of the three products, with its location."""
    out = []
    p = payload or {}
    _walk(p.get("bottom_line"), "report.bottom_line", out)
    _walk(p.get("key_judgements"), "report.key_judgements", out)
    for i, d in enumerate(p.get("developments") or []):
        # a fact-only item publishes its attributed fact by design
        fields = ("title",) if d.get("release_status") == "fact_only" else DEV_FIELDS
        txt = " ".join(str(d.get(k) or "") for k in fields)
        if txt.strip():
            out.append(("report.developments[{}]".format(i), txt))
    _walk(p.get("priority_watch"), "report.priority_watch", out)
    _walk(p.get("intelligence_gaps"), "report.intelligence_gaps", out)
    _walk(p.get("briefing"), "briefing", out)
    _walk(p.get("command_brief"), "command_brief", out)
    return out


def leadership(developments):
    """Developments the leadership products may use: released, assessed AND
    news of this week. An older event with new evidence stays in the full
    report, labelled; it never opens a commander's page (AT-08, AT-18)."""
    return [d for d in developments or []
            if d.get("release_status", "released") in ("released", "released_redacted")
            and d.get("novelty_class") not in (ac_state.EARLIER, ac_state.REPEAT)]
