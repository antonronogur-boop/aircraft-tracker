# -*- coding: utf-8 -*-
r"""P1.3 — which official and trade sources have a working public feed?

READ-ONLY for everyone: opens public pages once, politely, with an honest
user agent. No database, no key, no login; a site that refuses is recorded
as refused, never worked around.

  python _update_bundles\SRC\source_probe.py     (about 10-15 minutes)

For each candidate: the site is opened, feeds it announces are collected
(plus a few usual addresses), and every feed is measured: entries, newest
entry, time covered, share with an air topic, usable summaries.
"""
import json
import re
import ssl
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin, urlparse

HERE = Path(__file__).resolve().parent
UA = "AircraftTracker/1.0 (+RSS source check; read-only)"
USUAL = ("rss", "rss.xml", "feed/", "en/rss", "en/feed/", "news/rss", "atom.xml")
# air topic in the languages of the list; stems, matched case-insensitively
AIR = re.compile(
    r"air ?force|aircraft|fighter|helicopt|drone|uav|air defen[cs]e|missile|squadron|f-16|f-35|gripen|rafale|eurofighter|typhoon|"
    r"luftwaffe|luftstreit|flugzeug|hubschrauber|drohn|kampfjet|flugabwehr|"
    r"arm[ée]e de l.air|avion|h[ée]licopt|chasseur|aeronautic|aere[ao]|elicotter|velivol|velivoli|caccia|"
    r"ej[ée]rcito del aire|aeron|caza|for[çc]a a[ée]rea|helic[óo]ptero|"
    r"lotnic|my[śs]liw|[śs]mig[łl]ow|samolot|bezza[łl]og|dron|"
    r"letectv|let[ie]ck|vrtuln|st[íi]hac|lietad|vrt[ug][uľl]n[íi]|zrakoplov|helikopter|vazduhoplov|borben|letal|"
    r"flyvev|kampfly|flyvapn|stridsflyg|ilmavoim|h[äa]vitt|kopteri|[õo]huv|gaisa sp|oro paj|"
    r"l[ée]gier|vad[áa]szg|rep[üu]l[őo]|avia[țt]i|aeronav|"
    r"повітрян|авіац|безпілот|дрон|шахед|ппо|ракет|вертол|літак|авиац|воздушн|самол|вертолет|изтребит|въздушн|авиаци|хеликоптер|"
    r"hava kuvvet|u[çc]ak|sava[şs] u[çc]a|[iİ]ha|αεροπορ|μαχητικ|ελικοπτ|drejt[ëe]s|ajrore", re.I)


try:                            # Windows Python often lacks intermediate roots
    import certifi
    CTX = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    CTX = ssl.create_default_context()


def get(url, limit=3_000_000):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/rss+xml, application/atom+xml, text/html;q=0.8, */*;q=0.5"})
    with urllib.request.urlopen(req, timeout=20, context=CTX) as r:  # noqa: S310
        return r.geturl(), r.headers.get("Content-Type", ""), r.read(limit)


def discover(site):
    final, _ct, body = get(site)
    html = body.decode("utf-8", errors="replace")
    out = []
    for tag in re.findall(r"<link\b[^>]*>", html, re.I):
        if re.search(r"application/(rss|atom)\+xml", tag, re.I):
            m = re.search(r"href\s*=\s*[\"']([^\"']+)", tag, re.I)
            if m:
                out.append(urljoin(final, m.group(1).replace("&amp;", "&")))
    for m in re.finditer(r"href\s*=\s*[\"']([^\"']*(?:rss|\.atom|/feed)[^\"']*)[\"']", html, re.I):
        u = urljoin(final, m.group(1).replace("&amp;", "&"))
        if urlparse(u).scheme in ("http", "https") and not re.search(r"\.(css|js|png|svg)(\?|$)", u):
            out.append(u)
    seen, keep = set(), []
    for u in out:
        if u not in seen and "comments/feed" not in u:
            seen.add(u)
            keep.append(u)
    return final, len(html), keep[:12]


def measure(url):
    import feedparser
    _f, ct, body = get(url)
    d = feedparser.parse(body)
    if not d.entries:
        return {"feed": url, "ok": False, "why": "no entries ({})".format(ct.split(";")[0])}
    days = sorted(time.mktime(p) for e in d.entries for p in [e.get("published_parsed") or e.get("updated_parsed")] if p)
    texts = [re.sub(r"<[^>]+>", " ", (e.get("title") or "") + " " + (e.get("summary") or "")) for e in d.entries]
    summ = [len(re.sub(r"<[^>]+>", " ", e.get("summary") or "").strip()) for e in d.entries]
    return {"feed": url, "ok": True, "title": (d.feed.get("title") or "")[:100], "language": d.feed.get("language"),
            "entries": len(d.entries),
            "newest_age_days": round((time.time() - days[-1]) / 86400, 1) if days else None,
            "span_hours": round((days[-1] - days[0]) / 3600) if len(days) > 1 else None,
            "air_entries": sum(bool(AIR.search(t)) for t in texts),
            "summary_median": sorted(summ)[len(summ) // 2],
            "links": sum(bool(e.get("link")) for e in d.entries),
            "sample": [(e.get("title") or "")[:140] for e in d.entries[:6]]}


def err(e):
    return "HTTP {}".format(e.code) if isinstance(e, urllib.error.HTTPError) else "{}: {}".format(type(e).__name__, str(e)[:90])


def probe_page(c):
    """An official news page without feed: does the page reader find articles?"""
    sys.path.insert(0, str(HERE.parent))
    import page_reader
    r = dict(c, site_ok=False, results=[])
    try:
        rows = page_reader.read(c["site"])
        r["site_ok"] = True
        dates = sorted(x["published"] for x in rows if x["published"])
        age = (time.time() - time.mktime(time.strptime(dates[-1], "%Y-%m-%d"))) / 86400 if dates else None
        r["results"].append({"feed": "page:" + c["site"], "ok": True, "entries": len(rows), "newest_age_days": round(age, 1) if age else None,
                             "span_hours": None, "air_entries": sum(bool(AIR.search(x["title"])) for x in rows), "summary_median": 0,
                             "dated": len(dates), "sample": [x["title"][:140] for x in rows[:8]], "links_sample": [x["link"] for x in rows[:8]]})
    except Exception as e:  # noqa: BLE001
        r["site_error"] = err(e)
    return r


def probe(c):
    if c.get("page"):
        return probe_page(c)
    r = dict(c, site_ok=False, results=[])
    feeds = list(c["feeds"])
    try:
        final, size, found = discover(c["site"])
        r.update(site_ok=True, final=final, html_bytes=size, announced=found)
        feeds += [u for u in found if u not in feeds]
        root = "{0.scheme}://{0.netloc}/".format(urlparse(final))
    except Exception as e:  # noqa: BLE001
        r["site_error"] = err(e)
        root = "{0.scheme}://{0.netloc}/".format(urlparse(c["site"]))
        if isinstance(e, urllib.error.HTTPError) and e.code in (401, 403, 429) and not feeds:
            return r          # refused: do not knock on other doors
    if not feeds and r["site_ok"]:
        feeds = [root + p for p in USUAL]
    for u in feeds[:14]:
        time.sleep(1.0)
        try:
            r["results"].append(measure(u))
        except Exception as e:  # noqa: BLE001
            r["results"].append({"feed": u, "ok": False, "why": err(e)})
    return r


def best(r):
    ok = [x for x in r["results"] if x["ok"]]
    return max(ok, key=lambda x: (x["newest_age_days"] is not None and x["newest_age_days"] <= 30, x["air_entries"], x["entries"]), default=None)


def main():
    name = sys.argv[1] if len(sys.argv) > 1 else "candidates.json"
    cands = json.load(open(HERE / name, encoding="utf-8"))
    with ThreadPoolExecutor(8) as ex:       # different hosts in parallel, one request at a time per site
        res = []
        for i, r in enumerate(ex.map(probe, cands), 1):
            res.append(r)
            b = best(r)
            print("{:>3}/{} {:<3} {:<5} {:<58} {}".format(i, len(cands), r["country"], r["kind"], r["site"][:58], (
                "FEED {} entries, newest {} d, air {}".format(b["entries"], b["newest_age_days"], b["air_entries"]) if b
                else "no feed" if r["site_ok"] else r.get("site_error"))), flush=True)
    out = HERE / "probe_{}.json".format(datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
    out.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    countries = sorted({r["country"] for r in res} - {"*", "usa"})
    live = {r["country"] for r in res if best(r) and (best(r)["newest_age_days"] or 999) <= 60}
    print("\ncountries with a live feed: {} of {} | without: {}".format(len(live & set(countries)), len(countries), " ".join(c for c in countries if c not in live)))
    print("DONE ->", out)


if __name__ == "__main__":
    sys.exit(main())
