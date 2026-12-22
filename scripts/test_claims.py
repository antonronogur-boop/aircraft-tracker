# -*- coding: utf-8 -*-
"""Claim records: ids, many-to-many evidence, premise chain, analyst decision.
  python scripts/test_claims.py [export_dir]   (export: real W47-W51 check)"""
import copy
import json
import os
import sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ac_claims as K  # noqa: E402
import ac_release as R  # noqa: E402
FAILS = []


def check(label, ok, extra=""):
    print("  {} {}{}".format("ok  " if ok else "FAIL", label, "  — " + str(extra) if extra and not ok else ""))
    if not ok:
        FAILS.append(label)


SUM = {1: "Croatia received two Rafale jets; the jets are based at Zagreb.", 2: "Two Rafale jets received by Croatia, based at Zagreb.",
       3: "Croatia Rafale: 2 jets received at Zagreb.", 4: "Croatia ordered spare Rafale engines."}
EV = {1: {"article_id": "a1", "originating_evidence_id": "mod-pr"}, 2: {"article_id": "a2", "originating_evidence_id": "mod-pr"},
      3: {"article_id": "a3", "originating_evidence_id": "nato-doc"}, 4: {"article_id": "a1", "originating_evidence_id": None}}
for _i, _t in SUM.items():
    EV[_i]["summary"] = _t
ART = {a: {"source_id": "S" + a, "url": "https://x/" + a, "publish_date": "2026-12-01"} for a in ("a1", "a2", "a3")}


def week():
    return ([{"title": "Alpha", "event_ids": [1, 2, 3], "fact": "Croatia received two Rafale jets. The jets are based at Zagreb.",
              "capability_delta": "The squadron can now train at home.", "so_what": "Neighbouring air policing gains depth."},
             {"title": "Beta", "event_ids": [4], "fact": "Croatia ordered spare engines.",
              "capability_delta": "Sustains the fleet.", "so_what": ""}],
            {"key_judgements": [{"id": "KJ-01", "judgement": "Croatia's Rafale squadron is now training at its home base.",
                                 "supporting_event_ids": [1, 2, 3]},
                                {"id": "KJ-02", "judgement": "Engine spares lower the sustainment risk.", "supporting_event_ids": [4]}],
             "judgements_requiring_review": [], "priority_watch": [], "intelligence_gaps": [], "bottom_line": ""})


print("\nA. Ids and evidence")
check("same statement, other punctuation/case -> same id",
      K.claim_id("fact", "Croatia received two jets.") == K.claim_id("fact", "croatia  received two jets"))
check("another number -> another id", K.claim_id("fact", "Two jets") != K.claim_id("fact", "Three jets"))
devs, j = week()
rel, held, man = R.apply(devs, j, events_by_id=EV, articles_by_id=ART)
led = man["claims"]
by = {c["text"]: c for c in led["claims"]}
f1 = by["Croatia received two Rafale jets."]
check("one claim, several sources", {x["article_id"] for x in f1["supported_by"]} == {"a1", "a2", "a3"})
idx = K.source_index(led)
check("one source, several claims", len(idx["a1"]) == 3, idx)
check("two outlets with one origin count once: 2 known origins from 3 articles", f1["origins_known"] == 2, f1["origins_known"])
check("unknown origin is reported as unknown, never as independent",
      (by["Croatia ordered spare engines."]["origins_known"], by["Croatia ordered spare engines."]["origins_unknown"]) == (0, 1))
check("analysis and judgement name their premises",
      by["The squadron can now train at home."]["premises"] and
      f1["claim_id"] in by["Croatia's Rafale squadron is now training at its home base."]["premises"])
check("every claim has a decision; clean week -> all released", led["counts"] == {"released": len(led["claims"]), "withheld": 0, "needs_review": 0}, led["counts"])

e2 = {1: {"summary": "Peru signed for 12 F-16 Block 70 worth USD 1,567 million on 9 December.", "article_id": "a1"},
      2: {"summary": "Hungary extended the Gripen lease.", "article_id": "a2"}}
hit, odd = K.support("Peru signed a contract for 12 F-16 Block 70 aircraft worth $1.5 billion.", [1, 2], e2)
check("only the record that carries the statement is linked", hit == [1], hit)
check("a figure missing from the evidence is listed (1.5 vs 1,567), designators are not figures", odd == ["1.5"], odd)
check("no carrying record -> no support, not a silent pass", K.support("Serbia scrapped its MiG fleet.", [1, 2], e2)[0] == [])

print("\nB. Analyst withholds ONE claim by id")
devs, j = week()
rel, held, man = R.apply(devs, j, analyst_withheld=[f1["claim_id"]], events_by_id=EV, articles_by_id=ART)
a = [d for d in rel if d["title"] == "Alpha"][0]
txt = json.dumps([rel, j["key_judgements"]])
check("the claim is gone from every released text", "received two Rafale" not in txt)
check("the item's other verified fact stays", a["fact"] == "The jets are based at Zagreb.")
check("analysis resting on it falls", not a["capability_delta"] and not a["so_what"])
check("the key judgement resting on it goes to review, the other stays",
      [k["id"] for k in j["key_judgements"]] == ["KJ-02"] and [k["id"] for k in j["judgements_requiring_review"]] == ["KJ-01"])
check("the unrelated item is untouched", [d for d in rel if d["title"] == "Beta"][0]["capability_delta"] == "Sustains the fleet.")
b2 = {c["text"]: c["decision"] for c in man["claims"]["claims"]}
check("register records the decision per claim", b2["Croatia received two Rafale jets."] == "withheld"
      and b2["The jets are based at Zagreb."] == "released"
      and b2["Croatia's Rafale squadron is now training at its home base."] == "needs_review", b2)
devs, j = week()
rel, held, man = R.apply(devs, j, analyst_withheld=[by["Croatia ordered spare engines."]["claim_id"]])
check("item whose only fact is withheld leaves the edition", [d["title"] for d in held] == ["Beta"] and [d["title"] for d in rel] == ["Alpha"])

if len(sys.argv) > 1:
    print("\nC. Real weeks (read-only export)")
    L = lambda n: json.load(open(os.path.join(sys.argv[1], n + ".json"), encoding="utf-8"))
    ev = {e["event_id"]: e for e in L("events_recent")}
    art = {x["article_id"]: x for x in L("articles_recent")}
    for r in L("reports_w46_w51"):
        p = copy.deepcopy(r["payload"])
        jj = {k: p.get(k) for k in ("bottom_line", "key_judgements", "judgements_requiring_review", "priority_watch", "intelligence_gaps")}
        n = len(p["developments"])
        rel, held, man = R.apply(p["developments"], jj, events_by_id=ev, articles_by_id=art)
        c = man["claims"]["claims"]
        f = [x for x in c if x["kind"] == "fact"]
        print("     {}: {} items, {} claims {} | fact claims without a carrying record {} | with >=2 known origins {}".format(
            r["week_label"], n, len(c), man["claims"]["counts"], sum(not x["supported_by"] for x in f),
            sum(x["origins_known"] >= 2 for x in f)))
        odd = [(x["figures_not_in_evidence"], x["text"][:110]) for x in f if x["figures_not_in_evidence"]]
        for o in odd[:3]:
            print("       figure not in evidence:", o)
        check(r["week_label"] + ": ids unique, register complete", len({x["claim_id"] for x in c}) == len(c) and len(f) > 0)
        again = R.apply(copy.deepcopy(r["payload"]["developments"]), {k: copy.deepcopy(r["payload"].get(k)) for k in jj},
                        events_by_id=ev, articles_by_id=art)[2]["claims"]
        check(r["week_label"] + ": same input -> identical register (AT-29)", again == man["claims"])
print("\n{} — claims ({} failure(s))".format("PASS" if not FAILS else "FAIL", len(FAILS)))
sys.exit(1 if FAILS else 0)
