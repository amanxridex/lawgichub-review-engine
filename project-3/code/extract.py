"""Field extraction, party/title builder, outcome detection, and PoSH anonymisation (Python 3.11)."""

from __future__ import annotations

import os
import re
import sys
from datetime import date
from typing import Dict, List, Optional, Tuple

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
_P3_DIR = os.path.dirname(_THIS_DIR)
if _P3_DIR not in sys.path:
    sys.path.insert(0, _P3_DIR)

import helpers  # noqa: E402

_MONTHS = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}

_MONTH_PAT = (
    r"Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|"
    r"Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?"
)

_RE_DMY_TEXT = re.compile(
    rf"(?<![\d.\[/०])(\d{{1,2}})\s*(?:st|nd|rd|th|\"|'|‘|’|“|”)?\s*(?:Day\s+of\s+)?({_MONTH_PAT})\.?\s*,?\s*(\d{{4}})\b",
    re.I,
)
_RE_MDY_TEXT = re.compile(
    rf"\b({_MONTH_PAT})\.?\s+(\d{{1,2}})\s*(?:st|nd|rd|th|\"|')?\s*,?\s*(\d{{4}})\b",
    re.I,
)
_RE_NUMERIC_DMY = re.compile(r"(?<![\d./\-])(\d{1,2})\s*[/.\-]\s*(\d{1,2})\s*[/.\-]\s*(\d{4})(?![\d.\-])")
_RE_NUMERIC_YMD = re.compile(r"(?<![\d.\-])(\d{4})\.(\d{2})\.(\d{2})(?![\d.\-])")


def _parse_valid_date(text_snippet: str) -> Optional[Tuple[date, str]]:
    """Parse first strict valid calendar date (1992..2026) from a short header/sig snippet."""
    if not text_snippet:
        return None
    for pat, kind in ((_RE_DMY_TEXT, "dmy"), (_RE_MDY_TEXT, "mdy"), (_RE_NUMERIC_DMY, "num_dmy"), (_RE_NUMERIC_YMD, "num_ymd")):
        for m in pat.finditer(text_snippet):
            try:
                if kind == "dmy":
                    d, mon_s, y = int(m.group(1)), m.group(2).lower().rstrip("."), int(m.group(3))
                    mon = _MONTHS.get(mon_s)
                elif kind == "mdy":
                    mon_s, d, y = m.group(1).lower().rstrip("."), int(m.group(2)), int(m.group(3))
                    mon = _MONTHS.get(mon_s)
                elif kind == "num_ymd":
                    y, mon, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
                else:
                    d, mon, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
                if not mon or not (1992 <= y <= 2026):
                    continue
                dt = date(y, mon, d)
                return dt, m.group(0).strip()
            except ValueError:
                continue
    return None


def _reject_corrupt_date_line(line: str) -> bool:
    """Return True if a dedicated 'Dated ...' or 'Interim Order / ...' line has a garbled date."""
    s = " ".join(line.split())
    has_mon = bool(re.search(rf"\b(?:{_MONTH_PAT})\b", s, re.I))
    has_corrupt_day = bool(
        re.search(
            rf"\[|[०-९]|"
            rf"(?:Dated|Order)\s*[-:/]?\s*(?:[4-9]\d|3[2-9]|x\s*\d)\b|"
            rf"(?:{_MONTH_PAT})\s*(?:[4-9]\d|3[2-9])\b",
            s,
            re.I,
        )
    )
    has_year_only = has_mon and bool(re.search(rf"(?:Dated|Order)\s*[-:/]?\s*(?:{_MONTH_PAT})\s*,?\s*\d{{4}}", s, re.I))
    return (has_corrupt_day or has_year_only) and (_parse_valid_date(s) is None)


def extract_pronounced_date(actual_body: str, folder_code: str, cleaned: str, raw: str, hints: dict) -> Tuple[str, str, List[str]]:
    """Extract ISO YYYY-MM-DD pronounced/order date cleanly; return ('', '', [problems]) if missing/garbled."""
    problems: List[str] = []
    fc = (folder_code or "").lower()
    dsig_date = (hints or {}).get("dsig", {}).get("date", "")
    lines = cleaned.splitlines()

    if fc == "atfp":
        # 1. Line right under FINAL ORDER / INTERIM ORDER / ORDER
        for i, ln in enumerate(lines):
            if re.match(r"^(?:FINAL\s+ORDER|INTERIM\s+ORDER|ORDER|JUDG(?:E)?MENT)$", ln.strip(), re.I):
                win = "\n".join(lines[i : min(len(lines), i + 3)])
                if _reject_corrupt_date_line(win):
                    problems.append("garbled_header_date")
                    return "", win[:80], problems
                parsed = _parse_valid_date(win)
                if parsed:
                    return parsed[0].isoformat(), parsed[1], problems
        # 2. Footer Pronounced on / New Delhi, <date>
        tail = "\n".join(lines[-15:])
        for m in re.finditer(r"(?:Pronounced\s+on\s+(?:this\s+)?[^\n]+|(?:New\s+Delhi|Delhi)\s*,?\s*\n\s*[^\n]+)", tail, re.I):
            parsed = _parse_valid_date(m.group(0))
            if parsed:
                return parsed[0].isoformat(), parsed[1], problems
        parsed = _parse_valid_date(tail)
        if parsed:
            return parsed[0].isoformat(), parsed[1], problems
        return "", "", problems + ["missing_date"]

    if fc == "rera":
        head = "\n".join(lines[:450])
        for pat in (
            r"Order\s+Pronounced\s+on\s*[^\n]{0,80}",
            r"Date\s+of\s+Order\s*:?\s*[^\n]{0,60}",
            r"(?:FINAL\s+ORDER|INTERIM\s+ORDER|ORDER)\s*(?:/|\n)\s*\(?[^\n]{4,70}",
        ):
            for m in re.finditer(pat, head, re.I):
                seg = m.group(0)
                if "hearing" in seg.lower() or "reserved" in seg.lower():
                    continue
                if _reject_corrupt_date_line(seg):
                    problems.append("garbled_header_date")
                    return "", seg[:80], problems
                parsed = _parse_valid_date(seg)
                if parsed:
                    return parsed[0].isoformat(), parsed[1], problems
        for m in re.finditer(r"(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)\s*,?\s*[^\n]{6,50}", head, re.I):
            parsed = _parse_valid_date(m.group(0))
            if parsed:
                return parsed[0].isoformat(), parsed[1], problems
        if dsig_date and re.match(r"^(?:199\d|20[0-2]\d)-\d{2}-\d{2}$", dsig_date):
            return dsig_date, f"Digital signature Date: {dsig_date}", problems
        return "", "", problems + ["missing_date"]

    if fc in ("sat", "sebi"):
        tail = "\n".join(lines[-35:])
        # Look for Date: ... near bottom signature (avoid SCN dated...)
        for pat in (
            r"(?:Date|DATE)\s*:\s*[^\n]{6,45}",
            r"Place\s*:[^\n]*\n\s*([^\n]{6,45})",
        ):
            for m in re.finditer(pat, tail):
                seg = m.group(0)
                if re.search(r"Digitally\s+signed", tail[max(0, m.start() - 40) : m.start() + 40], re.I):
                    continue
                parsed = _parse_valid_date(seg)
                if parsed:
                    return parsed[0].isoformat(), parsed[1], problems
        # Also handle SAT top Date of Decision or standalone date lines near bottom AO name
        head = "\n".join(lines[:30])
        for m in re.finditer(r"(?:Date\s+of\s+Decision|DATE)\s*:\s*[^\n]{6,45}", head, re.I):
            parsed = _parse_valid_date(m.group(0))
            if parsed:
                return parsed[0].isoformat(), parsed[1], problems
        for ln in reversed(lines[-20:]):
            parsed = _parse_valid_date(ln)
            if parsed:
                return parsed[0].isoformat(), parsed[1], problems
        if dsig_date and re.match(r"^(?:199\d|20[0-2]\d)-\d{2}-\d{2}$", dsig_date):
            return dsig_date, f"Digital signature Date: {dsig_date}", problems
        return "", "", problems + ["missing_date"]

    if fc == "tdsat":
        head = "\n".join(lines[:25])
        for m in re.finditer(r"Dated\s*[-:]?\s*[^\n]{3,60}", head, re.I):
            seg = m.group(0)
            if _reject_corrupt_date_line(seg):
                problems.append("garbled_header_date")
                return "", seg[:80], problems
            parsed = _parse_valid_date(seg)
            if parsed:
                return parsed[0].isoformat(), parsed[1], problems
        # Pronounced on / bottom signature date
        for m in re.finditer(r"Pronounced\s+on\s*:?\s*[^\n]{6,50}", cleaned[:2500] + "\n" + cleaned[-2000:], re.I):
            parsed = _parse_valid_date(m.group(0))
            if parsed:
                return parsed[0].isoformat(), parsed[1], problems
        tail = "\n".join(lines[-15:])
        for ln in reversed(tail.splitlines()):
            if "HKC/" in ln or "file:///" in ln:
                continue
            parsed = _parse_valid_date(ln)
            if parsed:
                return parsed[0].isoformat(), parsed[1], problems
        return "", "", problems + ["missing_date"]

    if fc == "cci":
        head = "\n".join(lines[:22])
        tail = "\n".join(lines[-25:])
        # Top explicit decision date or top date line before Notice/Case body
        for m in re.finditer(r"(?:Date\s+of\s+(?:Decision|Order)|Dated?)\s*:\s*[^\n]{5,50}", head + "\n" + tail, re.I):
            seg = m.group(0)
            if _reject_corrupt_date_line(seg):
                problems.append("garbled_header_date")
                return "", seg[:80], problems
            parsed = _parse_valid_date(seg)
            if parsed:
                return parsed[0].isoformat(), parsed[1], problems
        # Top bare date line right under COMPETITION COMMISSION OF INDIA (common in Combination orders)
        for ln in lines[:14]:
            s = ln.strip()
            if _reject_corrupt_date_line(s):
                problems.append("garbled_header_date")
                return "", s[:80], problems
            if re.match(rf"^(?:\d{{1,2}}[\s\"'‘’thsnrd]*?(?:{_MONTH_PAT})|\d{{2}}\.\d{{2}}\.\d{{4}})", s, re.I):
                parsed = _parse_valid_date(s)
                if parsed:
                    return parsed[0].isoformat(), parsed[1], problems
        if dsig_date and re.match(r"^(?:199\d|20[0-2]\d)-\d{2}-\d{2}$", dsig_date):
            return dsig_date, f"Digital signature Date: {dsig_date}", problems
        return "", "", problems + ["missing_date"]

    parsed = _parse_valid_date("\n".join(lines[:25]) + "\n" + "\n".join(lines[-20:]))
    if parsed:
        return parsed[0].isoformat(), parsed[1], problems
    return "", "", problems + ["missing_date"]


def _dedup_preserve(seq: List[str]) -> List[str]:
    seen = set()
    out = []
    for x in seq:
        k = re.sub(r"\s+", " ", x).strip()
        kl = k.lower()
        if k and kl not in seen:
            seen.add(kl)
            out.append(k)
    return out


def extract_case_numbers(folder_code: str, cleaned: str, rel_path: str = "") -> List[str]:
    """Extract all consolidated / cited primary case numbers cleanly from the caption/header."""
    fc = (folder_code or "").lower()
    lines = cleaned.splitlines()
    # Use generous caption slice (multi-party orders can have 150+ lines)
    head = "\n".join(lines[:500])

    if fc == "atfp":
        # Scan up to 2500 caption lines so 168-appeal consolidated captions are complete
        cap_lines = []
        for ln in lines[:2500]:
            if re.match(r"^(?:CORAM|For\s+the\s+appellants?|Advocates)\b", ln.strip(), re.I):
                break
            cap_lines.append(ln)
        cap = "\n".join(cap_lines) or "\n".join(lines[:30])
        found: List[str] = []
        pat = re.compile(
            r"(?:FPA|MP)(?:-[A-Z0-9]+){0,3}[-/]\d+[A-Z]?(?:\s*(?:to|-)\s*\d+)?/\s*[A-Z]{2,5}(?:\s*[A-Z])?\s*/?\s*\d{4}|"
            r"(?:ND-)?DIARY\s+No[.-]?\s*\d+[-/]\d{4}|"
            r"DNO-\d{10,20}",
            re.I,
        )
        for m in pat.finditer(cap):
            found.append(" ".join(m.group(0).upper().split()))
        return _dedup_preserve(found)

    if fc == "rera":
        cap = "\n".join(lines[:400])
        found = []
        for m in re.finditer(r"\b(?:CC\d{6,18}|SM\d{6,15}(?:\s+OF\s+\d{4})?)\b", cap, re.I):
            found.append(m.group(0).upper())
        # Fallback to PDF stem if clean CC number
        stem = os.path.splitext(os.path.basename(rel_path))[0]
        if not found and re.match(r"^(?:CC|SM)\d+$", stem, re.I):
            found.append(stem.upper())
        return _dedup_preserve(found)

    if fc in ("sat", "sebi"):
        cap = "\n".join(lines[:180])
        found = []
        for m in re.finditer(
            r"(?:WTM|ORDER|Order|EAD\d*|PD\d*|ASK|SEBI)\s*[A-Z0-9_\-]*(?:\s*/\s*[A-Z0-9_\-]+){1,7}|"
            r"SAT\s+Appeal\s+No\.?\s*\d+\s+of\s+\d{4}|"
            r"Appeal\s+No\.?\s*\d+\s+of\s+\d{4}",
            cap,
        ):
            tok = re.sub(r"\s*/\s*", "/", m.group(0)).strip()
            if tok.lower().startswith("sebi/") and (len(tok) < 12 or "/cir/" in tok.lower()):
                continue
            found.append(tok)
        return _dedup_preserve(found)

    if fc == "cci":
        cap = "\n".join(lines[:65])
        found = []
        for m in re.finditer(
            r"\bC\s*-\s*\d{4}\s*/\s*\d{1,2}\s*/\s*\d{1,5}\b|"
            r"\b(?:File\s+No\.?\s*)?C\s*-\s*\d{1,4}\s*/\s*\d{4}\s*/\s*DGIR(?:\s*\([^)]+\))?|"
            r"(?:MRTP\s+Case\s*[-:]?\s*|Case\s+No\.?\s*)?(?:UTPE|RTPE|MTPE)[-\s]*\d+\s*(?:/|of)\s*\d{4}|"
            r"(?:Ref\.?\s*|Suo\s*Motu\s*)?(?:Case|C\.?)\s*No\.?\s*\d+\s*(?:of|/)\s*\d{4}",
            cap,
            re.I,
        ):
            tok = re.sub(r"\s+", " ", m.group(0)).strip()
            tok = re.sub(r"^C\.\s*No\.?", "Case No.", tok, flags=re.I)
            tok = re.sub(r"\s*-\s*", "-", tok).replace(" / ", "/").replace("/ ", "/").replace(" /", "/")
            found.append(tok)
        return _dedup_preserve(found)

    if fc == "tdsat":
        # Collect from caption before BEFORE: or paragraph 1.
        cap_lines = []
        for ln in lines[:120]:
            if re.match(r"^(?:BEFORE\s*:|JUDG(?:E)?MENT\s*$|1\.\s+)", ln.strip(), re.I):
                break
            cap_lines.append(ln)
        cap = "\n".join(cap_lines) or "\n".join(lines[:25])
        found = []
        pat = re.compile(
            r"(?:Telecommunication|Telecom|Broadcasting|Execution|Review|Misc\.?|AERA)?\s*"
            r"(?:Petition|Appeal|Application|R\.A\.|M\.A\.|E\.A\.)\s*(?:No\.?|/)?\s*\d+\s*(?:\([A-Z]\))?\s*(?:of|/)\s*\d{4}",
            re.I,
        )
        for m in pat.finditer(cap):
            tok = re.sub(r"\s+", " ", m.group(0)).strip()
            # Filter false short duplicate fragments like "Petition No. 342 of 2013" if "Broadcasting Petition No. 342 of 2013" already present on same line
            if any(tok.lower() in existing.lower() and len(existing) > len(tok) for existing in found):
                continue
            found.append(tok)
        return _dedup_preserve(found)

    return []


def infer_case_type_and_year(case_numbers: List[str], folder_code: str = "", actual_body: str = "") -> Tuple[str, Optional[int]]:
    """Infer structured (case_type, case_year) strictly from extracted case_numbers; return None year if absent."""
    case_year: Optional[int] = None
    for cn in case_numbers or []:
        # Skip 15-digit MahaRERA complaint IDs (CC006...) which do not encode filing year
        if re.match(r"^CC\d{6,18}$", cn, re.I):
            continue
        m_yr = (
            re.search(r"(?:/|of\s+)(199\d|20[0-2]\d)\b", cn, re.I)
            or re.search(r"\bC-(199\d|20[0-2]\d)/", cn, re.I)
            or re.search(r"\b(199\d|20[0-2]\d)\b", cn)
        )
        if m_yr:
            case_year = int(m_yr.group(1))
            break

    case_type = ""
    first_cn = (case_numbers[0] if case_numbers else "").strip()
    fc = (folder_code or "").lower()
    ab = (actual_body or "").upper()

    if first_cn:
        if fc == "atfp" or first_cn.upper().startswith(("FPA", "MP", "DNO", "DIARY")):
            m_tp = re.match(r"^((?:FPA|MP)(?:-[A-Z]+)?|DNO|DIARY)", first_cn, re.I)
            case_type = m_tp.group(1).upper() if m_tp else "FPA"
        elif fc == "rera" or re.match(r"^CC\d+", first_cn, re.I):
            case_type = "Suo Motu" if first_cn.upper().startswith("SM") else "Complaint"
        elif fc == "cci":
            if re.match(r"^C-\d{4}/", first_cn, re.I):
                case_type = "Combination"
            elif re.search(r"\b(?:UTPE|RTPE|MTPE|DGIR)\b", first_cn, re.I):
                case_type = "MRTP Transfer"
            elif "suo motu" in first_cn.lower():
                case_type = "Suo Motu Case"
            else:
                case_type = "Case"
        elif fc == "tdsat" or ab == "SAT":
            m_tp = re.match(
                r"^((?:Telecommunication|Telecom|Broadcasting|Execution|Review|Misc\.?|AERA|SAT)?\s*"
                r"(?:Petition|Appeal|Application|R\.A\.|M\.A\.|E\.A\.))",
                first_cn,
                re.I,
            )
            case_type = re.sub(r"\s+", " ", m_tp.group(1)).strip() if m_tp else ("Appeal" if ab == "SAT" else "Petition")
        elif ab == "SEBI":
            if first_cn.upper().startswith("WTM"):
                case_type = "WTM Order"
            elif "EAD" in first_cn.upper() or "ORDER/" in first_cn.upper():
                case_type = "Adjudication Order"
            else:
                case_type = "Order"
    else:
        default_map = {"ATFP": "FPA", "CCI": "Case", "MAHARERA": "Complaint", "SAT": "Appeal", "SEBI": "Order", "TDSAT": "Petition"}
        case_type = default_map.get(ab, "")

    return case_type, case_year


def detect_language_and_hindi_share(text: str) -> Tuple[str, float]:
    """Return ('en'|'hi'|'mixed', devanagari_char_share) over alphabetic characters."""
    if not text:
        return "en", 0.0
    sample = text[:50000]
    hi = sum(1 for c in sample if "\u0900" <= c <= "\u097f")
    alpha = sum(1 for c in sample if c.isalpha())
    if alpha == 0:
        return "en", 0.0
    share = round(hi / alpha, 4)
    if share >= 0.30:
        lang = "hi"
    elif share >= 0.05:
        lang = "mixed"
    else:
        lang = "en"
    return lang, share


def _clean_party_token(s: str) -> str:
    s = re.sub(r"\.{2,}|…+", " ", s)
    s = re.sub(
        r"\s*(?:Appellant|Appellants|Petitioner|Petitioners|Complainant|Complainants|Respondent|Respondents|Opposite\s+Party|Informant)s?(?:\s*/\s*s)?\s*(?:No\.?\s*\d+)?\s*$",
        "",
        s,
        flags=re.I,
    )
    s = re.sub(r"^\s*\d{1,3}\.\s*", "", s)
    s = re.sub(r"^\s*\(?With\s+(?:M\.?A\.?|E\.?A\.?|I\.?A\.?|Review|Execution|Misc\.?)\s+Nos?\.?\s*[^)\n]+\)?\s*", "", s, flags=re.I)
    s = re.sub(r"^\s*(?:FPA|MP)(?:-[A-Z0-9]+){1,3}[-/]\d+[^\s]*\s*", "", s, flags=re.I)
    s = re.sub(r"^\s*(?:Compl[a-z]{2,4}[nt]\s+No\.?\s*)?CC[0Oo]{2}[0Oo\d]{5,16}(?:\s*\([^)]+\))?\s*", "", s, flags=re.I)
    s = re.sub(r"^\s*(?:Informants?|Opposite\s+Part(?:y|ies))\s*[:\-–—]?\s+", "", s, flags=re.I)
    s = re.sub(r"\s+The\s+notice\s+(?:was\s+)?given.*$", "", s, flags=re.I)
    s = helpers.tidy_party(s)
    return s.strip(" ,;:-")


def _extract_cci_legacy_parties(cap_lines: List[str], infs: List[str], ops: List[str]) -> Tuple[List[str], List[str]]:
    """Fallback party parser for legacy (2009-2012) CCI / transferred MRTP orders."""
    head_block = "\n".join(cap_lines)
    new_infs = list(infs)
    new_ops = list(ops)

    # 1. "Information Filed by X ... Against ... Y" or "Filed by: X ... Against: Y"
    if not new_infs or not new_ops:
        m_fb = re.search(
            r"(?:Information\s+)?Filed\s+by\s*:?\s*([\s\S]+?)(?:\n\s*Against\b|\n\s*O\s*R\s*D\s*E\s*R\b|\n\s*ORDER\b|$)",
            head_block,
            re.I,
        )
        if m_fb and not new_infs:
            for ln in m_fb.group(1).splitlines():
                s = ln.strip()
                if not s or re.match(r"^(?:Filed\s+by|Through\b|[A-Z]-\d+|Sector\b|\d+[a-z]*\s+Floor|PIN\b)", s, re.I):
                    continue
                if re.search(r"\b(?:Apartment|Sector\s*\d+|Rohini|PIN|Delhi-\d{6}|Road|Street)\b", s, re.I):
                    continue
                s = re.sub(r",?\s*through\s+(?:its\s+)?(?:Proprietor|Advocate|Partner|Director|Shri).*$", "", s, flags=re.I)
                c = _clean_party_token(s)
                if c and len(c) > 2:
                    new_infs.append(c)
        m_ag = re.search(
            r"\n\s*Against\s*:?\s*([\s\S]+?)(?:\n\s*(?:Order\s+under|O\s*R\s*D\s*E\s*R|ORDER|CORAM)\b|$)",
            head_block,
            re.I,
        )
        if m_ag and not new_ops:
            blk = re.sub(r"\n(?=[a-z(])", " ", m_ag.group(1))
            for raw_ln in blk.splitlines():
                s = raw_ln.strip()
                if not s:
                    continue
                for seg in re.split(r"(?:\(\d{1,2}\)|\b\d{1,2}\.)\s*", s):
                    seg = re.sub(r"\band\s*$", "", seg.strip(), flags=re.I)
                    c = _clean_party_token(seg)
                    if c and len(c) > 3 and not re.match(r"^(?:Ambala|Bilaspur|Shimla|Patna|Delhi|Mumbai)$", c, re.I):
                        new_ops.append(c)

    # 2. Inline prefix "Informant <Name>" / "Opposite Party <Name>" without colon
    if not new_infs:
        for m in re.finditer(r"^\s*Informants?\s*[:\-–—]?\s+([^\n]+)", head_block, re.I | re.M):
            c = _clean_party_token(m.group(1))
            if c and len(c) > 2:
                new_infs.append(c)
    if not new_ops:
        for m in re.finditer(r"^\s*Opposite\s+Part(?:y|ies)\s*[:\-–—]?\s+([^\n]+)", head_block, re.I | re.M):
            c = _clean_party_token(m.group(1))
            if c and len(c) > 2:
                new_ops.append(c)

    # 3. Legacy Complainant v. Respondent block inside caption
    if not new_infs or not new_ops:
        vs_i = next((i for i, ln in enumerate(cap_lines) if re.match(r"^(?:Versus|Vs\.?|V/s\.?|v\.)\s*$", ln, re.I)), None)
        if vs_i is not None and vs_i > 0:
            left = []
            for j in range(vs_i - 1, -1, -1):
                ln = cap_lines[j].strip()
                if not ln or _parse_valid_date(ln) or re.match(r"^(?:COMPETITION\s+COMMISSION|Case\s+No|File\s+No|MRTP|\d{1,2}\.\d{1,2}\.\d{4}|Dated)", ln, re.I):
                    if left:
                        break
                    continue
                if re.search(r"\b(?:Chamber\s+No|High\s+Court|District\s+Court|Pin\s*\d{6}|New\s+Delhi\s*[-—]\s*\d{6})\b", ln, re.I):
                    continue
                ln_c = re.sub(r"\bInformants?\b", "", ln, flags=re.I).strip()
                c = _clean_party_token(ln_c)
                if c and len(c) > 2:
                    left.append(c)
            left.reverse()
            right = []
            for j in range(vs_i + 1, len(cap_lines)):
                ln = cap_lines[j].strip()
                if not ln:
                    continue
                c = _clean_party_token(ln)
                if c and len(c) > 2:
                    right.append(c)
            if not new_infs:
                new_infs.extend(left)
            if not new_ops:
                new_ops.extend(right)

    # 4. Legacy "InRe : <Party>" (with optional missing space)
    if not new_infs and not new_ops:
        m_re = re.search(r"\bIn\s*Re\s*[:\-–—]+\s*([^\n]+)", head_block, re.I)
        if m_re:
            c = _clean_party_token(m_re.group(1))
            if c and len(c) > 2:
                new_infs.append(c)

    return _dedup_preserve(new_infs), _dedup_preserve(new_ops)


def extract_parties(folder_code: str, actual_body: str, cleaned: str) -> Tuple[List[str], List[str]]:
    """Extract clean (appellants/complainants/noticees, respondents/opposite_parties)."""
    fc = (folder_code or "").lower()
    lines = [ln.strip() for ln in cleaned.splitlines()]

    if fc in ("atfp", "tdsat", "rera"):
        vs_idx = None
        role_split_mode = False
        end_idx = min(len(lines), 2500)
        # Pass 1: explicit Versus / Vs. / V/s. / V. / V separator line
        for i in range(min(len(lines), 2400)):
            if re.match(r"^(?:Versus|Vs\.?|V/s\.?|V\.?)\s*$", lines[i], re.I):
                vs_idx = i
                break

        # Pass 2a: role-marker split when Vs separator is missing or OCR-corrupted
        if vs_idx is None:
            for i in range(0, min(len(lines), 160)):
                ln = lines[i]
                if re.match(
                    r"^(?:CORAM\b|BEFORE\b\s*:?|ORDER\b|FINAL\s+ORDER\b|INTERIM\s+ORDER\b|ROZNAMA\b|JUDG(?:E)?MENT\b|MahaRERA\s+Project\b)",
                    ln,
                    re.I,
                ):
                    break
                if re.match(r"^(?:For\s+|Appearance|Complainant\s*:|Petitioner\s*:|Appellant\s*:|\d+\.\s+(?:The|That)\s)", ln, re.I):
                    continue
                if re.match(r"^(?:.*?\s+)?\.{0,4}\s*(?:Complainant|Petitioner|Appellant)s?(?:\s*/\s*s)?\s*$", ln, re.I):
                    tail_win = "\n".join(lines[i + 1 : min(len(lines), i + 20)])
                    if re.search(r"(?:Respondent|Opponent|BEFORE\s*:|CORAM|MahaRERA\s+Project|\bORDER\b|\bROZNAMA\b)", tail_win, re.I):
                        vs_idx = i
                        role_split_mode = True
                        break

        # Pass 2b: standalone AND separator only when next line is not another petition/complaint heading
        if vs_idx is None:
            for i in range(2, min(len(lines), 160)):
                if re.match(r"^AND\s*$", lines[i], re.I):
                    nxt = next((lines[k] for k in range(i + 1, min(len(lines), i + 5)) if lines[k]), "")
                    if nxt and not re.match(r"^(?:Petition|Appeal|Telecom|Broadcasting|Complaint|FPA|MP|M\.A\.|E\.A\.|R\.A\.)\b", nxt, re.I):
                        vs_idx = i
                        break

        banner_pat = re.compile(
            r"^(?:APPELLATE\s+TRIBUNAL|AT\s+NEW\s+DELHI|TELECOM\s+DISPUTES|BEFORE\s+THE\s+MAHARASHTRA|"
            r"REAL\s+ESTATE\s+REGULATORY|AUTHORITY\s*$|MUMBAI\s*$|NEW\s+DELHI\s*$|DELHI\s*$|Page\s+\d+|Dated\b|DATED\b|"
            r"Virtual\s+Hearing|Hearing\s+held|MahaRERA\s+Circular|In\s+respect\s+of|CORAM|Video\s+Conferencing|"
            r"NON-COMPLIANCE\s+APPLICATION|In\s*$|S\.?\s*No\.|Sr\.?\s*No\.|"
            r"\(?With\s+(?:M\.?A\.?|E\.?A\.?|I\.?A\.?|Review|Execution|Misc\.?|Diary)|"
            r"(?:\d+\.\s*)?Compl[a-z]{2,4}[nt]\s+No\.|Petition\s+No\.|Telecom(?:munication)?\s+Petition|Broadcasting\s+Petition|"
            r"AERA\s+Appeal|Appeal\s+No\.|R\.A\.|M\.A\.|E\.A\.)",
            re.I,
        )

        def _group_party_lines(raw_lines: List[str]) -> List[str]:
            out = []
            for ln in raw_lines:
                cleaned_p = _clean_party_token(ln)
                if not cleaned_p or len(cleaned_p) < 2 or len(re.sub(r"[^A-Za-z]", "", cleaned_p)) < 2:
                    continue
                if re.match(r"^(?:\(?\s*(?:Exem\.?|Stay|CoD|Misc\.?)\s*\)?|Compi?a?r?n?ant\s*/?\s*s?|Respondent\s*/?\s*s?)$", cleaned_p, re.I):
                    continue
                if out and re.match(r"^(?:Directorate\s+of\s+Enforcement|Benami\s+Prohibition|BPU\b|Competent\s+Authority)", cleaned_p, re.I):
                    out[-1] = f"{out[-1]}, {cleaned_p}"
                else:
                    out.append(cleaned_p)
            return _dedup_preserve(out)

        if vs_idx is None:
            # Handle Suo Motu RERA
            if fc == "rera" and "suo motu" in cleaned[:800].lower():
                apps = ["MahaRERA on its own Motion"]
                resps = []
                for ln in lines[:35]:
                    m = re.search(r"(?:M/s\.?\s+)?[A-Z][A-Za-z0-9 &.,()/-]+(?:Construction|Developers|Realty|Infra|LLP|Ltd\.?|Builders)", ln)
                    if m and "MAHARASHTRA" not in m.group(0).upper():
                        resps.append(_clean_party_token(m.group(0)))
                        break
                return apps, _dedup_preserve(resps)
            # Handle ATFP orders/judgements that omit Versus & Respondent line
            if fc == "atfp":
                solo_raw: List[str] = []
                for ln in lines[:120]:
                    if not ln:
                        continue
                    if re.match(r"^(?:Advocates?(?:/Authorized)?|For\s+the\s+Appellant|CORAM\b|FINAL\s+ORDER|INTERIM\s+ORDER|ORDER\b|JUDG(?:E)?MENT\b)", ln, re.I):
                        break
                    if banner_pat.match(ln) or re.match(r"^(?:\(\d+\)|\d+\.)?\s*(?:FPA|MP|DNO|DIARY)[-\w\s./]*(?:\([^)]+\))?$", ln, re.I):
                        continue
                    if re.match(r"^\(\s*(?:Exem\.?|Stay|CoD|Misc\.?)\s*\)$", ln, re.I) or re.match(r"^(?:\(\d+\)|\d+\.)$", ln):
                        continue
                    solo_raw.append(ln)
                solo = _group_party_lines(solo_raw)
                if solo:
                    return solo, []
            return [], []

        for i in range(vs_idx + 1, min(len(lines), vs_idx + 60)):
            if re.match(
                r"^(?:CORAM\b|BEFORE\b\s*:?|Present\b\s*:?|Advocates?\b|For\s+the\b|Counsel\b|MahaRERA\s+Project\b|Appearance\b|ROZNAMA\b|JUDG(?:E)?MENT\b|FINAL\s+ORDER\b|INTERIM\s+ORDER\b|ORDER\b)",
                lines[i],
                re.I,
            ):
                end_idx = i
                break

        left_start = vs_idx if role_split_mode else vs_idx - 1
        left_raw: List[str] = []
        for i in range(max(0, left_start), -1, -1):
            ln = lines[i]
            if not ln:
                continue
            if banner_pat.match(ln):
                if left_raw and fc != "atfp":
                    break
                if fc == "atfp" and re.match(r"^(?:APPELLATE\s+TRIBUNAL|AT\s+NEW\s+DELHI)", ln, re.I):
                    break
                continue
            if re.match(r"^(?:\(\d+\)|\d+\.)?\s*(?:FPA|MP|DNO|DIARY)[-\w\s./]*(?:\([^)]+\))?$", ln, re.I):
                continue
            if fc == "atfp" and re.match(r"^\(\s*(?:Exem\.?|Stay|CoD|Misc\.?)\s*\)$", ln, re.I):
                continue
            if re.match(r"^(?:CC[0Oo]{2}[0Oo\d]{5,16}|\(?\s*(?:With\s+)?(?:M\.?A\.?|E\.?A\.?)\s+Nos?\.?.*)$", ln, re.I):
                continue
            if re.match(r"^[.…\s]*(?:Appellant|Petitioner|Compi?a?r?n?ant|Applicant)s?(?:\s*/\s*s)?\s*$", ln, re.I):
                continue
            if re.match(r"^(?:Versus|Vs\.?|V/s\.?|V\.?)$", ln, re.I):
                continue
            if fc == "atfp" and re.match(r"^(?:\(\d+\)|\d+\.)$", ln):
                continue
            left_raw.append(ln)
            if len(left_raw) >= 600:
                break
        left_raw.reverse()

        right_raw: List[str] = []
        for i in range(vs_idx + 1, end_idx):
            ln = lines[i]
            if not ln or re.match(r"^[.…\s]*(?:Respondent|Opponent)s?(?:\s*/\s*s)?\s*$", ln, re.I):
                continue
            if role_split_mode and not right_raw and re.match(r"^(?:V[a-z]{1,6}|\\\\|V/?S\.?|AND)$", ln, re.I):
                continue
            if fc == "tdsat" and re.match(r"^(?:AERA\s+Appeal|Telecom|Broadcasting|Petition|Appeal|R\.A\.)\b", ln, re.I):
                break
            right_raw.append(ln)

        return _group_party_lines(left_raw), _group_party_lines(right_raw)

    if fc in ("sat", "sebi"):
        head = "\n".join(lines[:160])
        if actual_body == "SAT":
            return extract_parties("tdsat", "SAT", cleaned)
        apps: List[str] = []

        def _strip_pan_addr(txt: str) -> str:
            t = re.sub(r"\(?\bPAN\s*[:\-]?[^)\n]*\)?", "", txt, flags=re.I)
            t = re.sub(r"\(?\bSEBI\s+Registration\s+No\.?[^)]*\)?", "", t, flags=re.I)
            t = re.sub(r"\s+having\s+(?:its\s+)?(?:registered\s+)?address(?:es)?\s+(?:at\b.*)?$", "", t, flags=re.I)
            t = re.sub(r"\s+having\s+addresses?\s+at.*$", "", t, flags=re.I)
            return t.strip(" ,;:-–—")

        # 1. Multi-line "In respect of [Noticees] [: / ; / :- / –]" block above "In the matter of / BACKGROUND / FACTS / Appearances / ____"
        _sebi_hdr_noise = re.compile(
            r"^(?:Sr\.?\s*No\.?|Sl\.?\s*No\.?|No\.?|PAN(?:\s+No\.?)?|CIN|Serial|"
            r"Name\s+of\s+(?:the\s+)?(?:Noticees?|Entities?|Company|Appellant)\b.*|"
            r"Registration|Number|Address|Part\s*[-–]\s*[A-Z]|Amount|[A-Z]{2,5}\d{5,}[A-Z0-9]*)$",
            re.I,
        )
        m_ir = re.search(
            r"(?:In\s+respect\s+of\s*(?:Noticees?)?)\s*[:;,\-–—]*\s*\n([\s\S]{3,3500}?)(?:\n\s*(?:In\s+the\s+matter\s+of|BACKGROUND|FACTS|\(hereinafter|Date\s+of\s+hearing|Appearances|ORDER|____))",
            head,
            re.I,
        )
        if m_ir:
            blk = m_ir.group(1)
            numbered = re.findall(r"(?:^|\n)\s*(?:\(\d{1,3}\)|\d{1,3}[.)])\s*\n?\s*([A-Z][A-Za-z0-9 &.,()'/-]{2,95})", blk)
            if numbered:
                for n in numbered:
                    nc = _clean_party_token(_strip_pan_addr(n))
                    if nc and len(nc) >= 3 and not _sebi_hdr_noise.match(nc):
                        apps.append(nc)
            else:
                for ln in blk.splitlines():
                    s = ln.strip()
                    if not s or re.match(r"^(?:\(?PAN\b|PIN|Address|Serial|Sr\.|Sl\.|No\.|Noticee|\d+$|\d+,\s|[A-Z]{5}\d{4}[A-Z])", s, re.I):
                        continue
                    s_nopan = _strip_pan_addr(s)
                    if not s_nopan or _sebi_hdr_noise.match(s_nopan) or re.search(r"^[A-Z],\s+|\b(?:Samadhi|Road|Street|Gali|Floor|Nagar|Extension|Colony|Sector|Mumbai|Kolkata|Delhi|Bengaluru|Chennai|PIN|\d{6})\b", s_nopan, re.I):
                        continue
                    nc = _clean_party_token(s_nopan)
                    if nc and len(nc) >= 3 and not _sebi_hdr_noise.match(nc):
                        apps.append(nc)

        # 2. Inline "Order Against <X>", "Order passed in respect of <X>", "Order: <X> in the matter of"
        if not apps:
            head_flat = " ".join(lines[:28])
            for pat_inline in (
                r"(?:Adjudication\s+|Final\s+)?Order\s+(?:passed\s+)?(?:Against|in\s+respect\s+of)\s*[:;,\-–—]*\s*(.+?)\s+(?:in\s+the\s+matter\s+of\b|Page\s+\d+\s+of)",
                r"(?:Adjudication\s+|Final\s+)?Order\s*:\s*([A-Z][^:\n]{2,100}?)\s+in\s+the\s+matter\s+of\b",
                r"\bIn\s+respect\s+of\s+(.+?)\s+(?:in\s+the\s+matter\s+of\b|[-–—]+\s*in\s+the\s+matter\s+of\b)",
                r"(?:Final\s+|Adjudication\s+)?Order\s+in\s+the\s+matter\s+of\s+(?:inspection\s+of\s+|the\s+)?(.+?)(?:\s+Page\s+\d+|\n|$)",
            ):
                m = re.search(pat_inline, head_flat if "Order" in pat_inline else head, re.I)
                if m:
                    cand = _clean_party_token(_strip_pan_addr(m.group(1)))
                    if cand and len(cand) >= 3 and not _sebi_hdr_noise.match(cand) and not re.search(r"^\d+\s+entities", cand, re.I):
                        apps.append(cand)
                        break

        # 3. Extract Noticees from table/Para 1 if headline only said "36 entities" / "all"
        if not apps or re.search(r"\d+\s+entities|In\s+respect\s+of\s+all", " ".join(apps), re.I):
            for lm in re.finditer(r"Noticee(?:\s+No\.?\s*\d+)?\s*[-:]\s*([^\n]+)", head, re.I):
                c = _clean_party_token(_strip_pan_addr(lm.group(1)))
                if c and len(c) >= 3 and not _sebi_hdr_noise.match(c):
                    apps.append(c)

        # 4. Legacy pre-2013 SEBI headers ("REGULATIONS, 2003 AGAINST <X>", "IN THE CASE OF <X>", "IN THE MATTER OF <X>")
        if not apps:
            head_leg = "\n".join(lines[:45])
            m_cut = re.search(r"\n\s*(?:1\.0?\s|BACKGROUND\b|FACTS\b)", head_leg, re.I)
            if m_cut and m_cut.start() > 40:
                head_leg = head_leg[: m_cut.start()]
            for pat_leg in (
                r"\bREGULATIONS?,?\s*\d{4}[^\n]{0,60}?\bAGAINST\s+([A-Z0-9][A-Za-z0-9 &.,()'/-]{2,100}?)(?=\s+(?:IN\s+THE\s+MATTER|ON\s+\d|UNDER\s+SECTION|FOR\s+)|\.?\s*(?:\n|$))",
                r"\bIN\s+THE\s+CASE\s+OF\s*[:\-–—]?\s*(?:\n\s*)?([A-Z0-9][A-Za-z0-9 &.,()'/-]{2,100}?)(?=\s+(?:UNDER\s+SECTION|PURSUANT|IN\s+THE\s+MATTER|ON\s+\d|Page\s+\d)|\.?\s*(?:\n|$))",
                r"\bIN\s+THE\s+MATTER\s+OF\s*[:\-–—]?\s*(?:\n\s*)?([A-Z0-9][A-Za-z0-9 &.,()'/-]{2,100}?)(?=\s+(?:UNDER\s+SECTION|PURSUANT|SEBI\s+ACT|PROHIBITION|REGULATIONS|IN\s+TERMS|Page\s+\d)|\.?\s*(?:\n|$))",
            ):
                m_leg = re.search(pat_leg, head_leg, re.I)
                if m_leg:
                    cand = _clean_party_token(_strip_pan_addr(m_leg.group(1)))
                    if (
                        cand
                        and len(cand) >= 3
                        and not re.match(
                            r"^(?:SEBI\s+Act|Directions?\s+under|Section\s+\d+|Regulations?\b|Order\s+under|Securities\s+and\s+Exchange\s+Board)",
                            cand,
                            re.I,
                        )
                    ):
                        apps.append(cand)
                        break
        return _dedup_preserve(apps), []

    if fc == "cci":
        cap_lines = []
        for ln in lines[:85]:
            if re.match(r"^(?:CORAM\s*:|Order\s+under\s+Section|FINAL\s+ORDER\s*$|O\s+R\s+D\s+E\s+R\s*$|ORDER\s*$)", ln, re.I):
                break
            cap_lines.append(ln)
        head_block = "\n".join(cap_lines)

        def _split_cci_parties(raw_p: str) -> List[str]:
            # Clean bullets & quotes
            raw_p = re.sub(r"[\uf0a7\uf0b7•*]", "\n", raw_p)
            raw_p = " ".join(re.sub(r"\([^)]{0,60}\)", "", raw_p).split())
            raw_p = re.sub(r"\s*\[.*$", "", raw_p)
            parts = [p.strip() for p in re.split(r"\n+|,\s*(?=and\s+)|,\s+|;\s*|\band\b(?=\s+[A-Z])", raw_p) if p.strip()]
            cleaned_parts = [_clean_party_token(re.sub(r"^and\s+", "", p, flags=re.I)) for p in parts]
            return _dedup_preserve([p for p in cleaned_parts if len(p) > 2])

        # Combination: "Notice ... (jointly) given/filed by <Parties>" (single or bulleted block)
        m_comb = re.search(
            r"Notice\s+(?:(?:u/s|under\s+Section)\s*6\s*\(\s*2\s*\)(?:\s+of\s+the\s+Competition\s+Act,?\s*2002\s*,?\s*(?:\([“\"']?Act[”\"']?\)\s*,?\s*)?)?)?"
            r"(?:jointly\s+)?(?:given|filed)\s+by\s*:?\s*([\s\S]+?)(?:\n\s*Order\s+under|\n\s*CORAM|$)",
            head_block,
            re.I,
        )
        if m_comb:
            pts = _split_cci_parties(m_comb.group(1))
            if pts:
                return pts, []

        # Section 43A / 44 proceedings: "Proceedings against <Party> under Section 43A..."
        m_43a = re.search(r"Proceedings\s+against\s+(.+?)\s+under\s+Section\s+\d+", head_block, re.I)
        if m_43a:
            c = _clean_party_token(m_43a.group(1))
            if c:
                return [], [c]

        # Combination Paragraph-1 fallback ("received a notice ... from/given by <Parties> ...")
        m_p1 = re.search(
            r"received\s+a\s+notice[\s\S]{0,160}?(?:of\s+the\s+(?:proposed\s+)?combination,?\s*(?:given\s+by|from)|under\s+(?:sub-section\s*\(2\)\s+of\s+Section\s+6|Section\s+6\s*\(\s*2\s*\))[\s\S]{0,60}?\b(?:given\s+by|filed\s+by|from))\s+(.+?)(?:,\s*pursuant\s+to|\s+pursuant\s+to|\.\s*(?:\n|$))",
            " ".join(lines[:40]),
            re.I,
        )
        if m_p1:
            pts = _split_cci_parties(m_p1.group(1))
            if pts:
                return pts, []

        # Antitrust: Informant vs Opposite Party (incl. INFORMANT :- ... RESPONDENTS :- ... and Suo Motu In Re:)
        antitrust_head = "\n".join(lines[:45])
        infs: List[str] = []
        ops: List[str] = []
        m_inf_colon = re.search(r"\bINFORMANT\s*:?\s*[-–—]+\s*([^\n]+)", antitrust_head, re.I)
        if m_inf_colon:
            c = _clean_party_token(m_inf_colon.group(1).split(",")[0])
            if c and len(c) > 2:
                infs.append(c)
        if not infs:
            m_inre = re.search(
                r"In\s+Re\s*:?\s*(.+?)\s*(?:\.\.\.\s*Informant|\bInformant\b|\bAnd\b|\bVersus\b|\bVs\.?\b|\n\s*CORAM)",
                head_block,
                re.I | re.S,
            )
            if m_inre:
                first_line = m_inre.group(1).strip().splitlines()[0]
                c = _clean_party_token(first_line)
                if c and len(c) > 2 and "opposite party" not in c.lower():
                    infs.append(c)
        if not infs:
            m_inf2 = re.search(r"\n\s*([^\n]{3,90}?)\s*\n\s*(?:\.\.\.\s*)?Informant\b", head_block, re.I)
            if m_inf2:
                c = _clean_party_token(m_inf2.group(1))
                if c and len(c) > 2 and "case no" not in c.lower() and "date" not in c.lower():
                    infs.append(c)

        m_resp_colon = re.search(r"\bRESPONDENTS?\s*:?\s*[-–—]+\s*([^\n]+)", antitrust_head, re.I)
        if m_resp_colon:
            c = _clean_party_token(m_resp_colon.group(1).split(",")[0])
            if c and len(c) > 2:
                ops.append(c)
        if not ops:
            m_op = re.search(
                r"(?:\n\s*(?:And|Versus|Vs\.?|V/s\.?|v\.)\s*\n|information\s+against\s*:?)([\s\S]+)",
                head_block,
                re.I,
            ) or re.search(
                r"(?:Informant[^\n]*\n)([\s\S]+)",
                head_block,
                re.I,
            )
            if m_op:
                op_blk = m_op.group(1)
                for ln in op_blk.splitlines():
                    if not ln or re.match(r"^(?:And|Opposite\s+Part(?:y|ies)|CORAM|Date|\d+[a-z]*\s+Floor|SM\s+Center|[A-Z]-\d+|RESPONDENTS?\s*:-)", ln, re.I):
                        continue
                    if re.search(r"\b(?:Road|Street|Colony|Extension|Sector|Block|Nagar|Vihar|Marg|Floor|Chamber\s+No|High\s+Court|PIN|\d{6}|New\s+Delhi|Mumbai|Bangalore|Kolkata|Jaipur|Bhubaneswar|@)\b", ln, re.I):
                        continue
                    c = _clean_party_token(ln)
                    if c and len(c) > 3 and "informant" not in c.lower():
                        ops.append(c)
        if not infs or not ops:
            infs, ops = _extract_cci_legacy_parties(cap_lines, infs, ops)
        return _dedup_preserve(infs), _dedup_preserve(ops)

    return [], []


def build_h2_2(appellants: List[str], respondents: List[str], iso_date: str) -> str:
    """Build h2_2 following FORMAT.md rules: never fabricate missing dates or titles."""
    parsed_date: Optional[date] = None
    if iso_date:
        try:
            y, m, d = map(int, iso_date.split("-"))
            parsed_date = date(y, m, d)
        except Exception:
            parsed_date = None

    def _side_label(parties: List[str]) -> str:
        if not parties:
            return ""
        first = helpers.tidy_title_party(parties[0])
        if len(parties) == 1:
            return first
        if "ors" in first.lower() or "anr" in first.lower():
            return first
        return f"{first} & Ors."

    a_lbl = _side_label(appellants)
    r_lbl = _side_label(respondents)

    if not a_lbl and not r_lbl:
        return ""

    if a_lbl and r_lbl:
        if parsed_date is not None:
            return helpers.case_title(a_lbl, r_lbl, parsed_date)
        return f"{a_lbl} vs {r_lbl}"

    solo = a_lbl or r_lbl
    if not solo.lower().startswith("in re "):
        solo_in_re = f"In re {solo}"
    else:
        solo_in_re = solo

    if parsed_date is not None:
        return helpers.case_title(solo_in_re, "", parsed_date)
    return solo_in_re


def _clean_member_name(name: str) -> str:
    s = re.sub(r"[()\[\]]", " ", name or "")
    s = re.sub(
        r"(?<![A-Za-z])(?:Hon['’]?ble\s*(?:Mr\.?|Mrs\.?|Ms\.?|Dr\.?|Shri\.?|Smt\.?|Justice)?|Justice|Retd\.?|Lt\.?\s*Gen\.?|Maj\.?\s*Gen\.?|Air\s+Marshal|Brig\.?|Col\.?|"
        r"Mr\.?|Mrs\.?|Ms\.?|Shri\.?|Smt\.?|Dr\.?|Prof\.?|"
        r"Acting\s+Chairman|Chairman|Chairperson|Whole\s+Time\s+Member|Adjudicating\s+Officer|"
        r"Judicial\s+Member|Technical\s+Member|Expert\s+Member|"
        r"Member(?:\s*-\s*\d+/MahaRERA|\s*\([A-Z]\))?|Registrar(?:\s*-?\s*in\s*-?\s*Charge)?|J\.?)(?=$|[\s,;:])",
        " ",
        s,
        flags=re.I,
    )
    s = re.sub(r"[:,\-.]+$", "", re.sub(r"^[.,\s:]+", "", re.sub(r"\s+", " ", s))).strip()
    if s.isupper() and len(s) > 4:
        s = " ".join(w if len(w) <= 2 else w.title() for w in s.split())
    return s


def extract_bench_and_author(folder_code: str, actual_body: str, cleaned: str, hints: dict) -> Tuple[List[str], str]:
    """Extract clean bench member list and explicit author (if stated/single-member)."""
    fc = (folder_code or "").lower()
    tail = "\n".join(cleaned.splitlines()[-45:])
    head = "\n".join(cleaned.splitlines()[:45])
    bench: List[str] = []
    author = ""

    if fc == "atfp":
        # Check CORAM section (even after 160-appeal multi-line captions)
        m_coram = re.search(
            r"CORAM\s*:?\s*([\s\S]{10,700}?)(?:\n\s*(?:FINAL\s+ORDER|INTERIM\s+ORDER|ORDER|JUDG(?:E)?MENT|\d{1,2}\.\d{1,2}\.\d{4}))",
            cleaned[:60000],
            re.I,
        )
        if m_coram:
            for ln in m_coram.group(1).splitlines():
                s = ln.strip()
                if not s or re.match(r"^[:\-]+$|^(?:ACTING\s+)?CHAIR(?:MAN|PERSON)$|^MEMBER$", s, re.I):
                    continue
                if len(s) > 65 or len(s.split()) > 8 or re.match(r"^\d+\.\s", s) or re.search(r"\b(?:so\s+far|the\s+present\s+case|complaint\s+refers|it\s+is)\b|[.;]$", s, re.I):
                    break
                if "registrar" in s.lower() or re.match(r"^(?:FPA|MP|DNO|DIARY)[-/]", s, re.I):
                    continue
                cand = _clean_member_name(s.split(":")[0])
                if len(cand) >= 4:
                    bench.append(cand)
        if not bench:
            for m in re.finditer(r"\(([^()\n]{4,50})\)\s*\n\s*(?:Acting\s+)?(?:Chairman|Chairperson|Member)\b", tail, re.I):
                cand = _clean_member_name(m.group(1))
                if len(cand) >= 4 and "registrar" not in cand.lower():
                    bench.append(cand)
        m_auth = re.search(r"(?:Dictated|Authored|Pronounced)\s+by\s*:?\s*([^\n]+)", tail, re.I)
        if m_auth:
            author = _clean_member_name(m_auth.group(1))
        return _dedup_preserve(bench), author

    if fc == "rera":
        for m in re.finditer(r"CORAM\s*:?\s*([^\n]+)", head, re.I):
            cand = _clean_member_name(m.group(1).split(",")[0])
            if len(cand) >= 4:
                bench.append(cand)
        if not bench:
            for m in re.finditer(r"\(([^()\n]{4,45})\)\s*\n\s*Member", tail, re.I):
                cand = _clean_member_name(m.group(1))
                if len(cand) >= 4:
                    bench.append(cand)
        if not bench and hints.get("dsig", {}).get("signer"):
            cand = _clean_member_name(hints["dsig"]["signer"])
            if len(cand) >= 4:
                bench.append(cand)
        bench = _dedup_preserve(bench)
        if len(bench) == 1:
            author = bench[0]
        return bench, author

    if fc in ("sat", "sebi"):
        if actual_body == "SEBI":
            for m in re.finditer(
                r"(?:^|\n)\s*(?:DATE\s*:[^\n]*\s+|Sd/-\s*\n\s*|-?Sd-?\s*\n\s*)?"
                r"([A-Z][A-Za-z.\s]{3,42}?)\s*\n"
                r"(?:\s*(?:Date|DATE|Place|PLACE)\s*:?[^\n]*\n\s*)*"
                r"(?:\s*Mumbai\s*\n\s*)?"
                r"(?:Place\s*:?\s*Mumbai\s+)?(?:ADJUDICATING\s+OFFICER|WHOLE\s+TIME\s+MEMBER)\b",
                tail,
                re.I,
            ):
                cand = _clean_member_name(m.group(1))
                if len(cand) >= 3 and not re.search(r"securities and exchange|\bdate\b|\bplace\b|\bmumbai\b|adjudication", cand, re.I):
                    bench.append(cand)
            if not bench and hints.get("dsig", {}).get("signer"):
                cand = _clean_member_name(hints["dsig"]["signer"])
                if len(cand) >= 3:
                    bench.append(cand)
            bench = _dedup_preserve(bench)
            if len(bench) == 1:
                author = bench[0]
            return bench, author

    if fc == "tdsat":
        m_bef = re.search(r"BEFORE\s*:\s*([\s\S]{10,400}?)\n\s*(?:For\s+Petitioner|ORDER|JUDG(?:E)?MENT|\d+\.)", cleaned[:4500], re.I)
        if m_bef:
            for ln in m_bef.group(1).splitlines():
                if re.search(r"CHAIRPERSON|CHAIRMAN|MEMBER", ln, re.I):
                    cand = _clean_member_name(ln.split(",")[0])
                    if len(cand) >= 4:
                        bench.append(cand)
        if not bench:
            for m in re.finditer(r"[\(\[]\s*([^\(\)\[\]\n]{4,45}?)\s*[\)\]]\s*\n\s*(?:Chairperson|Chairman|Member)\b", tail, re.I):
                cand = _clean_member_name(m.group(1))
                if len(cand) >= 4:
                    bench.append(cand)
        bench = _dedup_preserve(bench)
        if len(bench) == 1:
            author = bench[0]
        return bench, author

    if fc == "cci":
        # Check CORAM block near top first
        m_coram = re.search(r"CORAM\s*:?\s*([\s\S]{10,500}?)(?:Order\s+under\s+Section|FINAL\s+ORDER|\n\s*1\.)", cleaned[:4500], re.I)
        if m_coram:
            for ln in m_coram.group(1).splitlines():
                s = ln.strip()
                if re.match(r"^(?:Appearances?|Legal\s+Representatives?|For\s+the|Order\s+under)\b", s, re.I):
                    break
                if not s or re.match(r"^(?:Chairperson|Chairman|Member)$", s, re.I):
                    continue
                if re.match(r"^(?:Case\s+No|C-\d{4}|Ref\.|C\.\s*No\.|Page\s+\d+|Present\s*:|Fair\s+Competition|For\s+Greater\s+Good)", s, re.I):
                    continue
                cand = _clean_member_name(s)
                if len(cand) >= 4 and not re.search(r"fair\s+competition|for\s+greater\s+good", cand, re.I):
                    bench.append(cand)
        if not bench:
            for m in re.finditer(r"\(([^()\n]{4,45})\)\s*(?:\n\s*)?(?:Member|Chairperson)\b", tail, re.I):
                raw_m = m.group(1).strip()
                if re.search(r"assistant\s+director|office\s+manager|\d{3,}", raw_m, re.I):
                    continue
                cand = _clean_member_name(raw_m)
                if len(cand) >= 4 and sum(c.isalpha() for c in cand) >= 4:
                    bench.append(cand)
        if not bench:
            # Handle unparenthesized signature names just above Member
            for m in re.finditer(r"(?:^|\n)\s*(?:\(?[Ss]d/-\)?\s*\n\s*)?([A-Z][a-z]+(?:\s+[A-Z]\.?\s*|\s+[A-Z][a-z]+){1,3})\s*\n\s*(?:Member|Chairperson)\b", tail):
                cand = _clean_member_name(m.group(1))
                if len(cand) >= 4:
                    bench.append(cand)
        return _dedup_preserve(bench), ""

    return [], ""


def extract_outcome(folder_code: str, order_type: Optional[str], cleaned: str) -> str:
    """Extract conservative outcome tag ('allowed', 'partly allowed', 'dismissed', 'remanded', or '')."""
    if not order_type:
        return ""
    if order_type == "interim":
        # Interim orders rarely represent final allowed/dismissed outcomes unless explicitly stated
        tail = cleaned[-1800:].lower()
        if "preliminary issue" in tail or "pending final disposal" in tail or "made absolute" in tail:
            return ""
    tail = re.sub(r"Digitally\s+signed\s+by[\s\S]*$", "", cleaned[-3000:], flags=re.I).lower()
    fc = (folder_code or "").lower()

    if re.search(r"\bremand(?:ed|s|ing)?\b|\bremit\s+(?:the\s+)?(?:matter|case|issue|appeal)\s+(?:back|for\s+fresh|for\s+de\s+novo)", tail):
        return "remanded"
    if re.search(r"partly\s+allow|allow(?:ed|s)?\s+in\s+part|penalty\s+(?:is\s+)?reduced", tail):
        return "partly allowed"
    if fc == "cci":
        if re.search(r"approves\s+the\s+(?:proposed\s+)?combination\s+under\s+(?:sub-section\s*\(1\)\s+of\s+)?section\s+31", tail):
            return "allowed"
        if re.search(r"ordered\s+to\s+be\s+closed|closed\s+forthwith|no\s+prima\s+facie\s+case", tail):
            return "dismissed"
        if re.search(r"impos(?:e|ed)\s+a?\s*penalty|cease\s+and\s+desist", tail):
            return "allowed"
    if fc in ("sat", "sebi"):
        if re.search(r"dispose\s+of\s+.*?\s+without\s+(?:imposing\s+)?any\s+(?:monetary\s+)?penalty|not\s+established|exonerate|no\s+further\s+directions", tail):
            return "dismissed"
        if re.search(r"impos(?:e|ed)\s+.*?\s*penalty|hereby\s+direct|restrain(?:ed|s)?\s+from\s+accessing|debar", tail):
            return "allowed"
    if re.search(r"\b(?:appeal|appeals|petition|petitions|application|complaint|complaints)\s+(?:is|are|stands?)\s+(?:hereby\s+)?allowed\b|set\s+aside|quashed", tail):
        return "allowed"
    if re.search(r"\b(?:appeal|appeals|petition|petitions|application|complaint|complaints)\s+(?:is|are|stands?)\s+(?:hereby\s+)?(?:dismissed|rejected)\b", tail):
        return "dismissed"
    if fc == "rera" and re.search(r"directed\s+to\s+(?:refund|pay|hand\s+over|execute)|allowed\s+the\s+complaint", tail):
        return "partly allowed"
    return ""


def extract_citations(cleaned: str) -> List[str]:
    """Extract reported case citations and principal statutes cited in text."""
    cites: List[str] = []
    # Reported citations
    for m in re.finditer(
        r"\(\s*\d{4}\s*\)\s*\d{1,2}\s+SCC\s+\d+|"
        r"\d{4}\s+SCC\s+OnLine\s+[A-Z]+\s+\d+|"
        r"AIR\s+\d{4}\s+(?:SC|[A-Z][a-z]+)\s+\d+",
        cleaned,
    ):
        cites.append(re.sub(r"\s+", " ", m.group(0)).strip())
    # Key tribunal statutes
    cleaned_low = cleaned.lower()
    for stat in (
        "Prevention of Money Laundering Act",
        "Foreign Exchange Management Act",
        "SAFEMA",
        "Prohibition of Benami Property Transactions Act",
        "Competition Act, 2002",
        "Real Estate (Regulation and Development) Act, 2016",
        "SEBI Act, 1992",
        "PFUTP Regulations",
        "LODR Regulations",
        "PIT Regulations",
        "TRAI Act, 1997",
    ):
        if stat.lower() in cleaned_low:
            cites.append(stat)
    return _dedup_preserve(cites)[:25]


# Strict PoSH / sexual-offence detector avoiding false hits ("posh area", "Austrian Commercial Code Section 376", "Vishaka Pankaj")
_RE_POSH_STRICT = re.compile(
    r"Sexual\s+Harassment\s+of\s+Women\s+at\s+Workplace|"
    r"\bPOSH\b(?=\s+(?:Act|Policy|Complaint|Committee|Rules|Inquiry))|"
    r"Protection\s+of\s+Children\s+from\s+Sexual\s+Offences|\bPOCSO\b|"
    r"\bBNS\s+(?:Section\s+)?(?:6[3-9]|7[0-9])\b|"
    r"Internal\s+Complaints?\s+Committee[^\n]{0,120}sexual\s+harassment|"
    r"Section\s+(?:354[A-D]?|376[A-E]?|509)\b(?![^\n]{0,40}Commercial\s+Code)(?=[^\n]{0,120}(?:IPC|Indian\s+Penal\s+Code|modesty|rape|sexual))|"
    r"Vishaka\s+(?:guidelines|v\.\s*State\s+of\s+Rajasthan)",
)


def check_and_anonymise_victim(
    cleaned: str,
    appellants: List[str],
    respondents: List[str],
) -> Tuple[str, List[str], List[str], dict]:
    """Detect sexual-offence / PoSH matters strictly and redact identifiable victim names if present."""
    m = _RE_POSH_STRICT.search(cleaned or "")
    if not m:
        return (
            cleaned,
            appellants,
            respondents,
            {"is_sensitive": False, "reason": "no sexual-offence or PoSH workplace-harassment context"},
        )

    # Redact complainant/victim names when proceeding is triggered
    redacted_entities: List[str] = []
    out_text = cleaned
    new_apps = []
    for a in appellants:
        if len(a) >= 3 and not re.search(r"\b(?:Ltd|Limited|LLP|Pvt|Bank|Corporation|Union|State|Authority)\b", a, re.I):
            redacted_entities.append(a)
            out_text = re.sub(re.escape(a), "[COMPLAINANT/VICTIM REDACTED]", out_text, flags=re.I)
            new_apps.append("[COMPLAINANT/VICTIM REDACTED]")
        else:
            new_apps.append(a)

    return (
        out_text,
        new_apps,
        respondents,
        {
            "is_sensitive": True,
            "reason": f"Matched PoSH/sexual-offence context: {m.group(0)}",
            "anonymised_entities": redacted_entities,
        },
    )
