# -*- coding: utf-8 -*-
"""P1.3 — official news pages without a feed, read as if they had one.

One public page per source and run, with the collector's honest user agent. A
site that refuses is recorded as failed and left alone. Only links that look
like articles of the same site are taken: a menu, an empty page or a removed
section yields nothing, and nothing is an ERROR here, never a success (AT-25)."""
import re
import urllib.request
from html import unescape
from urllib.parse import urljoin, urlparse

UA = "AircraftTracker/1.0 (+public news page reader; read-only)"
MIN_TITLE = 28
_SKIP = re.compile(r"(#|javascript:|mailto:|tel:|/(login|search|contact|kontakt|sitemap|privacy|cookie|impressum|terms)\b|"
                   r"\.(jpe?g|png|gif|svg|zip|mp4)(\?|$))", re.I)
_DATE = [(re.compile(r"\b(20\d\d)[-./](\d{1,2})[-./](\d{1,2})\b"), (1, 2, 3)), (re.compile(r"\b(\d{1,2})[-./]\s?(\d{1,2})[-./]\s?(20\d\d)\b"), (3, 2, 1))]


def fetch(url, timeout=25):
    import ssl
    try:
        import certifi
        ctx = ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        ctx = ssl.create_default_context()
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html"})
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:  # noqa: S310
        raw = r.read(3_000_000)
        m = re.search(r"charset=([\w-]+)", r.headers.get("Content-Type", "")) or re.search(rb"<meta[^>]+charset=[\"']?([\w-]+)", raw[:4000], re.I)
        enc = m.group(1) if m else "utf-8"
        enc = enc.decode("ascii", "ignore") if isinstance(enc, bytes) else enc
        try:
            return r.geturl(), raw.decode(enc, errors="replace")
        except LookupError:
            return r.geturl(), raw.decode("utf-8", errors="replace")


def _date_near(text):
    for rx, (y, m, d) in _DATE:
        x = rx.search(text)
        if x and 1 <= int(x.group(m)) <= 12 and 1 <= int(x.group(d)) <= 31:
            return "{:04d}-{:02d}-{:02d}".format(int(x.group(y)), int(x.group(m)), int(x.group(d)))
    return None


def entries(html, base, limit=30):
    """[{"title", "link", "published"}] — article links of one listing page."""
    html = re.sub(r"(?is)<(script|style|nav|header|footer|noscript)\b[^>]*>.*?</\1>", " ", html)
    root = urlparse(base)
    out, seen = [], set()
    for m in re.finditer(r"(?is)<a\b([^>]*)>(.*?)</a>", html):
        h = re.search(r"href\s*=\s*[\"']([^\"']+)", m.group(1), re.I)
        if not h:
            continue
        link = urljoin(base, unescape(h.group(1)).strip()).split("#")[0]
        u = urlparse(link)
        if u.scheme not in ("http", "https") or u.netloc != root.netloc or _SKIP.search(link) or link.rstrip("/") == base.rstrip("/"):
            continue
        title = re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", m.group(2)))).strip()
        t2 = re.search(r"title\s*=\s*[\"']([^\"']{%d,})" % MIN_TITLE, m.group(1), re.I)
        if len(title) < MIN_TITLE and t2:
            title = unescape(t2.group(1)).strip()
        # an article has a longer path (or an id) than the section it is listed in
        if len(title) < MIN_TITLE or len(title.split()) < 4 or link in seen:
            continue
        if len(u.path.strip("/")) <= len(root.path.strip("/")) and not u.query:
            continue
        seen.add(link)
        around = re.sub(r"<[^>]+>", " ", html[max(0, m.start() - 250):m.end() + 250])
        out.append({"title": title[:500], "link": link, "published": _date_near(around)})
        if len(out) >= limit:
            break
    return out


def read(url):
    final, html = fetch(url)
    rows = entries(html, final)
    if len(rows) < 3:
        raise ValueError("news page without article links ({} found, {} bytes)".format(len(rows), len(html)))
    return rows
