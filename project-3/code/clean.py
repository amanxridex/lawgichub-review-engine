"""Text cleanup, header/footer removal, and canonical text hashing for tribunal orders."""

from __future__ import annotations

import hashlib
import os
import re
import sys
from typing import Tuple

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
_P3_DIR = os.path.dirname(_THIS_DIR)
if _P3_DIR not in sys.path:
    sys.path.insert(0, _P3_DIR)

import helpers  # noqa: E402

# Browser-print stamps commonly embedded in legacy TDSAT PDFs
_RE_FILE_URI = re.compile(r"^\s*file:///[^\s]+\s*$", re.I | re.M)
_RE_PRINT_DATE_TOP = re.compile(r"^\s*6/7/2018\s*$", re.M)
_RE_FRACTION_PAGE = re.compile(r"^\s*\d{1,3}/\d{1,3}\s*$", re.M)
_RE_PAGE_OF = re.compile(
    r"^\s*(?:Page\s*\d*\s*(?:of|\|)\s*\d*|Page\s+\d+\s*$|\d+\s*\|\s*P\s*a\s*g\s*e)\s*$",
    re.I | re.M,
)
_RE_BROKEN_PAGE_OF = re.compile(r"(?:^|\n)\s*Page\s+of\s*\n\s*\d+\s*\n\s*\d+\s*(?=\n|$)", re.I)

# Scanner & OCR watermarks
_RE_SCANNER_WM = re.compile(
    r"^\s*[^\w\n]{0,3}\s*Scanned\s+(?:with|by)\s+(?:OKEN|CamScanner|Adobe\s*Scan|TapScanner).*$",
    re.I | re.M,
)
_RE_OCR_SYMBOL_GARBAGE = re.compile(r"^\s*[$०-९+\-*/.=~_|•·`\s]{5,}\s*$", re.M)
_RE_UNDERSCORE_RULE = re.compile(r"^\s*_{6,}\s*$", re.M)

# Repeated running headers mid-document (after opening caption)
_RE_CCI_MOTTO = re.compile(r"^\s*(?:Fair Competition|For Greater Good)\s*$", re.I | re.M)
_RE_SEBI_RUNNING = re.compile(
    r"^\s*(?:Adjudication\s+Order|Final\s+Order|Order)\s+in\s+(?:respect\s+of|the\s+matter\s+of)\s+.*?(?:Page\s+\d+\s*(?:of|\|)\s*\d+)?\s*$",
    re.I | re.M,
)
_RE_CCI_RUNNING = re.compile(
    r"^\s*(?:\(?\s*Combination\s+Registration\s+No\.?:?\s*C-\d{4}/\d{1,2}/\d+\s*\)?|C-\d{4}/\d{1,2}/\d+|(?:Ref\.?\s*)?Case\s+No\.?\s*\d+\s*(?:of|/)\s*\d{4})\s+(?:Page\s+\d+\s+of\s+\d+|\d+)\s*$",
    re.I | re.M,
)
_RE_RERA_RUNNING = re.compile(
    r"^\s*Complaint\s+No\.?\s*CC\d+[^\n]*Page\s+\d+\s+of\s+\d+\s*$",
    re.I | re.M,
)
_RE_ATFP_RUNNING = re.compile(
    r"^\s*(?:FPA|MP)-[A-Z0-9\-/]+[^\n]*Page\s+\d+\s*(?:of\s*\d+)?\s*$",
    re.I | re.M,
)

# Typist/stenographer initials and trailing print-path stamps on isolated lines
_RE_STENO_TAIL = re.compile(
    r"^\s*(?:['‘`]?(?:s|A|D|M|NS|AS|KA|KN|SK|ST|AK|ASH|PKV|RAS|pkb|rkc|sks|HKC|NC)['’`]?|/[A-Za-z]{2,4}/?|HKC/\d{1,2}\.\d{1,2}\.\d{4}-\d{1,2}\.\d{1,2}\.\d{4})\s*$",
    re.M,
)

_RE_DSIG_BLOCK = re.compile(
    r"(?:Digitally\s+signed\s+by\s+[^\n]+(?:\n[^\n]{1,60}){0,4}\n\s*Date:\s*\d{4}\.\d{2}\.\d{2}[^\n]*)",
    re.I,
)


def extract_digital_signature_info(raw_text: str) -> dict:
    """Capture Adobe/eSign digital signature signer & date before noise stripping."""
    if not raw_text:
        return {"signer": "", "date": ""}
    m = _RE_DSIG_BLOCK.search(raw_text)
    if not m:
        dm = re.search(
            r"Digitally\s+signed(?:\s+by)?\s*([^\n]*(?:\n[^\n]{1,40}){0,4}?)\s*Date:\s*(\d{4})\.(\d{2})\.(\d{2})",
            raw_text,
            re.I,
        )
        if not dm:
            return {"signer": "", "date": ""}
        signer = re.sub(r"\bby\b", "", " ".join(dm.group(1).split()), flags=re.I).strip()
        iso = f"{dm.group(2)}-{dm.group(3)}-{dm.group(4)}"
        return {"signer": signer, "date": iso}
    block = m.group(0)
    dm = re.search(r"Date:\s*(\d{4})\.(\d{2})\.(\d{2})", block)
    iso = f"{dm.group(1)}-{dm.group(2)}-{dm.group(3)}" if dm else ""
    sm = re.search(
        r"Digitally\s+signed\s+by\s+([A-Za-z.\s]+?)(?:\s+Date:|$)",
        " ".join(block.split()),
        re.I,
    )
    signer = sm.group(1).strip() if sm else ""
    return {"signer": signer, "date": iso}


def clean_decision_text(raw_text: str, tribunal: str = "") -> Tuple[str, dict]:
    """Clean raw extracted PDF/OCR text without truncating substantive reasoning.

    Returns (cleaned_text, meta_hints) where meta_hints captures digital signature
    and browser-print metadata stripped during cleaning.
    """
    if not raw_text:
        return "", {"dsig": {"signer": "", "date": ""}, "browser_print": False}

    raw = re.sub(r"[\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]", "", raw_text)
    raw = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", raw)
    raw = raw.replace("\xa0", " ")
    dsig = extract_digital_signature_info(raw)
    has_browser_print = bool(_RE_FILE_URI.search(raw) or _RE_PRINT_DATE_TOP.search(raw))

    t = _RE_FILE_URI.sub("", raw)
    t = _RE_PRINT_DATE_TOP.sub("", t)

    # Fix sticky ordinal+Month spacing ("10thOctober, 2024", "06thJanuary, 2025")
    t = re.sub(r"(\d{1,2}(?:st|nd|rd|th))([A-Za-z]{3,})", r"\1 \2", t)
    # Fix Page 1of1 -> Page 1 of 1
    t = re.sub(r"Page\s+(\d+)\s*of\s*(\d+)", r"Page \1 of \2", t, flags=re.I)

    lines = t.splitlines()
    out_lines = []
    tb = (tribunal or "").lower()
    seen_tdsat_header = False

    for idx, line in enumerate(lines):
        s = line.strip()
        if not s:
            out_lines.append("")
            continue
        if _RE_PAGE_OF.match(line) or _RE_SCANNER_WM.match(line) or _RE_UNDERSCORE_RULE.match(line):
            continue
        if _RE_FRACTION_PAGE.match(line) and (has_browser_print or tb == "tdsat"):
            continue
        if idx > 12 and _RE_OCR_SYMBOL_GARBAGE.match(line):
            continue
        if tb == "tdsat" and s.upper() == "TELECOM DISPUTES SETTLEMENT & APPELLATE TRIBUNAL":
            if seen_tdsat_header:
                continue
            seen_tdsat_header = True
        if idx > 5:
            if tb == "cci" and (_RE_CCI_MOTTO.match(line) or _RE_CCI_RUNNING.match(line)):
                continue
            if tb in ("sat", "sebi") and _RE_SEBI_RUNNING.match(line):
                continue
            if tb == "rera" and _RE_RERA_RUNNING.match(line):
                continue
            if tb == "atfp" and _RE_ATFP_RUNNING.match(line):
                continue
        if idx >= max(5, len(lines) - 6) and _RE_STENO_TAIL.match(line):
            continue
        out_lines.append(line.rstrip())

    t = "\n".join(out_lines)
    t = _RE_BROKEN_PAGE_OF.sub("", t)

    t = helpers.drop_page_stamps(t)
    t = helpers.clean_text(t)
    t = re.sub(r"\s+Page\s+\d+\s+of\s+\d+\s*", " ", t, flags=re.I)
    t = re.sub(r"\n{3,}", "\n\n", t).strip()

    return t, {"dsig": dsig, "browser_print": has_browser_print}


def canonical_text_hash(cleaned_text: str) -> str:
    """Compute SHA-256 over canonical whitespace-normalized cleaned text for exact dedup."""
    norm = re.sub(r"\s+", " ", cleaned_text or "").strip().lower()
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()


def split_pre_and_p_tag(cleaned_text: str, tribunal: str = "") -> Tuple[str, str]:
    """Losslessly split cleaned text into caption/coram header (`pre_tag`) and body (`p_tag`)."""
    if not cleaned_text:
        return "", ""

    lines = cleaned_text.splitlines()
    if len(lines) <= 3:
        return "", cleaned_text

    tb = (tribunal or "").lower()
    heading_re = re.compile(
        r"^(?:FINAL\s+ORDER|INTERIM\s+ORDER|ORDER|JUDG(?:E)?MENT)\s*$",
        re.I,
    )
    para1_re = re.compile(r"^\s*(?:1\.\s+|1\s+[A-Z]|In\s+the\s+instant\s+matter|Facts\s+of\s+the\s+case)", re.I)
    cue_re = re.compile(r"^(?:CORAM\b|BEFORE\s*:|Present\s*:|Versus\b|Vs\.?\b|Respondents?\b)", re.I)

    split_idx = None
    seen_cue = False
    max_search = min(len(lines), 450)

    for i in range(2, max_search):
        s = lines[i].strip()
        if not s:
            continue
        if cue_re.match(s):
            seen_cue = True
            continue
        if tb in ("atfp", "tdsat", "rera") and heading_re.match(s) and (seen_cue or i >= 6):
            split_idx = i
            break
        if para1_re.match(s):
            split_idx = i
            break

    if split_idx is None:
        for i in range(min(18, len(lines) - 1), 2, -1):
            if not lines[i].strip():
                split_idx = i + 1
                break
        if split_idx is None:
            split_idx = min(8, len(lines) - 1)

    pre = "\n".join(lines[:split_idx]).strip()
    body = "\n".join(lines[split_idx:]).strip()
    if not body:
        return "", cleaned_text
    return pre, body
