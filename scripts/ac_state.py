# -*- coding: utf-8 -*-
"""P0.3 — state, money, time and novelty, decided once for every product.

Works on the event dicts of a report run (never on the database) and only
annotates; the value the extractor recorded is kept next to every change.

  planned_signature()  "plans to sign a contract" is a plan, whatever stage
                       label the extractor gave it                    (AT-05)
  contract_groups()    one contract reported several times counts once;
                       equal amount + date alone is only a CANDIDATE   (AT-06, AT-14)
  novelty()            new event / new milestone / new evidence of an
                       earlier event / repetition                      (AT-08..12)
  normalise()          applies all of them to a week
"""
import re
import ac_text
from datetime import date, timedelta

VERSION = "state-1"
CONTRACTED = {"contract_signed", "production", "delivery"}

_VERB = r"(?:sign|award|conclude|order|buy|purchase|procure|acquire|finali[sz]e|contract)"
PLAN_RX = re.compile(
    r"\b(?:plans?|planned|planning|intends?|intended|expects?|expected|aims?|seeks?|set|due|about|preparing|"
    r"proposes?|wants?|hopes?|scheduled|will|would|is|are)\s+(?:\w+\s+){0,2}?to\s+(?:\w+\s+)?" + _VERB +
    r"\b|\b(?:will|would|could|may|might)\s+(?:\w+\s+)?" + _VERB + r"\b", re.I)
DONE_RX = re.compile(
    r"\b(?:signed|awarded|concluded|finali[sz]ed|secured|won|contracted|exercised|ordered|placed an order|"
    r"was signed|has been signed|under (?:a|the|an existing) contract|contract dated)\b", re.I)
_PLAN_PASSIVE = re.compile(
    r"\b(?:expected|planned|scheduled|due|intended|set|likely|will|would|could|may|might|is|are)\s+(?:\w+\s+){0,2}?(?:to\s+)?be\s+(?:\w+\s+)?"
    r"(?:signed|awarded|concluded|finali[sz]ed|contracted|ordered)\b", re.I)
NOT_DONE_RX = re.compile(r"\b(?:not (?:yet )?(?:been )?(?:signed|awarded|concluded|finali[sz]ed)|"
                         r"no contract|unsigned|before (?:it is|being) signed)\b", re.I)

EARLIER, REPEAT, MILESTONE, NEW = ("new evidence of an earlier event", "repetition",
                                   "new milestone", "new event")


def _day(v):
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", str(v or ""))
    return date(int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else None


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def planned_signature(event):
    """True when the text only announces a future signature or award."""
    t = event.get("summary") or ""
    if NOT_DONE_RX.search(t):
        return True
    # "the contract is expected to be signed by 30 November": the participle
    # belongs to the plan and is no evidence of a signature
    rest = _PLAN_PASSIVE.sub(" ", t)
    return bool(PLAN_RX.search(t) or rest != t) and not DONE_RX.search(rest)


_GENERIC = {"the", "ministry", "defence", "defense", "contract", "air", "force", "us", "usaf", "million",
            "billion", "under", "same", "a", "an", "new", "block", "department"}


def _names(event):
    t = event.get("summary") or ""
    return {w.lower() for w in re.findall(r"\b[A-Z][A-Za-z0-9\-/()]{2,}", t)} - _GENERIC


def _same_contract(a, b):
    """'same' | 'candidate' | None. Amount and date never decide alone."""
    va, vb = _num(a.get("value_usd_m")), _num(b.get("value_usd_m"))
    if not va or not vb or abs(va - vb) > 0.03 * max(va, vb):
        return None
    da = _day(a.get("event_date")) or _day(a.get("announcement_date"))
    db_ = _day(b.get("event_date")) or _day(b.get("announcement_date"))
    if not da or not db_ or abs((da - db_).days) > 7:
        return None
    ca, cb = a.get("contract_number"), b.get("contract_number")
    if ca and cb:
        return "same" if ca == cb else None
    if a.get("programme_id") and a.get("programme_id") == b.get("programme_id"):
        return "same"
    shared = _names(a) & _names(b)
    said = re.search(r"\bsame \$?[\d.,]*\s*(?:million|billion)?.{0,20}contract|\bshared (?:with|contract)",
                     "{} {}".format(a.get("summary"), b.get("summary")), re.I)
    # supplier AND product (or prime) in common, not merely one country name
    if len(shared) >= 3 or (said and len(shared) >= 2):
        return "same"
    return "candidate" if shared else None


def contract_groups(events):
    """[{key, event_ids, value_usd_m, end_user_disputed}], candidates."""
    groups, cands = [], []
    for e in sorted(events, key=lambda x: x.get("event_id") or 0):
        if _num(e.get("value_usd_m")) is None:
            continue
        home = None
        for g in groups:
            rel = [_same_contract(e, m) for m in g]
            if "same" in rel:
                home = g
                break
            if "candidate" in rel:
                cands.append([g[0].get("event_id"), e.get("event_id")])
        (home.append(e) if home is not None else groups.append([e]))
    out = []
    for g in groups:
        users = {e.get("country_id") for e in g if e.get("country_id")}
        open_user = any(re.search(r"end[- ]user.{0,60}(?:not|un)|undisclosed customer", e.get("summary") or "", re.I)
                        for e in g)
        out.append({"key": "CG-{}".format(g[0].get("event_id")), "event_ids": [e.get("event_id") for e in g],
                    "value_usd_m": _num(g[0].get("value_usd_m")),
                    "beneficiaries_reported": sorted(users),
                    "end_user_disputed": bool(open_user and users),
                    "split_between_beneficiaries": "unknown" if len(users) > 1 else None})
    return out, cands


def _stage(e):
    return e.get("lifecycle_stage") or {"order": "contract_signed", "delivery": "delivery"}.get(e.get("event_type"), "other")


MONTHS = {m: i + 1 for i, m in enumerate(
    "january february march april may june july august september october november december".split())}
_PAST_RX = re.compile(r"\b(?:in|on|since|from|dated)\s+(?:\d{1,2}\s+)?(" + "|".join(MONTHS) +
                      r")?\s*(?:\d{1,2},?\s+)?(20\d\d)\b", re.I)
_ALREADY_RX = re.compile(r"\b(?:already|previously|earlier (?:this|last) year|last year)\b", re.I)
MILESTONES = {"contract_award", "first_delivery", "final_delivery", "ioc", "foc", "withdrawal_start",
              "production_start", "selection", "loss"}
LATE_DAYS = 14
ONCE = {"first_delivery", "final_delivery", "ioc", "foc"}


_FIRST_RX = re.compile(r"\bfirst\b", re.I)


def _same_first(a, b):
    """Both records tell of the same once-only milestone. The label alone is
    loose ("first_delivery" also stood on follow-on deliveries, on a live
    weapon shot, on training flights): both texts must say "first", give the
    same number, and tell largely the same story."""
    if a.get("milestone_kind") in ("ioc", "foc"):
        said = re.compile(r"\b(?:ioc|foc|(?:initial|full) operational capability)\b", re.I)
    elif a.get("milestone_kind") == "final_delivery":
        said = re.compile(r"\b(?:final|last|complet\w+)\b", re.I)
    else:
        said = _FIRST_RX
    qa, qb = _num(a.get("quantity")), _num(b.get("quantity"))
    da, db_ = _day(a.get("event_date")), _day(b.get("event_date"))
    if da and db_ and abs((da - db_).days) > 45:
        return False      # MQ-9B: handover in the US in March, arrival in Taiwan in December
    return bool(said.search(a.get("summary") or "") and said.search(b.get("summary") or "")
                and (qa is None or qb is None or qa == qb) and _variants_agree(a, b)
                and len(_content(a.get("summary")) & _content(b.get("summary"))) >= 0.35 * min(
                    len(_content(a.get("summary"))), len(_content(b.get("summary")))))


def _variants_agree(a, b):
    """False only when both records name a variant and the variants differ
    (F-16A and F-16 Block 70 each have a first delivery)."""
    x, y = (re.sub(r"[^a-z0-9]", "", str(e.get("variant_raw") or "").lower()) for e in (a, b))
    return not x or not y or x in y or y in x


def _content(text):
    return set(re.findall(r"[a-z0-9][a-z0-9\-]{3,}", (text or "").lower()))


def _same_story(a, b):
    x, y = _content(a.get("summary")), _content(b.get("summary"))
    return bool(x and y) and len(x & y) >= 0.4 * min(len(x), len(y))


def _figures_agree(a, b):
    for k in ("quantity", "value_usd_m"):
        x, y = _num(a.get(k)), _num(b.get(k))
        if x is not None and y is not None and abs(x - y) > 0.03 * max(x, y):
            return False
    return True


def _past_reference(event, before):
    """The text itself dates the event before the window ("in August 2025")."""
    for m in _PAST_RX.finditer(event.get("summary") or ""):
        y, mo = int(m.group(2)), MONTHS.get((m.group(1) or "").lower(), 12)
        if date(y, mo, 28) < before:
            return m.group(0)
    return None


def novelty(event, history, window_start, week=(), published=()):
    """(class, reason). `history` = approved events recorded before the
    window, `week` = the other events of the period. "Entered the database
    this week" is never news by itself, and a missing date is not invented."""
    occurred, prog, st = _day(event.get("event_date")), event.get("programme_id"), _stage(event)
    late_from = window_start - timedelta(days=LATE_DAYS)

    def peers(pool):
        return [h for h in pool if h.get("event_id") != event.get("event_id") and prog
                and h.get("programme_id") == prog and _stage(h) == st and _figures_agree(event, h)]
    if event.get("event_id") in published:
        return REPEAT, "already used in an earlier edition"
    for h in history:
        if h.get("event_id") != event.get("event_id") and _same_contract(event, h) == "same" and _stage(h) == st:
            return REPEAT, "same contract as event {}".format(h.get("event_id"))
    # A country receives its first aircraft of a type once, whatever programme
    # id the record was filed under (ROKAF C-390: three ids, reported as new
    # in W48, W49 and W51).
    if event.get("milestone_kind") in ONCE and event.get("type_id") and event.get("country_id"):
        for h in history:
            if h.get("event_id") != event.get("event_id") and h.get("milestone_kind") == event["milestone_kind"] \
                    and (h.get("type_id"), h.get("country_id")) == (event["type_id"], event["country_id"]) \
                    and _same_first(event, h):
                return REPEAT, "'{}' already recorded as event {}".format(
                    event["milestone_kind"].replace("_", " "), h.get("event_id"))
    for h in peers(history):
        hd = _day(h.get("event_date"))
        if (not occurred or not hd or abs((occurred - hd).days) <= 7) and _same_story(event, h):
            return REPEAT, "already recorded as event {}".format(h.get("event_id"))
    if occurred and occurred < late_from:
        return EARLIER, "occurred {}, before the window".format(occurred.isoformat())
    known = any(h.get("programme_id") == prog for h in history) if prog else False
    fresh = MILESTONE if known else NEW
    if occurred:
        return fresh, ("occurred {}{}".format(occurred.isoformat(), ", received late"
                                              if occurred < window_start else ""))
    # --- no event date -----------------------------------------------------
    for h in peers(week):
        hd = _day(h.get("event_date"))
        if hd and hd < late_from:
            return EARLIER, "event {} dates the same matter {}".format(h.get("event_id"), hd.isoformat())
    past = _past_reference(event, late_from) or (_ALREADY_RX.search(event.get("summary") or "") or [None])[0]
    if past:
        return EARLIER, "the source itself refers back ('{}')".format(past)
    ann = _day(event.get("announcement_date"))
    if event.get("evidence_kind") == "new_confirmation" and not (
            event.get("milestone_kind") in MILESTONES and ann and ann >= late_from):
        return EARLIER, "confirmation without its own dated milestone"
    return fresh, "event date not stated; announced {}".format(ann.isoformat() if ann else "unknown")


_OFFICIAL_RX = re.compile(r"\b(confirmed by|confirmed|ministry|centcom|general staff|official statement)\b", re.I)


def incident_groups(events):
    """AT-22: one night, several reports, one event. Same operator and type,
    dates within a day, both losses. The latest official account leads; the
    earlier ones stay linked as its history (first attributions change:
    F-16, Strait of Hormuz, 4 Dec 2026 - missile first, friendly fire once
    CENTCOM had reported)."""
    pool = [e for e in events if _stage(e) == "loss" and _day(e.get("event_date")) and e.get("type_id")]
    groups = []
    for e in sorted(pool, key=lambda x: str(x.get("event_date"))):
        for g in groups:
            h = g[0]
            if (h.get("type_id"), h.get("country_id")) == (e.get("type_id"), e.get("country_id")) and \
                    abs((_day(h["event_date"]) - _day(e["event_date"])).days) <= 1:
                g.append(e)
                break
        else:
            groups.append([e])
    out = []
    for g in (g for g in groups if len(g) > 1):
        lead = max(g, key=lambda e: (len(set(x.lower() for x in _OFFICIAL_RX.findall(e.get("summary") or ""))) > 0,
                                     str(e.get("announcement_date") or ""), str(e.get("created_at") or ""),
                                     e.get("event_id") or 0))
        rest = [e for e in g if e is not lead]
        qty = {_num(e.get("quantity")) for e in g if e.get("quantity") is not None}
        lead["incident_reports"] = [{"event_id": e.get("event_id"), "summary": (e.get("summary") or "")[:240]} for e in rest]
        lead["incident_quantity_disputed"] = len(qty) > 1
        for e in rest:
            e["same_incident_as"] = lead.get("event_id")
        out.append({"lead": lead.get("event_id"), "also": [e.get("event_id") for e in rest],
                    "quantity_disputed": len(qty) > 1})
    return out


def _same_report(a, b):
    """Two articles about one step of one programme: same operator, type and
    stage, the same day (or, undated, the same number or sum), and no figure
    that contradicts. One article listing two items means two items."""
    if not a.get("type_id") or (a.get("country_id"), a["type_id"], _stage(a)) != (b.get("country_id"), b.get("type_id"), _stage(b)):
        return False
    if not a.get("country_id") or a.get("article_id") == b.get("article_id"):
        return False
    # FQ-42A and FQ-44A sit under one catalogue type but are two aircraft
    na, nb = ({re.sub(r"\D", "", m) for m in re.findall(r"\b[A-Z]{1,4}-?\d{1,3}", str(x.get("variant_raw") or ""))} for x in (a, b))
    if na and nb and not na & nb:
        return False
    qa, qb, va, vb = (_num(x.get(k)) for k in ("quantity", "value_usd_m") for x in (a, b))
    if qa is not None and qb is not None and qa != qb:
        return False
    if va and vb and abs(va - vb) > 0.05 * max(va, vb):
        return False
    da, db_ = _day(a.get("event_date")), _day(b.get("event_date"))
    if da and db_:
        return abs((da - db_).days) <= 1
    return bool((qa is not None and qa == qb) or (va and vb))


def report_groups(events):
    """W52: one Gripen contract stood in the annex five times and moved the
    on-order figure four times. One lead per step; the others are its further
    reports: shown under it, and never moving the baseline again."""
    groups = []
    for e in sorted(events, key=lambda x: (_num(x.get("quantity")) is None, not _day(x.get("event_date")), x.get("event_id") or 0)):
        g = next((g for g in groups if _same_report(g[0], e)), None)
        if g:
            g.append(e)
        else:
            groups.append([e])
    out = []
    for g in (g for g in groups if len(g) > 1):
        mover = next((e for e in g if e.get("on_order_delta")), None)
        for e in g[1:]:
            e["same_report_as"] = g[0].get("event_id")
        for e in g:
            if e.get("on_order_delta") and e is not mover:
                e["on_order_delta"], e["on_order_delta_reason"] = 0, "another report of the same step; already counted once"
        out.append([e.get("event_id") for e in g])
    return out


def normalise(events, history, window_start, published=()):
    """Annotate the week's events in place; return the audit record."""
    changes = []
    for e in events:
        st = _stage(e)
        if st in CONTRACTED and planned_signature(e):
            e["lifecycle_stage_reported"] = e.get("lifecycle_stage_reported") or st
            e["lifecycle_stage"], e["contract_state"] = "selection", "planned"
            e["stage_correction_note"] = "the source reports a planned signature, not a signed contract"
            e["on_order_delta"] = 0
            changes.append([e.get("event_id"), st, "planned signature"])
        e["novelty"], e["novelty_reason"] = novelty(e, history, window_start, events, published)
        if e["novelty"] in (EARLIER, REPEAT) and e.get("on_order_delta"):
            e["on_order_delta_reported"], e["on_order_delta"] = e["on_order_delta"], 0
            # shown to the reader: no database record numbers
            why = re.sub(r"\bsame contract as event \d+", "same contract as one already recorded", str(e["novelty_reason"]))
            e["on_order_delta_reason"] = "{}: {}".format(e["novelty"], re.sub(r"\brecorded as event \d+", "recorded earlier", why))
            changes.append([e.get("event_id"), "on-order", "no movement from a repeated or earlier event"])
    groups, cands = contract_groups(events)
    first = {g["event_ids"][0] for g in groups}
    for g in groups:
        for i in g["event_ids"]:
            e = next(x for x in events if x.get("event_id") == i)
            e["contract_group"] = g["key"]
            e["value_counted"] = i in first and e.get("contract_state") != "planned" \
                and e["novelty"] not in (EARLIER, REPEAT)
            if g["end_user_disputed"]:
                e["end_user_disputed"] = True
    incidents = incident_groups(events)
    for e in events:
        if e.get("same_incident_as") and e["novelty"] in (NEW, MILESTONE):
            e["novelty"], e["novelty_reason"] = REPEAT, "same incident as event {}".format(e["same_incident_as"])
    lead = {}
    for e in sorted(events, key=lambda x: (str(x.get("event_date") or "9"), x.get("event_id") or 0)):
        if e["novelty"] in (NEW, MILESTONE) and e.get("milestone_kind") in ONCE and e.get("type_id") and e.get("country_id"):
            k = (e["milestone_kind"], e["type_id"], e["country_id"])
            first = lead.get(k)
            if first is not None and _same_first(first, e):
                e["novelty"], e["novelty_reason"] = REPEAT, "same milestone as event {}".format(first.get("event_id"))
            else:
                lead.setdefault(k, e)
    # one contract reported by several records is one piece of news
    for g in groups:
        for i in g["event_ids"][1:]:
            e = next(x for x in events if x.get("event_id") == i)
            if e["novelty"] in (NEW, MILESTONE) and _stage(e) == _stage(next(
                    x for x in events if x.get("event_id") == g["event_ids"][0])):
                e["novelty"], e["novelty_reason"] = REPEAT, "same contract as event {}".format(g["event_ids"][0])
    reports = report_groups(events)
    n = {}
    for e in events:
        n[e["novelty"]] = n.get(e["novelty"], 0) + 1
    return {"version": VERSION, "changes": changes, "shared_contracts": [g for g in groups if len(g["event_ids"]) > 1],
            "contract_match_candidates": cands, "incidents": incidents, "same_reports": reports, "novelty_counts": n,
            "note": "Every event of the period falls in exactly one novelty class; only new events and new "
                    "milestones are developments of the week."}


def development_novelty(d, week_events):
    """(class, driving event ids). An item is news of the week if one of its
    events is — or if another event of the same programme and week is: the
    real milestone may have been filed as "context" of an older contract
    (Taiwan MQ-9B, W51: item built on the 2022 contract, delivery on
    8 December left out)."""
    by = {e.get("event_id"): e for e in week_events}
    own = [by[int(i)] for i in d.get("event_ids") or [] if str(i).isdigit() and int(i) in by]
    progs = {e.get("programme_id") for e in own if e.get("programme_id")}
    sib = [e for e in week_events if e.get("programme_id") in progs and e not in own]
    for pool in (own, sib):
        hit = [e for e in pool if e.get("novelty") in (NEW, MILESTONE)]
        if hit:
            cls = NEW if any(e["novelty"] == NEW for e in hit) else MILESTONE
            return cls, sorted(e["event_id"] for e in hit)
    ks = {e.get("novelty") for e in own}
    return (EARLIER if EARLIER in ks else REPEAT if REPEAT in ks else None), []


def week_start(d):
    return d if isinstance(d, date) else _day(d)


# A letter of intent or an agreement is no contract until a source says so.
_INTENT_RX = re.compile(r"\b(letters? of intent|memorand(?:um|a)|\bMoU\b|\bLOI\b|trilateral agreement|framework agreement|declaration)\b", re.I)
_CONTRACT_RX = re.compile(r"\b(contract(?:s|ed)?|purchase order|awarded|order(?:s|ed)?)\b", re.I)
_TITLE_INTENT = re.compile(r"\bcontract (?:confirmed|signed|awarded|concluded)\b", re.I)
_TITLE_PLAN = [(re.compile(r"\bcontracts\b"), "plans to contract"), (re.compile(r"\bsigns\b"), "plans to sign"),
               (re.compile(r"\borders\b"), "plans to order"), (re.compile(r"\bawards\b"), "plans to award"),
               (re.compile(r"\b(?:contract signed|contracted)\b", re.I), "contract planned"),
               (re.compile(r"\bContract for\b"), "Planned contract for"), (re.compile(r"\bcontract for\b"), "planned contract for")]
OPS_STAGES = {"loss"}
_OPS_RX = re.compile(r"\b(shot down|shoot[- ]?down|downed|intercept(?:ed|s|ion)|struck|strike on|destroyed|damaged|"
                     r"crash(?:ed)?|combat (?:use|debut|sortie)|employed in combat|used in combat|air raid|"
                     r"scrambled|glide bomb|airspace violation)\b", re.I)


def news_sentence(d):
    """The sentence of the fact that carries this week's news: the first one
    that does not itself refer back to an earlier date (a 2023 contract is
    the background of a December 2026 modification, not its headline)."""
    ss = ac_text.split(d.get("fact"))
    ref = _day(d.get("news_date"))
    if ref:
        cut = ref - timedelta(days=30)
        for x in ss:
            dated = [date(int(y), MONTHS.get((m or "").lower(), 12), 28) for m, y in _PAST_RX.findall(x)]
            if not dated or max(dated) >= cut:
                return x
    return ss[0] if ss else ""


def is_operational(event):
    """Reported use, loss or engagement — not a procurement record."""
    return (event.get("event_type") == "incident" or _stage(event) in OPS_STAGES
            or bool(_OPS_RX.search(event.get("summary") or "")))


def is_news(event):
    return event.get("novelty") in (None, NEW, MILESTONE)


def annotate_developments(developments, week_events):
    """Novelty, contract state and shared value on every item, in place."""
    by = {e.get("event_id"): e for e in week_events}
    for d in developments or []:
        own = [by[int(i)] for i in d.get("event_ids") or [] if str(i).isdigit() and int(i) in by]
        d["novelty_class"], d["news_event_ids"] = development_novelty(d, week_events)
        dates = [x for x in (_day(by[i].get("event_date")) or _day(by[i].get("announcement_date"))
                             for i in d["news_event_ids"] if i in by) if x]
        d["news_date"] = max(dates).isoformat() if dates else None
        if own and any(e.get("contract_state") == "planned" for e in own) and all(
                e.get("contract_state") == "planned" or _stage(e) not in CONTRACTED for e in own):
            d["contract_state"], d["lifecycle_stage"] = "planned", "selection"
            for rx, new in _TITLE_PLAN:
                if rx.search(d.get("title") or ""):
                    d["title"] = rx.sub(new, d["title"], count=1)
                    break
        said = " ".join(str(e.get("summary") or "") for e in own)
        if own and _INTENT_RX.search(said) and not _CONTRACT_RX.search(said) and _TITLE_INTENT.search(d.get("title") or ""):
            d["title"] = _TITLE_INTENT.sub("agreement reported", d["title"])
            d["contract_state"], d["lifecycle_stage"] = "intent", "selection"
        if any(e.get("end_user_disputed") for e in own):
            d["end_user_disputed"] = True
        if own and d.get("value_usd_m") is not None:
            d["value_counted"] = any(e.get("value_counted") for e in own)
        if own:       # after normalisation: only events that still move it
            d["programme_delta"] = sum(int(e.get("on_order_delta") or 0) for e in own)
            d["baseline_moved"] = d["programme_delta"] != 0
        if d.get("novelty_class") in (EARLIER, REPEAT):
            d["programme_delta"], d["baseline_moved"] = 0, False
    return developments


def reconcile_base(prior_stats, in_window, rejected, published_at):
    """AT-11: why last week's published event count is not today's count. The
    published figure stands; each cause is counted, the rest is named unknown.

    in_window: last week's events by event date, as recorded today (not
    rejected); rejected: the same week's rejected ones."""
    st = prior_stats or {}
    pub = st.get("events_this_week")
    if pub is None:
        return None
    at = str(published_at or "")
    older = int((st.get("collection_health") or {}).get("new_confirmations_of_older_events") or 0)
    late = sum(str(e.get("created_at") or "") > at for e in in_window)
    gone = sum(str(e.get("created_at") or "") <= at and str(e.get("reviewed_at") or "") > at for e in rejected)
    now = len(in_window)
    rest = now - (int(pub) - older - gone + late)
    parts = ["{} of them were new evidence of earlier events, counted by arrival".format(older) if older else None,
             "{} rejected in review since".format(gone) if gone else None, "{} arrived after publication".format(late) if late else None,
             "{:+d} not explained by the records (re-dated or merged)".format(rest) if rest else None]
    return {"published": int(pub), "recomputed": now, "older_evidence": older, "rejected_since": gone, "arrived_since": late,
            "unexplained": rest, "note": "Last week's edition counted {}; by event date the same week now holds {}. {}. The published "
            "figure stands, and the two counts are not used as a trend.".format(pub, now, "; ".join(p for p in parts if p) or "No cause recorded")}


def published_corrections(week_events, earlier_editions):
    """AT-16: a correction or reassessment that concerns something an earlier
    edition published. The edition itself is never rewritten (it is archived);
    this week's report says what was stated, where, and what is reported now."""
    out = []
    for e in week_events:
        if e.get("evidence_kind") not in ("correction", "reassessment"):
            continue
        best = None
        for ed in earlier_editions or []:
            for d in (ed.get("payload") or {}).get("developments") or []:
                ids = {str(i) for i in d.get("event_ids") or []}
                same = str(e.get("same_incident_as") or "") in ids or str(e.get("event_id")) in ids or (
                    e.get("programme_id") and e.get("programme_id") == d.get("programme_id"))
                if not same:
                    cid, day = e.get("country_id"), str(e.get("event_date") or "")[:10]
                    same = bool(cid and day and cid in (d.get("country_ids") or []) and e.get("type_id") in (d.get("type_ids") or [])
                                and day in (str(d.get("event_date") or "")[:10], str(d.get("news_date") or "")[:10]))
                if same and (best is None or str(ed.get("week_label")) > best["week"]):
                    best = {"week": str(ed.get("week_label")), "stated": d.get("title")}
        if best:
            out.append(dict(best, now=e.get("summary"), kind=e["evidence_kind"], event_id=e.get("event_id"), recheck=True))
    return out


# AT-20 — purely Hungarian news is archived, not published: the reader knows
# his own force. Anything with a foreign party is judged on its own weight.
def domestic_hungarian(e, countries=None):
    if e.get("country_id") != "hun":
        return False
    if e.get("counterparty_country_id") not in (None, "", "hun"):
        return False
    text = " {} ".format(e.get("summary") or "")
    if re.search(r"\b(NATO|EU|European|allied|multinational|joint|foreign|international|Swedish|Saab|German|Airbus|Czech|Aero Vodochody|"
                 r"Turkish|American|U\.?S\.?|export(?:ed|s)?)\b", text):
        return False
    for c in (countries or {}).values():
        if c.get("country_id") != "hun" and len(c.get("name") or "") > 3 and re.search(r"\b" + re.escape(c["name"]) + r"\b", text):
            return False
    return True


def gate_judgements(judgements, week_events, developments=()):
    """A key judgement of the week needs news of the week under it (AT-09):
    background alone never carries one. The item counts, not only the cited
    record: Belgium's F-16 transfer (W50) cited the September decision while
    the new export licence stood in another record of the same programme.

    A judgement set aside here did not fail QA. It goes to its own list, so
    the facts and analysis beneath it stay usable."""
    by = {e.get("event_id"): e for e in week_events}
    moved = []
    for k in list((judgements or {}).get("key_judgements") or []):
        ids = {int(i) for i in k.get("supporting_event_ids") or [] if str(i).isdigit()}
        own = [by[i] for i in ids if i in by]
        items = [d for d in developments or [] if ids & {int(i) for i in d.get("event_ids") or [] if str(i).isdigit()}]
        if not own or any(is_news(e) for e in own) or any(d.get("novelty_class") in (NEW, MILESTONE) for d in items):
            continue
        judgements["key_judgements"].remove(k)
        k["set_aside_reason"] = "rests only on events from before the reporting window"
        judgements.setdefault("judgements_on_earlier_events", []).append(k)
        moved.append(k.get("id"))
    return moved


_CONF = {"low": 0, "moderate": 1, "high": 2}


def align_confidence(judgements, developments):
    """A judgement is never surer than the weakest item it rests on. It may be
    LESS sure: an inference across several facts is weaker than each fact."""
    fixed = []
    for k in (judgements or {}).get("key_judgements") or []:
        ids = {str(i) for i in k.get("supporting_event_ids") or []}
        sup = [d for d in developments or [] if ids & {str(i) for i in d.get("event_ids") or []} and d.get("confidence") in _CONF]
        cs = [d["confidence"] for d in sup]
        # built on ONE item: the same record, so one value - the lower one
        if len(sup) == 1 and _CONF.get(k.get("confidence"), 9) < _CONF[cs[0]]:
            fixed.append([sup[0].get("title"), cs[0], k["confidence"]])
            sup[0]["confidence_reported"], sup[0]["confidence"] = cs[0], k["confidence"]
        low = min(cs, key=_CONF.get) if cs else None
        if low and _CONF.get(k.get("confidence"), -1) > _CONF[low]:
            fixed.append([k.get("id"), k["confidence"], low])
            k["confidence_reported"], k["confidence"] = k["confidence"], low
    return fixed


def align_horizons(judgements, developments):
    """AT-07: one milestone, one effect horizon. A key judgement takes the
    horizon of the item it is built on (computed from the reported years);
    the model's own value is kept beside it when it differed."""
    fixed = []
    for k in (judgements or {}).get("key_judgements") or []:
        ids = {str(i) for i in k.get("supporting_event_ids") or []}
        best = max(developments or [], default=None,
                   key=lambda d: len(ids & {str(i) for i in d.get("event_ids") or []}))
        if not best or not ids & {str(i) for i in best.get("event_ids") or []}:
            continue
        t = best.get("effect_timing")
        if t and k.get("effect_timing") != t:
            k["effect_timing_reported"], k["effect_timing"] = k.get("effect_timing"), t
            fixed.append([k.get("id"), k["effect_timing_reported"], t])
    return fixed
