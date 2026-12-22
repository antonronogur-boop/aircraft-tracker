# -*- coding: utf-8 -*-
"""RH S1 — ORBAT trust labels (requirement 9). Offline, no database.

Rows are real ac_fleets rows from the S0b export (2026-11-22)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ac_orbat_trust as T  # noqa: E402

FAILS = []


def check(label, ok, extra=""):
    print("  {} {}{}".format("ok  " if ok else "FAIL", label, "  — " + str(extra) if extra else ""))
    if not ok:
        FAILS.append(label)


UKR_GRIPEN_ACTIVE = {"fleet_id": 3767, "country_id": "ukr", "type_id": "gripen", "fleet_status": "active", "quantity": 32,
                     "source_note": "[event] auto-applied from event #1086", "verification_verdict": None, "verified_quantity": None}
USA_T7A_ACTIVE = {"fleet_id": 3744, "country_id": "usa", "type_id": "t-7a", "fleet_status": "active", "quantity": 26,
                  "source_note": "[event] auto-applied from event #1144 by Anton", "verification_verdict": None, "verified_quantity": None}
HUN_GRIPEN_ACTIVE = {"fleet_id": 3179, "country_id": "hun", "type_id": "gripen", "fleet_status": "active", "quantity": 18,
                     "source_note": "[baseline] 12 C + 2 D, lease-to-own", "verification_verdict": "corrected", "verified_quantity": 18}
UKR_SU27 = {"fleet_id": 3399, "country_id": "ukr", "type_id": "su-27", "fleet_status": "active", "quantity": 30,
            "source_note": "[baseline] Baseline estimate — Flight Global World Air Forces 2025", "verification_verdict": None}
BRA_GRIPEN = {"fleet_id": 3604, "country_id": "bra", "type_id": "gripen", "fleet_status": "active", "quantity": 22,
              "source_note": "[event] auto-applied from event #802", "verification_verdict": "corrected", "verified_quantity": 11}
AUS_AH64_LOGGED = {"fleet_id": 3717, "country_id": "aus", "type_id": "ah-64", "fleet_status": "active", "quantity": 8,
                   "source_note": "[S1 apply 1a2b3c4d] event #1083 (delivery) by Anton"}
CHANGED_AFTER_VERIFY = dict(HUN_GRIPEN_ACTIVE, quantity=20)

print("Trust levels")
check("UKR Gripen active 32 (legacy apply of an expected delivery) → unverified", T.trust_of(UKR_GRIPEN_ACTIVE)[0] == "unverified")
check("USA T-7A active 26 (legacy apply) → unverified", T.trust_of(USA_T7A_ACTIVE)[0] == "unverified")
check("verified row unchanged since verification → verified", T.trust_of(HUN_GRIPEN_ACTIVE)[0] == "verified")
check("verified row changed afterwards → unverified", T.trust_of(CHANGED_AFTER_VERIFY)[0] == "unverified")
check("legacy apply on a verified row (BRA Gripen 22 vs verified 11) → unverified", T.trust_of(BRA_GRIPEN)[0] == "unverified")
check("July baseline estimate → estimate", T.trust_of(UKR_SU27)[0] == "estimate")
check("change through the S1 log → logged", T.trust_of(AUS_AH64_LOGGED)[0] == "logged")
check("missing row → unverified", T.trust_of(None)[0] == "unverified")

print("Annotation of an ORBAT delta (W47 Ukraine card)")
rows = [{"country_id": "ukr", "entries": [
    {"type_id": "gripen", "active": 32, "on_order": 16},
    {"type_id": "su-27", "active": 30, "on_order": None}]}]
fleets = [UKR_GRIPEN_ACTIVE, dict(UKR_GRIPEN_ACTIVE, fleet_status="on_order", quantity=16,
                                  source_note="[event] auto-applied from event #1080"), UKR_SU27]
n = T.annotate(rows, fleets)
g = rows[0]["entries"][0]
check("both Gripen figures labelled unverified, with the reason", g["trust"] == {"active": "unverified", "on_order": "unverified"}
      and g["orbat_unverified"] and "not verified" in (g["trust_note"] or "")
      and "#" not in g["trust_note"] and "event #" not in g["trust_note"])
check("the Su-27 figure is labelled estimate; withheld figures are not labelled",
      rows[0]["entries"][1]["trust"] == {"active": "estimate"})
check("count of shown figures not usable as fact = 3", n == 3, n)

print("\n{} — ORBAT trust ({} failure(s))".format("PASS" if not FAILS else "FAIL", len(FAILS)))
sys.exit(1 if FAILS else 0)
