"""Small pieces of our High Court loader, given as they are.

- COLS and insert_value: the exact columns our loader writes, and how a value is written.
- case_title and the party helpers: our title format, "Babu And 3 Ors. vs State Of U.P. on 6 March, 2024".
- drop_page_stamps and OFFICE_TAIL: the High Court versions of our stamp and end-of-document cleanup.

Python 3.11, standard library only.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Optional

# --------------------------------------------------------------------------- #
# The loader's columns. Only these reach the database; anything else in a row
# (such as _meta) is for checking.
# --------------------------------------------------------------------------- #
COLS = ("url", "h2_1", "h2_2", "doc_citations", "doc_author", "doc_bench", "pre_tag", "p_tag", "date",
        "court_name", "source_database", "original_id")


def insert_value(row: dict, col: str):
    """The value written for `col`. original_id is an integer column: anything else is written as empty.
    The database cannot hold NUL characters in text (some PDFs carry them), so they are removed."""
    v = row.get(col)
    if col == "original_id" and not (isinstance(v, int) or (isinstance(v, str) and v.isdigit())):
        return None
    if isinstance(v, str) and "\x00" in v:
        return v.replace("\x00", "")
    return v


# --------------------------------------------------------------------------- #
# Text
# --------------------------------------------------------------------------- #
MONTHS = ("January February March April May June July August September October "
          "November December").split()

_SPACES = re.compile(r"[ \t\u00a0\u200b]+")
_BLANKS = re.compile(r"\n\s*\n+")


def clean_text(raw: str) -> str:
    """PDF text with runs of spaces collapsed and blank lines squeezed; line breaks are kept."""
    t = (raw or "").replace("\r", "\n").replace("\x00", "")
    t = "\n".join(_SPACES.sub(" ", line).strip() for line in t.split("\n"))
    return _BLANKS.sub("\n", t).strip()


def flat(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


# --------------------------------------------------------------------------- #
# Parties and titles
# --------------------------------------------------------------------------- #
_KEEP_UPPER = re.compile(r"^(?:[A-Z]\.){1,4}[A-Z]?\.?,?$|^M/S\.?$|^(?:II|III|IV|VI|VII|VIII|IX|XI|XII)\b\.?,?$|^\(?[A-Z]{1,3}\d+\)?$"
                         r"|^\([A-Z]{2,5}\)[,.]?$")      # "(CBI)", "(UP)"


def _cap(word: str) -> str:
    """'BABU' -> 'Babu'; '(MAURYA)' -> '(Maurya)': the first letter, after any bracket or quote."""
    m = re.match(r"^([^A-Za-z]*)(.*)$", word, re.S)
    lead, rest = m.group(1), m.group(2)
    return lead + rest[:1].upper() + rest[1:].lower()


def tidy_party(name: Optional[str]) -> str:
    """'BABU AND 3 ORS.' -> 'Babu And 3 Ors.'; 'STATE OF U.P.' -> 'State Of U.P.'.
    Mixed-case names are left as written; initials and M/S stay upper case."""
    s = flat(name).strip(" ,;:-")
    if not s:
        return ""
    letters = [c for c in s if c.isalpha()]
    if letters and sum(c.isupper() for c in letters) / len(letters) < 0.7:
        return s
    out = []
    for w in s.split(" "):
        if _KEEP_UPPER.match(w):
            out.append(w)
        else:
            out.append("-".join(_cap(p) for p in w.split("-")))
    return " ".join(out)


_ACRONYMS = frozenset("""HDFC ICICI LIC SBI IDBI UOI MCD DDA NDMC CBI DTC MTNL BSNL ONGC NTPC MSEB MSRTC CIDCO MHADA
MIDC ESIC HUF NCT GNCTD BMC MCGM PMC TMC UCO IDFC IFCI NHAI RBI SEBI NIA DRT CST GST TDS LRS LR LTD PVT""".split())


def _squash(x: str) -> str:
    return re.sub(r"[^a-z0-9]", "", x.lower())


def clean_party(name: Optional[str]) -> str:
    """A party name without listing artefacts: lone dots ("SHAIKH ."), a stray "Vs" at either end, a doubled
    name ("X Vs X"), a repeated or trailing "And", short "Ac+" style tags."""
    s = flat(name)
    s = re.sub(r"\s+[A-Za-z]{1,3}\+(?=\s|$)", "", s)
    s = re.sub(r"^(?:Vs\.?|V/s\.?)\s+|\s+(?:Vs\.?|V/s\.?)$", "", s, flags=re.I)
    parts = re.split(r"\s+(?:Vs\.?|V/s\.?|Versus)\s+", s, flags=re.I)
    if len(parts) == 2 and _squash(parts[0]) == _squash(parts[1]):
        s = parts[0]
    s = re.sub(r"\s+\.(?=\s|,|$)", "", s)
    s = re.sub(r"\b(And|&)(?:\s+\1\b)+", r"\1", s, flags=re.I)
    s = re.sub(r"\s+(?:And|&)\s*$", "", s, flags=re.I)
    return s.strip(" ,;:-")


def tidy_title_party(name: Optional[str]) -> str:
    """tidy_party on the cleaned name, plus initials glued to a name split off ('K.n.krishnamurthy' ->
    'K.N. Krishnamurthy', 'Dr.narayan' -> 'Dr. Narayan'), an all-lower-case name capitalised, and well-known
    acronyms kept upper case ('Hdfc' -> 'HDFC')."""
    raw = clean_party(name)
    if raw and raw == raw.lower():
        raw = raw.upper()
    s = tidy_party(raw)
    s = re.sub(r"\b(Dr|Mr|Mrs|Ms|Smt|Shri|Sau|Kum)\.([A-Za-z])", lambda m: m.group(1) + ". " + m.group(2).upper(), s)
    s = re.sub(r"\b((?:[A-Za-z]\.){1,4})([A-Za-z][a-z]+)", lambda m: m.group(1).upper() + " " + m.group(2).capitalize(), s)
    s = re.sub(r"(?<=[A-Za-z][.,])([a-z])", lambda m: m.group(1).upper(), s)      # "Pvt.ltd", "Raut,bicholim"
    return re.sub(r"\b[A-Za-z]{2,5}\b", lambda m: m.group(0).upper() if m.group(0).upper() in _ACRONYMS
                  and m.group(0).upper() not in ("LTD", "PVT", "LR", "LRS") else m.group(0), s)


def case_title(petitioner: str, respondent: str, d: date) -> str:
    """'<petitioner> vs <respondent> on <D Month, YYYY>'; one side alone when the other is missing."""
    p, r = tidy_title_party(petitioner), tidy_title_party(respondent)
    p, r = (x if len(re.sub(r"[^A-Za-z]", "", x)) >= 2 else "" for x in (p, r))    # "." is not a party
    name = f"{p} vs {r}" if p and r else (p or r)
    return f"{name} on {d.day} {MONTHS[d.month - 1]}, {d.year}" if name else ""


# --------------------------------------------------------------------------- #
# High Court stamps and office tails. Tuned to High Court PDFs; tribunal PDFs carry their own.
# --------------------------------------------------------------------------- #

# Office copy-to lists and certified-copy lines after the judgment. Cut only in the last 40% of the text,
# and only at a real end of document: a "TRUE COPY" line can sit on a cover sheet BEFORE the judgment.
OFFICE_TAIL = re.compile(
    r"\bOne\s+CC\s+to\b|\bTwo\s+CD\s+Cop|(?-i:\bHIGH\s*COU\s*R\.?\s*T\s*DA\s*[TI]ED\b)"
    r"|/{1,2}\s*TRUE\s*COPY\s*/{1,2}|(?-i:\bSECTION\s+OFFICER\b)"
    r"|(?:^|\n)[ \t]*(?:\d+[ \t]*[.)][ \t]*)?The[ \t]+Section[ \t]+Officer\b[ \t]*(?:[,(]|\n|$)", re.I)

# E-signature stamps printed on EVERY page: removed wherever they are, never cut at
# (cutting at them once cut judgments short at a page near the end).
_PAGE_STAMPS = [
    re.compile(r"(?:^[^\n]{1,40}\n)?^\s*\d{4}\.\d{2}\.\d{2}\s+\d{1,2}:\d{2}(?::\d{2})?[^\n]*\n\s*I\s+attest\s+to\s+the\s+"
               r"accuracy\s+and\s*(?:\n\s*)?(?:integrity|authenticity)\s+of\s+this\s*(?:\n\s*)?(?:order\s*/\s*judgment|document|"
               r"order|judgment)\.?(?:\s*\n\s*(?:HIGH\s+COURT\s+)?CHANDIGARH)?", re.I | re.M),
    re.compile(r"I\s+attest\s+to\s+the\s+accuracy\s+and\s*(?:\n\s*)?(?:integrity|authenticity)\s+of\s+this\s*(?:\n\s*)?"
               r"(?:order\s*/\s*judgment|document|order|judgment)\.?", re.I),
    re.compile(r"Digitally\s+signed\s+by\b(?:[^\n]*\n){0,4}?[^\n]*?(?:Location\s*:\s*High\s*(?:\n\s*)?Court\s+of\s*(?:\n\s*)?"
               r"[A-Za-z ]{3,30}|Date\s*:\s*\d{4}\.\d{2}\.\d{2}[^\n]*)", re.I),
    re.compile(r"Digitally\s+signed\s+by\b[^\n]{0,80}", re.I),
    re.compile(r"Signature\s+Not\s+Verified\s*(?:\n\s*Signed\s+by\s*:[^\n]*)?(?:\n\s*Signing\s+time\s*:[^\n]*)?", re.I),
]


def drop_page_stamps(t: str) -> str:
    for rx in _PAGE_STAMPS:
        t = rx.sub(" ", t)
    return t


def cut_office_tail(t: str) -> str:
    """The text without an office tail found in its last 40%."""
    m = OFFICE_TAIL.search(t, int(len(t) * 0.6))
    return t[:m.start()] if m else t


if __name__ == "__main__":
    print(case_title("BABU AND 3 ORS.", "STATE OF U.P.", date(2024, 3, 6)))
