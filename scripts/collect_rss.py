# -*- coding: utf-8 -*-
"""Collect aircraft-related articles from RSS sources into ac_articles.

Relevance pre-filter: an item is PROCESSED if it mentions any catalogue
aircraft name/alias OR a generic procurement keyword. Since hotfix HF-01
(2026-12) every other feed entry is STORED as well, with status
prefilter_out or potentially_relevant and a reason in failure_reason. Those
rows are never sent to the (paid) AI step — process_articles.py selects
status=raw only — so the running cost is unchanged, but nothing collected is
lost any more.

Dedupe: article_id = 'rss-' + sha256(url)[:16]; DB-side on_conflict ignore.

Deps: pip install feedparser
Env:  SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY
"""
import hashlib
import json
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

import feedparser

sys.path.insert(0, str(Path(__file__).resolve().parent))
import page_reader  # noqa: E402  (P1.3)
import supabase_client as db  # noqa: E402

# HF-01: 30 -> 50. Militarnyi publishes ~30 entries in ~28 h (feed snapshot
# 2026-12-21) and the collector runs once a day, so a busy day overflowed the
# old cap. Entries are cheap to store; only prefilter-passing ones cost money.
MAX_PER_FEED = 50
POLITENESS_DELAY_S = 2
# Egy forras SOHA nem allithatja meg a gyujtest: minden feed sajat
# idokorlattal (FETCH_TIMEOUT_S) es sajat hibakezelessel fut; a hibas feed
# kimarad, a tobbi vegigmegy, es a futas naploja forrasonkent rogziti az
# eredmenyt (pipeline_runs.details.sources). Bongeszo-szeru User-Agent: tobb
# vedett oldal (pl. Cloudflare) a "feedparser/x.y" ugynokot elutasitja.
FETCH_TIMEOUT_S = 25
# User-Agent letra. ELOSZOR a feedparser sajat (oszinte) ugynoke — ezzel ment
# honapokig minden forras a GitHub-futtatorol; 2026-11-09-en kiderult, hogy
# egy bongeszo-ugynok EGYEDUL (bongeszo-fejlecek nelkul) nehany
# bot-vedett oldalon (Airforce Technology) 403-at kap. A bongeszo-ugynok
# csak tartalek, ha az elso HTTP-hibat ad.
FETCH_UAS = (
    "feedparser/{} +https://github.com/kurtmckee/feedparser/".format(
        getattr(feedparser, "__version__", "6.0")),
    "AircraftTracker/1.0 (+RSS collector; read-only)",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
)
CFG_EXPANSION = Path(__file__).resolve().parent.parent / "config" / \
    "source_expansion.json"
SUMMARY_MAX_CHARS = 2000

# Generic keywords that signal a procurement / fleet event even when the
# exact type name is missing from the headline.
GENERIC_KEYWORDS = [
    "fighter jet", "fighter aircraft", "combat aircraft", "military aircraft",
    "air force", "procurement", "arms deal", "foreign military sale", "fms",
    "aircraft order", "aircraft delivery", "squadron", "helicopter", "airlifter",
    "tanker aircraft", "trainer aircraft", "retire", "phase out", "fleet",
    "arms sale", "defense contract", "defence contract", "awacs", "aew&c",
]


def sha16(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


# Words of catalogue names that never identify an aircraft on their own.
_FAMILY_STOP = {
    "fighting", "lightning", "block", "super", "light", "heavy", "advanced",
    "strike", "eagle", "falcon", "hornet", "hawk", "global", "multi", "role",
    "combat", "aircraft", "helicopter", "transport", "tanker", "trainer",
    "system", "systems", "variant", "upgrade", "series", "model", "military",
    "airbus", "boeing", "lockheed", "martin", "saab", "dassault", "leonardo",
    "sikorsky", "embraer", "general", "dynamics", "atomics", "northrop",
    "grumman", "bell", "textron", "airlifter", "defence", "defense", "jet",
    "dominance", "guardian", "dragon", "atlas", "cobra", "night",
}
_DESIGNATOR_RX = re.compile(r"\b([a-z]{1,4}-\d{1,3})(?=[a-z]{0,2}\b|\s|/|$)")


def family_keywords(values):
    """P0.3: family names the catalogue only holds inside longer names.
    "Saab JAS 39 Gripen" -> "gripen", "jas 39"; "F-16 Fighting Falcon" ->
    "f-16". Headlines say "16 more Gripens", "damaged F-16s" — the full
    catalogue names never matched them (feed audit 2026-12-21). Only
    designators and the capitalised last word of a multi-word name qualify;
    they are matched as whole words (plural allowed) by is_relevant()."""
    out = set()
    for v in values:
        raw = (v or "").strip()
        low = raw.lower()
        out |= set(_DESIGNATOR_RX.findall(low))
        m = re.search(r"\b(jas|ka|mi|su|tu|il|an)[ -]?\d{1,3}\b", low)
        if m:
            out.add(m.group(0))
        words = raw.split()
        if len(words) >= 2:
            last = re.sub(r"[^A-Za-z]", "", words[-1])
            if (len(last) >= 5 and last[0].isupper()
                    and last.lower() not in _FAMILY_STOP):
                out.add(last.lower())
    return {k for k in out if len(k) >= 3}


_FAMILY = set()


def build_keyword_index():
    """Catalogue names + aliases + family names, lowercased."""
    types = db.select("ac_aircraft_types", {"select": "type_id,name,designation,aliases"})
    keywords = set()
    for t in types:
        vals = [t.get("name"), t.get("designation")] + list(t.get("aliases") or [])
        for value in vals:
            if value and len(value) >= 3:
                keywords.add(value.lower())
        _FAMILY.update(family_keywords(vals))
    return keywords


_RX_CACHE = {}


def _family_rx(fam):
    """Whole-word match of family names, plural and possessive allowed."""
    if fam not in _RX_CACHE:
        alt = "|".join(sorted((re.escape(k) for k in fam), key=len, reverse=True))
        _RX_CACHE[fam] = re.compile(r"(?<![a-z0-9\-])(?:" + alt +
                                    r")(?:s|es|'s|’s)?(?![a-z0-9\-])")
    return _RX_CACHE[fam]


def is_relevant(title, summary, type_keywords, family=None):
    text = " ".join([title or "", summary or ""]).lower()
    if any(kw in text for kw in type_keywords):
        return True
    fam = _FAMILY if family is None else family
    if fam and _family_rx(frozenset(fam)).search(text):
        return True
    return any(kw in text for kw in GENERIC_KEYWORDS)


# HF-01: air-domain news outside the fleet scope (operations, air policing,
# air defence, C-UAS, air-launched weapons, basing). Tagged
# potentially_relevant: stored, NOT processed, no model call.
AIR_DOMAIN_KEYWORDS = [
    "air defence", "air defense", "air-defence", "air-defense", "drone",
    "uav", "unmanned aerial", "counter-drone", "c-uas", "shahed", "geran",
    "missile", "interceptor", "patriot", "iris-t", "nasams", "s-300", "s-400",
    "airspace", "air base", "airbase", "airfield", "scrambled", "scramble",
    "intercept", "air policing", "qra", "radar", "air strike", "airstrike",
    "glide bomb", "cruise missile", "ballistic missile", "sortie",
    "air force", "airlift", "air traffic",
]

STATUS_PREFILTER_OUT = "prefilter_out"
STATUS_POTENTIALLY_RELEVANT = "potentially_relevant"


def air_domain(title, summary):
    text = "{} {}".format(title or "", summary or "").lower()
    return any(k in text for k in AIR_DOMAIN_KEYWORDS)


def classify_row(row, title, summary, english, type_keywords):
    """HF-01: decide the stored status. Returns the row (mutated).
    raw -> will be processed; prefilter_out / potentially_relevant -> stored
    only. Non-English sources are never prefiltered (the Haiku gate decides
    there, unchanged)."""
    if not english or is_relevant(title, summary, type_keywords):
        return row
    if air_domain(title, summary):
        row["status"] = STATUS_POTENTIALLY_RELEVANT
        row["failure_reason"] = ("prefilter: air-domain, outside the current "
                                 "fleet scope (stored, not processed)")
    else:
        row["status"] = STATUS_PREFILTER_OUT
        row["failure_reason"] = ("prefilter: no fleet or air-domain keyword "
                                 "(stored, not processed)")
    return row


def article_row(entry, source):
    # type: (Any, Dict[str, Any]) -> Dict[str, Any]
    url = entry.get("link") or ""
    publish_date = None
    if getattr(entry, "published_parsed", None):
        publish_date = time.strftime("%Y-%m-%d", entry.published_parsed)
    raw_summary = (entry.get("summary") or entry.get("description") or "").strip()
    if "<" in raw_summary:
        raw_summary = re.sub(r"<[^>]+>", " ", raw_summary)
        raw_summary = re.sub(r"\s+", " ", raw_summary).strip()
    return {
        "article_id": "rss-" + sha16(url),
        "source_id": source["source_id"],
        "title": (entry.get("title") or "").strip()[:500],
        "url": url,
        "publish_date": publish_date,
        "collected_date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "short_summary": raw_summary[:SUMMARY_MAX_CHARS] or None,
        "dedupe_hash": sha16(url),
        "status": "raw",
    }


def fetch_feed(url):
    """A feed letoltese sajat idokorlattal. HTTP-hiba eseten a kovetkezo
    User-Agenttel probalja ujra; halozati / idotullepesi hibat nem ismetel.
    Hiba eseten kivetelt dob (a hivo forrasonkent kezeli)."""
    last = None
    for ua in FETCH_UAS:
        req = urllib.request.Request(url, headers={
            "User-Agent": ua,
            "Accept": "application/rss+xml, application/atom+xml, "
                      "application/xml;q=0.9, text/xml;q=0.9, */*;q=0.5"})
        try:
            with urllib.request.urlopen(req, timeout=FETCH_TIMEOUT_S) as r:  # noqa: S310
                body = r.read(5_000_000)
            break
        except urllib.error.HTTPError as e:
            last = e
            if e.code in (401, 403, 406, 429):
                continue          # masik ugynokkel meg egy esely
            raise
    else:
        raise last
    feed = feedparser.parse(body)
    if not feed.entries and (getattr(feed, "bozo", False)
                             or not getattr(feed, "version", "")):
        raise ValueError("not a valid RSS/Atom feed (0 entries)")
    return feed


def apply_feed_url_fixes():
    """config/source_expansion.json -> feed_url_fixes: a meglevo forrasok
    javitott feed-URL-je. Idempotens: csak ott ir, ahol az URL elter; nem
    vesz fel, nem kapcsol ki, nem torol semmit. Igy a javitas a szokasos
    napi futassal eletbe lep, kezi lepes nelkul."""
    try:
        fixes = json.loads(CFG_EXPANSION.read_text(encoding="utf-8")).get(
            "feed_url_fixes") or []
    except Exception as e:  # noqa: BLE001
        print("  [warn] feed_url_fixes unreadable: {}".format(e))
        return 0
    if not fixes:
        return 0
    current = {s["source_id"]: s for s in db.select(
        "ac_sources", {"select": "source_id,rss_url"})}
    n = 0
    for f in fixes:
        cur = current.get(f["source_id"])
        if cur is None or cur.get("rss_url") == f["rss_url"]:
            continue
        try:
            db.update("ac_sources", {"source_id": "eq." + f["source_id"]},
                      {"rss_url": f["rss_url"]})
            print("  [FIX] {} feed URL -> {}".format(f["source_id"], f["rss_url"]))
            n += 1
        except Exception as e:  # noqa: BLE001
            print("  [warn] feed URL fix failed for {}: {}".format(
                f["source_id"], str(e)[:120]))
    return n


_P1 = {"loaded": False, "rx": None, "ids": set()}


def store_only_air(source_id):
    """P1.3: general news feeds (100+ items a day) store only items with an air
    topic; the rest is counted. Specialist and ministry feeds store everything."""
    if not _P1["loaded"]:
        _P1["loaded"] = True
        try:
            cfg = json.loads((CFG_EXPANSION.parent / "source_expansion_p1.json").read_text(encoding="utf-8"))
            _P1["rx"] = re.compile(cfg["store_only_air_rx"], re.I)
            _P1["ids"] = {s["source_id"] for s in cfg["sources"] if s.get("_store_only_air")}
        except Exception as e:  # noqa: BLE001
            print("  [warn] source_expansion_p1.json unreadable ({}): everything is stored".format(str(e)[:80]))
    return _P1["rx"] if source_id in _P1["ids"] else None


def page_entries(source):
    """A source whose rss_url starts with "page:" is a news page without feed."""
    out = []
    for e in page_reader.read(source["rss_url"][5:]):
        row = article_row({"link": e["link"], "title": e["title"], "summary": ""}, source)
        row["publish_date"] = e["published"]
        out.append((e["title"], "", row))
    return out


def collect_source(source, type_keywords):
    """Egy forras teljes feldolgozasa. Visszaad: (tarolt sorok, ebbol
    feldolgozasra NEM kerulo, statusz-dict). Kivetelt NEM dob tovabb."""
    st = {"ok": False, "entries": 0, "submitted": 0, "to_process": 0,
          "stored_only": 0}
    try:
        is_page = str(source["rss_url"]).startswith("page:")
        if is_page:
            items = page_entries(source)
        else:
            feed = fetch_feed(source["rss_url"])
            items = [(e.get("title") or "", e.get("summary") or e.get("description") or "", article_row(e, source))
                     for e in feed.entries if e.get("link")]
        st["entries"] = len(items) if is_page else len(feed.entries)
        only = store_only_air(source["source_id"])
        if only:
            kept = [x for x in items if only.search("{} {}".format(x[0], x[1]))]
            st["not_air_not_stored"] = len(items) - len(kept)
            items = kept
        rows, skipped = [], 0
        # Nem angol nyelvu (pl. szerb MoD, cirill) forrasnal az angol
        # kulcsszo-szuro mindent kidobna: ott a tobbnyelvu olcso
        # Haiku-kapu dont (config/source_policy.json -> haiku_gate).
        # Az eredeti nyelvu cim valtozatlanul kerul tarolasra.
        english = (source.get("language") or "en").lower().startswith("en")
        for title, summary, row in items[:MAX_PER_FEED]:
            row = classify_row(row, title, summary, english, type_keywords)
            if row["status"] != "raw":
                skipped += 1
            rows.append(row)
        if rows:
            db.insert_ignore_duplicates("ac_articles", rows, "article_id")
        st.update(ok=True, submitted=len(rows), to_process=len(rows) - skipped,
                  stored_only=skipped)
        return len(rows), skipped, st
    except Exception as e:  # noqa: BLE001
        st["error"] = "{}: {}".format(type(e).__name__, str(e)[:160])
        return 0, 0, st


def main():
    run = db.start_run("ac_collect_rss")
    try:
        type_keywords = build_keyword_index()
        apply_feed_url_fixes()
        sources = db.select("ac_sources", {
            "select": "source_id,source_name,rss_url,language",
            "rss_url": "not.is.null", "enabled": "eq.true"})
        print("RSS sources: {}".format(len(sources)))

        # total = rows that go on to processing (raw) — the same meaning
        # items_processed always had; stored = every row written (HF-01).
        total, skipped, stored, per_source = 0, 0, 0, {}
        for source in sources:
            n, sk, st = collect_source(source, type_keywords)
            total += n - sk
            skipped += sk
            stored += n
            per_source[source["source_id"]] = st
            if not st["ok"]:
                print("  [FAIL] {} — {} (skipped; the other sources continue)"
                      .format(source["source_name"], st["error"]))
            elif n - sk:
                print("  [OK] {} — {} stored, {} to process".format(
                    source["source_name"], n, n - sk))
            else:
                print("  [--] {} — {} stored, nothing to process ({} entries)"
                      .format(source["source_name"], n, st["entries"]))
            time.sleep(POLITENESS_DELAY_S)

        failed = sorted(k for k, v in per_source.items() if not v["ok"])
        print("Done. Stored: {} · to process: {} · stored only, not processed: {} "
              "· sources ok {} / failed {}{}".format(
                  stored, total, skipped, len(sources) - len(failed),
                                    len(failed),
                                    " ({})".format(", ".join(failed))
                                    if failed else ""))
        # HF-01: skipped_irrelevant keeps its name for dashboard continuity
        # but these entries are now STORED (stored_not_processed).
        details = {"sources_checked": len(sources), "skipped_irrelevant": skipped,
                   "stored_not_processed": skipped, "stored_total": stored,
                   "collector_rule": "HF-01",
                   "sources_failed": failed, "sources": per_source}
        if sources and len(failed) == len(sources):
            # Ha EGYETLEN forras sem mukodott, az rendszerhiba (halozat,
            # konfiguracio) — ezt hibakent jelezzuk.
            db.finish_run(run, "error", items_processed=0,
                          error_message="all {} sources failed".format(
                              len(sources)), details=details)
            raise SystemExit("All sources failed — see the log above.")
        db.finish_run(run, "success", items_processed=total, details=details)
    except SystemExit:
        raise
    except Exception as e:  # noqa: BLE001
        db.finish_run(run, "error", error_message=str(e))
        raise


if __name__ == "__main__":
    main()
