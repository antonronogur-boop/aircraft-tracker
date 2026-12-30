# -*- coding: utf-8 -*-
"""A Command Brief publikacios retege (draft) — Python oldal.

A draftot a webes szerkeszto kezeli (web/src/lib/briefDraft.ts); a tarolasa
az ac_reports.payload.command_brief_draft kulcs alatt van (uj tabla /
kezi SQL nelkul). A Python irok (generator --restate, backfill) a teljes
payloadot ujrairjak, ezert iras ELOTT ujraolvassak az aktualis draftot es
valtozatlanul atviszik — a szerkesztett publikacios szoveg, a jovahagyas es
a kiadasok (releases) igy nem vesznek el. Az elemzoi reteget a draft nem
modositja; a draftot a Python csak egy audit-bejegyzessel egesziti ki
("rebase": az alap brief ujraepult). Hogy a jovahagyas ervenyes-e, azt a
web a generalt brief hash-ebol donti el (ujra-jovahagyas kell).
"""
import re
from datetime import datetime, timezone

DRAFT_KEY = "command_brief_draft"


def current_draft(db, week_label):
    try:
        rows = db.select("ac_reports", {
            "select": "draft:payload->" + DRAFT_KEY,
            "week_label": "eq." + str(week_label)})
    except Exception:  # noqa: BLE001
        return None
    if not rows:
        return None
    r = rows[0]
    return r.get("draft") or (r.get("payload") or {}).get(DRAFT_KEY)


_KEYLIKE = re.compile(r"^[0-9a-fA-F]{32,}$")


def _texts(o):
    if isinstance(o, str):
        return {o}
    vals = o.values() if isinstance(o, dict) else o if isinstance(o, list) else []
    return set().union(*[_texts(v) for v in vals]) if vals else set()


def renew_unreleased(d, brief, stamp):
    """A draft that was never released is rebuilt: edits, hidden items, order
    and overrides were made for the OLD text. An edit stays only if its
    generated text is still the same; every other edit is kept in the audit
    log, so that no wording is lost and nothing stale blocks the approval."""
    now = _texts(brief)
    rev = (d.get("revision") or 0) + 1
    log = d.setdefault("audit", [])
    for a in log:                       # an access key typed in as a "reason"
        if a.get("action") == "gate_override" and _KEYLIKE.match(str(a.get("next") or "").strip()):
            a["next"] = "[removed: this looked like an access key]"
    keep = {}
    for fid, ov in (d.get("overrides") or {}).items():
        if ov.get("base") in now:
            keep[fid] = ov
        else:
            log.append({"rev": rev, "at": stamp, "actor": "system", "action": "revert", "field": fid,
                        "previous": ov.get("value"), "note": "generated text renewed; the earlier edit is kept here"})
    for k, note in (("hidden", "hidden items shown again after renewal"), ("gate_overrides", "gate overrides cleared after renewal")):
        if d.get(k):
            log.append({"rev": rev, "at": stamp, "actor": "system", "action": "rebase", "note": note})
    d.update(overrides=keep, hidden=[], order={}, gate_overrides=[], approval=None, revision=rev, updated_utc=stamp,
             status="EDITING" if keep else "GENERATED")
    return d


def released(row):
    """Was this stored report ever released by an analyst? Reports from before
    the release rule count as released."""
    p = (row or {}).get("payload") or {}
    return not p.get("publication") or bool((p.get(DRAFT_KEY) or {}).get("releases"))


def carry_draft(db, week_label, payload, reason):
    """A tarolt draft atvitele az ujrairt payloadba (audit-bejegyzessel)."""
    d = current_draft(db, week_label)
    if not d:
        payload.pop(DRAFT_KEY, None)
        return None
    if payload.get("publication") and not d.get("releases"):
        renew_unreleased(d, payload.get("command_brief"), datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    d.setdefault("audit", []).append({
        "rev": d.get("revision") or 0,
        "at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "actor": "system",
        "action": "rebase",
        "note": "generated brief rebuilt: {}".format(reason)})
    payload[DRAFT_KEY] = d
    return d
