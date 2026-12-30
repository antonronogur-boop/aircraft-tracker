# -*- coding: utf-8 -*-
"""Generate the weekly AIR POWER DEVELOPMENT INTELLIGENCE BRIEF -> ac_reports.

v3 — a W33/W34 osszehasonlitas alapjan javitott valtozat.

Ami a v2-ben mar helyes volt es marad:
  * az EVENT_DATE alapjan valogat, es kizarja a periodus utani datumokat;
  * ertektipusonkent osszegez (firm / ceiling / DSCA-max kulon), arfolyam-evvel;
  * darabszamot kepesseg-domainenkent bont;
  * a fo terméket a KEPESSEG-VALTOZAS koré epiti;
  * automatikus analitikai QA-t futtat, atirat, es visszatart.

Ami v3-ban UJ — mindegyik egy konkret, a ket jelentesben azonositott hibara:

  1. PROGRAMME-REteg. Egy ujabb cikk ugyanarrol a programrol nem ad hozza
     darabszamot. (Lengyel AH-64E 190 -> 284 -> 286.)
  2. WoW A PUBLIKALT ELOZO ERTEKBOL. A W33 18-at irt, a W34 "22 (+0 WoW)"-t;
     ket egymast koveto het ugyanazon metrikaja +4. Az ok: a W34 ujraszamolta
     az elozo hetet a sajat, kesobbi adatallapotabol. Most a publikalt szam az
     osszehasonlitasi alap, es a drift LATHATO.
  3. STADIUM-VISSZAIRAS. Az elemzoi downgrade visszahat az esemenyekre, igy az
     ORBAT nem irhat "Contract signed x24"-et arra, amit a szoveg
     negotiationnek nevez.
  4. VARIANS-BIZTOS ORBAT es programme-tudatos baseline.
  5. SINCE LAST WEEK — longitudinalis diff az elozo publikalt jelentesbol.
  6. BRIEFING VIEW — 4 slide-os szobeli briefinghez, a 13 oldalas jelentes
     mellett (az marad a reference product).

v3.1 (2026-11) — COMMAND AIR INTELLIGENCE BRIEF:
  7. HETI ABLAK: Europe/Budapest SZERDA 00:00:00 -> KEDD 23:59:59 (ac_window).
     A gyujtes napi marad; a jelentes szerda reggel fut. Atallaskor egy nap
     sem esik ki (az ablak eleje az elozo publikalt periodushoz igazodik).
  8. KESOI ADAT: ami a publikalas UTAN erkezik egy mar lezart ablakrol, az a
     kovetkezo heten "late-arriving confirmation"-kent jelenik meg. Egy mar
     publikalt het CSENDES felulirasa tilos: ujrafuttatas csak
     --restate "<ok>" kapcsoloval, es a jelentesben lathatoan.
  9. COVERAGE AUDIT orszagonkent (ADEQUATE / PARTIAL / GAP).
 10. COMMAND BRIEF (ac_command_brief) — 4 oldal ugyanabbol a payloadbol,
     HU-relevanciaval (ac_hungary). Nincs masodik pipeline.

Env: SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY, ANTHROPIC_API_KEY
     AC_BRIEF_SYNTHESIS=0   -> a brief executive synthesis modellhivas nelkul
     AC_REPORT_NOW=...      -> teszthez: a "most" (UTC ISO)
Usage: python scripts\\generate_weekly_report.py [--dry-run] [--restate "reason"]
"""
import json
import os
import sys
from datetime import timedelta
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parent))
import supabase_client as db  # noqa: E402
import ac_intel  # noqa: E402
import ac_programmes as acprog  # noqa: E402
import ac_window  # noqa: E402
import ac_hungary  # noqa: E402
import ac_command_brief  # noqa: E402
import ac_articles  # noqa: E402
import ac_brief_draft  # noqa: E402
import usage_tracker as usage  # noqa: E402  (RH-06)
import coverage_audit  # noqa: E402
import ac_orbat_trust  # noqa: E402  (RH S1)
import ac_state  # noqa: E402
import ac_release  # noqa: E402  (P0.1 one release basis)
import ac_employment  # noqa: E402  (P1.1 / P1.2)

DAY = timedelta(days=1)
METHODOLOGY_VERSION = "v3.1"


def load_events(since_iso):
    """Szeles betoltes a gyujtes ideje szerint; az idobeli besorolast utana az
    event_date vegzi (a friss cikk nem tesz egy regi esemenyt hetive)."""
    return db.select("ac_events", {
        "select": "*", "review_status": "neq.rejected",
        "created_at": "gte." + since_iso, "order": "created_at.desc"})


def load_rejected(since_iso):
    """Rejected records: only to explain a changed event count (AT-11)."""
    try:
        return db.select("ac_events", {
            "select": "event_id,event_date,announcement_date,created_at,reviewed_at", "review_status": "eq.rejected",
            "created_at": "gte." + since_iso})
    except Exception:  # noqa: BLE001
        return []


def load_prior_report(current_week):
    """Az elozo PUBLIKALT jelentes + annak rogzitett metrikai.

    Ez a WoW-osszehasonlitas alapja. Ha nincs elozo jelentes, a WoW nem
    szamolhato — es ezt ki is irjuk, nem +0-nak mutatjuk.
    """
    try:
        rows = db.select("ac_reports", {
            "select": "week_label,period_start,period_end,generated_at,"
                      "payload",
            "week_label": "neq." + current_week,
            "order": "period_end.desc", "limit": "1"})
    except Exception as exc:  # noqa: BLE001
        print("  [warn] prior report unavailable: {}".format(str(exc)[:120]))
        return None, None, None
    if not rows:
        return None, None, None
    prior = rows[0]
    payload = prior.get("payload")
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except ValueError:
            payload = None
    metrics = None
    try:
        m = db.select("ac_report_metrics", {
            "select": "*", "week_label": "eq." + str(prior.get("week_label"))})
        metrics = m[0] if m else None
    except Exception:  # noqa: BLE001
        metrics = None
    if payload is not None:
        payload.setdefault("week_label", prior.get("week_label"))
    meta = {"week_label": prior.get("week_label"),
            "period_start": prior.get("period_start"),
            "period_end": prior.get("period_end"),
            "generated_at": prior.get("generated_at")}
    return payload, metrics, meta


def load_articles(article_ids):
    """Csak a hivatkozott cikkek — lasd ac_articles.load_articles."""
    return ac_articles.load_articles(db, article_ids)


def load_employment(start_d, end_d, now):
    """Approved documented-use records of the week and of the week before.
    Before supabase/add_p1_employment.sql is applied: nothing, and the chapter
    says that daily war reporting was not collected."""
    first = start_d - 7 * DAY
    try:
        rows = db.select("ac_employment", {
            "select": "*", "review_status": "eq.approved", "report_day": "gte." + first.isoformat()})
    except Exception as exc:  # noqa: BLE001
        print("  [info] ac_employment not available ({})".format(str(exc)[:80]))
        return {"week": [], "prior": []}
    cut = now.isoformat()
    rows = [r for r in rows if str(r.get("created_at") or "")[:19] <= cut[:19]]
    day_of = lambda r: str(r.get("report_day") or r.get("event_start") or "")[:10]
    return {"week": [r for r in rows if start_d.isoformat() <= day_of(r) <= end_d.isoformat()],
            "prior": [r for r in rows if first.isoformat() <= day_of(r) < start_d.isoformat()]}


def existing_report(week_label):
    """Van-e mar publikalt jelentes erre a hetre? (csendes feluliras ellen)"""
    try:
        rows = db.select("ac_reports", {
            "select": "week_label,generated_at,payload",
            "week_label": "eq." + week_label, "limit": "1"})
    except Exception:  # noqa: BLE001
        return None
    return rows[0] if rows else None


def resolve_programmes(events, programmes):
    """Az esemenyek programhoz kotese es a programallapot frissitese.

    Ez a fuggveny NEM ir adatbazisba — a jelentes idejere allitja elo a
    konzisztens kepet, es visszaadja a javasolt program-patcheket, hogy a
    kulon futtatando reconcile-script alkalmazhassa oket.
    """
    by_id = {p.get("programme_id"): dict(p) for p in (programmes or [])}
    proposed, unlinked = {}, []
    for e in events:
        if e.get("programme_id") and e["programme_id"] in by_id:
            continue
        found, why = acprog.find_programme(e, list(by_id.values()))
        if found:
            e["programme_id"] = found.get("programme_id")
            continue
        # Nincs meglevo program: javaslunk egyet, de NEM hozunk letre.
        if not (e.get("country_id") and e.get("type_id")):
            unlinked.append({"event_id": e.get("event_id"), "reason": why})
            continue
        kind = acprog.kind_from_event(e)
        year = None
        d = ac_intel.parse_day(e.get("event_date"))
        if d:
            year = d.year
        key = acprog.programme_key(
            e.get("country_id"), e.get("type_id"), e.get("variant_raw"),
            e.get("service"), kind, year)
        e["programme_id"] = key
        e["_programme_proposed"] = True
        proposed.setdefault(key, {
            "programme_id": key, "country_id": e.get("country_id"),
            "type_id": e.get("type_id"),
            "variant": e.get("variant_raw"), "service": e.get("service"),
            "programme_kind": kind, "lifecycle_stage": None,
            "canonical_quantity": None, "review_status": "active",
            "title": "{} {}{}".format(
                (e.get("country_id") or "?").upper(),
                e.get("variant_raw") or e.get("type_id") or "?",
                " ({})".format(acprog.PROGRAMME_KINDS.get(kind, kind))
                if kind != "acquisition" else ""),
            "_events": [],
        })
        proposed[key]["_events"].append(e.get("event_id"))
        by_id[key] = proposed[key]

    # A baseline-delta minden esemenyre kiszamol — ALAPERTELMEZESBEN 0.
    # A programot MINDIG atadjuk: program nelkul az on_order_delta 0-t ad,
    # mert egy nem kotott esemenyrol nem tudjuk, ujramondas-e.
    deltas = []
    for e in events:
        prog = by_id.get(e.get("programme_id") or "")
        delta, why = acprog.on_order_delta(e, prog, e.get("summary"))
        e["on_order_delta"] = delta
        e["on_order_delta_reason"] = why
        if e.get("quantity_claimed") in (None, "") and e.get("quantity"):
            e["quantity_claimed"] = e.get("quantity")
        if delta:
            deltas.append((e.get("event_id"), e.get("programme_id"), delta))
    return by_id, proposed, unlinked, deltas


def main(dry_run=False, restate_reason=None):
    run = None if dry_run else db.start_run("ac_weekly_report")
    try:
        now = ac_window.now_utc()
        naive_now = now.replace(tzinfo=None)
        # ---- HETI ABLAK: Budapest, szerda 00:00:00 -> kedd 23:59:59 ----
        win = ac_window.reporting_window(now)
        week_label = win["week_label"]

        # Csendes feluliras tilos: ha erre a hetre mar van publikalt
        # jelentes, csak --restate "<ok>" mellett irjuk ujra, lathatoan.
        prior_same = None if dry_run else existing_report(week_label)
        if prior_same and not restate_reason:
            print("Report {} was already published at {}. Not overwritten: "
                  "late information is carried into next week's report as a "
                  "late-arriving confirmation. To restate deliberately, run "
                  "with --restate \"<reason>\".".format(
                      week_label, prior_same.get("generated_at")))
            db.finish_run(run, "success", items_processed=0)
            return

        prior_payload, prior_metrics, prior_meta = load_prior_report(
            week_label)
        win = ac_window.reporting_window(
            now, prior_period_end=(prior_meta or {}).get("period_end"))
        if win["transition"]:
            print("  Window transition: {}".format(win["transition"]["note"]))
        start_d, end_d = win["start_date"], win["end_date"]
        wk_start = win["start_local"]          # a QA-hoz (napi pontossag)
        wk_end = win["end_local"]
        print("  Reporting window {} -> {}".format(week_label, win["label"]))

        # A gyujtesi ablak szelesebb (60 nap), mert egy most beerkezett cikk
        # regebbi esemenyrol is szolhat — azt viszont NEM e hetinek soroljuk be.
        raw = load_events((now - 60 * DAY).isoformat())
        rejected = load_rejected((now - 60 * DAY).isoformat())

        countries = {c["country_id"]: c for c in db.select(
            "ac_countries", {"select": "country_id,name,region,aliases"})}
        types = {t["type_id"]: t for t in db.select(
            "ac_aircraft_types", {"select": "type_id,name,category"})}
        articles = load_articles(e.get("article_id") for e in raw)
        try:
            sources_by_id = {s["source_id"]: s for s in db.select(
                "ac_sources", {"select": "source_id,source_name,language,"
                                         "homepage"})}
        except Exception:  # noqa: BLE001
            sources_by_id = {}
        fleets = db.select("ac_fleets", {
            "select": "country_id,type_id,fleet_status,quantity,variant,"
                      "service,baseline_scope,source_note,"
                      "verification_verdict,verified_quantity"})
        try:
            programmes = db.select("ac_programmes", {"select": "*"})
        except Exception as exc:  # noqa: BLE001
            programmes = []
            print("  [warn] ac_programmes unavailable ({}) — run "
                  "supabase/add_programme_layer.sql; falling back to "
                  "event-only mode".format(str(exc)[:100]))

        domestic = [e for e in raw if ac_state.domestic_hungarian(e, countries)]
        if domestic:        # AT-20: stays in the database, not in a product
            raw = [e for e in raw if e not in domestic]
            print("  Purely Hungarian items kept in the archive only: {}".format([e.get("event_id") for e in domestic]))

        def day(e):
            return ac_intel.effective_day(e)

        this_week, prev_week, prev_4wk, future_dated, undated = [], [], [], [], []
        for e in raw:
            d = day(e)
            if d is None:
                undated.append(e)
                continue
            dd = d.date()
            if dd > end_d:
                # az ablak UTANI datum: a kovetkezo heti jelentesbe tartozik
                future_dated.append(e)
            elif dd >= start_d:
                this_week.append(e)
            elif dd >= start_d - 28 * DAY:
                prev_4wk.append(e)
                if dd >= start_d - 7 * DAY:
                    prev_week.append(e)

        if future_dated:
            print("  Excluded {} event(s) dated beyond the period end.".format(
                len(future_dated)))

        # ------------------------------------------------------------------
        # EVIDENCIA-IDOREND: a regi esemeny UJ IGAZOLASA nem e heti esemeny
        # ------------------------------------------------------------------
        # A W34-ben a 2025-ben elvesztett A-100LL a het "capability
        # development"-jekent jelent meg. Ez nem feltetlenul hiba — 2026-W34-ben
        # jott az uj, vizualis megerosites —, de MEG KELL KULONBOZTETNI.
        # KESOI ADAT: a frissesseg kuszobe az ELOZO JELENTES PUBLIKALASA (ha
        # az kesobbi az ablak kezdetenel). Ami a szerda hajnali gyujtesben
        # meg bekerult az elozo jelentesbe, azt nem szamoljuk ujra.
        fresh_after = win["start_utc"]
        prior_gen = ac_window.parse_utc((prior_meta or {}).get("generated_at"))
        if prior_gen and prior_gen > fresh_after:
            fresh_after = prior_gen
        prior_start = ac_intel.parse_day((prior_meta or {}).get("period_start"))
        confirmations, late_arriving = [], 0
        for e in raw:
            occurred = ac_intel.parse_day(e.get("event_date"))
            fresh = (ac_window.parse_utc(e.get("new_evidence_at"))
                     or ac_window.parse_utc(e.get("created_at")))
            if not occurred or not fresh:
                continue
            if occurred.date() < start_d and fresh > fresh_after:
                e["evidence_kind"] = e.get("evidence_kind") or "new_confirmation"
                e["_occurred_year"] = occurred.year
                # Az elozo, mar publikalt ablakra eso, de csak utana
                # beerkezett esemeny: LATE-ARRIVING, nem csendes modositas.
                if prior_start and occurred >= prior_start:
                    e["_late_arriving"] = True
                    late_arriving += 1
                if e not in this_week:
                    confirmations.append(e)
        if confirmations:
            print("  {} older event(s) carry NEW evidence this period — "
                  "presented as confirmations, not as this week's "
                  "events.".format(len(confirmations)))
            this_week.extend(confirmations)

        # Datum nelkuli esemeny: a gyujtes napja szerint kerulhet be, de
        # jeloljuk — a temporal integritas resze, hogy ez latszik.
        for e in undated:
            d = ac_window.local_day_of_timestamp(e.get("created_at"))
            if d and start_d <= d <= end_d:
                e["_undated"] = True
                this_week.append(e)
        if undated:
            print("  {} event(s) without an event_date (dated by collection "
                  "time).".format(sum(1 for e in this_week if e.get("_undated"))))

        # ------------------------------------------------------------------
        # PROGRAMME-REteg: kotes, allapot, baseline-delta
        # ------------------------------------------------------------------
        programmes_by_id, proposed, unlinked, deltas = resolve_programmes(
            this_week, programmes)
        # P0.3: state, money, time and novelty decided ONCE, before any figure
        # or text is built. History = records older than the window, and
        # everything an earlier edition already used.
        in_week = {e.get("event_id") for e in this_week}
        fresh_iso = fresh_after.isoformat()
        history = [e for e in raw if e.get("event_id") not in in_week
                   and str(e.get("created_at") or "") < fresh_iso]
        published = {int(i) for d in ((prior_payload or {}).get("developments") or [])
                     for i in d.get("event_ids") or [] if str(i).isdigit()}
        state_audit = ac_state.normalise(this_week, history, start_d, published)
        corrections = []
        if any(e.get("evidence_kind") in ("correction", "reassessment") for e in this_week):
            try:
                corrections = ac_state.published_corrections(this_week, db.select("ac_reports", {
                    "select": "week_label,payload", "week_label": "neq." + week_label, "order": "period_end.desc", "limit": "8"}))
            except Exception as exc:  # noqa: BLE001
                print("  [warn] corrections not checked: {}".format(str(exc)[:100]))
        state_audit["domestic_archived"] = [e.get("event_id") for e in domestic]
        by_eid = {e.get("event_id"): e for e in this_week}
        deltas = [(eid, pid, dl) for eid, pid, dl in deltas
                  if (by_eid.get(eid) or {}).get("on_order_delta")]
        print("  Novelty: {} · {} correction(s) · shared contracts {}".format(
            state_audit["novelty_counts"], len(state_audit["changes"]),
            [g["event_ids"] for g in state_audit["shared_contracts"]]))
        if proposed:
            print("  {} new programme(s) proposed (not yet written — run "
                  "scripts/reconcile_programmes.py):".format(len(proposed)))
            for k, p in list(proposed.items())[:8]:
                print("    + {}  [{}]".format(k, p.get("programme_kind")))
        if deltas:
            print("  {} event(s) move the on-order baseline:".format(len(deltas)))
            for eid, pid, dl in deltas[:8]:
                print("    event {} / {}: {:+d}".format(eid, pid, dl))
        else:
            print("  No event moves the on-order baseline this period "
                  "(restatements and unconfirmed claims do not).")
        merge_flags = acprog.merge_candidates(
            [p for p in programmes_by_id.values()
             if p.get("review_status") in (None, "active")])
        if merge_flags:
            print("  {} possible duplicate programme pair(s) flagged for "
                  "analyst review.".format(len(merge_flags)))

        # ------------------------------------------------------------------
        # WoW A PUBLIKALT ELOZO ERTEKBOL  (a 18 -> 22 = +0 hiba javitasa)
        # ------------------------------------------------------------------
        recomputed_prev = len(prev_week)
        published_prev, wow, wow_basis, wow_drift = None, None, None, None
        if prior_metrics and prior_metrics.get("events_published") is not None:
            published_prev = int(prior_metrics["events_published"])
            wow_basis = "published figure from {}".format(
                prior_metrics.get("week_label"))
        elif prior_payload:
            published_prev = ((prior_payload.get("stats") or {})
                              .get("events_this_week"))
            if published_prev is not None:
                published_prev = int(published_prev)
                wow_basis = "published figure from {}".format(
                    prior_payload.get("week_label"))
        if published_prev is not None:
            wow = len(this_week) - published_prev
            if recomputed_prev != published_prev:
                # EZ A LENYEG: a drift nem elhallgatando, hanem kiirando.
                in_prev = lambda e: day(e) and start_d - 7 * DAY <= day(e).date() < start_d
                wow_drift = ac_state.reconcile_base(
                    dict((prior_payload or {}).get("stats") or {}, events_this_week=published_prev),
                    prev_week, [e for e in rejected if in_prev(e)], (prior_meta or {}).get("generated_at"))
            prior_method = (prior_metrics or {}).get("methodology_version")
            if prior_method and prior_method != METHODOLOGY_VERSION:
                wow, wow_basis = None, (
                    "not comparable — collection methodology changed ({} -> "
                    "{})".format(prior_method, METHODOLOGY_VERSION))
        else:
            wow_basis = "no prior published report — week-over-week begins next "\
                        "period"

        prev_n, prev_avg = recomputed_prev, len(prev_4wk) / 4.0
        volume_not_comparable = bool(
            (prev_n < 8 and len(this_week) > 3 * max(prev_n, 1))
            or (prev_avg >= 1 and len(this_week) > 2.5 * prev_avg)
            or (len(this_week) >= 1 and prev_avg > 2.5 * len(this_week)))

        # Szerzodesnek MINOSULO stadiumok — csak ezekre mondjuk, hogy "firm",
        # es most mar szerzodes-evidenciat is kerunk hozza.
        firm_stages = {"contract_signed", "production", "delivery", "ioc", "foc"}
        firm = [e for e in this_week
                if ac_intel.stage_of(e) in firm_stages
                and acprog.contract_evidenced(e)[0]]
        labelled_firm = [e for e in this_week
                         if ac_intel.stage_of(e) in firm_stages]

        by_stage, by_domain, by_region = {}, {}, {}
        for e in this_week:
            by_stage[ac_intel.stage_of(e)] = by_stage.get(
                ac_intel.stage_of(e), 0) + 1
            dm = ac_intel.domain_of(e, types)
            by_domain[dm] = by_domain.get(dm, 0) + 1
            reg = (countries.get(e.get("country_id") or "") or {}).get("region")
            if reg:
                by_region.setdefault(reg, []).append(e)

        stats = {
            "events_this_week": len(this_week),
            "events_prev_week_published": published_prev,
            "events_prev_week_recomputed": recomputed_prev,
            "wow": wow,
            "wow_basis": wow_basis,
            "wow_drift": wow_drift,
            "events_prev_4wk_weekly_avg": round(prev_avg, 1),
            "volume_not_comparable": volume_not_comparable,
            "firm_procurement_actions": len(firm),
            "firm_actions_labelled": len(labelled_firm),
            "firm_actions_note": (
                "{} event(s) carried a contracted lifecycle label; {} are "
                "backed by signing language, an award reference or a contract "
                "date. Only the latter are counted as firm.".format(
                    len(labelled_firm), len(firm))),
            "value": ac_intel.value_breakdown(this_week),
            "airframes_by_domain": ac_intel.platform_breakdown(this_week, types),
            "by_lifecycle_stage": by_stage,
            "by_capability_domain": by_domain,
            "by_region": {r: len(v) for r, v in by_region.items()},
            "baseline_movement": {
                "events_moving_baseline": len(deltas),
                "total_on_order_delta": sum(d[2] for d in deltas),
                "note": ("Restatements of existing programmes contribute zero. "
                         "This is what prevents a programme of record from "
                         "inflating week by week."),
            },
            "programme_layer": {
                "programmes_touched": len({e.get("programme_id")
                                           for e in this_week
                                           if e.get("programme_id")}),
                "programmes_proposed": len(proposed),
                "events_unlinked": len(unlinked),
                "duplicate_pairs_flagged": len(merge_flags),
            },
            "collection_health": {
                "unique_events": len(this_week),
                "events_missing_event_date": sum(
                    1 for e in this_week if e.get("_undated")),
                "future_dated_excluded": len(future_dated),
                "new_confirmations_of_older_events": len(confirmations),
                "late_arriving_from_previous_period": late_arriving,
                "pending_review": sum(
                    1 for e in this_week
                    if e.get("review_status") == "pending"),
                "wow_comparable": wow is not None and not volume_not_comparable,
            },
        }

        # RH-06: merest vegzo kliens — a heti jelentes es a Command Brief
        # minden modellhivasa (stream, retry) cel szerint elszamolva.
        client = usage.client()

        # ---------------- elemzoi retegek ----------------
        developments, background = [], []
        judgements, self_checks, orbat = None, [], []
        orbat_unverified = 0
        stage_fixes = []
        try:
            developments, background = ac_intel.build_developments(
                client, this_week, types, countries, fleets,
                programmes_by_id=programmes_by_id, articles_by_id=articles)
            ac_state.annotate_developments(developments, this_week)
            if developments:
                judgements = ac_intel.build_judgements(
                    client, developments, stats)

            # A STADIUM-VISSZAIRAS AZ ORBAT ELOTT TORTENIK. Enelkul all elo az
            # uzbeg allapot: az elemzoi reteg "negotiation, unconfirmed", az
            # ORBAT "Contract signed x24".
            stage_fixes = ac_intel.propagate_stage_corrections(
                developments, this_week)
            if stage_fixes:
                print("  Stage corrections propagated to {} event(s):".format(
                    len(stage_fixes)))
                for eid, was, now_ in stage_fixes[:6]:
                    print("    event {}: {} -> {}".format(eid, was, now_))

            dev_ids = {i for d in developments
                       for i in (d.get("event_ids") or [])}
            orbat = ac_intel.orbat_delta(
                [e for e in this_week if e.get("event_id") in dev_ids]
                or this_week, fleets, types, countries,
                programmes_by_id=programmes_by_id)
            # RH S1 (req. 9): every shown ORBAT figure carries its trust
            # level; unverified / estimated figures are labelled, never
            # presented as established fact.
            orbat_unverified = ac_orbat_trust.annotate(orbat, fleets)
            self_checks = ac_intel.run_self_checks(
                developments, judgements, wk_start, wk_end, stats,
                events=this_week, countries_by_id=countries, orbat=orbat)
            if self_checks:
                applied = ac_intel.qa_language_gate(
                    client, developments, judgements, self_checks)
                if applied:
                    print("  QA gate: {} field(s) rewritten, re-checking".format(
                        applied))
                    rechecked = ac_intel.run_self_checks(
                        developments, judgements, wk_start, wk_end, stats,
                        events=this_week, countries_by_id=countries,
                        orbat=orbat)
                    self_checks = ac_intel.mark_unresolved(
                        self_checks, rechecked)
            state_audit["horizons_aligned"] = ac_state.align_horizons(judgements, developments)
            state_audit["confidence_aligned"] = ac_state.align_confidence(judgements, developments)
            state_audit["unsourced_dropped"] = ac_intel.drop_unsourced(
                developments, judgements, this_week, self_checks)
            stale = ac_state.gate_judgements(judgements, this_week, developments)
            if stale:
                print("  KJ gate: {} rest(s) only on earlier events".format(stale))
            gated = ac_intel.gate_key_judgements(judgements, self_checks)
            if stale and not gated:
                ac_intel.rebuild_bottom_line(client, judgements,
                                             developments, stats)
            if gated:
                print("  KJ gate: {} judgement(s) withheld for analyst "
                      "review: {}".format(len(gated),
                                          ", ".join(str(g.get("id"))
                                                    for g in gated)))
                ac_intel.rebuild_bottom_line(client, judgements,
                                             developments, stats)
                leak = ac_intel.check_bottom_line_leak(judgements)
                if leak:
                    self_checks.extend(leak)
                    print("  [warn] bottom line still echoes a withheld "
                          "judgement — flagged in the report")
            if self_checks:
                print("  self-checks raised {} issue(s):".format(
                    len(self_checks)))
                for c in self_checks[:8]:
                    print("    - {}: {}".format(c["check"], c["item"]))
        except Exception as exc:  # noqa: BLE001
            print("  [warn] intelligence layer unavailable ({}: {})".format(
                type(exc).__name__, str(exc)[:200]))

        # ---------------- P0.1 egyetlen kiadasi alap ----------------
        # A visszatartott itelet bizonyitekan alapulo fejlemeny, es minden
        # azt ujramondo figyelesi pont / gap / bottom-line mondat ITT esik ki,
        # MIELOTT barmelyik termek (riport, brief, briefing) epulne.
        developments, withheld_devs, release_manifest = ac_release.apply(
            developments, judgements,
            events_by_id={e.get("event_id"): e for e in this_week},
            articles_by_id=articles)
        ac_release.clean_items(background)
        ac_release.complete_bottom_line(judgements, developments)
        if withheld_devs or release_manifest["dropped"]:
            print("  Release basis: {} development(s) and {} text(s) held "
                  "back with the withheld judgement(s) {}".format(
                      len(withheld_devs), len(release_manifest["dropped"]),
                      ", ".join(str(x) for x in
                                release_manifest["withheld_judgements"])))

        try:
            self_checks = ac_intel.final_checks(
                developments, judgements, wk_start, wk_end, stats, this_week, countries, orbat, self_checks)
        except Exception as exc:  # noqa: BLE001
            print("  [warn] final QA pass failed, earlier findings kept: {}".format(str(exc)[:160]))

        # ---------------- szarmaztatott nezetek ----------------
        timeline = ac_intel.capability_timeline(
            developments, this_week, types, countries,
            programmes_by_id=programmes_by_id)
        matrix = ac_intel.maturity_matrix(developments)
        diff = ac_intel.since_last_week(
            {"developments": developments,
             "week_events": this_week,
             "priority_watch": (judgements or {}).get("priority_watch") or [],
             "report_meta": {"week_label": week_label}},
            prior_payload)
        # ---------------- P1.1 / P1.2 dokumentalt alkalmazas ----------------
        air_war = None
        try:
            emp = load_employment(start_d, end_d, now)
            air_war = ac_employment.build(
                emp["week"], start_d.isoformat(), end_d.isoformat(), emp["prior"], this_week, countries)
            need = [a for a in ac_employment.article_ids(air_war) if a not in articles]
            articles.update(load_articles(need))
            air_war["sources"] = [dict({k: articles[a].get(k) for k in ("article_id", "url", "title", "publish_date")},
                                       source_name=articles[a].get("source_name") or (sources_by_id.get(
                                           articles[a].get("source_id")) or {}).get("source_name"))
                                  for a in ac_employment.article_ids(air_war) if a in articles]
            print("  Air war log: {} ({} of {} days with both sides); {} documented use(s), {} loss(es)".format(
                air_war["state"], air_war["days_checked_both"], air_war["days"],
                len(air_war["theatre"]) + len(air_war["neighbours"]) + len(air_war["other_uses"]), len(air_war["losses"])))
        except Exception as exc:  # noqa: BLE001
            print("  [warn] air war chapter unavailable: {}".format(str(exc)[:160]))
        briefing = ac_intel.build_briefing(
            week_label, judgements, ac_release.leadership(developments),
            timeline, diff, stats, air_war)

        def event_view(e):
            art = articles.get(e.get("article_id") or "")
            c = countries.get(e.get("country_id") or "") or {}
            t = types.get(e.get("type_id") or "") or {}
            return {
                "event_id": e["event_id"], "event_type": e["event_type"],
                "lifecycle_stage": ac_intel.stage_of(e),
                "lifecycle_stage_reported": e.get("lifecycle_stage_reported"),
                "stage_correction_note": e.get("stage_correction_note"),
                "capability_domain": ac_intel.domain_of(e, types),
                "programme_id": e.get("programme_id"),
                "country": c.get("name") or e.get("unresolved_country_name"),
                # A KANONIKUS nev; a forras tipusjele kulon. Nev alapjan itt
                # SOHA nem keresunk vissza.
                "aircraft": t.get("name") or e.get("unresolved_type_name"),
                "variant_reported": e.get("variant_raw"),
                "type_match_kind": e.get("type_match_kind"),
                "quantity": e.get("quantity"),
                "quantity_claimed": e.get("quantity_claimed"),
                "on_order_delta": e.get("on_order_delta") or 0,
                "on_order_delta_reason": e.get("on_order_delta_reason"),
                "value_usd_m": e.get("value_usd_m"),
                "value_type": e.get("value_type"),
                "event_date": e.get("event_date"),
                "evidence_kind": e.get("evidence_kind") or "new_event",
                "late_arriving": bool(e.get("_late_arriving")),
                "occurred_year": e.get("_occurred_year"),
                "expected_ioc_year": e.get("expected_ioc_year"),
                "summary": e["summary"],
                "undated": bool(e.get("_undated")),
                "pending": e.get("review_status") == "pending",
                "article_title": art.get("title") if art else None,
                "article_url": art.get("url") if art else None,
                "more_reports": [
                    {"title": (articles.get(x.get("article_id") or "") or {}).get("title"),
                     "url": (articles.get(x.get("article_id") or "") or {}).get("url")}
                    for x in this_week if x.get("same_report_as") == e["event_id"]
                    or x.get("same_incident_as") == e["event_id"]],
            }

        payload = {
            "schema": "air_power_v3",
            "week_label": week_label,
            "report_meta": {
                "week_label": week_label,
                "period_start": start_d.isoformat(),
                "period_end": end_d.isoformat(),
                "timezone": win["timezone"],
                "window_label": win["label"],
                "window_transition": win["transition"],
                "collection_cutoff_utc": now.strftime("%Y-%m-%d %H:%M UTC"),
                "generated_utc": now.strftime("%Y-%m-%d %H:%M UTC"),
                "status": ("analyst review required" if self_checks
                           else "auto-generated, QA clean"),
                "version": METHODOLOGY_VERSION,
                "methodology_version": METHODOLOGY_VERSION,
            },
            "stats": stats,
            "bottom_line": (judgements or {}).get("bottom_line") or "",
            "key_judgements": (judgements or {}).get("key_judgements") or [],
            "judgements_on_earlier_events": (judgements or {}).get(
                "judgements_on_earlier_events") or [],
            "judgements_requiring_review": (judgements or {}).get(
                "judgements_requiring_review") or [],
            "developments": developments,
            # analyst view only — never rendered in a product
            "withheld_developments": withheld_devs,
            "release_manifest": release_manifest,
            "state_audit": state_audit,
            # P0: generation is not publication. The whole edition (report,
            # briefing, Command Brief) becomes public with the Command Brief
            # release, for exactly this payload (web/src/lib/publication.ts).
            "publication": {"status": "draft", "rule": "p0-1",
                            "note": "public after analyst release of the edition"},
            "background_items": background,
            "air_war": air_war,
            "corrections": corrections,
            "priority_watch": (judgements or {}).get("priority_watch") or [],
            "intelligence_gaps": (judgements or {}).get(
                "intelligence_gaps") or [],
            "orbat_delta": orbat,
            "orbat_trust": {"version": ac_orbat_trust.TRUST_VERSION,
                            "unverified_figures_shown": orbat_unverified},
            "capability_timeline": timeline,
            "maturity_matrix": matrix.get("introduction"),
            "capability_withdrawal": matrix.get("withdrawal"),
            "since_last_week": diff,
            "briefing": briefing,
            "programme_state": [
                acprog.programme_view(
                    p, [e for e in this_week
                        if e.get("programme_id") == p.get("programme_id")])
                for p in programmes_by_id.values()
                if any(e.get("programme_id") == p.get("programme_id")
                       for e in this_week)
            ],
            "programme_review": {
                "proposed": [{"programme_id": k, "kind": v.get("programme_kind"),
                              "title": v.get("title"),
                              "events": v.get("_events")}
                             for k, v in proposed.items()],
                "duplicate_pairs": merge_flags,
                "unlinked_events": unlinked,
            },
            "self_checks": self_checks,
            # one step, one card: further reports stand on the same card
            "annex_events": [event_view(e) for e in sorted(
                [e for e in this_week if not e.get("same_report_as") and not e.get("same_incident_as")],
                key=lambda x: -(float(x.get("value_usd_m") or 0)))[:60]],
        }
        if prior_same and restate_reason and ac_brief_draft.released(prior_same):
            payload["report_meta"]["restatement"] = {
                "reason": restate_reason,
                "previous_generated_utc": prior_same.get("generated_at"),
                "restated_utc": now.strftime("%Y-%m-%d %H:%M UTC"),
                "number": int((((prior_same.get("payload") or {}).get(
                    "report_meta") or {}).get("restatement") or {}).get(
                        "number") or 0) + 1,
            }

        # ---------------- COVERAGE + COMMAND BRIEF ----------------
        # Ugyanabbol a payloadbol; a brief a developments-et annotalja
        # (ref, orszag, HU-relevancia), es azokra HIVATKOZIK.
        hu_cfg = ac_hungary.load_config()
        coverage = None
        try:
            coverage = coverage_audit.audit(
                raw, articles, countries, hu_cfg, window=win, now=naive_now)
            payload["coverage"] = coverage
        except Exception as exc:  # noqa: BLE001
            print("  [warn] coverage audit failed: {}".format(str(exc)[:160]))
        try:
            synth_client = None if os.environ.get(
                "AC_BRIEF_SYNTHESIS", "1") == "0" else client
            payload["command_brief"] = ac_command_brief.build_command_brief(
                payload, countries, coverage=coverage, cfg=hu_cfg,
                client=synth_client,
                events_by_id={e.get("event_id"): e for e in raw},
                window=win, articles_by_id=articles,
                sources_by_id=sources_by_id)
            cb = payload["command_brief"]
            tr = cb["traceability"]
            print("  Command brief v2: {} primary KJ ({} executive "
                  "synthesis), {} secondary, {} regional row(s), {} "
                  "source(s), bottom line: {}".format(
                      len(cb["page1"]["primary"]),
                      len(tr["executive_synthesis_items"]),
                      len(cb["page1"]["secondary_watch"]),
                      len(cb["page2"]["rows"]), len(cb["page5"]["sources"]),
                      cb["page1"]["bottom_line"]["origin"]))
            if tr["unresolved_refs"] or tr["unresolved_sources"]:
                self_checks.append({
                    "check": "command brief cites a reference missing from "
                             "the report or source register",
                    "item": ", ".join(tr["unresolved_refs"]
                                      + tr["unresolved_sources"])})
            if tr["items_without_source"]:
                self_checks.append({
                    "check": "command brief item without an original source",
                    "item": ", ".join(str(x) for x in
                                      tr["items_without_source"])})
        except Exception as exc:  # noqa: BLE001
            print("  [warn] command brief unavailable ({}: {})".format(
                type(exc).__name__, str(exc)[:200]))

        # P0.1 utoellenorzes: a KESZ termekek egyetlen szovege sem mondhatja
        # ujra a visszatartott iteletet. Talalat -> a kiadas nem tiszta.
        leaks = ac_release.leaks(
            ac_release.product_texts(payload), release_manifest,
            payload.get("judgements_requiring_review"),
            (payload.get("developments") or [])
            + (payload.get("withheld_developments") or []))
        release_manifest["post_build_leaks"] = leaks
        if leaks:
            self_checks.append({
                "check": "withheld judgement reappears in a product",
                "item": "; ".join("{} ({})".format(x["where"], x["judgement"])
                                  for x in leaks[:6])})
            payload["report_meta"]["status"] = "analyst review required"
            print("  [FAIL] withheld content in {} product text(s)".format(
                len(leaks)))

        ac_intel.scrub_report_payload(payload)

        if dry_run:
            out = Path(__file__).resolve().parent.parent / "data" / \
                "dry_run_report_{}.json".format(week_label)
            out.write_text(json.dumps(payload, ensure_ascii=False, indent=2,
                                      default=str), encoding="utf-8")
            print("\nDRY RUN — nothing written to the database.")
            print("Report preview saved to {}".format(out))
            print("  {} in-period events, {} development(s), {} judgement(s), "
                  "{} self-check issue(s)".format(
                      len(this_week), len(developments),
                      len(payload["key_judgements"]), len(self_checks)))
            return

        if prior_same:
            # A szerkesztett publikacios reteg (draft, jovahagyas, kiadasok)
            # nem veszhet el egy restatementnel.
            ac_brief_draft.carry_draft(
                db, week_label, payload,
                "restatement — {}".format(restate_reason))
        db.upsert("ac_reports", [{
            "week_label": week_label,
            "period_start": start_d.isoformat(),
            "period_end": end_d.isoformat(),
            "generated_at": now.isoformat(),
            "payload": payload,
        }], "week_label")

        # A PUBLIKALT metrikak rogzitese — ez lesz a kovetkezo het WoW-alapja.
        try:
            db.upsert("ac_report_metrics", [{
                "week_label": week_label,
                "period_start": start_d.isoformat(),
                "period_end": end_d.isoformat(),
                "events_published": len(this_week),
                "developments_published": len(developments),
                "firm_actions_published": len(firm),
                "methodology_version": METHODOLOGY_VERSION,
                "metrics": {"by_lifecycle_stage": by_stage,
                            "by_capability_domain": by_domain,
                            "baseline_movement":
                                stats["baseline_movement"]},
            }], "week_label")
        except Exception as exc:  # noqa: BLE001
            print("  [warn] could not record published metrics ({}) — run "
                  "supabase/add_programme_layer.sql".format(str(exc)[:120]))

        print("Report {} saved ({} in-period events, {} development(s), "
              "{} judgement(s), {} self-check issue(s)).".format(
                  week_label, len(this_week), len(developments),
                  len(payload["key_judgements"]), len(self_checks)))
        usage.report("HETI JELENTES + COMMAND BRIEF — MODELLHIVASOK")
        db.finish_run(run, "success", items_processed=len(this_week),
                      details={"usage": usage.summary()})
    except Exception as e:  # noqa: BLE001
        if run is not None:
            db.finish_run(run, "error", error_message=str(e),
                          details={"usage": usage.summary()})
        raise


if __name__ == "__main__":
    _reason = None
    if "--restate" in sys.argv:
        i = sys.argv.index("--restate")
        _reason = (sys.argv[i + 1] if i + 1 < len(sys.argv)
                   else "").strip() or None
        if not _reason:
            sys.exit("--restate needs a reason, e.g. --restate \"late MoD "
                     "confirmation of Serbian Rafale deliveries\"")
    main(dry_run="--dry-run" in sys.argv, restate_reason=_reason)
