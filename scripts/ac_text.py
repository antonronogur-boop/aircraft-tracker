# -*- coding: utf-8 -*-
"""One sentence splitter for every product.

A full stop does not end a sentence after an abbreviation: "on Dec. 23",
"Gen. Brown", "(e.g. AARGM-ER)". Cutting there produced "...clearance (e.g."
and "...central Finland on Dec." in the W53 brief."""
import re

_MONTH = r"(?:Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept?|Oct|Nov|Dec)"
_NEVER_ENDS = re.compile(
    r"(?:\bU\.S|\bU\.K|\be\.g|\bi\.e|\bcf|\bvs|\bapprox|\bca|\b(?:Gen|Lt|Col|Maj|Capt|Cpt|Sgt|Adm|Brig|Cmdr|Dr|Mr|Mrs|Ms|Prof|St|Sen|Rep|Gov))\.$")
_ENDS_NOT_BEFORE_DIGIT = re.compile(r"\b(?:" + _MONTH + r"|No|Nos|Art|Fig|pp?)\.$")
_BOUNDARY = re.compile(r"(?<=[.!?])\s+")


def split(text, capital=False):
    """Whole sentences. capital=True: a boundary also needs a capital letter,
    a digit or an opening quote / bracket after it."""
    t = str(text or "").strip()
    out, start = [], 0
    for m in _BOUNDARY.finditer(t):
        before, after = t[start:m.start()], t[m.end():m.end() + 1]
        if _NEVER_ENDS.search(before) or (after.isdigit() and _ENDS_NOT_BEFORE_DIGIT.search(before)):
            continue
        # an open bracket is never a place to cut
        if before.count("(") > before.count(")") and ")" in t[m.end():]:
            continue
        if capital and not (after.isupper() or after.isdigit() or after in "\"'(“‘"):
            continue
        out.append(before.strip())
        start = m.end()
    out.append(t[start:].strip())
    return [s for s in out if s]
