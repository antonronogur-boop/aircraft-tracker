# -*- coding: utf-8 -*-
"""P0.3 acceptance: state, money, time, novelty (AT-05..AT-12, AT-14..AT-16).
Real records of W49-W51 plus synthetic cases. python scripts/test_state.py"""
import copy
import json
import os
import sys
from datetime import date
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.environ.setdefault("SUPABASE_URL", "https://offline.invalid")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "x")
import ac_claims as K  # noqa: E402
import ac_intel as I  # noqa: E402
import ac_release as R  # noqa: E402
import ac_state as S  # noqa: E402
import ac_window as W  # noqa: E402
FX = {e["event_id"]: e for e in json.load(open(os.path.join(HERE, "fixtures", "state", "events_w49_w51.json"), encoding="utf-8"))}
RES = {}


def check(at, label, ok, extra=""):
    RES.setdefault(at, []).append(bool(ok))
    print("  {} {} {}{}".format("ok  " if ok else "FAIL", at, label, "" if ok else "  — {}".format(extra)))


def ev(*ids):
    return [copy.deepcopy(FX[i]) for i in ids]


WS = date(2026, 12, 9)
# AT-05
w = ev(1486)
S.normalise(w, [], WS)
check("AT-05", "'plans to sign a contract' is a plan, the recorded label is kept",
      w[0]["contract_state"] == "planned" and w[0]["lifecycle_stage"] == "selection" and w[0]["lifecycle_stage_reported"] == "contract_signed")
d = {"title": "Croatia contracts overhaul of seven Mi-171Sh helicopters", "event_ids": [1486], "value_usd_m": 60}
S.annotate_developments([d], w)
check("AT-05", "title says plan; no aircraft added; amount not counted", "plans to contract" in d["title"] and w[0]["on_order_delta"] == 0
      and d["contract_state"] == "planned", d)
s2 = ev(1486)[0]
s2["summary"] = "Croatia's Ministry of Defence signed a contract with LOM Praha on 18 December 2026 to overhaul seven Mi-171Sh helicopters."
s2["event_date"] = "2026-12-18"
check("AT-05", "a separately evidenced signature is a milestone of its own", not S.planned_signature(s2)
      and S.novelty(s2, w, date(2026, 12, 16))[0] == S.MILESTONE)
for t, exp in (("The ministry will sign the contract in January.", True), ("Poland expects to conclude the deal next year.", True),
               ("The contract has not yet been signed.", True), ("Poland signed a contract and plans to order more.", False),
               ("Boeing was awarded a contract; the USAF plans to buy 60 per year.", False), ("Deliveries are set to begin in 2028 under the signed contract.", False)):
    check("AT-05", "'{}' -> {}".format(t[:48], "plan" if exp else "not a plan"), S.planned_signature({"summary": t}) is exp)
# AT-06
w = ev(1500, 1501, 1567)
a = S.normalise(w, [], date(2026, 12, 2))
v = I.value_breakdown(w)["by_value_type"]
check("AT-06", "Viper Shield: three records, one contract, 544 counted once",
      [g["event_ids"] for g in a["shared_contracts"]] == [[1500, 1501, 1567]] and sum(x["usd_m"] for x in v.values()) == 544, v)
g = a["shared_contracts"][0]
check("AT-06", "end user disputed, split between beneficiaries unknown", g["end_user_disputed"] and g["split_between_beneficiaries"] == "unknown", g)
w = ev(1567)
S.normalise(w, ev(1500, 1501), WS)
check("AT-06", "reported again the next week -> repetition, no second amount",
      w[0]["novelty"] == S.REPEAT and not I.value_breakdown(w)["by_value_type"], w[0]["novelty_reason"])
# AT-07
w = ev(1246, 1256, 1257, 1263, 1288, 1311)
a = S.normalise(w, [], date(2026, 11, 25))
check("AT-07", "KC-46A Lot 13: six records, one contract, one amount",
      len(a["shared_contracts"]) == 1 and sum(x["events"] for x in I.value_breakdown(w)["by_value_type"].values()) == 1, a["shared_contracts"])
jj = {"key_judgements": [{"id": "KJ-01", "effect_timing": ">3 years", "supporting_event_ids": [1246, 1256]}]}
S.align_horizons(jj, [{"event_ids": [1246, 1256, 1257], "effect_timing": "1-3 years"}, {"event_ids": [1], "effect_timing": "immediate"}])
check("AT-07", "a judgement and the item it is built on carry one horizon; the model's value is kept",
      (jj["key_judgements"][0]["effect_timing"], jj["key_judgements"][0]["effect_timing_reported"]) == ("1-3 years", ">3 years"))
# AT-08
w = ev(1609, 1517, 1524, 1516)
S.normalise(w, ev(858, 925), WS)
check("AT-08", "June CCA contract, December article -> not news of the week", not any(S.is_news(e) for e in w), [(e["event_id"], e["novelty"]) for e in w])
w = ev(1537, 1538)
S.normalise(w, [], WS)
d = {"title": "Taiwan", "event_ids": [1537]}
S.annotate_developments([d], w)
check("AT-08", "Taiwan: 2022 contract is background, the 8 December handover is the news",
      d["novelty_class"] in (S.NEW, S.MILESTONE) and d["news_event_ids"] == [1538], d)
late = {"event_id": 1, "event_date": "2026-12-15", "summary": "x", "programme_id": "p"}
check("AT-08", "event before the close, article after it -> stays an event of 15 December",
      S.novelty(late, [], date(2026, 12, 16))[1] == "occurred 2026-12-15, received late")
# AT-09
w = ev(1576)
S.normalise(w, [], WS)
j = {"key_judgements": [{"id": "KJ-03", "judgement": "x", "supporting_event_ids": [1576]}], "judgements_requiring_review": []}
check("AT-09", "Czech F-35A contract of January 2024: not a weekly contract", w[0]["novelty"] == S.EARLIER)
check("AT-09", "background alone never carries a key judgement", S.gate_judgements(j, w) == ["KJ-03"] and not j["key_judgements"])
check("AT-09", "set aside, not failed: it bars nothing beneath it", not j["judgements_requiring_review"] and len(j["judgements_on_earlier_events"]) == 1)
j = {"key_judgements": [{"id": "KJ-01", "judgement": "x", "supporting_event_ids": [1576]}]}
check("AT-09", "the cited record is old but its item is news -> the judgement stays (Belgium F-16, W50)",
      S.gate_judgements(j, w, [{"event_ids": [1576], "novelty_class": S.NEW}]) == [] and j["key_judgements"])
d = {"title": "CZ", "event_ids": [1576], "release_status": "released"}
S.annotate_developments([d], w)
check("AT-09", "background item is not leadership material, stays in the full report", R.leadership([d]) == [])
# AT-10
w = ev(1586, 1600)
for e in w:
    e["on_order_delta"] = 25
S.normalise(w, [], WS)
check("AT-10", "F-35I third squadron: earlier contract, no second increment", all(e["on_order_delta"] == 0 and not S.is_news(e) for e in w),
      [(e["novelty"], e["on_order_delta"]) for e in w])
n = dict(ev(1586)[0], event_id=9, event_date="2026-12-14", value_usd_m=2100, quantity=20, on_order_delta=20,
         summary="Israel signed a new contract on 14 December 2026 for 20 further F-35I aircraft.")
S.normalise([n], ev(1600), WS)
check("AT-10", "a separately evidenced new contract does move the baseline", S.is_news(n) and n["on_order_delta"] == 20)
# AT-12
w = ev(1486, 1500, 1501, 1537, 1538, 1576, 1586, 1600, 1609)
a = S.normalise(w, ev(858, 925), WS)
check("AT-12", "every record in exactly one class, with a reason", sum(a["novelty_counts"].values()) == len(w) and all(e["novelty_reason"] for e in w))
check("AT-12", "no arithmetic 'new capabilities' figure is produced", "note" in a and not any("capabilit" in k for k in a["novelty_counts"]))
# AT-14
x = {"event_id": 1, "summary": "Norway signed a contract with Kongsberg for NASAMS spares worth $100 million.", "value_usd_m": 100, "event_date": "2026-12-10",
     "programme_id": "nor-nasams", "lifecycle_stage": "contract_signed", "country_id": "nor"}
y = {"event_id": 2, "summary": "Chile signed a contract with Airbus for C295 support worth $100 million.", "value_usd_m": 100, "event_date": "2026-12-10",
     "programme_id": "chl-c295", "lifecycle_stage": "contract_signed", "country_id": "chl"}
a = S.normalise([x, y], [], WS)
check("AT-14", "two contracts of equal amount and date stay separate", a["shared_contracts"] == [] and
      I.value_breakdown([x, y])["by_value_type"]["unknown"]["usd_m"] == 200)
z = dict(x, event_id=3)
S.normalise([z], [x], WS)
check("AT-14", "the same source fetched again creates no new event", z["novelty"] == S.REPEAT)
check("AT-14", "a corrected statement is a new claim version, the old id stays traceable",
      K.claim_id("fact", x["summary"]) != K.claim_id("fact", x["summary"].replace("100", "110")))
# AT-15
from datetime import datetime, timedelta
# the PRODUCTION window function, one report run per week for a year
wins = [W.reporting_window(datetime(2026, 1, 7, 6, 0) + timedelta(days=7 * i)) for i in range(52)]
allday = [wins[0]["start_date"] + timedelta(days=i) for i in range(7 * 52)]
check("AT-15", "every day of 2026, both clock changes included, lies in exactly one report window",
      all(sum(w_["start_date"] <= x <= w_["end_date"] for w_ in wins) == 1 for x in allday))
check("AT-15", "windows meet exactly: Tuesday 23:59:59 UTC+1 -> Wednesday 00:00 local, no gap and no overlap",
      all(0 <= (b_["start_utc"] - a_["end_utc"]).total_seconds() <= 1 for a_, b_ in zip(wins, wins[1:])))
check("AT-15", "the hours follow the clock change (a week of 167 and one of 169 hours exist)",
      {round((b_["start_utc"] - a_["start_utc"]).total_seconds() / 3600) for a_, b_ in zip(wins, wins[1:])} == {167, 168, 169})
u = {"event_id": 5, "summary": "Hungary receives aircraft.", "event_date": None, "delivery_start_year": 2028, "lifecycle_stage": "delivery"}
S.normalise([u], [], WS)
check("AT-15", "a year is not turned into a day", u["event_date"] is None and "not stated" in u["novelty_reason"], u["novelty_reason"])
# AT-22
H = json.load(open(os.path.join(HERE, "fixtures", "state", "incident_w50.json"), encoding="utf-8"))
w = copy.deepcopy(H)
a = S.normalise(w, [], date(2026, 12, 2))
lead = [e for e in w if S.is_news(e)]
check("AT-22", "F-16, 4 December: six reports, one event; the CENTCOM account leads",
      len(a["incidents"]) == 1 and len(lead) == 1 and "friendly fire" in lead[0]["summary"] and len(lead[0]["incident_reports"]) == 5,
      (a["incidents"], [e["event_id"] for e in lead]))
check("AT-22", "the earlier missile attribution stays linked", any("missile" in r["summary"] for r in lead[0]["incident_reports"]))
check("AT-22", "a loss is an operational event, a training flight is not", S.is_operational(H[0]) and not S.is_operational(
      {"summary": "Two pilots flew German F-35As, marking the first pilot sorties.", "event_type": "delivery"}))
other = dict(H[0], event_id=99, event_date="2026-12-07", summary="A USAF F-16 crashed in Nevada.")
check("AT-22", "another loss three days later stays a separate event", len([e for e in (lambda q: (S.normalise(q, [], date(2026, 12, 2)), q)[1])(copy.deepcopy(H) + [other]) if S.is_news(e)]) == 2)
# once-only milestones, across programme ids
F1 = json.load(open(os.path.join(HERE, "fixtures", "state", "first_deliveries.json"), encoding="utf-8"))
f = {e["event_id"]: e for e in F1}
def cls(i, hist, ws):
    e = copy.deepcopy(f[i]); S.normalise([e], [f[h] for h in hist], ws); return e["novelty"]
check("AT-18", "ROKAF first C-390: arrival, later reports and the ceremony three weeks on are one milestone",
      cls(1243, [], date(2026, 11, 18)) == S.NEW and cls(1320, [1243], date(2026, 11, 25)) == S.REPEAT and cls(1612, [1243, 1320], date(2026, 12, 9)) == S.REPEAT)
check("AT-18", "Taiwan MQ-9B: arrival in December is not the US handover of March", cls(1538, [848], date(2026, 12, 9)) != S.REPEAT)
check("AT-18", "a live weapon shot and first German training sorties are not swallowed by an earlier label",
      cls(1350, [838], date(2026, 11, 25)) != S.REPEAT and cls(1546, [1004], date(2026, 12, 9)) != S.REPEAT)
kj = {"key_judgements": [{"id": "KJ-02", "confidence": "moderate", "supporting_event_ids": [1441],
                          "judgement": "The friendly-fire loss indicates that IFF procedures were not reliably maintained."}], "intelligence_gaps": []}
iss = I.run_self_checks([], kj, None, None, {}, events=[f[1441]])
check("AT-21", "one friendly-fire loss does not prove a standing deficiency", any("single incident" in x["check"] for x in iss) and
      [k["id"] for k in I.gate_key_judgements(kj, iss)] == ["KJ-02"], iss)
CR = R.clean_refs
for a_, b_ in (("Peru signed (events 1492, 1483) for 12 aircraft.", "Peru signed for 12 aircraft."),
               ("Event 1473: a Su-30SM crashed.", "A Su-30SM crashed."), ("Events 1419 and 1487 remain unconfirmed.", ""),
               ("The fleet is 20-25 aircraft per event 1186.", "The fleet is 20-25 aircraft according to reporting."),
               ("Event 1481, reported 9 December 2026, restates the figure.", "Reporting, reported 9 December 2026, restates the figure."),
               ("Three major events in 2026 changed the fleet.", "Three major events in 2026 changed the fleet.")):
    check("AT-27", "record numbers: '{}'".format(a_[:44]), CR(a_) == b_, CR(a_))
log = []
check("AT-21", "a breakdown of procedures is not inferred from one loss; the loss itself stays",
      R.drop_overreach("One F-16 was destroyed. The cause indicates a breakdown in IFF procedures.", log, "x") == "One F-16 was destroyed." and len(log) == 1)
import ac_intel as _I  # noqa: E402
w_ = _I.maturity_matrix([{"title": "F-16 lost", "lifecycle_stage": "loss", "capability_domain": "fighter",
                          "capability_delta": "One aircraft was destroyed. " + "The unit continues flying operations. " * 9}])["withdrawal"]
check("AT-27", "withdrawal notes are whole sentences, never cut inside a word",
      w_[0]["note"] == "One aircraft was destroyed.", w_)
dv = [{"title": "Turkey orders trainers", "event_ids": [7001], "fact": "Turkey ordered 12 trainers.",
       "so_what": "Event 7002 shows the reserve is exhausted. Training output rises."}]
jj = {"judgements_requiring_review": [{"id": "KJ-09", "judgement": "The MQ-9 reserve is exhausted.", "supporting_event_ids": [7002]}]}
rel_, _, man_ = R.apply(dv, jj)
check("AT-01", "naming a withheld judgement's record still removes the sentence once numbers are cleaned",
      rel_[0]["so_what"] == "Training output rises." and any("KJ-09" in x["reason"] for x in man_["dropped"]), rel_)
check("AT-27", "'Air Force', an office or a month is not an identifying name",
      R.distinctive("The Air Force Secretary confirmed on 4 December the loss of MQ-9 aircraft.") == {"mq-9"},
      R.distinctive("The Air Force Secretary confirmed on 4 December the loss of MQ-9 aircraft."))
for t_, want_ in (("The contract is expected to be signed by 30 November 2026 without a tender.", True), ("The contract was signed on 10 December 2026.", False),
                  ("A contract signed in June will be followed by a second one to be signed in 2027.", False)):
    check("AT-05", "'{}' -> {}".format(t_[:52], "plan" if want_ else "signed"), S.planned_signature({"summary": t_}) is want_)
check("AT-27", "a sentence does not end at U.S.", R.sentences("It was hit by another U.S. aircraft. It crashed.") == ["It was hit by another U.S. aircraft.", "It crashed."],
      R.sentences("It was hit by another U.S. aircraft. It crashed."))
bl_ = {"bottom_line": "All 107 events represent restatements. Deliveries continued at a low rate."}
R.complete_bottom_line(bl_, [{"title": "Uzbekistan receives J-10CE", "fact": "Uzbekistan received its first J-10CE.", "significance": 4, "release_status": "released"},
                             {"title": "Held item about MQ-9", "fact": "Withheld.", "significance": 5, "release_status": "fact_only"}])
check("AT-02", "a thinned opening paragraph is completed from released items only, record counts go",
      bl_["bottom_line"] == "Uzbekistan received its first J-10CE. Deliveries continued at a low rate.", bl_)
# AT-16
four = {"supported_by": [{"article_id": "a%d" % i, "origin": "mod-release-1"} for i in range(4)]}
two = {"supported_by": [{"article_id": "a", "origin": "o1"}, {"article_id": "b", "origin": "o2"}, {"article_id": "c", "origin": None}]}
check("AT-16", "one release in four languages = one origin; two origins = two; unknown not counted", K.origins(four)[0] == 1 and K.origins(two) == (2, 1))

# AT-17 / AT-18
def wk_(label, watch, devs=(), carried=()):
    return {"week_label": label, "report_meta": {"week_label": label}, "priority_watch": [{"issue": x} for x in watch],
            "developments": list(devs), "since_last_week": {"watch": list(carried)}}
a1 = wk_("W1", ["Turkey KIZILELMA operational scaling", "Italian Typhoon Tranche 1 transfer to Ukraine", "GCAP demonstrator programme progress"])
c2 = wk_("W2", ["KIZILELMA scaling in the Turkish Air Force"], [{"title": "Spain flies first Typhoon Tranche 4", "display_label": "ESP Typhoon T4", "event_ids": [1]}])
r2 = I.since_last_week(c2, a1)["watch"]
st2 = {x["issue"][:7]: x["state"] for x in r2}
check("AT-17", "every earlier item has a state, none silently dropped", len([x for x in r2 if x["state"] != "new"]) == 3 and "dropped" not in st2.values(), st2)
check("AT-17", "the same issue in new words is recognised", st2["Turkey "] == "unchanged", st2)
check("AT-17", "another country's Typhoon does not close the Italian item", st2["Italian"] == "open", st2)
prev, states = dict(c2, since_last_week={"watch": r2}), []
for _ in range(4):
    r = I.since_last_week(wk_("Wn", []), prev)
    states.append(next((x["state"] for x in r["watch"] if x["issue"].startswith("GCAP")), None))
    prev = wk_("Wn", [], carried=[x for x in r["watch"]])
check("AT-17", "without evidence: open for four weeks, then closed with a reason, then gone", states == ["open", "open", "closed", None], states)
old = {"title": "Czech F-35A", "display_label": "CZ F-35A", "programme_id": "x", "event_ids": [1], "novelty_class": S.EARLIER}
check("AT-18", "an older event is not 'new to the reporting'", I.since_last_week(wk_("W2", [], [old]), a1)["programmes"] == [])
b = I.build_briefing("W", {"intelligence_gaps": ["Peru F-16 Block 70 (events 1469, 1534): no delivery schedule.", "Canada MQ-9B: no IOC basing."],
                           "judgements_requiring_review": [{"id": "x"}]},
                     [{"title": "Canada MQ-9B modification", "display_label": "CA MQ-9B", "event_ids": [1527], "fact": "Canada MQ-9B hardware was funded.",
                       "significance": 3, "capability_delta": "Funds hardware."}], [], {}, {})
s3 = b["slides"][2]["body"]["what_we_dont_know"]
check("AT-02", "slides: gaps belong to the item, a headline always exists", any("Canada" in x for x in s3) and not any("Peru" in x for x in s3)
      and b["slides"][0]["body"]["withheld"] == 1 and b["slides"][0]["body"]["bottom_line"], s3)

# entity matching: a production standard is not another aircraft family
import ac_match as M  # noqa: E402
IDX = M.build_index([{"type_id": "rafale", "name": "Dassault Rafale", "aliases": ["Rafale"]}, {"type_id": "f-5", "name": "Northrop F-5", "designation": "F-5"},
                     {"type_id": "tiger", "name": "Eurocopter Tiger", "aliases": ["Tiger"]}, {"type_id": "f-16", "name": "F-16 Fighting Falcon", "designation": "F-16"}],
                    "type_id", name_keys=("name", "designation"))
for raw, want in (("Rafale F5", "rafale"), ("Rafale F4.2", "rafale"), ("F-5E Tiger II", "f-5"), ("F5", "f-5"), ("F16 Falcon", "f-16"), ("F-16V Block 70", "f-16")):
    check("ENTITY", "'{}' -> {}".format(raw, want), M.match_type(raw, IDX)[0] == want, M.match_type(raw, IDX))

bad = sorted(k for k, v in RES.items() if not all(v))
print("\n{} — state ({} tests, {} checks){}".format("PASS" if not bad else "FAIL", len(RES), sum(map(len, RES.values())), " " + ", ".join(bad) if bad else ""))
sys.exit(1 if bad else 0)
