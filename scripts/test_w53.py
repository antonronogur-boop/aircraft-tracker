# -*- coding: utf-8 -*-
"""Regression of the W53 release (30 Dec 2026): duplicates, cut sentences,
findings that could never be cleared, guessed years."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("SUPABASE_URL", "https://offline.invalid")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "offline-test-key")
import ac_command_brief as cb  # noqa: E402
import ac_employment as emp  # noqa: E402
import ac_intel  # noqa: E402
import ac_state  # noqa: E402
import ac_text  # noqa: E402
import process_articles as pa  # noqa: E402

bad = 0


def check(name, got, want=True):
    global bad
    ok = got == want
    bad += not ok
    print("{} {}{}".format("PASS" if ok else "FAIL", name, "" if ok else "  got {!r}".format(got)))


# --- sentences ------------------------------------------------------------
check("Dec. 23 is not a sentence end", len(ac_text.split("Shot down over central Finland on Dec. 23, he said. Next.")), 2)
check("outlook is not cut at (e.g.", cb.fit("Italian F-35A SEAD weapons clearance (e.g. AGM-88G AARGM-ER) announced", 170),
      "Italian F-35A SEAD weapons clearance (e.g. AGM-88G AARGM-ER) announced.")
check("a real sentence end stays", ac_text.split("It ended in Dec. The next came."), ["It ended in Dec.", "The next came."])


# --- one use, one item ----------------------------------------------------
def use(i, country, place, text, equipment="F/A-18 Hornet", day="2026-12-23", **kw):
    return dict({"employment_id": i, "article_id": "a%d" % i, "record_kind": "employment", "context": "combat_use",
                 "country_id": country, "location": place, "summary": text, "equipment": equipment, "equipment_level": "type",
                 "event_start": day, "role": "air_defence", "side": "third", "war_related": True, "use_status": "confirmed_by_operator",
                 "incident_key": "{}-{}".format(country, place), "published_at": "2026-12-25"}, **kw)


fin = [use(1, "fin", "Havukkamäki area, approximately 20 km north", "Finnish Air Force F/A-18 Hornets shot down what President Stubb "
           "stated was 'highly likely' a Russian Kh-101 cruise missile over central Finland on Dec. 23."),
       use(2, "fin", "near Pyhäjärvi, Finland", "Finnish F-18 Hornet fighters shot down a Russian Kh-101 cruise missile near Pyhäjärvi.", "F-18"),
       use(3, "fin", "Pyhäjärvi, Northern Ostrobothnia", "Two F-18 Hornets intercepted and shot down a Russian Kh-101 cruise missile.", "F-18")]
ch = emp.build(fin, "2026-12-23", "2026-12-29", countries={"fin": {"name": "Finland"}})
check("the Kh-101 over Finland stands once", len(ch["neighbours"]), 1)
check("... with all three sources", sorted(ch["neighbours"][0]["article_ids"]), ["a1", "a2", "a3"])
check("... in the careful wording, not cut", "highly likely" in ch["neighbours"][0]["summary"] and "Dec. 23" in ch["neighbours"][0]["summary"])
check("... whatever the order", len(emp.build(fin[::-1], "2026-12-23", "2026-12-29")["neighbours"]), 1)
two = [use(4, "ukr", "Odesa", "F-16s shot down Kh-101 missiles over Odesa.", "F-16", side="ukr"),
       use(5, "ukr", "Kharkiv", "F-16s shot down Kh-101 missiles over Kharkiv.", "F-16", side="ukr")]
check("two places in the theatre stay two uses", len(emp.build(two, "2026-12-23", "2026-12-29")["theatre"]), 2)
other = [fin[1], use(6, "fin", "Helsinki", "F-18 Hornets escorted an Il-20 near Helsinki.", "F-18")]
check("another target the same day stays apart", len(emp.build(other, "2026-12-23", "2026-12-29")["neighbours"]), 2)
nextday = [fin[1], dict(fin[2], event_start="2026-12-24")]
check("another day stays apart", len(emp.build(nextday, "2026-12-23", "2026-12-29")["neighbours"]), 2)


# --- one subject, one line on page 1 --------------------------------------
class Reg:
    has_direct = staticmethod(lambda d: True)
    for_dev = staticmethod(lambda d, u: ["S-" + d["ref"]])
    context_for = staticmethod(lambda d: [])


dev = lambda ref, ev, title, sig=4, conf="moderate", t="<12 months": {
    "ref": ref, "event_ids": ev, "title": title, "fact": title, "significance": sig, "confidence": conf, "effect_timing": t,
    "hu_relevance": {"level": "MINIMAL", "rationale": "x"}, "lifecycle_stage": "contract_signed", "countries": []}
D = [dev("D-03", [3], "Bangladesh contracts 20 J-10CE fighters from China"), dev("D-06", [6], "Turkey flies KAAN-1", 3, t=">3 years")]
KJ = [{"id": "KJ-03", "judgement": "a", "supporting_event_ids": [3], "confidence": "moderate", "effect_timing": "1-3 years"},
      {"id": "KJ-04", "judgement": "b", "supporting_event_ids": [3, 6], "confidence": "low", "effect_timing": "immediate"}]
cfg = cb.hu.load_config()
prim, sec = cb.page1({"key_judgements": KJ}, D, {}, cfg, Reg)
check("J-10CE line printed once", [x["line"].count("J-10CE") for x in sec], [1])

# --- judgement against its evidence ---------------------------------------
j = {"key_judgements": [dict(KJ[0], confidence="high"), dict(KJ[1])]}
ac_state.align_horizons(j, D)
ac_state.align_confidence(j, D)
check("a judgement is not surer than its evidence", j["key_judgements"][0]["confidence"], "moderate")
check("a more careful judgement stays careful", j["key_judgements"][1]["confidence"], "low")
one = [dict(D[1], confidence="high")]
ac_state.align_confidence({"key_judgements": [{"id": "K", "supporting_event_ids": [6], "confidence": "low"}]}, one)
check("a judgement on one item: one value, the lower", one[0]["confidence"], "low")
events = [{"event_id": 3, "summary": "Bangladesh signed for 20 J-10CE fighters."}, {"event_id": 6, "summary": "KAAN-1 flew."}]
D[0].update(fact="Bangladesh signed for 20 J-10CE fighters. They replace the F-7.", capability_delta="Replaces the F-7.",
            so_what="It matters.", display_label="BD J-10CE", indicators_to_watch=["F-7 retirement", "First delivery"])
j["priority_watch"] = [{"issue": "Bangladesh J-10CE first delivery", "next_observable": "Confirmed J-16CE delivery ceremony"}]
j["intelligence_gaps"] = ["Whether AGM-88 is cleared is unknown."]
first = ac_intel.run_self_checks(D, j, None, None, events=events)
check("the unsourced name is found", any("F-7" in c["check"] for c in first))
ac_intel.drop_unsourced(D, j, events, first)
check("its sentence is gone, the fact stays", D[0]["fact"], "Bangladesh signed for 20 J-10CE fighters.")
check("indicators cleaned too", D[0]["indicators_to_watch"], ["First delivery"])
check("one-letter slip corrected in the watch item", j["priority_watch"][0]["next_observable"], "Confirmed J-10CE delivery ceremony")
check("a gap keeps its example", j["intelligence_gaps"][0], "Whether AGM-88 is cleared is unknown.")
stale = first + [{"check": "effect timing contradicts the supporting development (1-3 years vs <12 months)", "item": "KJ-03 / BD J-10CE"}]
fin_ = ac_intel.final_checks(D, j, None, None, None, events, None, None, stale)
check("no finding survives its cause", [c for c in fin_ if "designation" in c["check"] or "KJ-03 / " in c["item"]], [])

# --- renewing a draft nobody released --------------------------------------
import ac_brief_draft as bd  # noqa: E402
dr = {"revision": 16, "status": "READY_FOR_APPROVAL", "hidden": ["primary/KJ-01"], "order": {"primary": ["b", "a"]}, "releases": [],
      "overrides": {"primary/KJ-02/statement": {"value": "mine", "base": "old text"}, "outlook/#0/x": {"value": "m2", "base": "same text"}},
      "gate_overrides": [{"finding_id": "x", "reason": "ab" * 32}], "audit": [{"action": "gate_override", "next": "ab" * 32}]}
bd.renew_unreleased(dr, {"page1": [{"statement": "new text"}, {"y": "same text"}]}, "2026-12-30T20:00:00Z")
check("an edit of a changed text is retired", list(dr["overrides"]), ["outlook/#0/x"])
check("... but its wording stays in the log", any(a.get("previous") == "mine" for a in dr["audit"]))
check("hidden items, order and overrides start clean", [dr["hidden"], dr["order"], dr["gate_overrides"]], [[], {}, []])
check("a key typed in as a reason is removed", "ab" * 32 in str(dr), False)
check("released or not", [bd.released({"payload": {"publication": {}}}), bd.released({"payload": {"publication": {"s": 1}}}),
                          bd.released({"payload": {"publication": {"s": 1}, "command_brief_draft": {"releases": [1]}}})], [True, False, True])

# --- the year of an event -------------------------------------------------
ev = lambda d, s="": {"events": [{"event_date": d, "summary": s}]}
g = lambda r: r["events"][0]["event_date"]
check("guessed year corrected", g(pa.correct_years(ev("2024-12-09", "on 9 December 2024"), "2026-12-10", "on 9 December France")), "2026-12-09")
check("the summary follows", pa.correct_years(ev("2024-12-09", "on 9 December 2024"), "2026-12-10", "x")["events"][0]["summary"], "on 9 December 2026")
check("a year the article names stays", g(pa.correct_years(ev("2024-12-01"), "2026-12-04", "signed in December 2024")), "2024-12-01")
check("an old day far from the article stays", g(pa.correct_years(ev("2024-06-30"), "2026-12-04", "on 30 June")), "2024-06-30")
check("a January article about December", g(pa.correct_years(ev("2024-12-28"), "2027-01-03", "on 28 December")), "2026-12-28")
check("no publication date: untouched", g(pa.correct_years(ev("2024-12-09"), "", "x")), "2024-12-09")

# --- one step, one card ---------------------------------------------------
e_ = lambda i, q=16, d="2026-12-18", v=2100, t="gripen", c="bra", **k: dict({
    "event_id": i, "article_id": "a%d" % i, "country_id": c, "type_id": t, "lifecycle_stage": "contract_signed",
    "quantity": q, "event_date": d, "value_usd_m": v, "on_order_delta": 16}, **k)
gr = [e_(1, d=None, v=2150), e_(2, d=None, v=2150), e_(3), e_(4), e_(5, v=None)]
check("one Gripen contract, five reports: one group", len(ac_state.report_groups(gr)), 1)
check("... and it moves the baseline once", sum(x["on_order_delta"] for x in gr), 16)
su = [e_(1, None, "2026-12-29", None, "su-35", "rus"), e_(2, 2, "2026-12-29", None, "su-35", "rus"), e_(3, None, "2026-12-29", None, "su-35", "rus")]
check("Su-35S batch: one group", ac_state.report_groups(su), [[2, 1, 3]])
check("another quantity is another step", ac_state.report_groups([e_(1, 6), e_(2, 1)]), [])
check("two items of one article stay two", ac_state.report_groups([e_(1), dict(e_(2), article_id="a1")]), [])
check("FQ-42A and FQ-44A are two aircraft", ac_state.report_groups([e_(1, variant_raw="FQ-42A"), e_(2, variant_raw="FQ-44A")]), [])
check("other days stay apart", ac_state.report_groups([e_(1), e_(2, d="2026-12-22")]), [])
check("undated and without figures: not merged", ac_state.report_groups([e_(1, None, None, None), e_(2, None, None, None)]), [])

print("RESULT:", "PASS" if not bad else "{} FAIL".format(bad))
sys.exit(bool(bad))
