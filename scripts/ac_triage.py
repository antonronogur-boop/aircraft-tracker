# -*- coding: utf-8 -*-
"""P0 (PM review 1, item 4.3) — article triage categories and reasons.

Nothing collected is discarded without a recorded category and reason; only
"irrelevant" is a negative verdict, and it is reached by a model or rule that
had enough content to decide. Pure functions, no I/O.

  status                 meaning
  raw                    waiting for processing
  prefilter_out          stored, not processed: the English collector keyword
                         prefilter found no fleet keyword (was: never stored)
  processed              events extracted
  irrelevant             a decision with enough content: not air-domain
  potentially_relevant   air-domain but outside the current fleet scope
                         (operations, air policing, intercepts, air defence,
                         exercises, basing, sustainment) — kept and searchable
  insufficient_content   the gate saw only a headline / boilerplate summary
                         and said NO — not a negative verdict
  duplicate              repost of an article already stored (same source,
                         same headline after a gallery/video prefix)
  failed                 processing error (reason recorded) — never irrelevant
"""
import re

STATUSES = ("raw", "prefilter_out", "processed", "irrelevant",
            "potentially_relevant", "insufficient_content", "duplicate",
            "failed")

REPOST_PREFIX_RX = re.compile(
    r"^\s*(fotogalerija|galerija|foto|video|photo gallery|gallery|"
    r"fotogaléria|fotogalerie|фото|видео)\s*[:\-–|]\s*", re.I)
BOILERPLATE_RX = re.compile(
    r"(appeared first on|pojavila se prvi puta|first appeared on|"
    r"je objavljen|se objevil|sa prvýkrát objavil)", re.I)


def base_title(title):
    """Headline without a repost prefix, normalised for comparison."""
    t = REPOST_PREFIX_RX.sub("", title or "")
    return re.sub(r"\s+", " ", t).strip().lower()


def is_repost(title):
    return bool(REPOST_PREFIX_RX.match(title or ""))


def summary_insufficient(title, summary):
    """True when the summary adds nothing a reader could decide on: empty,
    boilerplate ("… first appeared on …"), or only the headline again."""
    s = re.sub(r"\s+", " ", (summary or "")).strip()
    if not s or BOILERPLATE_RX.search(s):
        return True
    t = re.sub(r"\s+", " ", (title or "")).strip().lower()
    rest = s.lower().replace(t, "").strip(" .:-–")
    return len(rest) < 60


def gate_verdict(raw_answer):
    """'YES' / 'AIR' / 'NO' / None (undecided -> passes, as before)."""
    a = (raw_answer or "").strip().upper()
    for v in ("YES", "AIR", "NO"):
        if a.startswith(v):
            return v
    return None


def after_gate(verdict, insufficient):
    """(status, reason) when the gate stops an article, else None (go on)."""
    if verdict == "AIR":
        return ("potentially_relevant",
                "gate: air-domain, outside the current fleet scope")
    if verdict == "NO":
        if insufficient:
            return ("insufficient_content",
                    "gate: NO on headline only (summary empty or boilerplate)")
        return ("irrelevant", "gate: NO (headline + summary)")
    return None


_NAV_RX = re.compile(r"(cookie|skip to (main )?content|menu|search|"
                     r"preskoči|kolačić|vyhľadávanie|hlavné menu)", re.I)


def article_opening(body, title):
    """The text of a fetched page from the headline on (navigation and
    cookie banners before it dropped). Falls back to the page text."""
    b = re.sub(r"\s+", " ", body or "").strip()
    t = re.sub(r"\s+", " ", title or "").strip()
    if t:
        i = b.lower().find(t.lower()[:60])
        if i >= 0:
            rest = b[i + len(t):].strip(" .:-–|")
            if len(rest) >= 120:
                return rest
    return b

