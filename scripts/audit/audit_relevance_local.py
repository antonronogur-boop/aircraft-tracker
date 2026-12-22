# -*- coding: utf-8 -*-
r"""Aircraft Tracker — P0 relevance audit, LOCAL and READ-ONLY (2026-12-21).

Runs on your own computer (it needs internet). It writes nothing to the
database and never prints a key.

  Part 1  feeds:  fetches the 14 enabled RSS feeds once and records which
          entries the collector's English keyword prefilter would DROP
          (before 2026-12 those were never stored).
  Part 2  gate:   only if ANTHROPIC_API_KEY is set (in the environment or in
          .env / web/.env.local): runs the OLD and the NEW relevance gate
          (Claude Haiku, same model) on the 455 labelled ministry articles and
          on the Part-1 drops, so the change is measured before/after on the
          same sample. Cost: roughly 1,500 short Haiku calls, about USD 1.

  cd C:\Users\bdatA\Claude\Projects\Aircraft_Tracker
  pip install feedparser anthropic
  python _update_bundles\P0\audit_relevance_local.py

Output: _update_bundles\P0\audit_out_<time>\ (send me the folder name).
"""
import json
import os
import re
import sys
import time
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
FEEDS = {
    "ACS-0001": ("Defense News", "en", "https://www.defensenews.com/arc/outboundfeeds/rss/category/air/?outputType=xml"),
    "ACS-0002": ("Breaking Defense", "en", "https://breakingdefense.com/feed/"),
    "ACS-0003": ("The Aviationist", "en", "https://theaviationist.com/feed/"),
    "ACS-0004": ("Airforce Technology", "en", "https://www.airforce-technology.com/feed/"),
    "ACS-0005": ("Air & Space Forces Magazine", "en", "https://www.airandspaceforces.com/feed/"),
    "ACS-0007": ("Defence Blog", "en", "https://defence-blog.com/feed/"),
    "ACS-0008": ("Overt Defense", "en", "https://www.overtdefense.com/feed/"),
    "ACS-0009": ("Militarnyi (English)", "en", "https://militarnyi.com/en/news/feed/"),
    "ACS-0010": ("Army Recognition", "en", "https://www.armyrecognition.com/news/aerospace-news?format=feed&type=rss"),
    "ACS-0016": ("Serbian MoD", "sr", "https://www.mod.gov.rs/rss.php?eng"),
    "ACS-0017": ("Defence24", "en", "https://defence24.com/_rss"),
    "ACS-0018": ("Slovak MoD", "sk", "https://www.mosr.sk/rss"),
    "ACS-0019": ("Croatian MoD", "hr", "https://www.morh.hr/feed/"),
    "ACS-0020": ("Czech MoD", "cs", "https://mocr.army.cz/rss.xml"),
}
GENERIC_KEYWORDS = ["fighter jet", "fighter aircraft", "combat aircraft", "military aircraft",
    "air force", "procurement", "arms deal", "foreign military sale", "fms",
    "aircraft order", "aircraft delivery", "squadron", "helicopter", "airlifter",
    "tanker aircraft", "trainer aircraft", "retire", "phase out", "fleet",
    "arms sale", "defense contract", "defence contract", "awacs", "aew&c",]
OLD_GATE = """Filter for a military-aircraft FLEET tracker. Input: headline + short summary.

ALWAYS YES — these are fleet changes even when they read like incident news:
- any military aircraft crash, loss, shoot-down, destruction, write-off;
- any aircraft hit, struck, damaged or destroyed on the ground or in the air,
  including strikes on airbases (e.g. "Tu-95 destroyed at Engels",
  "aircraft hit at airbase", "F-16 goes down", "landing gear collapses");
- battle-damage repair, depot or maintenance programmes, readiness or
  availability problems, flight-hour or service-life milestones of a type.

ALSO YES: order, contract, purchase, delivery, acceptance, upgrade or
modernisation, export sale or approval (DSCA), type selection or programme
decision (e.g. GCAP, CCA, F-35 choices), negotiation or request, budget
approval, production milestone, retirement or withdrawal, a service buying any
aircraft or UAV. Fighters, bombers, helicopters, transports, tankers, trainers,
maritime patrol, AEW, military UAVs and CCAs all count.

NO only if it is clearly nothing but: a deployment or exercise with no loss
or damage, an air show or flypast, airline or civil aviation, naval ships,
ground vehicles, ground-based air defence systems, missiles or space.

Answer with one word: YES or NO. If unsure, YES."""
NEW_GATE = """Filter for a military-aircraft FLEET tracker. Input: headline + short summary,
possibly in Serbian, Croatian, Slovak, Czech, Polish, Ukrainian, Russian or another
language — judge the meaning, not the language.

ALWAYS YES — these are fleet changes even when they read like incident news:
- any military aircraft crash, loss, shoot-down, destruction, write-off, or a
  precautionary / emergency landing or grounding after a failure;
- any aircraft hit, struck, damaged or destroyed on the ground or in the air,
  including strikes on airbases (e.g. "Tu-95 destroyed at Engels",
  "aircraft hit at airbase", "F-16 goes down", "landing gear collapses");
- battle-damage repair, depot or maintenance programmes, readiness or
  availability problems, flight-hour or service-life milestones of a type.

ALSO YES: order, contract, purchase, delivery, acceptance, upgrade or
modernisation, weapon integration on an aircraft, export sale or approval
(DSCA), type selection or programme decision (e.g. GCAP, CCA, F-35 choices),
negotiation or request, budget approval, production milestone, retirement or
withdrawal, a service buying any aircraft or UAV. Fighters, bombers,
helicopters, transports, tankers, trainers, maritime patrol, AEW, military UAVs
and CCAs all count.

AIR — air-domain military news that is NOT a fleet change: air policing, QRA
scramble or interception, airspace violation or incursion, drone or missile
attack on or over a country, air defence system or engagement, military air
exercise, deployment or basing of air units, air base works, aircraft
sustainment or simulator support, training of aircrew or drone operators.

NO only if it is clearly none of the above: ceremonies, anniversaries,
personnel, religion, sport, politics without an air topic, ground or naval
forces, civil aviation, space.

Answer with one word: YES, AIR or NO. If unsure, YES."""
MODEL = "claude-haiku-4-5-20251001"


def env_key():
    if os.environ.get("ANTHROPIC_API_KEY"):
        return os.environ["ANTHROPIC_API_KEY"]
    for name in (".env", "scripts/.env", "web/.env.local"):
        p = os.path.join(ROOT, name)
        if os.path.exists(p):
            for line in open(p, encoding="utf-8"):
                if line.strip().startswith("ANTHROPIC_API_KEY="):
                    return line.split("=", 1)[1].strip().strip('"').strip("'")
    return None


def type_keywords():
    p = os.path.join(HERE, "types_keywords.json")
    return set(json.load(open(p, encoding="utf-8"))) if os.path.exists(p) else set()


def prefilter_pass(title, summary, kws):
    text = (title + " " + summary).lower()
    return any(k in text for k in kws) or any(k in text for k in GENERIC_KEYWORDS)


def part1(out):
    import feedparser
    kws = type_keywords()
    rows = []
    for sid, (name, lang, url) in FEEDS.items():
        try:
            f = feedparser.parse(url, agent="Mozilla/5.0 (aircraft-tracker audit)")
            ents = f.entries[:60]
            st = "ok" if ents else "empty ({})".format(getattr(f, "status", "?"))
        except Exception as e:  # noqa: BLE001
            ents, st = [], "error: {}".format(type(e).__name__)
        print("{:<9} {:<28} {:>3} entries  {}".format(sid, name, len(ents), st))
        for e in ents:
            title = (e.get("title") or "").strip()
            summ = re.sub(r"<[^>]+>", " ", e.get("summary") or e.get("description") or "")
            summ = re.sub(r"\s+", " ", summ).strip()[:600]
            rows.append({"source_id": sid, "language": lang, "title": title, "summary": summ,
                         "url": e.get("link"), "published": e.get("published"),
                         "prefilter": ("n/a (non-English: gate decides)" if lang != "en"
                                       else ("pass" if prefilter_pass(title, summ, kws) else "DROP"))})
    json.dump(rows, open(os.path.join(out, "feeds_now.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    drops = [r for r in rows if r["prefilter"] == "DROP"]
    print("prefilter would drop {} of {} English entries".format(
        len(drops), sum(1 for r in rows if r["language"] == "en")))
    return rows


def gate(client, prompt, title, summary):
    for attempt in range(3):
        try:
            m = client.messages.create(model=MODEL, max_tokens=5, system=prompt,
                                       messages=[{"role": "user", "content": "HEADLINE: {}\nSUMMARY: {}".format(title, summary[:600])}])
            return "".join(b.text for b in m.content if b.type == "text").strip().upper()[:4]
        except Exception as e:  # noqa: BLE001
            if attempt == 2:
                return "ERR:" + type(e).__name__
            time.sleep(3)


def part2(out, feed_rows):
    key = env_key()
    if not key:
        print("Part 2 skipped: ANTHROPIC_API_KEY not found (Part 1 is complete).")
        return
    import anthropic
    client = anthropic.Anthropic(api_key=key)
    lab = json.load(open(os.path.join(HERE, "mod_relevance_labels_2026-12-21.json"), encoding="utf-8"))["articles"]
    res = []
    items = [("mod455", a["article_id"], a["title"], "", a["label"]) for a in lab]
    items += [("feed_drop", r["url"], r["title"], r["summary"], None) for r in feed_rows if r["prefilter"] == "DROP"]
    for i, (kind, ident, title, summ, label) in enumerate(items):
        o = gate(client, OLD_GATE, title, summ)
        n = gate(client, NEW_GATE, title, summ)
        res.append({"set": kind, "id": ident, "title": title, "label": label, "old": o, "new": n})
        if i % 50 == 0:
            print("  gate {}/{}".format(i, len(items)))
    json.dump(res, open(os.path.join(out, "gate_old_vs_new.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    print("Part 2 done: {} items".format(len(res)))


def main():
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = os.path.join(HERE, "audit_out_" + stamp)
    os.makedirs(out, exist_ok=True)
    rows = part1(out)
    part2(out, rows)
    print("DONE ->", os.path.relpath(out, ROOT))


if __name__ == "__main__":
    sys.exit(main())
