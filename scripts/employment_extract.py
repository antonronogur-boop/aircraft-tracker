# -*- coding: utf-8 -*-
"""P1.1 / P1.2 — reads documented use of air power out of an article.

Called by process_articles.py for air-domain articles that carry no fleet
change (gate verdict AIR). A separate call with its own prompt: the fleet
extraction and its prompt are untouched. Every record is stored as pending and
waits for the reviewer. What the article does not prove is left out by
ac_employment.clean() and the reason is stored with the record."""
import hashlib
import json
import os
import re

import ac_employment

LIMIT = int(os.environ.get("AC_EMPLOYMENT_LIMIT", "25"))      # calls per run: a cost ceiling

PROMPT = """You read one article for an air force intelligence desk and record DOCUMENTED USE of air power:
fixed- and rotary-wing aircraft, reconnaissance and air command, airlift, tankers, ground-based air and missile
defence, drones and one-way attack drones, counter-drone systems, electronic warfare, air-launched weapons.
The article may be in any European language. Write in English.

Return STRICT JSON only: {"records": [ ... ]}   (an empty list is a correct answer)

Two kinds of record.

A) One use:
{"record_kind": "employment",
 "context": "demonstration|exercise|air_policing|operational_use|combat_use|loss_or_damage|return_to_service",
 "operator_country": "<who used it>", "location_country": "<or null>", "location": "<place, or null>",
 "role": "strike|air_defence|air_policing|isr|aew_c2|airlift|tanker|electronic_warfare|one_way_attack|counter_uas|training|maritime|rescue|other",
 "equipment": "<as written>", "equipment_level": "type|family|category|unknown", "equipment_category": "<e.g. fighter, one-way attack drone>",
 "event_start": "YYYY-MM-DD or null", "event_end": "YYYY-MM-DD or null",
 "issuer": "<who states it: the authority, not the news outlet>", "side": "ukr|rus|third", "war_related": true|false,
 "use_status": "claimed|confirmed_by_operator|independently_confirmed|disputed",
 "result_status": "none_stated|claimed|confirmed|disputed", "result": "<stated result, or null>",
 "prior_state": "<what the article says was known or done before, or null>",
 "change_vs_earlier": "<what is new against that, or null>",
 "summary": "<one or two plain sentences: who did what, where, when>", "confidence": 0.0-1.0}

B) One issuer's daily count of an air attack:
{"record_kind": "daily_tally", "side": "ukr|rus", "issuer": "<authority>", "window_kind": "overnight|daytime|day24|weekly|other",
 "report_day": "YYYY-MM-DD (the morning the report was issued)", "issuer_period": "<period as stated>",
 "tally": {"unit": "<the issuer's own category wording, in English>", "launched": n, "launched_jet": n, "neutralised_combined": n,
           "shot_down": n, "suppressed": n, "lost_track": n, "missiles_launched": n, "missiles_neutralised": n,
           "hit_locations": n, "debris_locations": n, "means": ["aviation", "electronic warfare"], "preliminary": true|false},
 "summary": "", "confidence": 0.0-1.0}

Rules:
- Only what the article states. Null when it is silent. Never add up, divide or estimate figures.
- "Shot down or suppressed" in one figure goes to neutralised_combined; shot_down and suppressed stay null. The Russian ministry's
  "intercepted and destroyed" is also one combined figure.
- launched_jet: jet-powered drones ("реактивні", "реактивные", "jet-propelled"), if a number is given for them.
- Drones and missiles of one report belong in ONE daily_tally: drones in launched, missiles in missiles_launched.
- side is the side that MAKES the statement. A count by Ukraine's Air Force is side ukr.
- A use may be proven while its result is not. A claim by one belligerent is "claimed", never "confirmed".
- A demonstration, trial or exercise is not combat use. A scramble is not an interception. An alert is not a violation.
- equipment_level "type" only if the article names the type for THIS use, not in background text or a photo caption.
- No "first ever", "record" or "unprecedented" unless the issuing authority says so; then keep it in quotation marks with the issuer.
- A daily report about the night to the 12th has report_day the 12th.
- Do not record: orders, deliveries, budgets, ceremonies, opinion, plans, and events older than 21 days before publication.
- Ground forces using small battlefield drones are recorded only if the article is about air defence, long-range strike or an effect
  on air operations.
- At most 4 records."""


def call(client, model, article, body, usage):
    content = "TITLE: {}\nPUBLISHED: {}\nURL: {}\nARTICLE TEXT:\n{}".format(
        article.get("title", ""), str(article.get("publish_date") or article.get("collected_date") or "")[:10], article.get("url", ""), body)
    with usage.call_group("employment"):
        msg = client.messages.create(model=model, max_tokens=2000, system=[
            {"type": "text", "text": PROMPT, "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": content}])
    raw = "".join(b.text for b in msg.content if b.type == "text").strip()
    if raw.startswith("```"):
        raw = raw.strip("`")
        raw = raw[4:] if raw.startswith("json") else raw
    i, j = raw.find("{"), raw.rfind("}")
    return (json.loads(raw[i:j + 1]).get("records") or [])[:4]


def merge_tallies(records):
    """One statement read as two counts (drones, then missiles) is one count."""
    out, first = [], {}
    for x in records:
        if not isinstance(x, dict):
            continue
        if x.get("record_kind") != "daily_tally":
            out.append(x)
            continue
        t = dict(x.get("tally") or {})
        missiles = ac_employment.unit_key(t.get("unit")) == "missiles"
        if missiles:        # missiles counted under the drone fields
            t = {"missiles_launched": t.get("missiles_launched") or t.get("launched"),
                 "missiles_neutralised": t.get("missiles_neutralised") or t.get("neutralised_combined") or t.get("shot_down")}
        key = (x.get("side"), x.get("report_day"), x.get("window_kind") or x.get("window"))
        if key in first:
            have = first[key]["tally"]
            for k, v in t.items():
                if have.get(k) in (None, "", []) and v is not None:
                    have[k] = v
        else:
            first[key] = dict(x, tally=t)
            out.append(first[key])
    return out


def rows(records, article, match_country, match_type):
    """Database rows (pending) from the model output; nothing unproven kept."""
    out = []
    for x in merge_tallies(records):
        x = dict(x, article_id=article["article_id"], country_id=match_country(x.get("operator_country")),
                 location_country_id=match_country(x.get("location_country")))
        x["type_id"] = match_type(x.get("equipment")) if x.get("equipment_level") == "type" else None
        r, notes = ac_employment.clean(x)
        if not r:
            continue
        tally = r["record_kind"] == "daily_tally"
        key = "|".join(str(v or "") for v in (r["article_id"], r["record_kind"], r.get("issuer"), r["report_day"], r.get("window"),
                                              r.get("context"), r.get("equipment"), r["event_start"], r.get("country_id")))
        row = {k: r.get(k) for k in (
            "article_id", "record_kind", "side", "war_related", "issuer", "issuer_period", "report_day", "event_start", "event_end",
            "country_id", "location_country_id", "location", "context", "role", "equipment", "equipment_level", "equipment_category",
            "type_id", "use_status", "result_status", "result", "prior_state", "change_vs_earlier", "summary")}
        row.update(window_kind=r.get("window"), tally=r.get("tally") if tally else None, extraction_notes=notes or None,
                   confidence=x.get("confidence"), published_at=article.get("publish_date"), review_status="pending",
                   record_hash=hashlib.sha256(key.encode("utf-8")).hexdigest())
        if not tally and row["event_start"] and row["country_id"]:
            # The same use reported by several articles becomes one item. Two
            # uses on one day stay apart: without a place there is no key.
            place = re.sub(r"[^a-z0-9]+", "-", str(row["location"] or "").lower()).strip("-")[:40]
            if row["context"] == "air_policing" or place:
                row["incident_key"] = "-".join([row["country_id"], row["context"], row["role"], row["event_start"]] + (
                    [] if row["context"] == "air_policing" else [place]))
        out.append(row)
    return out


# headline of an issuer's daily count: read first, the week's log needs it
TALLY_RX = re.compile(r"(збито|подавлено|знешкод|сбит|перехвачен|уничтож|shot down|shoot down|downed|neutrali[sz]ed|intercept)\w*.{0,80}\d{2,}|"
                      r"\d{2,}.{0,60}(бпла|дрон|безпілот|беспилот|drones?|uavs?)", re.I)
_OPS_OTHER = re.compile(r"(повітрян|\bппо\b|шахед|аеродром|перехоп|авіац|винищувач|\bпво\b|перехвач|аэродром|истребит|"
                        r"poderwa|my[śs]liwc|przestrze\w* powietrz|ridicat\w* de la sol|spa[țt]iul\w* aerian|dobor[âa]t|"
                        r"abgefangen|alarmrotte|luftraum|kampfjet|zachycen|vzdušn\w* prostor|vazdušn\w* prostor|lovac|espacio aéreo|"
                        r"spazio aereo|scramble|espace aérien|l[ée]gtér|vad[áa]szg[ée]p)", re.I)
OPS_RX = re.compile(r"\b(scrambl|intercept|shot down|shoot[- ]?down|air polic|quick reaction|airspace|air defen[cs]e|airstrike|air strike|"
                    r"drone attack|drones? (?:struck|hit|launched)|air raid|sorties?|exercise|electronic warfare|jamm(?:ed|ing)|maiden flight|"
                    r"in combat|combat debut|deployed)", re.I)


def looks_operational(article):
    text = "{} {}".format(article.get("title") or "", article.get("short_summary") or "")
    return bool(OPS_RX.search(text) or _OPS_OTHER.search(text) or TALLY_RX.search(text))


def ordered(articles):
    """Daily counts first, then the newest: the call ceiling must not cost a day."""
    return sorted((a for a in articles if looks_operational(a)),
                  key=lambda a: (not TALLY_RX.search(a.get("title") or ""), [-ord(c) for c in str(a.get("collected_date") or "")]))


def available(db):
    try:
        db.select("ac_employment", {"select": "employment_id", "limit": "1"})
        return True
    except Exception:  # noqa: BLE001
        return False
