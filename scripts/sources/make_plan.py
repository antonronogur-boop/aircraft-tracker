# -*- coding: utf-8 -*-
"""P1.3 — source plan from the two probes: what to add, at what volume and
cost, and the country x function table.  Read-only; writes three files:
  config/source_expansion_p1.json   sources proposed for ac_sources
  config/source_plan.json           country table (admin page + export)
  docs/SOURCE_PLAN_P1.csv           the same, for a spreadsheet
  python scripts/sources/make_plan.py <probe.json> [<probe.json> ...]"""
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
AIR = (r"air ?force|air def|aircraft|fighter|helicopter|drone|uav|shahed|geran|missile|airspace|air ?base|airfield|scrambl|intercept|"
       r"f-16|mirage|gripen|sukhoi|mig-|shot down|air raid|"
       r"повітрян|ппо|шахед|бпла|безпілот|дрон|ракет|аеродром|літак|винищувач|вертол|"
       r"бпла|беспилот|пво|самол[её]т|истребит|авиац|аэродром|"
       r"lotnic|my[śs]liw|[śs]mig[łl]ow|samolot|bezza[łl]og|dron|przestrze|obron[ay] powietrz|"
       r"avion|elicopter|dron[aăe]|rachet|spa[țt]iul aerian|vazduh|zrakoplov|helikopter|letal")
# id, name, country, function, kind, language, tier score, wave, policy, store_only, feed (as measured)
S = [
 (21, "Ministry of Defence of Ukraine", "ukr", "primary", "mod", "uk", 70, 1, "haiku_gate", 0, "https://mod.gov.ua/feed"),
 (22, "ArmyInform", "ukr", "primary", "mod", "uk", 70, 1, "use_only", 1, "https://armyinform.com.ua/rss"),
 (23, "Ukrainska Pravda (English)", "ukr", "control", "news", "en", 65, 1, "use_only", 1, "https://www.pravda.com.ua/eng/rss/view_news/"),
 (24, "Euromaidan Press", "ukr", "control", "news", "en", 60, 1, "use_only", 1, "https://euromaidanpress.com/feed/"),
 (25, "Kyiv Independent", "ukr", "control", "news", "en", 65, 2, "use_only", 1, "https://kyivindependent.com/news-archive/rss/"),
 (26, "TASS", "rus", "primary", "state", "en", 40, 1, "use_only", 1, "https://tass.com/rss/v2.xml"),
 (27, "The Moscow Times", "rus", "control", "news", "en", 65, 1, "use_only", 1, "https://www.themoscowtimes.com/rss/news"),
 (28, "bmpd", "rus", "control", "trade", "ru", 60, 1, "haiku_gate", 0, "https://bmpd.livejournal.com/data/rss"),
 (29, "Defense Romania", "rou", "control", "trade", "ro", 65, 1, "haiku_gate", 1, "https://www.defenseromania.ro/rss"),
 (30, "Defence24.pl", "pol", "control", "trade", "pl", 75, 1, "haiku_gate", 1, "https://defence24.pl/_rss"),
 (31, "Tango Six", "srb", "control", "trade", "sr", 70, 1, "haiku_gate", 0, "https://tangosix.rs/feed/"),
 (32, "Obris", "hrv", "control", "trade", "hr", 65, 1, "haiku_gate", 0, "https://obris.org/feed/"),
 (33, "Hungarian Defence Forces", "hun", "primary", "mod", "hu", 80, 1, "haiku_gate", 0, "https://honvedelem.hu/rss.xml"),
 (34, "Airportal.hu", "hun", "control", "trade", "hu", 60, 2, "haiku_gate", 1, "https://airportal.hu/feed/"),
 (35, "Austrian Wings", "aut", "control", "trade", "de", 60, 1, "haiku_gate", 1, "https://www.austrianwings.info/feed.rss"),
 (36, "Ministry of Defence of Slovenia", "svn", "primary", "mod", "en", 80, 1, "haiku_gate", 0, "https://www.gov.si/en/news/rss/?orgID%5B0%5D=30"),
 (37, "Security Magazin", "svk", "control", "trade", "cs", 60, 1, "haiku_gate", 1, "https://www.securitymagazin.cz/rss"),
 (38, "Armadni noviny", "cze", "control", "trade", "cs", 65, 1, "haiku_gate", 0, "https://www.armadninoviny.cz/rss.xml"),
 (39, "Moldovan National Army", "mda", "primary", "mod", "ro", 75, 1, "haiku_gate", 0, "https://www.army.md/index.php/ro/rss.xml"),
 (40, "ZBiAM", "pol", "control", "trade", "pl", 70, 2, "haiku_gate", 1, "https://zbiam.pl/feed/"),
 (41, "Zone Militaire (Opex360)", "fra", "control", "trade", "fr", 70, 1, "haiku_gate", 0, "https://www.opex360.com/feed/"),
 (42, "Air & Cosmos", "fra", "control", "trade", "fr", 75, 2, "haiku_gate", 1, "https://air-cosmos.latribune.fr/rss"),
 (43, "hartpunkt", "deu", "control", "trade", "de", 75, 1, "haiku_gate", 1, "https://www.hartpunkt.de/feed/"),
 (44, "Augen geradeaus!", "deu", "control", "trade", "de", 70, 2, "haiku_gate", 0, "https://augengeradeaus.net/feed/"),
 (45, "Aviation Report", "ita", "control", "trade", "it", 65, 1, "haiku_gate", 0, "https://www.aviation-report.com/feed/"),
 (46, "Infodefensa", "esp", "control", "trade", "es", 75, 1, "haiku_gate", 1, "https://www.infodefensa.com/feed/all"),
 (47, "Royal Air Force", "gbr", "primary", "mod", "en", 85, 1, "pass", 0, "https://www.raf.mod.uk/news/articles/?rss=true"),
 (48, "UK Defence Journal", "gbr", "control", "trade", "en", 65, 1, "haiku_gate", 1, "https://ukdefencejournal.org.uk/feed/"),
 (49, "Ministry of Defence of Estonia", "est", "primary", "mod", "en", 80, 1, "haiku_gate", 0, "https://www.kaitseministeerium.ee/en/rss-feeds/rss.xml"),
 (50, "ERR News", "est", "control", "news", "en", 75, 1, "use_only", 1, "https://news.err.ee/rss"),
 (51, "Ministry of Defence of Latvia", "lva", "primary", "mod", "lv", 80, 1, "haiku_gate", 0, "https://www.mod.gov.lv/rss.xml"),
 (52, "LSM", "lva", "control", "news", "en", 75, 1, "use_only", 1, "https://eng.lsm.lv/rss/"),
 (53, "LRT English", "ltu", "control", "news", "en", 75, 1, "use_only", 1, "https://www.lrt.lt/en/news-in-english?rss"),
 (54, "Hellenic Ministry of Defence", "grc", "primary", "mod", "en", 80, 2, "haiku_gate", 1, "https://www.mod.mil.gr/en/feed/"),
 (55, "Defence Review Greece", "grc", "control", "trade", "el", 65, 1, "haiku_gate", 0, "https://defencereview.gr/feed/"),
 (56, "Savunma Sanayi ST", "tur", "control", "trade", "tr", 60, 1, "haiku_gate", 0, "https://www.savunmasanayist.com/feed/"),
 (57, "Ministry of Defence of Azerbaijan", "aze", "primary", "mod", "en", 60, 2, "haiku_gate", 1, "https://mod.gov.az//en/rss/"),
 (58, "Ministry of Defence of Kazakhstan", "kaz", "primary", "mod", "en", 65, 2, "haiku_gate", 1, "https://www.gov.kz/api/v1/public/rss/mod/news/en"),
 (59, "Civil Georgia", "geo", "control", "news", "en", 65, 2, "use_only", 1, "https://civil.ge/feed"),
 (60, "Luxembourg Directorate of Defence", "lux", "primary", "mod", "en", 80, 2, "haiku_gate", 0, "https://defense.gouvernement.lu/en/actualites.rss"),
 (61, "Hangar Flying", "bel", "control", "trade", "nl", 65, 2, "haiku_gate", 0, "https://www.hangarflying.eu/feed/"),
 (62, "Government of Belgium news", "bel", "primary", "mod", "en", 80, 2, "haiku_gate", 1, "https://news.belgium.be/en/feeds/all"),
 (63, "Skynews.ch", "che", "control", "trade", "de", 65, 2, "haiku_gate", 0, "https://skynews.ch/feed/"),
 (64, "OLFI", "dnk", "control", "trade", "da", 70, 2, "haiku_gate", 1, "https://olfi.dk/feed/"),
 (65, "Lentoposti", "fin", "control", "trade", "fi", 65, 2, "haiku_gate", 1, "https://www.lentoposti.fi/lentoposti_rss.xml"),
 (66, "The Local Sweden", "swe", "control", "news", "en", 60, 2, "use_only", 1, "https://feeds.thelocal.com/rss/builder/se"),
 (67, "Up in the Sky", "nld", "control", "trade", "nl", 60, 2, "haiku_gate", 1, "https://www.upinthesky.nl/feed/"),
 (68, "Iceland Review", "isl", "control", "news", "en", 60, 2, "use_only", 1, "https://www.icelandreview.com/feed/"),
 (69, "Irish Examiner", "irl", "control", "news", "en", 65, 2, "use_only", 1, "https://www.irishexaminer.com/feed/35-top_news.xml"),
 (70, "Times of Malta", "mlt", "control", "news", "en", 65, 2, "use_only", 1, "https://timesofmalta.com/rss"),
 (71, "Cyprus Mail", "cyp", "control", "news", "en", 65, 2, "use_only", 1, "https://cyprus-mail.com/feed/"),
 (72, "MIA", "mkd", "control", "news", "en", 65, 2, "use_only", 1, "https://mia.mk/feed"),
 (73, "Tirana Times", "alb", "control", "news", "en", 60, 2, "use_only", 1, "https://www.tiranatimes.com/feed/"),
 (74, "Balkan Insight", "xkx", "control", "news", "en", 70, 2, "use_only", 1, "https://balkaninsight.com/feed/"),
 (75, "Government of Monaco", "mco", "primary", "gov", "fr", 75, 2, "use_only", 1, "https://www.gouv.mc/rss/feed/portail-gouv-actualites-fr"),
 (76, "Unmanned Airspace", "*", "control", "uas", "en", 70, 1, "haiku_gate", 0, "https://www.unmannedairspace.info/feed/"),
 (77, "DroneXL", "*", "control", "uas", "en", 55, 2, "haiku_gate", 1, "https://dronexl.co/feed/"),
 (78, "MILMAG", "*", "fallback", "trade", "en", 70, 1, "haiku_gate", 0, "https://milmag.pl/rss"),
 (79, "EDR Magazine", "*", "fallback", "trade", "en", 70, 1, "haiku_gate", 0, "https://www.edrmagazine.eu/feed"),
 (80, "The War Zone", "*", "fallback", "trade", "en", 75, 1, "haiku_gate", 0, "https://www.twz.com/feed"),
 # official news pages without a feed, read by scripts/page_reader.py
 (81, "Ministry of National Defence of Poland", "pol", "primary", "mod", "en", 80, 1, "haiku_gate", 0, "page:https://www.gov.pl/web/national-defence/news"),
 (82, "Polish Armed Forces Operational Command", "pol", "primary", "mod", "pl", 85, 1, "haiku_gate", 0, "page:https://www.wojsko-polskie.pl/dorsz/"),
 (83, "Ministry of National Defence of Romania", "rou", "primary", "mod", "ro", 80, 1, "haiku_gate", 0, "page:https://www.mapn.ro/cpresa/"),
 (84, "Finnish Air Force", "fin", "primary", "mod", "en", 85, 1, "haiku_gate", 0, "page:https://ilmavoimat.fi/en/news"),
 (85, "Portuguese Air Force", "prt", "primary", "mod", "pt", 80, 1, "haiku_gate", 0, "page:https://www.emfa.pt/noticias"),
 (86, "Ministry of Defence of Spain", "esp", "primary", "mod", "es", 80, 2, "haiku_gate", 0, "page:https://www.defensa.gob.es/gabinete/notasPrensa/"),
 (87, "Ministry of Defence of Albania", "alb", "primary", "mod", "sq", 75, 2, "haiku_gate", 0, "page:https://www.mod.gov.al/newsroom"),
 (88, "Ministry of Defence of Belarus", "blr", "primary", "state", "en", 40, 1, "haiku_gate", 0, "page:https://www.mil.by/en/news/"),
 (89, "Ministry of Defence of Armenia", "arm", "primary", "mod", "en", 65, 2, "haiku_gate", 0, "page:https://www.mil.am/en/news"),
 (90, "NATO Allied Air Command", "*", "primary", "org", "en", 90, 1, "haiku_gate", 0, "page:https://ac.nato.int/archive"),
 (91, "Ostanni Podii (daily Air Force statement)", "ukr", "control", "news", "uk", 55, 1, "use_only", 1, "page:https://ostannipodii.com/allnews/"),
]
EXISTING = {"srb": ("Serbian Ministry of Defence", "ACS-0016"), "svk": ("Slovak Ministry of Defence", "ACS-0018"),
            "hrv": ("Croatian Ministry of Defence", "ACS-0019"), "cze": ("Czech Ministry of Defence", "ACS-0020")}
CONTROL_EXISTING = {"ukr": "Militarnyi (ACS-0009)", "pol": "Defence24 (ACS-0017)"}
NEEDS_PARTNER = {"and": "Spain, France", "lie": "Switzerland, Austria", "mco": "France", "smr": "Italy", "vat": "Italy",
                 "isl": "NATO air policing contributors", "xkx": "KFOR (NATO)"}
NAMES = {"blr": "Belarus", "bgr": "Bulgaria", "cze": "Czechia", "hun": "Hungary", "pol": "Poland", "mda": "Moldova", "rou": "Romania",
         "rus": "Russia", "svk": "Slovakia", "ukr": "Ukraine", "dnk": "Denmark", "est": "Estonia", "fin": "Finland", "isl": "Iceland",
         "irl": "Ireland", "lva": "Latvia", "ltu": "Lithuania", "nor": "Norway", "swe": "Sweden", "gbr": "United Kingdom", "alb": "Albania",
         "and": "Andorra", "bih": "Bosnia and Herzegovina", "hrv": "Croatia", "grc": "Greece", "vat": "Holy See", "ita": "Italy",
         "mlt": "Malta", "mne": "Montenegro", "mkd": "North Macedonia", "prt": "Portugal", "smr": "San Marino", "srb": "Serbia",
         "svn": "Slovenia", "esp": "Spain", "aut": "Austria", "bel": "Belgium", "fra": "France", "deu": "Germany", "lie": "Liechtenstein",
         "lux": "Luxembourg", "mco": "Monaco", "nld": "Netherlands", "che": "Switzerland", "cyp": "Cyprus", "tur": "Turkey", "geo": "Georgia",
         "arm": "Armenia", "aze": "Azerbaijan", "kaz": "Kazakhstan", "xkx": "Kosovo"}


def main(paths):
    feeds, sites = {}, {}
    for p in paths:
        for r in json.load(open(p, encoding="utf-8")):
            sites.setdefault(r["country"], []).append(r)
            for x in r["results"]:
                if x.get("ok"):
                    feeds[x["feed"]] = dict(x, probed=Path(p).stem.split("_")[1][:8])
    out, miss = [], []
    for n, name, c, func, kind, lang, score, wave, pol, only, feed in S:
        m = feeds.get(feed)
        if not m:
            miss.append((name, feed))
            continue
        span = m.get("span_hours")
        # a listing page has no time span: volume unknown until collected
        per_day = round(min(m["entries"] / max(span / 24.0, 0.04), 300), 1) if span and span < 24 * 400 else None
        share = m["air_entries"] / float(m["entries"])
        out.append({"source_id": "ACS-{:04d}".format(n), "source_name": name, "rss_url": feed,
                    "homepage": "/".join(feed.replace("page:", "").split("/")[:3]), "reliability_score": score, "language": lang, "enabled": True,
                    "_country": c, "_function": func, "_kind": kind, "_wave": wave, "_policy": pol, "_store_only_air": bool(only),
                    "_measured": {"probed": m["probed"], "entries": m["entries"], "span_hours": span, "newest_age_days": m["newest_age_days"],
                                  "air_share": round(share, 2), "per_day": per_day, "air_per_day": round(per_day * share, 1) if per_day else None,
                                  "sample": m["sample"][:2]}})
    if miss:
        sys.exit("not measured: {}".format(miss))
    (ROOT / "config" / "source_expansion_p1.json").write_text(json.dumps({
        "_doc": "P1.3 proposal, measured by scripts/sources/source_probe.py. NOT active: added only by "
                "scripts/add_sources.py --file config/source_expansion_p1.json --wave 1, after approval.",
        "store_only_air_rx": AIR, "sources": out}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    plan = []
    for c, name in NAMES.items():
        mine = [s for s in out if s["_country"] == c]
        prim = [s for s in mine if s["_function"] == "primary"]
        ctrl = [s for s in mine if s["_function"] == "control"]
        ex = EXISTING.get(c)
        p_name = ex[0] if ex else prim[0]["source_name"] if prim else None
        c_name = CONTROL_EXISTING.get(c) or (ctrl[0]["source_name"] if ctrl else None)
        refused = [r["site"] for r in sites.get(c, []) if str(r.get("site_error", "")).startswith("HTTP 40")]
        nofeed = [r["site"] for r in sites.get(c, []) if r.get("site_ok") and not any(x.get("ok") for x in r["results"])
                  and r["kind"] in ("mod", "af", "gov")]
        gap = []
        if not p_name:
            gap.append("official site refuses automated reading" if refused and not nofeed else
                       "official site has no feed; needs a page reader" if nofeed else "no official channel found")
        if not c_name:
            gap.append("no separate national source with a working feed")
        plan.append({"country_id": c, "country": name, "primary": p_name, "primary_active": bool(ex),
                     "control": c_name, "control_active": c in CONTROL_EXISTING, "fallback": "MILMAG, EDR Magazine, The War Zone",
                     "partner": NEEDS_PARTNER.get(c), "official_without_feed": nofeed[:3], "refused": refused[:3],
                     "status": "ready" if p_name and c_name else "partial" if p_name or c_name else "open", "gap": "; ".join(gap)})
    order = {"open": 0, "partial": 1, "ready": 2}
    (ROOT / "config" / "source_plan.json").write_text(json.dumps({"countries": plan}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    with open(ROOT / "docs" / "SOURCE_PLAN_P1.csv", "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        cols = ["country", "status", "primary", "primary_active", "control", "control_active", "fallback", "partner", "official_without_feed", "refused", "gap"]
        w.writerow(cols)
        for r in sorted(plan, key=lambda r: (order[r["status"]], r["country"])):
            w.writerow([" ".join(r[k]) if isinstance(r[k], list) else r[k] for k in cols])
    for wv in (1, 2):
        ss = [s for s in out if s["_wave"] == wv]
        stored = sum((s["_measured"]["air_per_day"] if s["_store_only_air"] else s["_measured"]["per_day"]) or 0 for s in ss)
        gated = sum(((s["_measured"]["air_per_day"] if s["_store_only_air"] else s["_measured"]["per_day"]) or 0) for s in ss if s["_policy"] == "haiku_gate")
        print("wave {}: {} sources, {:.0f} new articles/day stored, {:.0f}/day through the gate (USD {:.2f}/day)".format(wv, len(ss), stored, gated, gated * 0.0005))
    n = {k: sum(r["status"] == k for r in plan) for k in order}
    print("countries:", n, "| open:", [r["country"] for r in plan if r["status"] == "open"])
    print("partial:", [(r["country"], r["gap"]) for r in plan if r["status"] == "partial"])


if __name__ == "__main__":
    main(sys.argv[1:])
