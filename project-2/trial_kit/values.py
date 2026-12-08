"""Find dates and amounts in text, in the common Indian spellings (used to check a fact's value against its quote)."""
from __future__ import annotations

import re
from typing import Set

from .text import flat

_MON = {m: i + 1 for i, m in enumerate("january february march april may june july august september october november "
                                       "december".split())}
_MON.update({m[:3]: v for m, v in list(_MON.items())}); _MON["sept"] = 9
_D1 = re.compile(r"(?<!\d)(\d{1,2})\s*[./-]\s*(\d{1,2})\s*[./-]\s*((?:19|20)\d{2}|\d{2})(?!\d)")
_D2 = re.compile(r"(?<!\d)(\d{1,2})(?:st|nd|rd|th)?\s*(?:day\s+of\s+)?([a-z]{3,9})[,.]?\s*((?:19|20)\d{2})(?!\d)")
_D3 = re.compile(r"\b([a-z]{3,9})\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s*((?:19|20)\d{2})(?!\d)")
_D4 = re.compile(r"(?<!\d)((?:19|20)\d{2})-(\d{2})-(\d{2})(?!\d)")
_AMT = re.compile(r"(?:rs\.?|inr|₹|रु\.?|रुपये)\s*/?-?\s*(\d[\d,]*(?:\.\d+)?)\s*(lakhs?|lacs?|crores?|cr\.?)?"
                  r"|(\d[\d,]*(?:\.\d+)?)\s*(lakhs?|lacs?|crores?)", re.I)
_NUM = re.compile(r"(?<![\d.])(\d{1,3}(?:,\d{2})*,\d{3}|\d{4,})(?:\.\d+)?(?![\d])")


def dates(text: str) -> Set[str]:
    t, out = flat(text), set()
    for d, m, y in _D1.findall(t):
        y = int(y) if len(y) == 4 else (2000 + int(y) if int(y) < 50 else 1900 + int(y))
        for dd, mm in ((int(d), int(m)), (int(m), int(d))):        # either order: the quote may be month-first
            if 1 <= dd <= 31 and 1 <= mm <= 12:
                out.add(f"{y:04d}-{mm:02d}-{dd:02d}")
    for d, mn, y in _D2.findall(t):
        if _MON.get(mn) and 1 <= int(d) <= 31:
            out.add(f"{int(y):04d}-{_MON[mn]:02d}-{int(d):02d}")
    for mn, d, y in _D3.findall(t):
        if _MON.get(mn) and 1 <= int(d) <= 31:
            out.add(f"{int(y):04d}-{_MON[mn]:02d}-{int(d):02d}")
    for y, m, d in _D4.findall(t):
        out.add(f"{y}-{m}-{d}")
    return out


def amounts(text: str) -> Set[int]:
    t, out = flat(text), set()
    for a, unit, b, unit2 in _AMT.findall(t):
        n, u = (a, unit) if a else (b, unit2)
        try:
            v = float(n.replace(",", ""))
        except ValueError:
            continue
        u = (u or "").lower()
        if u.startswith(("lakh", "lac")):
            v *= 1e5
        elif u.startswith(("crore", "cr")):
            v *= 1e7
        out.add(int(round(v)))
    for n in _NUM.findall(t):
        out.add(int(n.replace(",", "")))
    return out
