# -*- coding: utf-8 -*-
"""P1.1 / P1.2 — documented use of air power, and the weekly Russia-Ukraine log.

What was used, for what, where, when — separate from "what happened to the
programme". Two record kinds (table ac_employment):

  employment   one documented use (demonstration, exercise, air policing,
               operational use, combat use, loss, return to service)
  daily_tally  one issuer's own count for one reporting period, in the
               issuer's own categories

Rules, all deterministic:
  * a use can be confirmed while its result, exact type or "first ever" claim
    is not: the unproven part is dropped, the proven part stays;
  * a demonstration or exercise never proves combat performance;
  * an update or a weekly summary never adds to the daily reports (AT-22);
  * a weekly total exists only when every day is there, in the same
    categories, from the same issuer (AT-23); a missing day is a ticket;
  * "shot down or suppressed" in one figure gives no shoot-down rate;
  * a fully checked quiet week and a week without sources are different
    states, and neither says "nothing changed" (AT-24).
No model call and no database access here."""
import re
import unicodedata

import ac_text
from datetime import date, timedelta

VERSION = "p1-employment-1"
KINDS = ("employment", "daily_tally")
CONTEXTS = ("demonstration", "exercise", "air_policing", "operational_use",
            "combat_use", "loss_or_damage", "return_to_service")
ROLES = ("strike", "air_defence", "air_policing", "isr", "aew_c2", "airlift", "tanker", "electronic_warfare",
         "one_way_attack", "counter_uas", "training", "maritime", "rescue", "other")
EQUIPMENT_LEVELS = ("type", "family", "category", "unknown")
USE_STATUS = ("claimed", "confirmed_by_operator", "independently_confirmed", "disputed")
RESULT_STATUS = ("none_stated", "claimed", "confirmed", "disputed")
SIDES = ("ukr", "rus", "third")
WINDOWS = ("overnight", "daytime", "day24", "weekly", "other")
CONTEXT_LABEL = {"demonstration": "Demonstration", "exercise": "Exercise", "air_policing": "Air policing",
                 "operational_use": "Operational use", "combat_use": "Combat use", "loss_or_damage": "Loss or damage",
                 "return_to_service": "Return to service"}
LIMITS = {
    "demonstration": "Shows the function under trial conditions; it does not establish operational clearance.",
    "exercise": "Shows the task was carried out in training; it does not establish combat performance.",
    "air_policing": "A scramble is not an interception, and neither proves an airspace violation.",
}
_FIRST = re.compile(r"\b(first[- ]ever|first (?:time|combat|operational|known|recorded|documented|confirmed)|for the first time|"
                    r"never before|unprecedented|world'?s first|historic first)\b", re.I)
TALLY_INTS = ("launched", "launched_jet", "neutralised_combined", "shot_down", "suppressed", "lost_track",
              "missiles_launched", "missiles_neutralised", "hit_locations", "debris_locations")


def _day(v):
    try:
        return date.fromisoformat(str(v)[:10])
    except (TypeError, ValueError):
        return None


def _pick(v, allowed, default=None):
    v = str(v or "").strip().lower()
    return v if v in allowed else default


def _int(v):
    try:
        n = int(v)
    except (TypeError, ValueError):
        return None
    return n if n >= 0 else None


def sentences(t):
    return ac_text.split(t, capital=True)


def issuer_key(side, issuer):
    """The series an official count belongs to. Only the Ukrainian Air Force and
    the Russian Defence Ministry issue the daily series; a General Staff loss
    table or a president's weekly figure is another series and never fills a day."""
    s = str(issuer or "").lower()
    if side == "ukr" and re.search(r"air force|повітрян|пс зсу", s):
        return "ukr-air-force"
    if side == "rus" and re.search(r"defen[cs]e ministry|ministry of defen[cs]e|минобороны|министерств\w* обороны|\bmod\b", s):
        return "rus-mod"
    return re.sub(r"[^\w]+", "-", s).strip("-") or "unknown"


def unit_key(unit):
    """One category name for the same category in changing words and languages."""
    s = str(unit or "").lower()
    if re.search(r"shahed|geran|gerbera|drone|uav|unmanned|бпла|беспилот|безпілот|дрон|шахед", s):
        return "drones"
    if re.search(r"missile|ракет", s):
        return "missiles"
    return s.strip()


def clean(raw):
    """(record, notes). Keeps what is evidenced, drops what is not.
    record is None only when nothing usable is left."""
    notes = []
    kind = _pick(raw.get("record_kind"), KINDS, "employment")
    r = {k: raw.get(k) for k in ("employment_id", "article_id", "issuer", "location", "issuer_period", "incident_key",
                                 "change_vs_earlier", "prior_state", "evidence_note", "created_at", "review_status",
                                 "published_at", "country_id", "location_country_id", "type_id")}
    r["record_kind"] = kind
    r["side"] = _pick(raw.get("side"), SIDES, "third")
    r["war_related"] = bool(raw.get("war_related") or r["side"] in ("ukr", "rus"))
    r["event_start"], r["event_end"] = (_day(raw.get(k)) for k in ("event_start", "event_end"))
    r["report_day"] = _day(raw.get("report_day")) or r["event_end"] or r["event_start"]
    for k in ("event_start", "event_end", "report_day"):
        r[k] = r[k].isoformat() if r[k] else None
    r["related_event_ids"] = [int(i) for i in raw.get("related_event_ids") or [] if str(i).isdigit()]
    if kind == "daily_tally":
        t = raw.get("tally") or {}
        r["tally"] = {k: _int(t.get(k)) for k in TALLY_INTS}
        r["tally"]["unit"] = str(t.get("unit") or "").strip()[:200]
        r["tally"]["means"] = [str(x)[:60] for x in t.get("means") or []][:6]
        r["tally"]["preliminary"] = bool(t.get("preliminary"))
        r["issuer_key"], r["unit_key"] = issuer_key(r["side"], r.get("issuer")), unit_key(r["tally"]["unit"])
        # The Russian ministry's one word ("intercepted and destroyed") names no
        # method: it is the combined figure, whatever field it was read into.
        if r["side"] == "rus" and r["tally"]["neutralised_combined"] is None and r["tally"]["suppressed"] is None:
            r["tally"]["neutralised_combined"], r["tally"]["shot_down"] = r["tally"]["shot_down"], None
        r["window"] = _pick(raw.get("window") or raw.get("window_kind"), WINDOWS, "other")
        r["summary"] = str(raw.get("summary") or "").strip()[:600]
        if not r["report_day"] or not any(r["tally"].get(k) is not None for k in TALLY_INTS):
            return None, ["a daily count without a day or without a figure"]
        return r, notes
    r["context"] = _pick(raw.get("context"), CONTEXTS)
    r["role"] = _pick(raw.get("role"), ROLES, "other")
    r["equipment"] = str(raw.get("equipment") or "").strip()[:120]
    r["equipment_level"] = _pick(raw.get("equipment_level"), EQUIPMENT_LEVELS, "unknown")
    r["equipment_category"] = str(raw.get("equipment_category") or "").strip()[:80]
    r["use_status"] = _pick(raw.get("use_status"), USE_STATUS, "claimed")
    r["result_status"] = _pick(raw.get("result_status"), RESULT_STATUS, "none_stated")
    r["result"] = str(raw.get("result") or "").strip()[:300]
    if not r["context"]:
        return None, ["no usable context of use"]
    # the exact type is a separate claim: fall back to the proven category
    if r["equipment_level"] in ("category", "unknown") and r["type_id"]:
        notes.append("type not evidenced: {} -> category only".format(r["type_id"]))
        r["type_id"] = None
    kept = []
    for s in sentences(raw.get("summary")):
        if _FIRST.search(s) and not raw.get("first_claim_evidence"):
            s2 = re.sub(r",?\s*(?:in|as|marking|which (?:is|was))?\s*(?:the |its |a )?" + _FIRST.pattern + r"[^,.;]*", "", s, flags=re.I)
            notes.append("unproven 'first' claim removed: " + s[:120])
            s = "" if _FIRST.search(s2) or len(s2.split()) < 5 else s2.strip()
        if s:
            kept.append(s if s.endswith((".", "!", "?")) else s + ".")
    r["summary"] = " ".join(kept)[:900]
    if r["context"] in ("demonstration", "exercise") and r["result_status"] in ("claimed", "confirmed"):
        notes.append("a trial or exercise result is not a combat result")
        r["result_status"] = "none_stated"
    if r["result_status"] == "none_stated":
        r["result"] = ""
    if not r["summary"]:
        return None, notes + ["nothing evidenced is left after removing unproven claims"]
    return r, notes


def _version_key(r):
    return (str(r.get("published_at") or r.get("created_at") or ""), r.get("employment_id") or 0)


def tally_versions(records):
    """One count per issuer, reporting day and window: the latest version. The
    earlier ones stay listed as versions, never added (AT-22)."""
    groups = {}
    for r in records:
        if r["record_kind"] == "daily_tally":
            groups.setdefault((r["side"], r["issuer_key"], r["report_day"], r["window"]), []).append(r)
    out = []
    for g in groups.values():
        g = sorted(g, key=_version_key)
        last = dict(g[-1], tally=dict(g[-1]["tally"]), versions=[x.get("article_id") for x in g])
        # another outlet's copy of the SAME statement may fill a figure this
        # copy left out; a different statement never does
        for x in reversed(g[:-1]):
            same = all(x["tally"].get(k) == last["tally"].get(k) for k in ("launched", "neutralised_combined"))
            for k in TALLY_INTS if same else ():
                if last["tally"].get(k) is None:
                    last["tally"][k] = x["tally"].get(k)
        out.append(last)
    return sorted(out, key=lambda r: (r["report_day"], r["side"]))


_DESIG = re.compile(r"\b[A-Z][A-Za-z]{0,3}(?:/[A-Z])?-?\d{1,4}")
_PLACE_STOP = {"area", "region", "near", "approximately", "north", "south", "east", "west", "northern", "southern", "eastern",
               "western", "central", "airspace", "over", "province", "oblast", "district", "city", "base", "airbase"}
_HEDGED = re.compile(r"\b(?:likely|probabl[ey]|presum\w+|believed|suspected|possibl[ey]|apparently)\b", re.I)


def _designators(r):
    """F/A-18, F-18 and F18 are one name; so are Kh-101 and Kh101."""
    return {re.sub(r"/[A-Z]|-", "", m).lower() for m in _DESIG.findall("{} {}".format(r.get("equipment") or "", r.get("summary") or ""))}


def _places(r):
    t = unicodedata.normalize("NFKD", str(r.get("location") or "")).encode("ascii", "ignore").decode().lower()
    return {w for w in re.findall(r"[a-z]{5,}", t)} - _PLACE_STOP


def same_use(a, b):
    """Two articles about one use, although each names the place its own way
    (W53: the Kh-101 shot down over Finland stood on the page three times).
    Same operator, day and kind of use, AND the same weapon and target - or
    the same place and one of them. In the theatre itself many alike uses
    happen in one night: there the place must always agree."""
    if not a.get("country_id") or a.get("country_id") != b.get("country_id") or a["context"] != b["context"]:
        return False
    if not a["event_start"] or a["event_start"] != b["event_start"]:
        return False
    names, places = _designators(a) & _designators(b), _places(a) & _places(b)
    if a["country_id"] in ("ukr", "rus"):
        return bool(names and places)
    return len(names) >= 2 or bool(names and places)


def merge_incidents(records):
    """One use = one item, however many reports, updates and summaries."""
    groups = {}
    for i, r in enumerate(x for x in records if x["record_kind"] == "employment"):
        key = r.get("incident_key") or "#{}".format(r.get("employment_id") or i)
        home = key if key in groups else next((k for k, g in groups.items() if any(same_use(r, x) for x in g)), key)
        groups.setdefault(home, []).append(r)
    out = []
    strength = {"independently_confirmed": 3, "disputed": 2, "confirmed_by_operator": 1, "claimed": 0}
    for g in groups.values():
        g = sorted(g, key=_version_key)
        lead = dict(g[-1])
        if len({x.get("incident_key") for x in g}) > 1:
            # separate accounts of one use: the careful wording leads ("highly
            # likely a Kh-101"), then the fuller one
            best = max(g, key=lambda x: (bool(_HEDGED.search(x["summary"])), len(x["summary"])))
            lead.update({k: best[k] for k in ("summary", "location", "equipment", "equipment_level", "result_status", "result")})
        lead["article_ids"] = list(dict.fromkeys(x["article_id"] for x in g if x.get("article_id")))
        lead["use_status"] = max((x["use_status"] for x in g), key=lambda s: strength[s])
        # AT-16: a refutation that comes after the last confirmation stands
        if g[-1]["use_status"] == "disputed" or any(x["use_status"] == "disputed" and not any(
                strength[y["use_status"]] == 3 for y in g[i + 1:]) for i, x in enumerate(g)):
            lead["use_status"] = "disputed"
        lead["event_start"] = min([x["event_start"] for x in g if x["event_start"]] or [lead["event_start"]] or [None])
        lead["reports"] = len(g)
        out.append(lead)
    return out


def week_days(start, end):
    a, b = _day(start), _day(end)
    return [(a + timedelta(days=i)).isoformat() for i in range((b - a).days + 1)]


def side_week(tallies, side, days, window="overnight"):
    """The issuer's week: complete only if every day is there in the same unit."""
    main = {"ukr": "ukr-air-force", "rus": "rus-mod"}[side]
    rows = [t for t in tallies if t["side"] == side and t["window"] == window and t["report_day"] in days]
    if any(t["issuer_key"] == main for t in rows):
        rows = [t for t in rows if t["issuer_key"] == main]
    have = {t["report_day"] for t in rows}
    missing = [d for d in days if d not in have]
    units = {t["unit_key"] for t in rows}
    issuers = {t["issuer_key"] for t in rows}
    ok = bool(rows) and not missing and len(units) == 1 and len(issuers) == 1
    out = {"side": side, "issuer": next(iter(issuers)) if len(issuers) == 1 else None, "days_covered": len(have),
           "days": len(days), "missing_days": missing, "complete": ok, "unit": next(iter(units)) if len(units) == 1 else None,
           "daily": [{"day": t["report_day"], "article_ids": [x for x in t["versions"] if x], **{
               k: t["tally"].get(k) for k in TALLY_INTS}} for t in rows]}
    if len(units) > 1:
        out["not_summed"] = "the issuer changed its categories during the week"
    elif missing:
        out["not_summed"] = "no report found for {}".format(", ".join(missing))
    if ok:
        tot = {}
        for k in TALLY_INTS:
            vals = [t["tally"].get(k) for t in rows]
            # a figure missing on one day is not a zero
            if all(v is not None for v in vals):
                tot[k] = sum(vals)
        out["total"] = tot
        out["separate_shootdowns"] = "shot_down" in tot
    return out


def _d(iso):
    d = _day(iso)
    return "{} {}".format(d.day, d.strftime("%B")) if d else ""


def _n(x):
    return "{:,}".format(x)


_WORDS = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven", 8: "eight", 9: "nine", 10: "ten"}


def describe(cur, prev, end):
    """Short sentences for one side, each with its evidence day range."""
    if not cur["days_covered"]:
        return []
    out = []
    t, p = cur.get("total") or {}, (prev or {}).get("total") or {}
    nights = _WORDS.get(cur["days"], str(cur["days"]))
    if cur["side"] == "ukr":
        if not cur["complete"]:
            return ["Ukrainian Air Force reports were found for {} of {} nights ({}); no weekly total is given.".format(
                cur["days_covered"], cur["days"], cur.get("not_summed"))]
        if t.get("launched") is None:
            return []
        s = "Ukraine's Air Force reported {} long-range drones launched at Ukraine over the {} nights to {}".format(
            _n(t["launched"]), nights, _d(end))
        comparable = p.get("launched") and prev["unit"] == cur["unit"] and prev["days"] == cur["days"]
        if comparable:
            s += ", against {} the week before".format(_n(p["launched"]))
        out.append(s + ".")
        if t.get("launched_jet") and t["launched"]:
            share = round(100.0 * t["launched_jet"] / t["launched"])
            s = "{} of them ({}%) were jet-powered".format(_n(t["launched_jet"]), share)
            if comparable and p.get("launched_jet"):
                s += ", up from {}%" if share > round(100.0 * p["launched_jet"] / p["launched"]) else ", compared with {}%"
                s = s.format(round(100.0 * p["launched_jet"] / p["launched"]))
            out.append(s + ".")
        if t.get("neutralised_combined") is not None:
            out.append("It counted {} as shot down or suppressed, in one combined figure{}.".format(
                _n(t["neutralised_combined"]),
                " and recorded hits at {} locations".format(_n(t["hit_locations"])) if t.get("hit_locations") else ""))
        m = [x for x in cur["daily"] if x.get("missiles_launched")]
        for x in m[:2]:
            out.append("On {} it also listed {} air-launched cruise missiles{}.".format(
                _d(x["day"]), x["missiles_launched"],
                ", {} of them stopped".format(x["missiles_neutralised"]) if x.get("missiles_neutralised") is not None else ""))
    if cur["side"] == "rus":
        if not cur["complete"]:
            return ["Russian Defence Ministry night reports were found for {} of {} nights; no weekly total is given.".format(
                cur["days_covered"], cur["days"])]
        k = "neutralised_combined" if t.get("neutralised_combined") is not None else "shot_down"
        if t.get(k) is None:
            return []
        peak = max(cur["daily"], key=lambda x: x.get(k) or 0)
        out.append("Russia's Defence Ministry claimed {} Ukrainian drones brought down over the same {} nights, {} of them on the night to {}.".format(
            _n(t[k]), nights, _n(peak[k]), _d(peak["day"])))
    return out


def build(records, start, end, prior_records=(), events=(), countries=None):
    """The Russia-Ukraine chapter and the other documented uses of the week."""
    countries = countries or {}
    name = lambda c: (countries.get(c) or {}).get("name") or (str(c).upper() if c else None)
    cleaned, audit = [], []
    for raw in records or []:
        r, notes = clean(raw)
        if notes:
            audit.append({"article_id": raw.get("article_id"), "kept": bool(r), "notes": notes})
        if r:
            cleaned.append(r)
    prior = [r for r in (clean(x)[0] for x in prior_records or []) if r]
    days = week_days(start, end)
    pdays = week_days(_day(start) - timedelta(days=len(days)), _day(start) - timedelta(days=1))
    tallies, ptallies = tally_versions(cleaned), tally_versions(prior)
    ukr, rus = side_week(tallies, "ukr", days), side_week(tallies, "rus", days)
    pukr = side_week(ptallies, "ukr", pdays)
    uses = [r for r in merge_incidents(cleaned) if (r["event_start"] or r["report_day"] or "") in days]

    def view(r):
        lim = [LIMITS[r["context"]]] if r["context"] in LIMITS else []
        if r["use_status"] == "claimed":
            lim.append("Claimed by one side; not independently confirmed.")
        if r["use_status"] == "disputed":
            lim.append("Later reporting disputes this; the item is under review.")
        if r["result_status"] in ("claimed", "disputed"):
            lim.append("The stated result is {}.".format("disputed" if r["result_status"] == "disputed" else "a claim"))
        if r["equipment_level"] == "category":
            lim.append("The exact type is not evidenced.")
        return {"id": r.get("incident_key") or "E-{}".format(r.get("employment_id")), "day": r["event_start"] or r["report_day"],
                "context": r["context"], "context_label": CONTEXT_LABEL[r["context"]], "role": r["role"],
                "country_id": r["country_id"], "country": name(r["country_id"]), "location": r["location"],
                "equipment": r["equipment"], "equipment_level": r["equipment_level"], "summary": r["summary"],
                "prior_state": r.get("prior_state"), "change": r.get("change_vs_earlier"),
                "use_status": r["use_status"], "result_status": r["result_status"], "limit": " ".join(lim),
                "reports": r["reports"], "article_ids": r["article_ids"]}
    use_views = sorted((view(r) for r in uses), key=lambda v: (v["day"] or "", v["id"]))
    war = {r.get("incident_key") or "E-{}".format(r.get("employment_id")) for r in uses if r["war_related"]}
    neighbours = [v for v in use_views if v["id"] in war and v["country_id"] not in ("ukr", "rus")]
    theatre = [v for v in use_views if v["id"] in war and v["country_id"] in ("ukr", "rus")]
    losses = []
    for e in events or []:
        if e.get("country_id") in ("ukr", "rus") and (e.get("lifecycle_stage") == "loss" or e.get("event_type") == "incident") \
                and not e.get("same_incident_as") and e.get("novelty") in (None, "new event", "new milestone"):
            losses.append({"id": "EV-{}".format(e.get("event_id")), "day": str(e.get("event_date") or "")[:10] or None,
                           "country_id": e.get("country_id"), "country": name(e.get("country_id")), "context_label": "Loss or damage",
                           "summary": e.get("summary"), "event_ids": [e.get("event_id")] + [
                               x["event_id"] for x in e.get("incident_reports") or []],
                           "article_ids": [e.get("article_id")] if e.get("article_id") else []})
    log = []
    for d in days:
        row = {"day": d}
        for s in ("ukr", "rus"):
            row[s] = "report" if any(t["report_day"] == d and t["side"] == s for t in tallies) else "missing"
        row["uses"] = sum(v["day"] == d for v in use_views)
        log.append(row)
    checked = sum(r["ukr"] == "report" and r["rus"] == "report" for r in log)
    any_source = any(r["ukr"] == "report" or r["rus"] == "report" or r["uses"] for r in log)
    state = "covered" if checked == len(days) else "partial" if any_source else "not_collected"
    if state == "covered" and not (theatre or neighbours or losses) and not (ukr.get("total") or {}).get("launched"):
        state = "covered_no_releasable_item"
    text = describe(ukr, pukr if pukr["complete"] else None, end)
    limits = []
    if (ukr.get("total") or {}).get("launched"):
        limits.append("The launch count is the issuer's: Shahed-type drones, with decoys not counted separately.")
    if (ukr.get("total") or {}).get("neutralised_combined") is not None and not ukr.get("separate_shootdowns"):
        limits.append("No interception rate is derived: shoot-downs and electronic suppression are not separated, and each report was "
                      "issued with drones still in the air.")
    if pukr["complete"] and ukr["complete"]:
        limits.append("Two weeks are a comparison, not a trend.")
    rtext = describe(rus, None, end)
    if rtext and rus["complete"]:
        limits.append("The Russian count is the ministry's own claim; no independent evidence for it was found.")
    if state in ("partial", "not_collected"):
        limits.append({"partial": "Daily reporting was not complete for both sides, so no statement is made about the week as a whole.",
                       "not_collected": "Daily war reporting was not collected for this week; losses below come from the aircraft event record."}[state])
    tickets = [{"day": r["day"], "side": s, "action": "find the missing daily report"} for r in log for s in ("ukr", "rus")
               if r[s] == "missing"] if state != "not_collected" else [{"day": None, "side": "both", "action": "collect the daily reports"}]
    share = None
    a, b = ukr.get("total") or {}, pukr.get("total") or {}
    if a.get("launched") and a.get("launched_jet") and b.get("launched") and b.get("launched_jet") and pukr["unit"] == ukr["unit"]:
        share = (round(100.0 * a["launched_jet"] / a["launched"]), round(100.0 * b["launched_jet"] / b["launched"]))
    why = None
    if share and share[0] - share[1] >= 10:
        why = ("Assessment: jet-powered drones fly faster than the propeller-driven version, so guns and interceptor drones have less time "
               "to engage. A higher share raises the demand on radar warning and on missile-armed defences.")
    arts = lambda s: list(dict.fromkeys(x for d in s["daily"] for x in d["article_ids"]))
    return {
        "version": VERSION, "state": state, "log": log, "days_checked_both": checked, "days": len(days),
        "ukr": dict(ukr, prior=({k: pukr[k] for k in ("total", "days_covered", "days")} if pukr["complete"] else None)), "rus": rus,
        "lead": text[:2], "text": text, "text_rus": rtext, "why": why, "limits": limits,
        "article_ids_ukr": arts(ukr), "article_ids_rus": arts(rus), "article_ids_prior": arts(pukr) if pukr["complete"] else [],
        "theatre": theatre, "neighbours": neighbours, "losses": losses,
        "other_uses": [v for v in use_views if v["id"] not in war], "tickets": tickets, "audit": audit,
    }


def article_ids(ch):
    out = list(ch["article_ids_ukr"]) + list(ch["article_ids_rus"]) + list(ch["article_ids_prior"])
    for k in ("theatre", "neighbours", "losses", "other_uses"):
        for v in ch[k]:
            out += v["article_ids"]
    return list(dict.fromkeys(out))
