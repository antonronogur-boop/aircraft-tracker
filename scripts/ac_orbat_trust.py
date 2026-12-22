"""RH S1 — ORBAT trust labels (requirement 9, 2026-11-22).

An ORBAT figure may appear in a report as an established fact ONLY if it is
verified (August 2026 source verification, not changed since) or was written
through the logged S1 path (ac_fleet_apply_event / ac_fleet_correct). Every
other figure is shown, but labelled:

  verified                 confirmed / corrected against a cited source, unchanged since
  logged                   changed through the S1 log (policy-checked apply or analyst correction)
  estimate                 July 2026 baseline estimate (Flight Global + open sources), never verified
  unverified               changed by the pre-S1 "approve & apply" (S0b: 45 of 147 such rows wrong),
                           or of unknown origin

Deterministic, read-only: it only reads the ac_fleets row fields.
"""

TRUST_VERSION = "s1-1"
USABLE_AS_FACT = ("verified", "logged")
LABEL = {"verified": None, "logged": None, "estimate": "estimate", "unverified": "unverified"}


def trust_of(row):
    """(level, note) for one ac_fleets row (or None)."""
    if not row:
        return "unverified", "no fleet row"
    note = str(row.get("source_note") or "")
    if note.startswith("[S1 apply") or note.startswith("[S1 correction"):
        return "logged", "changed through the S1 change log"
    if note.startswith("[event]"):
        # reader wording: no record number and no analyst name
        return "unverified", ("changed on the basis of a reported event, without an independent "
                              "check of the fleet figure; not verified")
    verdict = (row.get("verification_verdict") or "").lower()
    if verdict in ("confirmed", "corrected"):
        vq = row.get("verified_quantity")
        if vq is None or vq == row.get("quantity"):
            return "verified", "source-verified (August 2026), unchanged since"
        return "unverified", "differs from its verified value {}".format(vq)
    if note.startswith("[baseline]"):
        return "estimate", "July 2026 baseline estimate — not verified"
    return "unverified", "origin unknown"


def annotate(orbat_rows, fleets):
    """Add per-entry trust levels to ac_intel.orbat_delta() rows (in place).
    Returns the number of shown figures that are NOT usable as fact."""
    idx = {}
    for f in fleets or []:
        idx[(f.get("country_id"), f.get("type_id"), f.get("fleet_status"))] = f
    shown_unverified = 0
    for r in orbat_rows or []:
        for e in r.get("entries") or []:
            trust, notes = {}, []
            for status in ("active", "on_order"):
                if e.get(status) is None:
                    continue
                level, why = trust_of(idx.get((r.get("country_id"), e.get("type_id"), status)))
                trust[status] = level
                if level not in USABLE_AS_FACT:
                    shown_unverified += 1
                    notes.append("{}: {}".format(status.replace("_", " "), why))
            e["trust"] = trust
            e["trust_note"] = "; ".join(notes) or None
            e["orbat_unverified"] = any(v not in USABLE_AS_FACT for v in trust.values())
    return shown_unverified
