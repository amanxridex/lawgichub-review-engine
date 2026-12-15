"""Shared provision normalization, statutory text cleaning, and text comparison utilities."""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Tuple

ORDINAL_TO_NUM: Dict[str, int] = {
    "first": 1, "second": 2, "third": 3, "fourth": 4,
    "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8,
    "ninth": 9, "tenth": 10, "eleventh": 11, "twelfth": 12,
    "thirteenth": 13, "fourteenth": 14, "fifteenth": 15, "sixteenth": 16,
}

NUM_TO_ROMAN: Dict[int, str] = {
    1: "I", 2: "II", 3: "III", 4: "IV", 5: "V", 6: "VI", 7: "VII", 8: "VIII",
    9: "IX", 10: "X", 11: "XI", 12: "XII", 13: "XIII", 14: "XIV", 15: "XV", 16: "XVI",
}

ROMAN_TO_NUM: Dict[str, int] = {v: k for k, v in NUM_TO_ROMAN.items()}

NUM_TO_ORDINAL: Dict[int, str] = {
    1: "First Schedule", 2: "Second Schedule", 3: "Third Schedule", 4: "Fourth Schedule",
    5: "Fifth Schedule", 6: "Sixth Schedule", 7: "Seventh Schedule", 8: "Eighth Schedule",
    9: "Ninth Schedule", 10: "Tenth Schedule", 11: "Eleventh Schedule", 12: "Twelfth Schedule",
    13: "Thirteenth Schedule", 14: "Fourteenth Schedule", 15: "Fifteenth Schedule", 16: "Sixteenth Schedule",
}

STOPWORDS = {
    "the", "and", "of", "to", "in", "for", "or", "by", "on", "with", "an", "a", "be",
    "as", "any", "such", "under", "this", "act", "section", "sections", "referred",
    "person", "income", "tax", "shall", "may", "made", "from", "that", "which", "not",
    "where", "other", "than", "has", "have", "had", "been", "being", "its", "his",
    "her", "their", "sub", "clause", "provided", "provisions", "provision", "means",
    "cases", "case", "respect", "certain", "specified", "purposes", "purpose",
}

SYNONYM_PATTERNS: List[Tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b(?:assessment\s+year|previous\s+year)\b", re.I), "tax year"),
    (re.compile(r"\bregistered\s+non-?profit\s+organi[sz]ation\b", re.I), "trust institution"),
    (re.compile(r"\bnon-?profit\s+organi[sz]ation\b", re.I), "trust institution"),
    (re.compile(r"\bassessees?\b", re.I), "person"),
    (re.compile(r"\birrespective\s+of\b", re.I), "notwithstanding"),
    (re.compile(r"\bper\s+cent\.?", re.I), "%"),
    (re.compile(r"\bone\s+hundred\s+and\s+fifty\s+thousand\s+rupees\b", re.I), "150000"),
    (re.compile(r"\bone\s+thousand\s+rupees\b", re.I), "1000"),
    (re.compile(r"\bfive\s+thousand\s+rupees\b", re.I), "5000"),
    (re.compile(r"\bfifty\s+thousand\s+rupees\b", re.I), "50000"),
    (re.compile(r"\bfive\s+lakh\s+rupees\b", re.I), "500000"),
    (re.compile(r"₹|`", re.I), "rs "),
]

_WORD_NUM_RE = re.compile(r"\b\d+(?:\.\d+)?%?\b|[a-z]{3,}", re.I)


def canon_base_key(raw: str) -> str:
    """
    Return canonical uppercase comparison key for a section/schedule identifier:
      - Schedules -> 'SCH_1' .. 'SCH_16'
      - Sections  -> '80IA', '115BBE', '234I', '354A', '10'
    """
    s = (raw or "").strip()
    if not s or s.startswith("-"):
        return ""
    m_ord = re.match(
        r"^(?:the\s+)?(first|second|third|fourth|fifth|sixth|seventh|eighth|"
        r"ninth|tenth|eleventh|twelfth|thirteenth|fourteenth|fifteenth|sixteenth)\s+schedule\b",
        s,
        re.I,
    )
    if m_ord:
        return f"SCH_{ORDINAL_TO_NUM[m_ord.group(1).lower()]}"
    m_sch = re.match(r"^(?:the\s+)?schedule[-\s]*([ivx]+|\d+)\b", s, re.I)
    if m_sch:
        tok = m_sch.group(1).upper()
        if tok.isdigit():
            return f"SCH_{int(tok)}"
        if tok in ROMAN_TO_NUM:
            return f"SCH_{ROMAN_TO_NUM[tok]}"

    head = re.split(r"\s+[-–:]\s+|\s+(?=[A-Z\"“\[])", s, maxsplit=1)[0].strip()
    base = head.split("(", 1)[0].strip()
    base = re.sub(r"[-.\s]+", "", base).upper()
    if re.match(r"^\d+[A-Z]*$", base):
        return base
    return ""


def format_printed_schedule(canon_sch: str, act_year: int) -> str:
    """Render 'SCH_11' as printed in that Act ('Schedule XI' for 2025, 'Eleventh Schedule' for 1961)."""
    if not canon_sch.startswith("SCH_"):
        return canon_sch
    num = int(canon_sch.split("_", 1)[1])
    if act_year == 1961:
        return NUM_TO_ORDINAL.get(num, f"Schedule {num}")
    return f"Schedule {NUM_TO_ROMAN.get(num, str(num))}"


def _extract_top_level_paren_groups(text: str) -> List[str]:
    """Extract balanced outer `(...)` groups without truncating nested parens like `(Explanation (Unnumbered 2))`."""
    groups: List[str] = []
    depth = 0
    start = -1
    for i, ch in enumerate(text):
        if ch == "(":
            if depth == 0:
                start = i
            depth += 1
        elif ch == ")" and depth > 0:
            depth -= 1
            if depth == 0 and start >= 0:
                groups.append(text[start : i + 1])
                start = -1
    return groups


def _is_part_paren_group(inner_lower: str) -> bool:
    """Return True when a parenthesized qualifier inside a statutory reference denotes a `part` descriptor."""
    low = inner_lower.strip()
    if any(
        k in low
        for k in (
            "proviso",
            "explanation",
            "table",
            "illustration",
            "sl. no",
            "sl no",
            "s. no",
            "s.no",
            "limb:",
            "branch:",
            "col.",
        )
    ):
        return True
    return low.startswith(("note ", "part ", "where")) or low in ("where,—", "where,-")


def parse_cbdt_ref(title: str, act_year: int) -> Optional[Dict[str, Optional[str]]]:
    """
    Parse a CBDT table/API title into `{section, sub, part, canon_key, heading}`
    preserving printed numbering like `'80-IA'`, `'80CCD'`, `'10'`, `'Schedule II'`.
    """
    s = (title or "").replace("\xa0", " ").strip()
    s = re.sub(r"\(\(+", "(", s).rstrip("}")
    if not s or s.startswith("-") or s.lower() in ("omitted", "n.a.", "new"):
        return None

    ckey = canon_base_key(s)
    if not ckey:
        return None

    part: Optional[str] = None
    sub: Optional[str] = None
    heading = ""

    if ckey.startswith("SCH_"):
        section = format_printed_schedule(ckey, act_year)
        parts_sch = re.split(r"\s+(?:[-–:]\s+)|(?<=[\d\)])\s*[:–-]\s+", s, maxsplit=1)
        prefix_sch = parts_sch[0].strip()
        heading = parts_sch[1].strip() if len(parts_sch) > 1 else ""

        part_tokens: List[str] = []
        clean_sch_tail = re.sub(
            r"^(?:Schedule[-\s]+[IVX0-9]+|(?:First|Second|Third|Fourth|Fifth|Sixth|Seventh|Eighth|Ninth|Tenth|Eleventh|Twelfth|Thirteenth|Fourteenth)\s+Schedule)\s*",
            "",
            prefix_sch,
            flags=re.I,
        ).strip()
        for m_pr in _extract_top_level_paren_groups(clean_sch_tail):
            inner = m_pr[1:-1].strip()
            if _is_part_paren_group(inner.lower()):
                # Split semicolon-joined compound parts cleanly while normalizing `S. No.` -> `Sl. No.`
                for seg in inner.split(";"):
                    seg_s = re.sub(r"\bTable\s*:\s*S\.?l?\.?\s*No\.?\s*", "Table: Sl. No. ", seg.strip(), flags=re.I)
                    seg_s = re.sub(r"\bS\.?l?\.?\s*No\.?\s*", "Sl. No. ", seg_s, flags=re.I) if "table" in seg_s.lower() else seg_s
                    if seg_s:
                        part_tokens.append(seg_s)
                clean_sch_tail = clean_sch_tail.replace(m_pr, "", 1)
        m_part = re.search(r"\b(Part\s+[A-Z])\b", prefix_sch, re.I)
        if m_part:
            if not any(p.lower().startswith("part ") for p in part_tokens):
                part_tokens.insert(0, f"Part {m_part.group(1).split()[-1].upper()}")
            clean_sch_tail = re.sub(r"\bPart\s+[A-Z]\b", "", clean_sch_tail, flags=re.I)
        m_tab = re.search(r"Table\s*:\s*S\.?l?\.?\s*No\.?\s*([0-9A-Za-z.]+(?:\([^)]+\))?)", prefix_sch, re.I)
        if m_tab and not any("table:" in p.lower() for p in part_tokens):
            part_tokens.append(f"Table: Sl. No. {m_tab.group(1).strip()}")
        if part_tokens:
            part = "; ".join(part_tokens)

        clean_sch_tail = clean_sch_tail.strip()
        m_row_only = re.match(r"^\(\s*([0-9]+[A-Z]?)\s*\)$", clean_sch_tail, re.I)
        if act_year == 2025 and ckey in ("SCH_2", "SCH_3", "SCH_4", "SCH_5", "SCH_6", "SCH_7") and m_row_only and not part:
            part = f"Table: Sl. No. {m_row_only.group(1)}"
        elif clean_sch_tail:
            sub = "".join(_extract_top_level_paren_groups(clean_sch_tail)) or clean_sch_tail
        return {"section": section, "sub": sub, "part": part, "canon_key": ckey, "heading": heading}

    # Split printed prefix token from title suffix
    parts = re.split(r"\s+(?:[-–:]\s+)|(?<=[\d\)\]])\s*[:–-]\s+", s, maxsplit=1)
    prefix = parts[0].strip()
    heading = parts[1].strip() if len(parts) > 1 else ""

    m_sec = re.match(r"^(\d+(?:-[A-Z]+|[A-Z]+(?:-[A-Z]+)?)?)\s*(.*)$", prefix, re.I)
    if not m_sec:
        return {"section": ckey, "sub": None, "part": None, "canon_key": ckey, "heading": heading}

    printed_sec = m_sec.group(1).strip()
    # Preserve upper suffix while retaining printed hyphen (e.g. '80-IA', '115V-I', '115V-O', '234-I')
    if "-" in printed_sec:
        printed_sec = printed_sec.upper()
    else:
        m_sp = re.match(r"^(\d+)([a-z]+)$", printed_sec, re.I)
        if m_sp:
            printed_sec = f"{m_sp.group(1)}{m_sp.group(2).upper()}"

    tail = m_sec.group(2).strip()
    while tail.endswith("]") and tail.count("]") > tail.count("["):
        tail = tail[:-1].strip()
    if tail:
        # Collapse CBDT `(Explanation)(3B)` / `Explanation (2)` into `(Explanation 3B)` before splitting `sub` vs `part`
        tail = re.sub(r"\(?(Explanation|Proviso)\)?\s*\(([0-9]+[A-Z]?)\)", r"(\1 \2)", tail, flags=re.I)
        part_tokens: List[str] = []
        clean_tail = tail
        # Extract bracketed [Table: ...] cleanly without truncating inner `(i)`, plus parenthesized (Table: ...)
        for m_tab in re.finditer(r"\[\s*(Table\s*:[^\]]+)\]|(\(\s*Table\s*:(?:[^()]|\([^)]*\))+\))", tail, flags=re.I):
            raw_tab = m_tab.group(1) if m_tab.group(1) is not None else m_tab.group(2)[1:-1]
            tab_txt = re.sub(r"\bTable\s*:\s*S[l.]?\s*No\.?\s*", "Table: Sl. No. ", raw_tab, flags=re.I)
            tab_txt = re.sub(r"\s+", " ", tab_txt).strip()
            part_tokens.append(tab_txt)
            clean_tail = clean_tail.replace(m_tab.group(0), "", 1)
        for pr in _extract_top_level_paren_groups(clean_tail):
            inner = pr[1:-1].strip()
            if _is_part_paren_group(inner.lower()):
                part_tokens.append(inner)
                clean_tail = clean_tail.replace(pr, "", 1)
        clean_tail = re.sub(r"\s+", " ", clean_tail).strip(" ,;-[]")
        if clean_tail:
            # Preserve readable separators for multi-clause titles like "(15)(iii), (iv)(c) to (iv)(f)"
            if any(sep in clean_tail.lower() for sep in (",", "&", " to ", " and ", " or ")):
                sub = clean_tail
            else:
                sub = "".join(_extract_top_level_paren_groups(clean_tail)) or clean_tail
        if part_tokens:
            part = "; ".join(part_tokens)

    return {"section": printed_sec, "sub": sub, "part": part, "canon_key": ckey, "heading": heading}


_FN_HEADER_RE = re.compile(
    r"^(?:\d+[a-z]{0,2}\.\s+(?:Ins\.|Subs?\.|Substituted|Omitted|Omtt\.|Inserted|Added|Re-?numbered|"
    r"Words|Word|Brackets|Figure|Figures|Expression|Clause|Clauses|Sub-clause|Sub-clauses|"
    r"Sub-section|Sub-sections|Item|Items|Section|Sections|Proviso|Explanation|See|Earlier|Reinserted|Modified|"
    r"For\s+the\s+words|The\s+words)\b"
    r"|(?:\d{1,2}-\d{1,2}-\d{4}\.?\s+)?Prior\s+to\s+(?:its|their)\s+(?:substitution|omission|amendment|insertion)\b"
    r"|Note\s+\d+\s*:\s+(?:Ins\.|Subs?\.|Omitted|Inserted))",
    re.I,
)


def extract_clean_lines(raw_text: str) -> Tuple[List[str], List[str], List[str], List[str]]:
    """
    Separate scraper prefixes, page/part markers, leaked next-chapter trailers,
    and editorial amendment footnotes cleanly from operative statutory lines.

    Returns `(clean_lines, editorial_note_lines, part_locators, leaked_chapters)`.
    """
    raw = (raw_text or "").replace("\xa0", " ").replace("\r\n", "\n")
    part_locators: List[str] = []
    for m_p in re.finditer(r"PART:\s*(\d+/\d+)", raw):
        tag = f"PART {m_p.group(1)}"
        if tag not in part_locators:
            part_locators.append(tag)

    raw = re.sub(r"^(?:\|\s*PART:\s*\d+/\d+\]\s*|\]\s*)", "", raw)
    raw = re.sub(r"\[ACT:[^\]]+\]", "", raw)
    raw = re.sub(r"\|\s*PART:\s*\d+/\d+\]", "", raw)

    raw_lines = raw.splitlines()
    body_lines: List[str] = []
    note_lines: List[str] = []
    leaked_chapters: List[str] = []

    in_end_notes = False
    in_fn_hdr = False
    fn_buf = ""
    in_prior_block = False
    fn_open_quote = ""

    def _is_closing_quote(line_s: str, qchar: str) -> bool:
        if qchar == "“" and (line_s.endswith("”") or line_s.endswith(".”") or line_s.endswith(";") or line_s.endswith('."')) and "”" in line_s[-4:]:
            return True
        if qchar == "‘" and "’" in line_s[-4:]:
            return True
        return line_s.endswith(("”", '"', ".”", '."', ";”", "’"))

    for idx_r, ln in enumerate(raw_lines):
        s = ln.strip()
        if not s:
            if not in_prior_block and not (in_fn_hdr and fn_buf and not fn_buf.endswith((".", "]"))):
                in_fn_hdr = False
                fn_buf = ""
            continue
        # Handle `(Contd. from page N)` page-continuation banners: if closing quote `”` follows without opening `“`, strip continued footnote block
        if re.match(r"^\(Contd\.\s+from\s+page\s+\d+\)$", s, re.I):
            has_unmatched_close = False
            saw_open_q = False
            for j in range(idx_r + 1, min(len(raw_lines), idx_r + 16)):
                nxt_s = raw_lines[j].strip()
                if not nxt_s or nxt_s.startswith("[ACT:"):
                    continue
                if "“" in nxt_s or re.match(r"^(?:TABLE\b|Sl\.\s*No\.?)", nxt_s, re.I):
                    break
                if "”" in nxt_s:
                    has_unmatched_close = not saw_open_q
                    break
            note_lines.append(ln)
            if has_unmatched_close:
                in_prior_block = True
                fn_open_quote = "“"
            continue
        if in_end_notes:
            # Recover embedded omitted 1961 sections concatenated AFTER trailing `Notes:` block (e.g. s. 194L at end of s. 194K)
            if re.match(r"^\s*\d+[A-Z-]*\.\s*(?:to\s+\d+[A-Z-]*\.\s*)?\[(?:Omitted|Repealed|\*{3})", s, re.I):
                if note_lines and len(note_lines[-1].strip()) < 140 and not re.match(r"^Note\s+\d+\s*:", note_lines[-1].strip(), re.I):
                    hdr_ln = note_lines.pop()
                    if hdr_ln.strip():
                        body_lines.append(hdr_ln)
                in_end_notes = False
                body_lines.append(ln)
                continue
            note_lines.append(ln)
            continue
        if re.match(r"^Notes?:\s*$", s, re.I):
            in_end_notes = True
            note_lines.append(ln)
            continue
        if in_fn_hdr:
            note_lines.append(ln)
            fn_buf = (fn_buf + " " + s).strip()
            if "read as under" in fn_buf.lower() or "read as follows" in fn_buf.lower():
                in_fn_hdr = False
                fn_buf = ""
                in_prior_block = True
                fn_open_quote = ""
                continue
            if re.search(r"(?:w\.e\.f\.|ibid\.|Act,?\s*\d{4}|Ordinance,?\s*\d{4})", s, re.I) and s.endswith((".", "]")):
                in_fn_hdr = False
                fn_buf = ""
            elif len(s) < 60 and re.match(r"^(?:19|20)\d{2}\s*[.\])]*$", s):
                in_fn_hdr = False
                fn_buf = ""
            elif not _FN_HEADER_RE.match(s) and re.match(r"^(?:\(\s*[a-z0-9]+\s*\)|Sl\.\s*No\.|S\.\s*No\.|TABLE\b|\d+\.\s+[A-Z])", s, re.I):
                in_fn_hdr = False
                fn_buf = ""
                body_lines.append(ln)
                note_lines.pop()
            elif _FN_HEADER_RE.match(s):
                fn_buf = s
                low_s = s.lower()
                if "read as under" in low_s or "read as follows" in low_s:
                    in_fn_hdr = False
                    fn_buf = ""
                    in_prior_block = True
                    fn_open_quote = ""
                elif re.search(r"(?:w\.e\.f\.|ibid\.|Act,?\s*\d{4}|Ordinance,?\s*\d{4})", s, re.I) and s.endswith((".", "]")):
                    in_fn_hdr = False
                    fn_buf = ""
            continue
        if in_prior_block:
            note_lines.append(ln)
            if not fn_open_quote:
                if s.startswith("“"):
                    fn_open_quote = "“"
                elif s.startswith("‘"):
                    fn_open_quote = "‘"
            # Guard against multi-line prior quote swallowing next non-quoted table/clause only after quote closes
            if _is_closing_quote(s, fn_open_quote):
                in_prior_block = False
                fn_open_quote = ""
            elif not fn_open_quote and re.match(r"^(?:Sl\.\s*No\.|TABLE\b)", s, re.I):
                in_prior_block = False
                body_lines.append(ln)
                note_lines.pop()
            continue
        if _FN_HEADER_RE.match(s):
            note_lines.append(ln)
            low_s = s.lower()
            if "read as under" in low_s or "read as follows" in low_s:
                in_prior_block = True
                fn_open_quote = ""
            elif not (re.search(r"(?:w\.e\.f\.|ibid\.|Act,?\s*\d{4}|Ordinance,?\s*\d{4})", s, re.I) and s.endswith((".", "]"))):
                # Continuation of wrapped footnote citation on next line(s) — preserve `fn_buf` so `read\nas under :` still triggers!
                if re.search(r"\b(?:Substituted|Omitted|Inserted|Words|Sub-section|Clauses?|Item|Prior to|for\s+[\"“‘])\b", s, re.I) and not s.endswith((".", "]")):
                    in_fn_hdr = True
                    fn_buf = s
                elif "w.e.f." in low_s and not re.search(r"\d{4}\s*[.\]]*$", s):
                    in_fn_hdr = True
                    fn_buf = s
            continue
        body_lines.append(ln)

    # Strip trailing Chapter headings & sub-chapter headers (e.g. 'CHAPTER III / INCOMES... / A.—General')
    # that extract.sqlite attached to the bottom of the preceding section
    for idx_ch, ln in enumerate(body_lines):
        if idx_ch >= 1 and re.match(r"^CHAPTER\s+[IVXLCDM]+(?:-[A-Z]+|[A-Z])?(?:\s|$)", ln.strip()):
            # Preserve inline references like 'CHAPTER III ...' only if sentence continues cleanly lowercase;
            # standalone CHAPTER headings start a new next-section trailer block
            tail_cand = body_lines[idx_ch:]
            if re.match(r"^CHAPTER\s+[IVXLCDM]+(?:-[A-Z]+|[A-Z])?\s*(?:[-–:].*)?$", ln.strip()) and len(tail_cand) <= 18:
                leaked_chapters = [x.strip() for x in tail_cand]
                body_lines = body_lines[:idx_ch]
                break
    # Also strip standalone trailing sub-heading 'B.—...' / '[Chapter VI-B... omitted...]' left right before next section
    while body_lines and re.match(r"^(?:[A-Z]{1,2}\.—[^\n]+|\[Chapter\s+[IVXLCDM]+[^\]]*\])$", body_lines[-1].strip(), re.I):
        leaked_chapters.insert(0, body_lines.pop().strip())

    return body_lines, note_lines, part_locators, leaked_chapters


def clean_statute_text(raw_text: str) -> Tuple[str, str]:
    """
    Separate scraper prefixes and trailing/inline editorial amendment notes from legislative body.

    Returns `(clean_body, editorial_notes)`.
    """
    body_lines, note_lines, _parts, _chaps = extract_clean_lines(raw_text)
    body = re.sub(r"\s+", " ", "\n".join(body_lines)).strip()
    notes = re.sub(r"\s+", " ", "\n".join(note_lines)).strip()
    return body, notes


def _find_clause_anchor(text: str, tok: str, min_pos: int = 0) -> Optional[int]:
    """Locate standalone clause marker `(<tok>)` skipping inline cross-references & enumerations."""
    esc = re.escape(tok)
    matches = list(re.finditer(rf"(?:^|[\s\[])\(\s*{esc}\s*\)", text[min_pos:]))
    for m in matches:
        abs_start = min_pos + m.start()
        prefix = re.sub(r"\s+", " ", text[max(0, abs_start - 48) : abs_start]).lower()
        if re.search(
            r"\b(?:section|sections|clause|clauses|sub-section|sub-sections|sub-clause|sub-clauses|item|items|rule|entry|sl\.?\s*no\.?|serial|paragraph)\s*"
            r"(?:\([^)]+\)\s*(?:of\s+(?:clause|sub-clause|item|section)\s*)?(?:,|or|and|to)?\s*)*$",
            prefix,
        ):
            continue
        if re.search(r"\)\s*(?:,|or|and|to)\s*$", prefix[-12:]):
            continue
        after = text[min_pos + m.end() : min_pos + m.end() + 30].lower()
        if re.match(r"^\s*(?:of\s+this|of\s+the|of\s+section|thereof|and\s*\(|or\s*\()", after):
            continue
        return abs_start
    return min_pos + matches[0].start() if matches else None


def extract_slice(full_text: str, sub: Optional[str] = None, part: Optional[str] = None) -> str:
    """
    Extract a focused sub-section/clause/proviso/Explanation/Schedule-row snippet from `full_text`
    for direct verification, falling back cleanly to `full_text` when boundaries are absent.
    """
    body, _ = clean_statute_text(full_text)
    if not body:
        return ""
    search_space = body

    # Handle Schedule table rows like `Schedule II (Table: Sl. No. 13)`
    is_sch_body = bool(re.search(r"\bSCHEDULE\b|\bSl\.\s*No\.?\b", body[:600], re.I))
    row_tok: Optional[str] = None
    if not sub and part and ("sl. no" in part.lower() or "s. no" in part.lower() or "s.no" in part.lower()):
        m_num = re.search(r"(\d+[A-Z]?)", part, re.I)
        if m_num:
            row_tok = m_num.group(1)
    elif is_sch_body and sub and re.match(r"^\(\s*(\d+[A-Z]?)\s*\)$", sub.strip(), re.I):
        # For Schedule XV paragraph 1, treat `(1)(y)` as paragraph path below unless Table exists
        if "table" in body[:500].lower():
            row_tok = re.match(r"^\(\s*(\d+[A-Z]?)\s*\)$", sub.strip(), re.I).group(1)

    if row_tok:
        matches = list(re.finditer(rf"(?:^|\s){re.escape(row_tok)}\.\s+", search_space))
        chosen = None
        for m_row in matches:
            after = search_space[m_row.end() : m_row.end() + 45]
            # Skip inner condition sub-tables (e.g. date ranges inside Schedule II S. No. 1)
            if re.match(r"^\d+(?:st|nd|rd|th)\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)", after, re.I):
                continue
            chosen = m_row
            break
        if chosen is None and matches:
            chosen = matches[-1]
        if chosen is not None:
            start = chosen.start()
            next_row = re.search(r"\s\d+[A-Z]?\.\s+[A-Z“(]", search_space[start + 8 : start + 4000])
            end = start + 8 + next_row.start() if next_row else start + 3000
            return search_space[start:end]

    if sub:
        toks = re.findall(r"\(([^)]+)\)", sub.strip())
        # Ignore synthetic multi-clause ranges; walk sequential sub-clause path when concise
        if toks and "," not in sub and " to " not in sub.lower() and "&" not in sub:
            cur_pos = 0
            found_any = False
            for idx_t, raw_t in enumerate(toks[:3]):
                t = raw_t.strip()
                hit = None
                # Inside numbered-paragraph Schedules (e.g. Schedule XV 1.(y)), try `1.` before `(1)` inside paragraph 2(1)
                if idx_t == 0 and is_sch_body and t.isdigit() and "table" not in body[:500].lower():
                    m_para = re.search(rf"(?:^|\s){re.escape(t)}\.\s+", search_space[cur_pos:])
                    if m_para:
                        hit = cur_pos + m_para.start()
                if hit is None:
                    hit = _find_clause_anchor(search_space, t, min_pos=cur_pos)
                max_jump = 220000 if not found_any else 45000
                if hit is not None and hit - cur_pos < max_jump:
                    cur_pos = hit
                    found_any = True
                else:
                    break
            if found_any:
                # For numeric top-level definition clauses in mega-sections like s. 2(48), bound tightly at `(N+1)`
                outer = toks[0].strip()
                if len(toks) == 1 and outer.isdigit() and not part:
                    next_num = str(int(outer) + 1)
                    nxt = _find_clause_anchor(search_space, next_num, min_pos=cur_pos + 25)
                    if nxt is not None and 25 <= (nxt - cur_pos) <= 6500:
                        return search_space[cur_pos:nxt]
                window = 22000 if (part and "sl. no" in part.lower()) else (2200 if len(toks) >= 2 else 6000)
                search_space = search_space[cur_pos : cur_pos + window]

    if part:
        low_p = part.lower()
        if "proviso" in low_p:
            hits = [m.start() for m in re.finditer(r"\bProvided\s+(?:also\s+|further\s+)?that\b", search_space, re.I)]
            if hits:
                idx = 0
                if "2" in low_p or "second" in low_p:
                    idx = min(1, len(hits) - 1)
                elif "3" in low_p or "third" in low_p:
                    idx = min(2, len(hits) - 1)
                return search_space[hits[idx] : hits[idx] + 2500]
        elif "explanation" in low_p:
            m_ex = re.search(r"explanation\s+([0-9]+[a-z]?)", low_p, re.I)
            if m_ex:
                ex_hit = re.search(rf"\bExplanation\s+{re.escape(m_ex.group(1).upper())}\s*[.—-]", search_space, re.I)
                if ex_hit:
                    return search_space[ex_hit.start() : ex_hit.start() + 2500]
            hits = [m.start() for m in re.finditer(r"\bExplanation(?:\s+\d+[A-Z]?)?\s*[.—-]", search_space, re.I)]
            if hits:
                return search_space[hits[0] : hits[0] + 2500]
        elif "sl. no" in low_p or "s. no" in low_p:
            m_num = re.search(r"(\d+[A-Z]?)", low_p, re.I)
            if m_num:
                m_row = re.search(rf"(?:^|\s){re.escape(m_num.group(1))}\.\s+", search_space)
                if m_row:
                    return search_space[m_row.start() : m_row.start() + 3000]
        elif "part " in low_p:
            m_pt = re.search(re.escape(part), search_space, re.I)
            if m_pt:
                return search_space[m_pt.start() : m_pt.start() + 12000]

    return search_space[:140000]


def _normalize_for_similarity(text: str) -> List[str]:
    s = (text or "").replace("\u201c", '"').replace("\u201d", '"').replace("\u2018", "'").replace("\u2019", "'")
    # Heal PDF line-break split hyphens like "is - sued" or "author- ity" while preserving "non-resident"
    s = re.sub(r"([a-z]{2,})(?:\s-\s|-\s|\s-)([a-z]{2,})", r"\1\2", s, flags=re.I)
    s = s.lower()
    for pat, repl in SYNONYM_PATTERNS:
        s = pat.sub(repl, s)
    tokens = [t.lower() for t in _WORD_NUM_RE.findall(s)]
    return [t for t in tokens if t not in STOPWORDS]


def _looks_like_omitted_stub(slice_text: str) -> bool:
    s = (slice_text or "").strip()
    if not s:
        return True
    # Only flag omitted stub when the slice itself has negligible operative wording beyond `[***]` / `[Omitted`
    stripped_prefix = re.sub(r"^\s*(?:\d+[A-Z-]*(?:\([^)]+\))*\.?|\(\s*\w+\s*\))\s*", "", s, count=1)
    if stripped_prefix.startswith("[***]") or stripped_prefix.lower().startswith("[omitted"):
        remainder = re.sub(r"\[(?:\*{3}|omitted[^\]]*)\]", "", stripped_prefix, flags=re.I).strip(" .;:-[]")
        if len(remainder) < 55:
            return True
    return False


_WORD_NUM_MAP = {
    "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7",
    "eight": "8", "nine": "9", "ten": "10", "twelve": "12", "fifteen": "15", "twenty": "20",
    "thirty": "30", "forty": "40", "fifty": "50", "sixty": "60", "ninety": "90", "hundred": "100",
}


def _extract_legal_metrics(text: str) -> Dict[str, object]:
    """Extract normalized percentages, monetary thresholds, durations, and proviso/exception cues."""
    s = re.sub(r"([a-z]{2,})(?:\s-\s|-\s|\s-)([a-z]{2,})", r"\1\2", (text or "").lower())
    for w, d in _WORD_NUM_MAP.items():
        s = re.sub(rf"\b{w}\b", d, s)
    rates = sorted(set(re.findall(r"\b(\d+(?:\.\d+)?)\s*(?:%|per\s+cent)", s)))
    amounts = sorted(set(
        f"{m[0].replace(',', '')} {m[1]}"
        for m in re.findall(r"(?:rs\.?|₹|`)?\s*(\d[\d,]*(?:\.\d+)?)\s*(rupees|lakh|lakhs|crore|crores|thousand)\b", s)
    ))
    periods = sorted(set(
        f"{m[0]} {m[1].rstrip('s')}"
        for m in re.findall(r"\b(\d+)\s+(days?|months?|years?|weeks?)\b", s)
        if m[0] not in ("1961", "2025", "2026")
    ))
    provisos = len(re.findall(r"\bprovided\s+(?:also\s+|further\s+)?that\b", s))
    explanations = len(re.findall(r"\bexplanation(?:\s+\d+[a-z]?)?\s*[.—-]", s))
    negations = len(re.findall(r"\b(?:shall\s+not|nothing\s+contained|except\s+where)\b", s))
    return {
        "rates": rates,
        "amounts": amounts,
        "periods": periods,
        "provisos": provisos,
        "explanations": explanations,
        "negations": negations,
    }


def detect_substantive_differences(new_slice: str, old_slice: str) -> Dict[str, object]:
    """
    Detect substantive differences (tax rates, monetary thresholds, time limits, provisos/exceptions)
    so modified provisions are never misclassified as `same`.
    """
    nm = _extract_legal_metrics(new_slice)
    om = _extract_legal_metrics(old_slice)
    reasons: List[str] = []
    if nm["rates"] != om["rates"]:
        reasons.append(f"rate_or_pct_change({om['rates']} -> {nm['rates']})")
    if nm["amounts"] != om["amounts"]:
        reasons.append(f"monetary_threshold_change({om['amounts']} -> {nm['amounts']})")
    if nm["periods"] != om["periods"]:
        reasons.append(f"time_limit_change({om['periods']} -> {nm['periods']})")
    if om["provisos"] > 0 and nm["provisos"] == 0 and abs(len(new_slice) - len(old_slice)) > 80:
        reasons.append(f"proviso_restructured(old={om['provisos']},new={nm['provisos']})")
    return {
        "has_diff": bool(reasons),
        "reasons": reasons,
        "new_metrics": nm,
        "old_metrics": om,
    }


def verify_text_overlap(
    new_title: str,
    new_raw_text: str,
    old_title: str,
    old_raw_text: str,
    new_sub: Optional[str] = None,
    new_part: Optional[str] = None,
    old_sub: Optional[str] = None,
    old_part: Optional[str] = None,
) -> Dict[str, object]:
    """
    Verify correspondence directly against both statutory texts cleanly.

    Returns `{confirmed, score, heading_score, body_score, reason, substantive_diff}`.
    """
    new_slice = extract_slice(new_raw_text, sub=new_sub, part=new_part)
    old_slice = extract_slice(old_raw_text, sub=old_sub, part=old_part)

    if not new_slice or not old_slice:
        return {"confirmed": False, "score": 0.0, "heading_score": 0.0, "body_score": 0.0, "reason": "missing_text_in_store", "substantive_diff": {"has_diff": False, "reasons": []}}

    if _looks_like_omitted_stub(new_slice) or _looks_like_omitted_stub(old_slice):
        return {"confirmed": False, "score": 0.0, "heading_score": 0.0, "body_score": 0.0, "reason": "omitted_stub_text", "substantive_diff": {"has_diff": False, "reasons": []}}

    diff_info = detect_substantive_differences(new_slice, old_slice)

    # Check direct statutory incorporation by reference (e.g. Schedule IV(14) incorporating 'section 10(6A), (6B), (6BB) of Income-tax Act, 1961')
    compact_new = re.sub(r"\s+", "", new_slice).lower()
    if "income-taxact,1961" in compact_new and old_sub:
        tok_str = re.sub(r"\s+", "", old_sub).lower()
        if tok_str in compact_new and re.search(r"\b1961\b", new_slice):
            return {
                "confirmed": True,
                "score": 0.65,
                "heading_score": 0.5,
                "body_score": 0.75,
                "reason": "explicit_1961_incorporation",
                "substantive_diff": diff_info,
            }

    nt_toks = set(_normalize_for_similarity(new_title + " " + new_slice[:160]))
    ot_toks = set(_normalize_for_similarity(old_title + " " + old_slice[:160]))
    nb_toks = set(_normalize_for_similarity(new_slice))
    ob_toks = set(_normalize_for_similarity(old_slice))

    h_overlap = len(nt_toks & ot_toks) / max(1, min(len(nt_toks), len(ot_toks))) if nt_toks and ot_toks else 0.0
    b_containment = len(nb_toks & ob_toks) / max(1, min(len(nb_toks), len(ob_toks))) if nb_toks and ob_toks else 0.0
    b_jaccard = len(nb_toks & ob_toks) / max(1, len(nb_toks | ob_toks)) if (nb_toks or ob_toks) else 0.0

    score = round(0.45 * b_containment + 0.30 * b_jaccard + 0.25 * h_overlap, 4)
    confirmed = bool(score >= 0.20 or b_containment >= 0.28 or (h_overlap >= 0.50 and b_containment >= 0.14))
    reason = "verified_text_overlap" if confirmed else f"low_overlap(score={score:.3f},b_cont={b_containment:.3f})"
    return {
        "confirmed": confirmed,
        "score": score,
        "heading_score": round(h_overlap, 4),
        "body_score": round(b_containment, 4),
        "reason": reason,
        "substantive_diff": diff_info,
    }
