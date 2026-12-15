"""Build exhaustive hierarchical provision inventories for Income-tax Act, 1961 & 2025."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import re
from collections import Counter
from datetime import datetime, timezone
from typing import Dict, List, Optional, Set, Tuple

from common import NUM_TO_ORDINAL, NUM_TO_ROMAN, canon_base_key, extract_clean_lines
from sources_io import DEFAULT_SOURCES_DIR, DEFAULT_SQLITE_PATH, REPO_ROOT, load_statutes_from_sqlite

DEFAULT_AUDIT_DIR = os.path.join(REPO_ROOT, "project-4", "audit")

ROMAN_TOKENS = {
    "i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x",
    "xi", "xii", "xiii", "xiv", "xv", "xvi", "xvii", "xviii", "xix", "xx",
    "xxi", "xxii", "xxiii", "xxiv", "xxv", "ia", "ib", "ic", "id", "ie",
    "iia", "iib", "iic", "iid", "iiia", "iiib", "iiic", "iiiaa", "iiiaaa", "iiiaaaa",
    "iiiab", "iiiac", "iiiad", "iiiae", "iva", "ivb", "va", "vb", "via",
    "vib", "viia", "viib", "ixA".lower(),
}

_ROMAN_WITH_SUFFIX_RE = re.compile(
    r"^(?:v|x{0,3}(?:ix|iv|v?i{1,4})|x{1,3}v?i{0,4}|i{1,4})(?:[a-h]{1,4}|h[a-m])$"
)
# Statutory list-opening punctuation (including Unicode em-dash `—`, en-dashes `––`/`–`, colons `:`, `:-`)
_OPEN_PUNCT_RE = re.compile(r"(?:—|––|--|–|:-|:)\s*$")
_CONT_END_PUNCT_RE = re.compile(r"(?:\.|;|;(?:\s*(?:and|or))?)\s*$", re.I)

ROMAN_SEQ_LIST = [
    "i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x",
    "xi", "xii", "xiii", "xiv", "xv", "xvi", "xvii", "xviii", "xix", "xx",
    "xxi", "xxii", "xxiii", "xxiv", "xxv", "xxvi", "xxvii", "xxviii", "xxix", "xxx",
    "xxxi", "xxxii", "xxxiii", "xxxiv", "xxxv",
]
_ROMAN_VAL = {r: idx + 1 for idx, r in enumerate(ROMAN_SEQ_LIST)}


def _roman_base_val(tok: str) -> Optional[int]:
    t = (tok or "").lower().strip()
    if t in _ROMAN_VAL:
        return _ROMAN_VAL[t]
    m = re.match(r"^([ivxlcdm]+)[a-z]{1,4}$", t)
    if m and m.group(1) in _ROMAN_VAL:
        return _ROMAN_VAL[m.group(1)]
    return None


def _is_expected_sibling_tok(prev_tok: Optional[str], cand_tok: str) -> bool:
    """Return True if `cand_tok` is a natural statutory sibling progression after `prev_tok`."""
    if not prev_tok or not cand_tok:
        return False
    p, c = prev_tok.strip(), cand_tok.strip()
    if p.isdigit() and c[0].isdigit():
        pn = int(re.match(r"^\d+", p).group(0))
        cn = int(re.match(r"^\d+", c).group(0))
        return pn <= cn <= pn + 4
    pr, cr = _roman_base_val(p), _roman_base_val(c)
    if pr is not None and cr is not None and (p.isupper() == c.isupper()):
        return pr <= cr <= pr + 3
    if p.isalpha() and c.isalpha() and p.islower() == c.islower() and len(p) <= 2 and len(c) <= 2:
        if len(p) == 1 and len(c) == 1:
            return ord(p) <= ord(c) <= ord(p) + 3
        if p[0] == c[0]:
            return True
        if len(p) >= 1 and len(c) == 1:
            return ord(p[0]) < ord(c) <= ord(p[0]) + 3
    return False


def _is_roman_token(tok: str, in_roman_seq: bool = False) -> bool:
    if tok in ROMAN_TOKENS:
        return True
    if in_roman_seq and _ROMAN_WITH_SUFFIX_RE.match(tok):
        return len(tok) >= 2 and tok not in ("if", "in", "is", "it", "id")
    return False
_SUP_OPEN_RE = re.compile(r"^\s*(?:\d+[a-z]{0,2}\[)?\s*", re.I)
_PAREN_TOK_RE = re.compile(
    r"^[“\"'\u2018\u201c]?(?:\d*[a-z]{0,2}\[)?\(\s*([0-9]+[A-Z]{0,4}|[a-z]{1,9}|[A-Z]{1,6})\s*\)\s*(.*)$",
    re.S,
)
_EXPLANATION_RE = re.compile(
    r"^(?:\d*[a-z]{0,2}\[)?Explanation(?:\s+(\d+[A-Z]?))?\s*(?:[.—:-]\s*(.*)|:\s*)$",
    re.I | re.S,
)
_PROVISO_LINE_RE = re.compile(
    r"^(?:\d*[a-z]{0,2})?\[?(Provided\s*(?:further\s*|also\s*)?that|Providedfurther\s+that)\b(.*)$",
    re.I | re.S,
)
_ILLUSTRATION_RE = re.compile(r"^(?:\d*[a-z]{0,2}\[)?Illustrations?\b[.:—-]?\s*(.*)$", re.I | re.S)
_SCHEDULE_PART_RE = re.compile(r"^(PART\s+[IVXLCDM]+|PART\s+[A-Z])\b(?:\s*[.—:-]\s*(.*))?$", re.I)
_SCHEDULE_SEC_HDR_RE = re.compile(r"^([A-Z])\.\s*[—–-]+\s*(.+)$")
_RULE_PARA_RE = re.compile(r"^(?:\d*[a-z]{0,2}\[)?(\d+[A-Z]?)\.(?:\s+(.*)|$)", re.S)
_SCH2_OCR_ROW9_RE = re.compile(r"^9\s+(Scholarships\..*)$")
_OMITTED_INLINE_SECTION_RE = re.compile(
    r"^\s*(\d+[A-Z-]*)\.\s*(?:to\s+(\d+[A-Z-]*)\.\s*)?\[((?:Omitted|Repealed|\*{3})[^\]]*)\]",
    re.I,
)
# Wrapped mid-sentence cross-references end WITHOUT sentence/clause punctuation (`;` `:` `.` `—` `––`)
_WRAP_CONTINUE_END_RE = re.compile(
    r"(?:(?<!;)\s+\b(?:and|or)|,|\b(?:of|to|in|under|by|from|for|with|as\s+to|section|sections|clause|clauses|"
    r"sub-section|sub-sections|sub-clause|sub-clauses|sub-?regulations?|regulations?|articles?|schedules?|parts?|"
    r"item|items|rule|rules|paragraph|paragraphs|serial\s+number|sl\.?\s*no\.?|table|columns?|column\s+[a-e])"
    r"|\b(?:section|clause|rule|sl\.?\s*no\.?)\s*\d+[a-z-]*|\(\d+[a-z]{0,3}\))\s*$",
    re.I,
)

ACT_META = {
    1961: {
        "act_name": "Income-tax Act, 1961 (43 of 1961)",
        "prefix": "ITA1961",
        "applicable_version": (
            "Income-tax Act, 1961 (43 of 1961) as amended up to Finance Act, 2026 "
            "(repealed w.e.f. 2026-04-01 u/s 536(1); saved for pre-2026-04-01 tax years & prior proceedings u/s 536(2)-(4))"
        ),
    },
    2025: {
        "act_name": "Income-tax Act, 2025 (30 of 2025)",
        "prefix": "ITA2025",
        "applicable_version": (
            "Income-tax Act, 2025 (30 of 2025) as amended by Finance Act, 2026 (4 of 2026) "
            "and Income-tax (Amendment) Ordinance, 2026 (2 of 2026), effective 2026-04-01"
        ),
    },
}


def _sha256_text(text: str) -> str:
    norm = re.sub(r"\s+", " ", text or "").strip()
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()


def _clean_line_text(line: str) -> str:
    s = re.sub(r"\s+", " ", (line or "").replace("\xa0", " ")).strip()
    s = re.sub(r"\(\s+([0-9A-Za-z]+)\s*\)", r"(\1)", s)
    return s


def _sanitize_id_tok(tok: str) -> str:
    return re.sub(r"[^A-Z0-9_]", "_", (tok or "").upper()).strip("_")


def _strip_embedded_omitted_sections_1961(
    canon_sec: str, body_lines: List[str]
) -> Tuple[List[str], List[dict]]:
    """
    Detect & detach omitted 1961 sections that extract.sqlite concatenated onto the bottom
    of the preceding section row (e.g. 206AB at end of 206AA, 158BI at end of 158BH).
    """
    recovered: List[dict] = []
    cut_idx: Optional[int] = None
    lines_clean = [_clean_line_text(ln) for ln in body_lines]
    for idx in range(2, len(lines_clean)):
        s = lines_clean[idx]
        m = _OMITTED_INLINE_SECTION_RE.match(s)
        if not m:
            continue
        sec1, sec2, om_txt = m.group(1), m.group(2), m.group(3)
        if canon_base_key(sec1) == canon_sec:
            continue
        if cut_idx is None:
            # Step back cleanly if immediate preceding line is a short heading or sub-heading for this omitted section
            cut_idx = idx
            if idx - 1 >= 2 and len(lines_clean[idx - 1]) < 120 and lines_clean[idx - 1].endswith(".") and "(" not in lines_clean[idx - 1][:8]:
                cut_idx = idx - 1
            elif idx - 1 >= 2 and re.match(r"^(?:[A-Z]\.—|\[?Chapter\s+)", lines_clean[idx - 1], re.I):
                cut_idx = idx - 1
        title_line = ""
        if idx - 1 >= 2 and not re.match(r"^\d+[A-Z-]*\.", lines_clean[idx - 1]) and "(" not in lines_clean[idx - 1][:10]:
            title_line = lines_clean[idx - 1].rstrip(".")
        # Gather wrapped continuation of this omitted bracket up to next blank/section/EOF
        end_i = idx
        full_parts = [s]
        while "]" not in full_parts[-1] and end_i + 1 < len(lines_clean):
            end_i += 1
            nxt = lines_clean[end_i]
            if _OMITTED_INLINE_SECTION_RE.match(nxt) or re.match(r"^CHAPTER\s+", nxt, re.I):
                end_i -= 1
                break
            full_parts.append(nxt)
        full_om = " ".join(full_parts)

        if sec2:
            # Expand small explicit omitted ranges like `18. to 21.` and `81. to 85C.`
            expanded: List[str] = []
            listed = re.findall(r"\b(\d+[A-Z-]*)\b", re.search(r"Provisions of sections\s+([^\.]+)", full_om, re.I).group(1)) if re.search(r"Provisions of sections\s+([^\.]+)", full_om, re.I) else []
            if listed:
                expanded = [canon_base_key(x) for x in listed if canon_base_key(x)]
            elif sec1.isdigit() and sec2.isdigit() and int(sec2) - int(sec1) <= 10:
                expanded = [str(n) for n in range(int(sec1), int(sec2) + 1)]
            else:
                expanded = [canon_base_key(sec1), canon_base_key(sec2)]
            for es in expanded:
                recovered.append({
                    "printed": es,
                    "canon": es,
                    "title": title_line or f"Section {es} (omitted in range {sec1} to {sec2})",
                    "text": full_om,
                    "host_section": canon_sec,
                    "kind": "repealed_provision" if "repealed" in full_om.lower() else "omitted_provision",
                })
        else:
            recovered.append({
                "printed": sec1.upper(),
                "canon": canon_base_key(sec1),
                "title": title_line,
                "text": full_om,
                "host_section": canon_sec,
                "kind": "repealed_provision" if "repealed" in full_om.lower() else "omitted_provision",
            })

    trimmed = body_lines[:cut_idx] if cut_idx is not None else body_lines
    return trimmed, recovered


def _ordinal_proviso_label(idx_one_based: int, total_in_parent: int) -> str:
    if total_in_parent <= 1:
        return "Proviso"
    names = {1: "First", 2: "Second", 3: "Third", 4: "Fourth", 5: "Fifth", 6: "Sixth", 7: "Seventh", 8: "Eighth"}
    return f"{names.get(idx_one_based, f'{idx_one_based}th')} Proviso"


_UPPER_ROMAN_TOKENS = {"i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x", "xi", "xii", "xiii", "xiv", "xv"}

_CLAUSE_TYPES = ("clause", "schedule_clause")


def _classify_token_level(
    tok: str,
    cur_sub_stack: List[dict],
    is_sec2: bool,
    is_sec10_1961: bool,
    prev_opened_child: bool = False,
    last_kid_by_pid: Optional[Dict[str, str]] = None,
    root_id: str = "",
) -> Optional[Tuple[int, str]]:
    """
    Determine `(depth_level, node_type)` for parenthesized token `tok` cleanly from legislative context:
      1: subsection / definition / s.10 clause
      2: clause / schedule_clause (lowercase letter a..z, aa..zz, or Roman direct under subsection)
      3: sub_clause (Roman i, ii, ... or inner-alpha (a),(b)... opened under Roman clause / clause (l))
      4: item (uppercase A, B, ... or inner lowercase under sub_clause)
      5: sub_item (uppercase Roman I, II, III inside item, or inner lowercase inside item)
    """
    t = tok.strip()
    top_types = [n["provision_type"] for n in cur_sub_stack]

    if re.match(r"^\d+[A-Z]{0,4}$", t):
        if "item" in top_types or "sub_clause" in top_types:
            if "table" in top_types:
                return (5, "sub_item")
        return (1, "definition" if is_sec2 else ("clause" if is_sec10_1961 else "subsection"))

    if re.match(r"^[A-Z]{1,6}$", t):
        # Uppercase Roman `(I)`, `(II)` inside an uppercase letter `(A)` item is `sub_item` (level 5);
        # whereas `(A)`, `(B)` inside an active Roman `(I)`/`(II)` item (e.g. `206(1)(d)(iii)(I)/(II) -> (A)-(C)`) nests under `(I)` at level 5!
        last_it = next((n["tok"] for n in reversed(cur_sub_stack) if n["provision_type"] == "item"), "")
        if t.lower() in _UPPER_ROMAN_TOKENS and "item" in top_types:
            if last_it and last_it.isupper() and not _is_roman_token(last_it.lower(), True) and not ((t == "I" and last_it == "H") or (t == "V" and last_it == "U") or (t == "X" and last_it == "W")):
                return (5, "sub_item")
        if last_it and last_it.isupper() and _is_roman_token(last_it.lower(), True) and not _is_roman_token(t.lower(), True):
            return (5, "sub_item")
        if any(x in top_types for x in ("subsection", "clause", "schedule_clause", "sub_clause", "definition", "schedule_paragraph", "proviso", "explanation", "table_row")):
            return (4, "item")
        return (2, "item")

    if re.match(r"^[a-z]{1,9}$", t):
        # Check if we are currently inside an active inner list opened inside the CURRENT container scope (never leak across explanation/proviso boundaries)
        scope_start = 0
        for si in range(len(cur_sub_stack) - 1, -1, -1):
            if cur_sub_stack[si]["provision_type"] in ("explanation", "proviso", "table_row", "limb"):
                scope_start = si + 1
                break
        active_inner = next((x for x in reversed(cur_sub_stack[scope_start:]) if x.get("is_inner_alpha")), None)
        if active_inner and active_inner["level"] >= 3:
            parent_of_inner = None
            idx_a = cur_sub_stack.index(active_inner)
            if idx_a > 0:
                parent_of_inner = cur_sub_stack[idx_a - 1]
            # Continue sibling lowercase letters inside this inner list unless token matches outer enclosing clause's expected next sibling AND `prev_opened_child` is False
            if (
                len(t) <= 2
                and _is_expected_sibling_tok(active_inner["tok"], t)
                and not (parent_of_inner and parent_of_inner["tok"].isalpha() and parent_of_inner["tok"].islower() and not _is_roman_token(parent_of_inner["tok"], True) and _is_expected_sibling_tok(parent_of_inner["tok"], t) and not prev_opened_child)
                and not (t in ROMAN_TOKENS and len(t) > 1)
            ):
                return (active_inner["level"], active_inner["provision_type"])
            if (t == "i" and active_inner["tok"].startswith("h")) and not (parent_of_inner and _is_roman_token(parent_of_inner["tok"], True)):
                return (active_inner["level"], active_inner["provision_type"])

        last_clause_node = next((x for x in reversed(cur_sub_stack) if x["provision_type"] in _CLAUSE_TYPES), None)
        has_clause = last_clause_node is not None
        last_clause_tok = last_clause_node["tok"] if last_clause_node else None
        last_subc_tok = next((x["tok"] for x in reversed(cur_sub_stack) if x["provision_type"] == "sub_clause"), None)

        in_roman_seq = bool(
            (last_clause_tok and (last_clause_tok in ROMAN_TOKENS or (len(last_clause_tok) >= 2 and last_clause_tok not in ("if", "in", "is", "it", "id") and _ROMAN_WITH_SUFFIX_RE.match(last_clause_tok))))
            or (last_subc_tok and (last_subc_tok in ROMAN_TOKENS or (len(last_subc_tok) >= 2 and last_subc_tok not in ("if", "in", "is", "it", "id") and _ROMAN_WITH_SUFFIX_RE.match(last_subc_tok))))
        )
        last_it_node = next((x for x in reversed(cur_sub_stack) if x["provision_type"] == "item"), None)
        last_subit_node = next((x for x in reversed(cur_sub_stack) if x["provision_type"] == "sub_item"), None)
        if t == "i" and last_it_node and last_it_node["tok"].isupper() and prev_opened_child and cur_sub_stack[-1]["provision_type"] == "item":
            return (last_it_node["level"] + 1, "sub_item")
        if _is_roman_token(t, in_roman_seq=bool(in_roman_seq or (last_subit_node and _is_roman_token(last_subit_node["tok"], True)))):
            if last_subit_node and _is_roman_token(last_subit_node["tok"], True) and last_subit_node["tok"].islower() == t.islower() and _is_expected_sibling_tok(last_subit_node["tok"], t):
                return (last_subit_node["level"], "sub_item")
        in_roman_seq = bool(
            in_roman_seq
            or (last_subit_node and _is_roman_token(last_subit_node["tok"], True))
        )
        if (
            _is_roman_token(t, in_roman_seq=in_roman_seq)
            and cur_sub_stack
            and cur_sub_stack[-1]["provision_type"] == "item"
            and _is_roman_token(cur_sub_stack[-1]["tok"], True)
            and cur_sub_stack[-1]["tok"].islower() == t.islower()
        ):
            return (cur_sub_stack[-1]["level"], "item")
        # Keep `(i), (ii)` after uppercase `(A), (B)` inside an open `sub_clause` (e.g. `56(2)(x)(b)`) when preceded by open punct!
        last_subc_node = next((x for x in reversed(cur_sub_stack) if x["provision_type"] == "sub_clause"), None)
        if (
            _is_roman_token(t, in_roman_seq=in_roman_seq)
            and t in ("i", "ia")
            and prev_opened_child
            and last_subc_node is not None
            and (cur_sub_stack[-1]["provision_type"] == "sub_clause" or (last_subc_node["tok"].islower() and not _is_roman_token(last_subc_node["tok"], False)))
        ):
            return (last_subc_node["level"] + 1, "item")
        # Continue inner lowercase `(a)->(b)->(c)` under an open Roman/non-alpha clause or Explanation even if earlier child popped
        top_cur = cur_sub_stack[-1] if cur_sub_stack else None
        if top_cur and top_cur["provision_type"] in _CLAUSE_TYPES and len(t) <= 2 and t.islower() and not _is_roman_token(t, in_roman_seq=False) and last_kid_by_pid:
            last_child_tok = last_kid_by_pid.get(top_cur["id"], "")
            if last_child_tok and last_child_tok.islower() and not _is_roman_token(last_child_tok, False) and _is_expected_sibling_tok(last_child_tok, t):
                return (top_cur["level"] + 1, "sub_clause")
        if _is_roman_token(t, in_roman_seq=in_roman_seq):
            if last_clause_tok and last_subc_tok and last_subc_tok != "h" and (
                (t == "i" and last_clause_tok.startswith("h"))
                or (t == "v" and last_clause_tok.startswith("u") and last_subc_tok != "iv")
                or (t == "x" and last_clause_tok.startswith("w") and last_subc_tok != "ix")
            ):
                return (2, "clause")
            if last_clause_tok and not last_subc_tok:
                if prev_opened_child and not (len(t) >= 2 and _is_expected_sibling_tok(last_clause_tok, t) and last_clause_tok != t):
                    return (3, "sub_clause")
                if (t == "i" and last_clause_tok.startswith("h")) or (t == "v" and last_clause_tok.startswith("u")) or (t == "x" and last_clause_tok.startswith("w")):
                    return (2, "clause")
            if last_clause_tok and _is_roman_token(last_clause_tok, True) and not prev_opened_child and last_clause_tok != t and _is_expected_sibling_tok(last_clause_tok, t) and not (last_subc_tok and _is_roman_token(last_subc_tok, True) and _is_expected_sibling_tok(last_subc_tok, t)):
                return (last_clause_node["level"], last_clause_node["provision_type"])
            if last_clause_tok and _is_roman_token(last_clause_tok, True) and not prev_opened_child and not last_subc_tok:
                return (2, "clause")
            if has_clause:
                return (3, "sub_clause")
            return (2, "clause")

        # Lowercase `(a)` opening an inner list inside a Roman `clause` (level 2), `sub_clause` (level 3), `item`/`sub_item` (level 4/5), or dash-opened `clause (l)`!
        top_n = cur_sub_stack[-1] if cur_sub_stack else None
        if top_n and t == "a" and prev_opened_child:
            if top_n["provision_type"] in ("sub_clause", "item", "sub_item"):
                lvl_next = top_n["level"] + 1
                ptype_next = "item" if top_n["provision_type"] == "sub_clause" else "sub_item"
                return (lvl_next, ptype_next)
            if top_n["provision_type"] in _CLAUSE_TYPES and _is_roman_token(top_n["tok"], True):
                return (top_n["level"] + 1, "sub_clause")
            if top_n["provision_type"] in _CLAUSE_TYPES and top_n["tok"].islower() and top_n["tok"] != "a":
                return (top_n["level"] + 1, "sub_clause")

        return (2, "clause")

    if re.match(r"^[a-z]+\([0-9a-z]+\)$", t, re.I):
        return (2, "clause")
    return None


def _build_node_identifiers(
    prefix: str,
    sec_canon: str,
    sec_printed: str,
    chap_id: Optional[str],
    parent_chain: List[dict],
    is_schedule: bool,
) -> Tuple[str, Optional[str], Optional[str], List[str]]:
    """Build deterministic ID, BRIEF-compatible `sub` & `part`, and hierarchy path."""
    parts_id = [prefix]
    hier = []
    if chap_id:
        hier.append(chap_id)
    if is_schedule:
        sch_num = sec_canon.split("_", 1)[1]
        parts_id.append(f"SCHEDULE{sch_num}")
        hier.append(f"SCHEDULE{sch_num}")
    else:
        parts_id.append(f"S{sec_canon}")
        hier.append(f"S{sec_canon}")

    sub_tokens: List[str] = []
    part_tokens: List[str] = []
    for node in parent_chain:
        nt = node["provision_type"]
        tok = node["tok"]
        if nt in ("schedule_part",):
            parts_id.append(f"PART_{_sanitize_id_tok(tok)}")
            hier.append(f"PART_{_sanitize_id_tok(tok)}")
            part_tokens.append(f"Part {tok}")
        elif nt == "table":
            parts_id.append(f"TABLE{tok}")
            hier.append(f"TABLE{tok}")
        elif nt == "table_column":
            parts_id.append(f"COL_{_sanitize_id_tok(tok)}")
            hier.append(f"COL_{_sanitize_id_tok(tok)}")
            part_tokens.append(node["display_label"])
        elif nt == "limb":
            parts_id.append(_sanitize_id_tok(tok))
            hier.append(_sanitize_id_tok(tok))
            part_tokens.append(node["display_label"])
        elif nt == "table_row":
            parts_id.append(f"ROW_{_sanitize_id_tok(tok)}")
            hier.append(f"ROW_{_sanitize_id_tok(tok)}")
            part_tokens.append(f"Table: Sl. No. {tok}")
        elif nt == "schedule_note":
            parts_id.append(f"NOTE{tok}")
            hier.append(f"NOTE{tok}")
            part_tokens.append(f"Note {tok}")
        elif nt == "schedule_paragraph":
            parts_id.append(f"PARA{tok}")
            hier.append(f"PARA{tok}")
            sub_tokens.append(f"({tok})")
        elif nt == "proviso":
            pidx = node.get("ord_idx", 1)
            parts_id.append(f"PROVISO{pidx}")
            hier.append(f"PROVISO{pidx}")
            part_tokens.append(node["display_label"])
        elif nt == "explanation":
            etok = f"_{_sanitize_id_tok(tok)}" if tok.startswith("U") else _sanitize_id_tok(tok)
            parts_id.append(f"EXPLANATION{etok}")
            hier.append(f"EXPLANATION{etok}")
            part_tokens.append(node["display_label"])
        elif nt == "illustration":
            parts_id.append(f"ILLUSTRATION{_sanitize_id_tok(tok)}")
            hier.append(f"ILLUSTRATION{_sanitize_id_tok(tok)}")
            part_tokens.append(node["display_label"])
        elif nt in ("subsection", "definition"):
            parts_id.append(f"SS{tok}")
            hier.append(f"SS{tok}")
            sub_tokens.append(f"({tok})")
        elif nt == "clause" or nt == "schedule_clause":
            c_tok = _sanitize_id_tok(tok)
            parts_id.append(f"CLAUSE_{c_tok}")
            hier.append(f"CLAUSE_{c_tok}")
            sub_tokens.append(f"({tok})")
        elif nt == "sub_clause":
            sc_prefix = "SUBCLAUSE_L_" if (tok.isalpha() and tok.islower() and not _is_roman_token(tok, True)) else "SUBCLAUSE_"
            parts_id.append(f"{sc_prefix}{_sanitize_id_tok(tok)}")
            hier.append(f"{sc_prefix}{_sanitize_id_tok(tok)}")
            sub_tokens.append(f"({tok})")
        elif nt == "sub_item":
            si_prefix = "SUBITEM_L_" if (tok.isalpha() and tok.islower()) else "SUBITEM_"
            parts_id.append(f"{si_prefix}{_sanitize_id_tok(tok)}")
            hier.append(f"{si_prefix}{_sanitize_id_tok(tok)}")
            sub_tokens.append(f"({tok})")
        elif nt == "item":
            it_prefix = "LITEM_" if (tok.isalpha() and tok.islower()) else "ITEM_"
            parts_id.append(f"{it_prefix}{_sanitize_id_tok(tok)}")
            hier.append(f"{it_prefix}{_sanitize_id_tok(tok)}")
            sub_tokens.append(f"({tok})")

    # Keep Table row sub-items like s.393 1.(i) concise as Table: Sl. No. 1(i)
    part_str = "; ".join(part_tokens) if part_tokens else None
    sub_str = "".join(sub_tokens) if sub_tokens else None
    return "/".join(parts_id), sub_str, part_str, hier


def parse_single_statute_unit(
    act_year: int,
    unit_obj: dict,
    chap_id: Optional[str],
    idx_meta: Optional[dict],
) -> Tuple[List[dict], List[dict], List[dict]]:
    """
    Hierarchically parse one SQLite section or Schedule into normalized inventory entries.

    Returns `(inventory_nodes, recovered_omitted_sections, parser_exceptions)`.
    """
    meta = ACT_META[act_year]
    prefix = meta["prefix"]
    sec_canon = unit_obj["canon_key"]
    sec_printed = unit_obj["printed"]
    is_sch = unit_obj["unit"] == "schedule" or sec_canon.startswith("SCH_")
    is_omitted = bool(unit_obj.get("omitted"))
    exceptions: List[dict] = []

    raw_body_lines, note_lines, part_locators, _leaked_chaps = extract_clean_lines(unit_obj["text"])
    recovered_omitted: List[dict] = []
    if act_year == 1961 and not is_sch:
        raw_body_lines, recovered_omitted = _strip_embedded_omitted_sections_1961(sec_canon, raw_body_lines)

    clean_lines = [_clean_line_text(x) for x in raw_body_lines if _clean_line_text(x)]
    clean_body = " ".join(clean_lines).strip()
    notes_str = " ".join(_clean_line_text(x) for x in note_lines if _clean_line_text(x))
    src_ref = f"extract.sqlite:sections[act='{meta['act_name'].split(' (')[0]}', section='{unit_obj['printed']}']"
    if unit_obj.get("has_ordinance_2_2026"):
        src_ref += " + ordinance_2_2026.txt"
    page_loc = ", ".join(part_locators) if part_locators else (idx_meta.get("friendlyUrlPath") if idx_meta else None)

    root_id = f"{prefix}/SCHEDULE{sec_canon.split('_', 1)[1]}" if is_sch else f"{prefix}/S{sec_canon}"
    root_type = "omitted_provision" if is_omitted else ("schedule" if is_sch else "section")
    if not is_omitted and ((act_year == 2025 and sec_canon == "536") or (act_year == 1961 and sec_canon == "297")):
        root_type = "savings_provision"
    elif not is_omitted and act_year == 1961 and sec_canon in ("71A", "115WM", "189A", "269UP"):
        root_type = "transitional_provision"

    nodes: List[dict] = []
    root_node = {
        "id": root_id,
        "act": meta["act_name"],
        "parent_id": chap_id,
        "provision_type": root_type,
        "hierarchy": ([chap_id] if chap_id else []) + [root_id.split("/", 1)[1]],
        "canon_section": sec_canon,
        "section": sec_printed,
        "sub": None,
        "part": None,
        "has_children": False,
        "is_omitted": is_omitted,
        "is_operative": not is_omitted,
        "source_text": clean_body or unit_obj["title"],
        "editorial_notes": notes_str or None,
        "source_reference": src_ref,
        "applicable_version": meta["applicable_version"],
        "page_locator": page_loc,
        "text_hash": _sha256_text(clean_body or unit_obj["title"]),
    }
    nodes.append(root_node)

    if is_omitted or not clean_lines:
        return nodes, recovered_omitted, exceptions

    is_sec2 = (not is_sch) and (sec_canon == "2")
    is_sec10_1961 = (act_year == 1961) and (sec_canon == "10")

    # Skip leading title & section heading line before scanning children
    start_idx = 0
    for i in range(min(4, len(clean_lines))):
        ln = clean_lines[i]
        if i == 0 and unit_obj["title"] and ln.rstrip(".").lower() == unit_obj["title"].rstrip(".").lower():
            start_idx = i + 1
            continue
        if is_sch and re.match(r"^(?:PART\s+[IVXABC]+)\b", ln, re.I):
            break
        if is_sch and re.match(r"^(?:THE\s+\w+\s+SCHEDULE|SCHEDULE\s+[IVX]+|\[?See\s+section)", ln, re.I):
            start_idx = i + 1
            continue
        # Strip leading section number token `<sec>.` only when followed immediately by `(1)` or body text
        m_head = re.match(r"^\d+[A-Z-]*\.\s*(.*)$", ln)
        if not is_sch and m_head and i <= 2:
            rest = m_head.group(1).strip()
            if rest:
                clean_lines[i] = rest
                start_idx = i
            else:
                start_idx = i + 1
            break

    # State machine collecting tree nodes cleanly
    stack: List[dict] = []
    # Track pending lines attached to the most recent open structural node (or root)
    child_buffers: Dict[str, List[str]] = {root_id: []}
    children_of_parent: Dict[str, List[dict]] = {root_id: []}
    last_kid_tok: Dict[str, str] = {root_id: ""}
    seen_ids: Dict[str, int] = {root_id: 1}

    in_table = False
    table_count = 0
    in_sch_subtable = False
    last_table_row_num = 0
    last_top_num = 0
    table_mode = ""  # '', 's206_dual', 's204_dual'
    s206_row_hits: Counter[str] = Counter()
    active_col_tag = ""

    def _current_parent_id() -> str:
        return stack[-1]["id"] if stack else root_id

    def _open_child(
        level: int,
        ptype: str,
        tok: str,
        display_lbl: str,
        initial_line: str,
        is_item_omitted: bool = False,
        ord_idx: int = 1,
        is_inner_alpha: bool = False,
        note_str: Optional[str] = None,
    ) -> dict:
        nonlocal stack
        while stack and stack[-1]["level"] >= level:
            stack.pop()
        parent_id = _current_parent_id()
        cand_chain = stack + [{"provision_type": ptype, "tok": tok, "display_label": display_lbl, "ord_idx": ord_idx}]
        nid, sub_s, part_s, hier = _build_node_identifiers(prefix, sec_canon, sec_printed, chap_id, cand_chain, is_sch)
        if nid in seen_ids:
            seen_ids[nid] += 1
            nid = f"{nid}_DUP{seen_ids[nid]}"
        else:
            seen_ids[nid] = 1
        actual_type = "omitted_provision" if is_item_omitted else ptype
        if actual_type in ("table_column", "limb"):
            actual_type = "table_row" if actual_type == "table_column" and is_sch else ("clause" if actual_type == "limb" else actual_type)
        if act_year == 2025 and sec_canon == "536" and ptype in ("subsection", "clause", "sub_clause", "item"):
            actual_type = "repealed_provision" if tok == "1" else "savings_provision"
        entry = {
            "id": nid,
            "act": meta["act_name"],
            "parent_id": parent_id,
            "provision_type": actual_type,
            "hierarchy": hier,
            "canon_section": sec_canon,
            "section": sec_printed,
            "sub": sub_s,
            "part": part_s,
            "has_children": False,
            "is_omitted": is_item_omitted,
            "is_operative": not is_item_omitted,
            "source_text": "",
            "editorial_notes": note_str,
            "source_reference": src_ref,
            "applicable_version": meta["applicable_version"],
            "page_locator": page_loc,
            "text_hash": "",
        }
        nodes.append(entry)
        child_buffers[nid] = [initial_line] if initial_line else []
        children_of_parent[parent_id].append(entry)
        if ptype in ("clause", "schedule_clause", "sub_clause", "item", "sub_item"):
            last_kid_tok[parent_id] = tok
        children_of_parent[nid] = []
        last_kid_tok[nid] = ""
        for ancestor in ([root_node] + [x["node_ref"] for x in stack]):
            ancestor["has_children"] = True
        stack_item = {
            "id": nid,
            "level": level,
            "provision_type": ptype,
            "tok": tok,
            "display_label": display_lbl,
            "ord_idx": ord_idx,
            "is_inner_alpha": is_inner_alpha,
            "node_ref": entry,
        }
        stack.append(stack_item)
        return entry

    # Pre-scan inline `:\s*Provided that` / `.\s*Explanation` onto synthetic line breaks;
    # split concatenated leading `(101) (a)` / `(5) (a)` / `(1) (a)` tokens;
    # in Schedules, also split `<para>. (1) ...` so Paragraph number & first clause parse distinctly.
    expanded_lines: List[str] = []
    slice_lines = clean_lines[start_idx:]
    for i_ln, ln in enumerate(slice_lines):
        prev_raw = slice_lines[i_ln - 1] if i_ln > 0 else ""
        prev_was_ref_wrap = bool(prev_raw and _WRAP_CONTINUE_END_RE.search(prev_raw) and not prev_raw.rstrip().endswith((",", ";", ":", "—", "–")))
        is_tbl_hdr_nums = bool(re.match(r"^(?:\(\s*[A-Za-z0-9]+\s*\)\s*){2,}$", ln))
        m_sch_num_sub = re.match(r"^(?:\d+[a-z]{0,2}\[)?(\d+[A-Z]?\.)\s+(\(\s*\d+\s*\)\s+.*)$", ln) if is_sch else None
        m_concat_num_alpha = (
            re.match(r"^((?:\d+[a-z]{0,2}\[)?\(\s*\d+[A-Z]{0,4}\s*\))\s*(\(\s*[0-9a-zA-Z]+\s*\)\s+(?!(?:and|or|of|to|read\s+with)\b).*)$", ln)
            if (not m_sch_num_sub and not is_tbl_hdr_nums and not prev_was_ref_wrap)
            else None
        )
        m_concat_roman_alpha = (
            re.match(r"^(\[?\(\s*[IVX]+\s*\))\s*(\(\s*[a-z]\s*\)\]?\s+(?!(?:and|or|of|to|read\s+with)\b).*)$", ln)
            if (not m_sch_num_sub and not m_concat_num_alpha and not is_tbl_hdr_nums and not prev_was_ref_wrap)
            else None
        )
        if m_sch_num_sub:
            pre_lines = [m_sch_num_sub.group(1), m_sch_num_sub.group(2)]
        elif m_concat_num_alpha:
            pre_lines = [m_concat_num_alpha.group(1), m_concat_num_alpha.group(2)]
        elif m_concat_roman_alpha:
            pre_lines = [m_concat_roman_alpha.group(1), m_concat_roman_alpha.group(2)]
        else:
            pre_lines = [ln]
        for pln in pre_lines:
            segs = re.split(
                r"(?<=[:;.”\"])\s+(?=(?:\d+[a-z]{0,2}\[)?(?:Provided\s+(?:further\s+|also\s+)?that|Providedfurther\s+that|Explanation(?:\s+\d+[A-Z]?)?\s*(?:[.—:-]|\s*:)))",
                pln,
                flags=re.I,
            )
            for sg in segs:
                if sg.strip():
                    expanded_lines.append(sg.strip())

    last_sch_para_num = 0
    last_sch_para_tok = ""
    last_table_row_tok = ""
    for idx_ln, ln in enumerate(expanded_lines):
        prev_ln = expanded_lines[idx_ln - 1] if idx_ln > 0 else ""

        # Detect Schedule PART headings & Schedule A./B./C. divisions
        if is_sch:
            m_part = _SCHEDULE_PART_RE.match(ln)
            if (m_part and ln.isupper()) or (m_part and len(ln) < 60):
                in_table = False
                in_sch_subtable = False
                last_table_row_num = 0
                # Preserve continuous rule numbering across PART II..VI in 1961 Second/Fourth Schedules unless rules restart at 1.
                restarts_at_one = False
                for nxt_j in range(idx_ln + 1, min(len(expanded_lines), idx_ln + 15)):
                    m_nr = _RULE_PARA_RE.match(expanded_lines[nxt_j])
                    if m_nr and m_nr.group(1).isdigit():
                        restarts_at_one = int(m_nr.group(1)) <= 2
                        break
                if restarts_at_one:
                    last_sch_para_num = 0
                tok_p = m_part.group(1).split()[-1].upper()
                _open_child(0, "schedule_part", tok_p, f"Part {tok_p}", ln)
                continue
            m_sec_h = _SCHEDULE_SEC_HDR_RE.match(ln)
            if m_sec_h and len(ln) < 90:
                in_table = False
                in_sch_subtable = False
                tok_h = m_sec_h.group(1).upper()
                _open_child(0, "schedule_part", tok_h, f"Part {tok_h}", ln)
                continue

        # Normalize OCR missing periods on Schedule II Row 9 (`9 Scholarships...`) & Schedule VII Row 33 (`33 Coffee Board...`)
        if is_sch and sec_canon == "SCH_2":
            m_s9 = _SCH2_OCR_ROW9_RE.match(ln)
            if m_s9:
                ln = f"9. {m_s9.group(1)}"
        elif is_sch and sec_canon == "SCH_7" and re.match(r"^33\s+Coffee\s+Board\b", ln):
            ln = f"33. {ln[3:].strip()}"

        # Re-enter Schedule IV TABLE on Ordinance 2 of 2026 Sl. No. 13D / 13E appended after Note 3
        if is_sch and sec_canon == "SCH_4" and re.match(r"^(?:13D|13E)\.(?:\s|$)", ln):
            in_table = True
            in_sch_subtable = False

        # Detect Notes inside/below Tables (numbered `Note 1` or unnumbered `Note.—`)
        m_note = re.match(r"^‘?(?:\d+[a-z]{0,2}\[)?(Note(?:\s*(\d+[A-Z]?))?)\s*[.:—-]\s*(.*)$", ln, re.I)
        if m_note and (in_table or is_sch):
            raw_ntok = (m_note.group(2) or "").strip()
            has_row_on_stack = any(x["provision_type"] == "table_row" for x in stack)
            more_rows_ahead = False
            if in_table:
                for nxt_j in range(idx_ln + 1, min(len(expanded_lines), idx_ln + 110)):
                    nxt_l = expanded_lines[nxt_j]
                    if re.match(r"^(?:TABLE\b|\(\d+\)\s+[A-Z])", nxt_l):
                        break
                    m_nxt_r = _RULE_PARA_RE.match(nxt_l)
                    if m_nxt_r:
                        nxt_m = re.match(r"^(\d+)", m_nxt_r.group(1))
                        if nxt_m and last_table_row_num < int(nxt_m.group(1)) <= last_table_row_num + 6:
                            more_rows_ahead = True
                            break
            if in_table and has_row_on_stack and (more_rows_ahead or re.search(r"\b(?:in\s+)?serial\s+numbers?\b|\bthis\s+Table\b|\bcolumn\s+[A-E]\b", ln, re.I)):
                in_sch_subtable = False
                row_node = next(x for x in reversed(stack) if x["provision_type"] == "table_row")
                note_lvl = row_node["level"] + 1
                parent_chk = row_node["id"]
            else:
                in_table = False
                in_sch_subtable = False
                note_lvl = 1 if is_sch else (next((x["level"] + 1 for x in reversed(stack) if x["provision_type"] == "subsection"), 1))
                parent_chk = root_id if is_sch else next((x["id"] for x in reversed(stack) if x["provision_type"] == "subsection"), root_id)

            if raw_ntok:
                ntok = raw_ntok.upper()
                nlbl = f"Note {raw_ntok}"
            else:
                existing_unnum = sum(1 for ch in children_of_parent.get(parent_chk, []) if ch["provision_type"] == "schedule_note" and ch["id"].split("/")[-1].startswith("NOTE_U"))
                ntok = f"U{existing_unnum + 1}"
                nlbl = f"Note U{existing_unnum + 1}"
            _open_child(note_lvl, "schedule_note", ntok, nlbl, ln)
            continue

        # Detect TABLE headers (and repeated multi-page `Sl. No.` headers, plus 1961 s. 206C Table 2)
        if re.match(r"^TABLE(?:\s|$|:)", ln) or (is_sch and re.match(r"^Sl\.\s*No\.?$", ln)) or (not is_sch and sec_canon == "206C" and act_year == 1961 and re.match(r"^Nature of contract or licence\b", ln, re.I)):
            if re.match(r"^Sl\.\s*No\.?$", ln):
                lookahead = " ".join(expanded_lines[idx_ln + 1 : idx_ln + 6])
                if "period of issue" in lookahead.lower():
                    in_sch_subtable = True
                elif in_table and "income not to be" in lookahead.lower():
                    in_sch_subtable = False
                child_buffers[_current_parent_id()].append(ln)
                continue
            if is_sch and in_table and any(x["provision_type"] == "table_row" for x in stack):
                in_sch_subtable = True
            else:
                # If a subsection's preceding intro clauses ended with '.', anchor TABLE on the subsection directly
                while stack and stack[-1]["provision_type"] in _CLAUSE_TYPES:
                    c_buf = " ".join(child_buffers.get(stack[-1]["id"], []))
                    if not _OPEN_PUNCT_RE.search(c_buf) and not re.search(r"said\s+Table\b|following\s+Table\b", c_buf, re.I):
                        stack.pop()
                    else:
                        break
                in_table = True
                in_sch_subtable = False
                last_table_row_num = 0
                table_count += 1
                s206_row_hits.clear()
                active_col_tag = ""
                if sec_canon == "206" and act_year == 2025:
                    table_mode = "s206_dual"
                elif sec_canon == "204" and act_year == 2025:
                    table_mode = "s204_dual"
                else:
                    table_mode = ""
                tbl_lvl = 1 if (not stack or stack[-1]["level"] == 0) else (stack[-1]["level"] + 1)
                _open_child(tbl_lvl, "table", str(table_count), f"Table {table_count}", ln)
                continue
        if in_table and re.match(r"^Period of issue of\b", ln, re.I):
            in_sch_subtable = True
        if in_table and table_mode == "s204_dual" and any(x["provision_type"] == "table" for x in stack):
            if re.match(r"^Such\s+co-?operative\s+society", ln, re.I):
                while stack and stack[-1]["provision_type"] != "table":
                    stack.pop()
                if stack:
                    active_col_tag = "COL_B"
                    _open_child(stack[-1]["level"] + 1, "table_column", "B", "Col. B", ln)
                    continue
            if active_col_tag == "" and re.match(r"^\(\s*a\s*\)\s*15%", ln):
                while stack and stack[-1]["provision_type"] != "table":
                    stack.pop()
                if stack:
                    active_col_tag = "COL_A"
                    _open_child(stack[-1]["level"] + 1, "table_column", "A", "Col. A", "")

        # Detect Rate:/Threshold limit:/Payer column transitions inside multi-column TDS/section Table rows
        if in_table and not is_sch and any(x["provision_type"] == "table_row" for x in stack):
            if re.match(r"^(?:Threshold\s+limit|Rate)\s*:", ln, re.I):
                row_node = next(x for x in reversed(stack) if x["provision_type"] == "table_row")
                c_tag = "THRESH" if ln.lower().startswith("threshold") else "RATE"
                existing_cols = {ch["id"].split("/")[-1] for ch in children_of_parent.get(row_node["id"], []) if ch["provision_type"] in ("table_column", "table_row")}
                col_tok = f"{c_tag}{len(existing_cols) + 1}" if f"COL_{c_tag}" in existing_cols else c_tag
                look_sub = " ".join(expanded_lines[idx_ln : idx_ln + 3])
                if re.search(r"\(\s*[a-z]\s*\)|\(\s*[ivx]+\s*\)", look_sub[len(ln.split(":")[0]) + 1 :], re.I):
                    _open_child(row_node["level"] + 1, "table_column", col_tok, f"Col. {c_tag.title()}", ln)
                    continue

        # Detect Proviso
        m_prov = _PROVISO_LINE_RE.match(ln)
        if m_prov and (not prev_ln or not re.search(r"\b(?:under|subject\s+to|referred\s+to\s+in)\s+the\s+$", prev_ln, re.I)):
            in_table = False
            in_sch_subtable = False
            has_top_subsec = any(x["provision_type"] in ("subsection", "definition", "schedule_paragraph") for x in stack)
            prov_sec_scope = bool(re.search(r"\bnothing\s+(?:contained\s+)?in\s+this\s+section\b", ln, re.I))
            prov_clause_scope = bool(re.search(r"\bthis\s+clause\b", ln, re.I))
            prov_subc_scope = bool(re.search(r"\bthis\s+sub-?clause\b", ln, re.I))
            prov_further = bool(re.match(r"^(?:\d*[a-z]{0,2})?\[?Provided\s*(?:further|also)\b", ln, re.I))
            last_expl_scope = max((i for i, x in enumerate(stack) if x["provision_type"] in ("explanation", "schedule_paragraph", "subsection", "definition")), default=-1)
            has_prov_on_stack = any(x["provision_type"] == "proviso" for x in stack[last_expl_scope + 1 :])
            while stack and stack[-1]["provision_type"] in ("proviso", "explanation", "illustration", "clause", "schedule_clause", "sub_clause", "item", "sub_item", "table_column", "table_row", "table", "limb"):
                pt_cur = stack[-1]["provision_type"]
                if pt_cur in ("subsection", "definition", "section", "schedule_paragraph"):
                    break
                if prov_further and has_prov_on_stack:
                    if pt_cur == "proviso":
                        stack.pop()
                        break
                    stack.pop()
                    continue
                if prov_subc_scope and pt_cur == "sub_clause":
                    break
                if prov_clause_scope and pt_cur in _CLAUSE_TYPES:
                    break
                # In sections without subsections (e.g. 1961 s. 10 level-1 clauses or s. 40(a)/(b) level-2 clauses), keep top clause attached unless section-wide proviso
                if pt_cur in _CLAUSE_TYPES and (stack[-1]["level"] == 1 or (not has_top_subsec and stack[-1]["level"] <= 2)) and not prov_sec_scope:
                    break
                if (
                    pt_cur in ("clause", "schedule_clause", "sub_clause")
                    and not has_prov_on_stack
                    and prev_ln
                    and _OPEN_PUNCT_RE.search(prev_ln)
                ):
                    break
                stack.pop()
            parent_id = _current_parent_id()
            ord_idx = sum(1 for ch in children_of_parent[parent_id] if "PROVISO" in ch["id"].split("/")[-1]) + 1
            lbl = _ordinal_proviso_label(ord_idx, ord_idx)
            if ord_idx == 2:
                for ch in children_of_parent[parent_id]:
                    if ch["id"].endswith("/PROVISO1"):
                        ch["part"] = (ch["part"] or "").replace("Proviso", "First Proviso")
            prov_lvl = (stack[-1]["level"] + 1) if stack else 1
            _open_child(prov_lvl, "proviso", str(ord_idx), lbl, ln, ord_idx=ord_idx)
            continue

        # Detect Explanation (ignore trailing wrapped sentence citations like '...\nExplanation 2A.' or '...\nExplanation 3:')
        m_exp = _EXPLANATION_RE.match(ln)
        if m_exp and not (
            re.match(r"^(?:\d*[a-z]*\[)?Explanation(?:\s+\d+[A-Z]?)?\s*[.:]\s*$", ln, re.I)
            and prev_ln
            and re.search(r"\b(?:this|the|in|to|of|under|Section)\s*$", prev_ln, re.I)
        ):
            sec_scope_section = bool(re.search(r"\bFor\s+the\s+purposes\s+of\s+this\s+(?:section|Chapter)\b", ln, re.I))
            sec_scope = bool(sec_scope_section or re.search(r"\bFor\s+the\s+purposes\s+of\s+(?:this\s+sub-section|clauses?\s+\([a-z0-9]+\)\s+and|clause\s+\([a-z]+\)\s+of\s+Explanation)", ln, re.I))
            prov_scope = bool(
                re.search(
                    r"\bFor\s+the\s+purposes\s+of\s+(?:(?:clauses?\s+\([a-z0-9]+\)(?:\s+and\s+\([a-z0-9]+\))?\s+of\s+|determining\s+the\s+amount\s+(?:of\s+\w+\s+)?under\s+)?(?:this|the\s+(?:first|second|third|fourth|foregoing))\s+proviso|(?:this\s+|the\s+said\s+)proviso)\b",
                    ln,
                    re.I,
                )
                or re.search(r"\b(?:under|in)\s+this\s+proviso\b", ln, re.I)
                or (any(x["provision_type"] == "proviso" for x in stack) and re.search(r"\bExplanation\s+\d+[A-Z]?\b", ln, re.I))
            )
            subc_scope = bool(re.search(r"\bFor\s+the\s+purposes\s+of\s+(?:this\s+(?:sub-?clause|item)|items?\s+\([a-z0-9]+\))", ln, re.I)) and not sec_scope
            clause_scope = bool(re.search(r"\b(?:For\s+the\s+purposes\s+of|In)\s+this\s+clause\b", ln, re.I)) and not sec_scope
            has_subc_on_stack = any(x["provision_type"] == "sub_clause" for x in stack)
            if sec_scope_section and not is_sch:
                stack.clear()
            else:
                while stack and stack[-1]["provision_type"] not in ("subsection", "definition", "schedule_paragraph", "table_row"):
                    pt_top = stack[-1]["provision_type"]
                    if prov_scope and pt_top == "proviso":
                        break
                    if subc_scope and (pt_top == "sub_clause" or (not has_subc_on_stack and pt_top in _CLAUSE_TYPES)):
                        break
                    if clause_scope and pt_top in ("clause", "schedule_clause", "sub_clause"):
                        break
                    if is_sec10_1961 and pt_top in _CLAUSE_TYPES and stack[-1]["level"] == 1 and not sec_scope:
                        break
                    if not sec_scope and not prov_scope and not subc_scope and pt_top in _CLAUSE_TYPES and stack[-1]["level"] <= 2:
                        break
                    stack.pop()
            parent_id = _current_parent_id()
            enum = (m_exp.group(1) or "").upper()
            if not enum:
                existing_exp = sum(1 for ch in children_of_parent.get(parent_id, []) if ch["provision_type"] == "explanation")
                if existing_exp > 0:
                    enum = f"U{existing_exp + 1}"
                    lbl = f"Explanation (Unnumbered {existing_exp + 1})"
                else:
                    lbl = "Explanation"
            else:
                lbl = f"Explanation {enum}".strip()
            exp_lvl = (stack[-1]["level"] + 1) if stack else 1
            in_table = False
            _open_child(exp_lvl, "explanation", enum, lbl, ln)
            continue

        # Detect Illustration
        m_ill = _ILLUSTRATION_RE.match(ln)
        if m_ill:
            while stack and stack[-1]["provision_type"] in ("proviso", "explanation", "illustration"):
                stack.pop()
            _open_child((stack[-1]["level"] + 1) if stack else 1, "illustration", "1", "Illustration", ln)
            continue

        # Detect numbered rows inside TABLE (or numbered Rules/Paragraphs inside non-table Schedules!)
        m_row = _RULE_PARA_RE.match(ln)
        if m_row:
            rtok = m_row.group(1)
            rbody = (m_row.group(2) or "").strip()
            rnum_m = re.match(r"^(\d+)", rtok)
            rnum = int(rnum_m.group(1)) if rnum_m else 0
            looks_like_date_or_year = bool(
                re.match(r"^(?:st|nd|rd|th)\b|^(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\b", rbody, re.I)
                or (rnum >= 1900 and len(rbody) < 40)
            )

            # In Schedule II, exit inner Period sub-table automatically when outer Sl. No. 3 (`Any payment...`) starts!
            if in_sch_subtable and rnum == last_table_row_num + 1 and not looks_like_date_or_year and not re.match(r"^(?:1st|On or after|\d+%)", rbody, re.I):
                in_sch_subtable = False

            if in_table and not in_sch_subtable:
                is_seq_ok = (last_table_row_num == 0 and rnum in (1, 13)) or (rnum > last_table_row_num and rnum - last_table_row_num <= 6) or (rnum == last_table_row_num and rtok != last_table_row_tok)
                if not looks_like_date_or_year and (is_seq_ok or (sec_canon == "SCH_4" and rtok in ("13D", "13E"))):
                    while stack and stack[-1]["provision_type"] != "table":
                        stack.pop()
                    if not stack:
                        table_count += 1
                        _open_child(1, "table", str(table_count), f"Table {table_count}", "")
                    om_row = bool(re.match(r"^\[?(?:Omitted|\*{3})", rbody, re.I) and len(rbody) < 120)
                    _open_child(stack[-1]["level"] + 1, "table_row", rtok, f"Sl. No. {rtok}", ln, is_item_omitted=om_row)
                    last_table_row_num = max(last_table_row_num, rnum)
                    last_table_row_tok = rtok
                    continue

            is_para_seq = (last_sch_para_num == 0 and rnum in (1, 2)) or (rnum > last_sch_para_num and rnum - last_sch_para_num <= 25) or (rnum == last_sch_para_num and rtok != last_sch_para_tok)
            if is_sch and not in_table and not in_sch_subtable and rnum >= 1 and is_para_seq and not looks_like_date_or_year:
                while stack and stack[-1]["provision_type"] not in ("schedule_part",):
                    stack.pop()
                base_lvl = 1 if stack else 0
                om_para = bool(re.match(r"^\[?(?:Omitted|\*{3})", rbody, re.I) and len(rbody) < 120)
                _open_child(base_lvl + 1, "schedule_paragraph", rtok, f"Paragraph {rtok}", ln, is_item_omitted=om_para)
                last_sch_para_num = max(last_sch_para_num, rnum)
                last_sch_para_tok = rtok
                continue

        # Detect post-clause statutory continuation/consequence/exclusion limbs introducing a new nested list (`—` / `:-`)
        if not in_table and _OPEN_PUNCT_RE.search(ln) and stack:
            recent_3ln = " ".join(expanded_lines[max(0, idx_ln - 3) : idx_ln + 1])
            if re.search(r"\bthe\s+assessee\s+shall.*be\s+allowed\s+a\s+deduction.*\bof\s*(?:—|––|–|:-)\s*$", recent_3ln, re.I) and any(x["provision_type"] == "subsection" for x in stack):
                while stack and stack[-1]["provision_type"] != "subsection":
                    stack.pop()
                _open_child(stack[-1]["level"] + 1, "limb", "DEDUCTION", "Limb: Deduction", ln)
                continue
            if re.search(r"\band\s+as\s+reduced\s+by\s*,?\s*(?:—|––|–|:-)\s*$", ln, re.I) and any(x["provision_type"] == "explanation" for x in stack):
                while stack and stack[-1]["provision_type"] != "explanation":
                    stack.pop()
                _open_child(stack[-1]["level"] + 1, "limb", "REDUCTIONS", "Limb: Reductions", ln)
                continue
            if re.match(r"^he\s+shall\s+be\s+punishable\s*(?:—|––|–|:-)\s*$", ln, re.I) and any(x["provision_type"] in ("subsection", "clause") for x in stack):
                while stack and stack[-1]["provision_type"] not in ("subsection", "clause"):
                    stack.pop()
                _open_child(stack[-1]["level"] + 1, "limb", "PUNISH", "Limb: Punishment", ln)
                continue
            if re.search(r"\bapply\s+thereto\b.*(?:being\s+reckoned|specified|period).*(?:—|––|–|:-)\s*$", ln, re.I) and any(x["provision_type"] in ("subsection", "clause") for x in stack):
                while stack and stack[-1]["provision_type"] not in ("subsection", "clause"):
                    stack.pop()
                _open_child(stack[-1]["level"] + 1, "limb", "LIMITATION", "Limb: Limitation", ln)
                continue
            if re.match(r"^\[?(?:but\s+)?(?:does|shall)\s+not\s+include(?:\s+any\s+payment\s+towards\s+or\s+by\s+way\s+of)?\s*(?:—|––|–|:-)\s*$", ln, re.I) and any(x["provision_type"] in ("sub_clause", "clause") for x in stack):
                target_pt = next((x for x in reversed(stack) if x["provision_type"] in ("sub_clause", "clause") and not x.get("is_inner_alpha")), None)
                if target_pt is not None and any(children_of_parent.get(target_pt["id"], [])):
                    while stack and stack[-1]["id"] != target_pt["id"]:
                        stack.pop()
                    _open_child(stack[-1]["level"] + 1, "limb", "EXCLUSION", "Limb: Exclusion", ln)
                    continue

        # Detect parenthesized provision token `(1)`, `(a)`, `(i)`, `(A)`
        m_par = _PAREN_TOK_RE.match(ln)
        if m_par:
            tok = m_par.group(1).strip()
            rest = m_par.group(2).strip()

            # Ignore multi-number / letter table header lines like `(1) (2) (3)` or `(A) (B)`
            if re.match(r"^(?:\(\s*[A-Za-z0-9]+\s*\)\s*){2,}$", ln):
                child_buffers[_current_parent_id()].append(ln)
                continue

            # Guard wrapped cross-references like `(e) and (f)...`, `(i)], means—`, `(a), for the purposes...`, `(1) of regulation...`
            if re.match(r"^(?:and|or|of|to|read\s+with)\s+(?:\(|section|clause|sub-|item|regulation)", rest) or re.match(
                r"^(?:\d*[a-z]{0,2}\[)?\(\s*[A-Za-z0-9]+\s*\)\s*(?:\]\s*[,;.]|,\s*(?:for|of|in|to|as|under|by|shall|means|and|or)\b)",
                ln,
            ):
                child_buffers[_current_parent_id()].append(ln)
                continue

            is_bare_prev = bool(prev_ln and re.match(r"^(?:\d*[a-z]{0,2}\[)?\(\s*[0-9A-Za-z]+\s*\)$", prev_ln.strip()))

            # Unconditional mid-sentence wrap guard (except `; and` / `:` / `—`), never swallowing new definition `(14) "..."` or natural sequential sibling or bare token splits
            if prev_ln and not is_bare_prev and _WRAP_CONTINUE_END_RE.search(prev_ln):
                is_new_sec2_def = is_sec2 and bool(re.match(r"^\(\s*\d+[A-Z]*\s*\)\s*[“\"]", ln))
                is_seq_next = bool(
                    prev_ln.rstrip().endswith(",")
                    and any(_is_expected_sibling_tok(a["tok"], tok) and a["tok"] != tok for a in stack)
                )
                if not is_new_sec2_def and not is_seq_next:
                    child_buffers[_current_parent_id()].append(ln)
                    continue

            # Handle s. 206 dual-column `(A) Additions` vs `(B) Reductions` Table rows cleanly inside TABLE
            if in_table and table_mode == "s206_dual" and re.match(r"^\d+$", tok) and any(x["provision_type"] == "table" for x in stack):
                if re.match(r"^(?:Amounts?\s+(?:credited|debited)|Amount\s+being|The\s+amount(?:s|\s+or\s+the\s+aggregate)?\s+(?:of|referred|credited|debited|carried|withdrawn)|Deferred\s+tax|Notional|Expenditure|Provision\s+for|Dividend|Depreciation|Brought\s+forward)", rest, re.I) and "applicable only to an assessee" not in rest.lower() and "save as otherwise" not in rest.lower():
                    while stack and stack[-1]["provision_type"] != "table":
                        stack.pop()
                    tbl_node = stack[-1]
                    s206_row_hits[tok] += 1
                    col_tok = f"COL_{'A' if s206_row_hits[tok] % 2 == 1 else 'B'}_{tok}"
                    _open_child(tbl_node["level"] + 1, "table_row", col_tok, f"Sl. No. {tok} ({'Col A' if s206_row_hits[tok] % 2 == 1 else 'Col B'})", ln)
                    continue

            # Handle s. 204 dual-column Table (Col A Rates vs Col B Conditions)
            if in_table and table_mode == "s204_dual" and any(x["provision_type"] == "table" for x in stack):
                if active_col_tag == "COL_B" and ((re.match(r"^\d+%\s", rest) or re.match(r"^(?:i|ii)\b", tok)) and (re.search(r"\b\d+%|derived\s+from|income\s+deemed", rest, re.I) or (tok == "ii" and "no specific rate of tax" in rest.lower()))):
                    while stack and stack[-1]["provision_type"] != "table":
                        stack.pop()
                    active_col_tag = "COL_A2"
                    _open_child(stack[-1]["level"] + 1, "table_column", "A2", "Col. A (contd.)", "")
                elif active_col_tag == "COL_A2" and re.match(r"^e$", tok) and "fulfils all the conditions" in rest.lower():
                    while stack and stack[-1]["provision_type"] != "table":
                        stack.pop()
                    active_col_tag = "COL_B2"
                    _open_child(stack[-1]["level"] + 1, "table_column", "B2", "Col. B (contd.)", "")

            prev_opens = bool((prev_ln and _OPEN_PUNCT_RE.search(prev_ln)) or is_bare_prev)

            # In `s. 2` definitions, standalone `where,—` exits closed sub-clauses back to the active `definition` before `(A)..(E)`
            if is_sec2 and prev_ln and re.match(r"^where\s*,?\s*(?:—|––|–|:-)\s*$", prev_ln.strip(), re.I):
                while stack and stack[-1]["provision_type"] != "definition":
                    stack.pop()
                if stack and children_of_parent.get(stack[-1]["id"]) and (tok.isupper() or any(ch["id"].split("/")[-1].endswith(f"_{_sanitize_id_tok(tok)}") for ch in children_of_parent[stack[-1]["id"]])):
                    _open_child(stack[-1]["level"] + 1, "limb", "WHERE", "where,—", prev_ln)

            # Exit single-purpose nested TABLE (e.g. s. 2(22)(iii)(B) distance table or s. 70(2) table) when an ancestor's next sibling `(iv)` / `where,—` arrives
            if in_table and not is_sch and table_mode != "s206_dual":
                tbl_idx = next((i for i, x in enumerate(stack) if x["provision_type"] == "table"), None)
                if tbl_idx is not None and tbl_idx > 0:
                    outer_match = any(_is_expected_sibling_tok(a["tok"], tok) and a["tok"] != tok for a in stack[:tbl_idx] if a["provision_type"] in ("sub_clause", "clause", "subsection", "definition"))
                    if (outer_match and not re.match(r"^\d+$", tok)) or (is_sec2 and tok in ("A", "B") and "mean" in rest.lower()) or (re.match(r"^[a-z]$", tok) and sec_canon in ("2", "70") and "where," in prev_ln.lower()):
                        in_table = False
                        in_sch_subtable = False
                        while len(stack) > tbl_idx:
                            stack.pop()

            in_exp_or_prov = any(x["provision_type"] in ("explanation", "proviso") for x in stack)
            is_num_tok = bool(re.match(r"^\d+[A-Z]{0,4}$", tok))
            if is_num_tok:
                num_val = int(re.match(r"^\d+", tok).group(0))
                has_alpha_suf = bool(re.match(r"^\d+[A-Z]+$", tok))
                is_real_subsec_restart = (
                    not is_sch
                    and not is_sec2
                    and (
                        (has_alpha_suf and (is_sec10_1961 or (last_top_num > 0 and num_val >= last_top_num and (not rest or re.match(r"^[A-Z]", rest)))))
                        or (is_sec10_1961 and num_val >= 4 and last_top_num > 0 and num_val >= last_top_num)
                    )
                )
                if is_real_subsec_restart:
                    in_table = False
                    in_sch_subtable = False
                    stack.clear()
                    in_exp_or_prov = False

                # Exit `table` monotonically on section-level subsection `(1)..(N)` (including `206(3)..(5)` after dual-col table)
                is_top_subsec_kw = is_sec2 or any(kw in rest.lower() for kw in ("for the purposes", "where ", "nothing ", "notwithstanding", "in the case", "no ", "every ", "any ", "the ", "if ", "irrespective", "save as otherwise", "the provisions of this sub-section"))
                if in_table and not is_sch and is_top_subsec_kw and (table_mode != "s206_dual" or "(a)" in ln.lower()[:20] or "save as otherwise" in rest.lower()):
                    if last_top_num == 0 or last_top_num <= num_val <= last_top_num + 6:
                        in_table = False
                        in_sch_subtable = False
                        table_mode = ""
                        stack.clear()
                        in_exp_or_prov = False

                # Check if `(1)`, `(2)` is an inner list inside open `explanation`, `proviso`, `clause`, `sub_clause`, or `schedule_clause`
                # STRICT: `(2)`/`(3)` CANNOT attach as inner list unless `(1)` ALREADY exists inside `parent_cand` (or `num_val == 1`)!
                # And in `s. 10`, top clauses `(4D)/(23C)/(46)` (`has_alpha_suf` or `num_val >= 4` when `last_top_num >= 2`) NEVER nest inside an Explanation!
                if not is_sch and not is_sec2 and stack and not (is_sec10_1961 and (has_alpha_suf or (num_val >= 4 and last_top_num >= 3))):
                    parent_cand = None
                    for x in reversed(stack):
                        xkids = children_of_parent.get(x["id"], [])
                        if x["provision_type"] in ("explanation", "proviso", "clause", "sub_clause", "item") or (x["provision_type"] == "subsection" and (num_val > 1 or (num_val == 1 and not xkids))):
                            has_1 = any(ch["id"].split("/")[-1] in ("CLAUSE_1", "SUBCLAUSE_1", "SUBCLAUSE_L_1", "ITEM_1") for ch in xkids)
                            if has_1 and not any(ch["id"].split("/")[-1].endswith(f"_{_sanitize_id_tok(tok)}") for ch in xkids):
                                parent_cand = x
                                break
                            xbuf = " ".join(child_buffers.get(x["id"], []))
                            if num_val == 1 and not has_1 and (is_bare_prev or (x["provision_type"] != "subsection" and (_OPEN_PUNCT_RE.search(xbuf) or re.search(r"\b(?:namely|modifications|conditions|falls\s+short)\b", xbuf, re.I)))):
                                parent_cand = x
                                break
                    if parent_cand is not None:
                        p_is_expl_or_prov = parent_cand["provision_type"] in ("explanation", "proviso")
                        looks_like_top_subsec = (
                            num_val == last_top_num + 1
                            and not p_is_expl_or_prov
                            and not any(ch.get("sub") and re.search(r"\(1\)$", ch["sub"]) for ch in children_of_parent.get(parent_cand["id"], []))
                        )
                        if not looks_like_top_subsec:
                            nxt_lvl = parent_cand["level"] + 1
                            nxt_pt = "sub_clause" if parent_cand["provision_type"] in _CLAUSE_TYPES else ("item" if parent_cand["provision_type"] == "sub_clause" else "clause")
                            _open_child(nxt_lvl, nxt_pt, tok, f"({tok})", ln)
                            continue

                # Guard monotonic top-level progression in sections & s. 2 so backward `(4)`/`(1)` wraps don't duplicate
                in_nested_container = (not in_table) and any(
                    x["provision_type"] in ("item", "sub_clause", "explanation", "proviso", "schedule_paragraph") for x in stack
                )
                if not is_sch and (is_sec2 or not in_nested_container):
                    if num_val < last_top_num or (last_top_num > 0 and num_val > last_top_num + 12 and not is_sec10_1961):
                        child_buffers[_current_parent_id()].append(ln)
                        continue
                    last_top_num = num_val

            # Inside Schedule II Row 2 inner sub-table: outer `(b) the conditions of aggregate...` / `(c)` exits sub-table
            if in_sch_subtable and re.match(r"^\([b-z]\)", f"({tok})") and re.search(r"\b(?:conditions|following\s+sums|eligible\s+for)\b", rest, re.I):
                in_sch_subtable = False

            # Exit s. 536(2)(m) 5-row Table as soon as subsequent subsection (2) clause `(n)`..`(v)` opens!
            if in_table and not is_sch and sec_canon == "536" and re.match(r"^[n-z]$", tok) and re.search(r"\b(?:any\s+amount|where\s+|credit|the\s+deduction|any\s+scheme)\b", rest, re.I):
                in_table = False
                while stack and stack[-1]["provision_type"] != "subsection":
                    stack.pop()

            # Inside TABLE row (`Schedule` or `section`), preserve `(a)-(z)` clauses, `(i)-(v)` items, and `(A)-(D)` sub-items cleanly!
            if in_table and (any(x["provision_type"] == "table_row" for x in stack) or (table_mode == "s204_dual" and any(x["provision_type"] == "table_column" for x in stack))):
                if not is_sch and is_sec2 and re.match(r"^[d-z]$", tok) and not re.search(r"\b(?:for\s+the\s+use|if\s+no)\b", ln, re.I):
                    in_table = False
                    in_sch_subtable = False
                elif not in_sch_subtable and re.match(r"^[a-z]{1,2}$", tok) and not (_is_roman_token(tok, True) and (any(x["provision_type"] == "schedule_clause" for x in stack) or (table_mode == "s204_dual" and any(x["provision_type"] == "clause" for x in stack))) and prev_opens):
                    while stack and stack[-1]["provision_type"] not in ("table_row", "table_column"):
                        stack.pop()
                    p_now = _current_parent_id()
                    c_id_cand = f"CLAUSE_{_sanitize_id_tok(tok)}"
                    if any(ch["id"].endswith(f"/{c_id_cand}") for ch in children_of_parent.get(p_now, [])) and any(x["provision_type"] == "table_row" for x in stack):
                        row_n = next(x for x in reversed(stack) if x["provision_type"] == "table_row")
                        while stack and stack[-1]["id"] != row_n["id"]:
                            stack.pop()
                        n_cols = sum(1 for ch in children_of_parent.get(row_n["id"], []) if ch["provision_type"] == "table_column" or ch["id"].split("/")[-1].startswith("COL_"))
                        _open_child(row_n["level"] + 1, "table_column", f"C{n_cols + 1}", f"Col. {n_cols + 2}", "")
                    _open_child(stack[-1]["level"] + 1, "schedule_clause" if is_sch else "clause", tok, f"({tok})", ln)
                    continue
                elif re.match(r"^[ivx]+$", tok, re.I) and not in_sch_subtable:
                    if tok.isupper() and any(x["provision_type"] in ("item", "clause", "schedule_clause", "table_column") for x in stack):
                        while stack and stack[-1]["provision_type"] not in ("item", "schedule_clause", "clause", "table_row", "table_column"):
                            stack.pop()
                        _open_child(stack[-1]["level"] + 1, "sub_item", tok, f"({tok})", ln)
                        continue
                    while stack and stack[-1]["provision_type"] not in ("table_row", "table_column", "schedule_clause", "clause"):
                        stack.pop()
                    p_now = _current_parent_id()
                    it_id_cand = f"LITEM_{_sanitize_id_tok(tok)}" if tok.islower() else f"ITEM_{_sanitize_id_tok(tok)}"
                    if any(ch["id"].endswith(f"/{it_id_cand}") or ch["id"].endswith(f"/ITEM_{_sanitize_id_tok(tok)}") or ch["id"].endswith(f"/SUBCLAUSE_{_sanitize_id_tok(tok)}") for ch in children_of_parent.get(p_now, [])) and any(x["provision_type"] == "table_row" for x in stack):
                        row_n = next(x for x in reversed(stack) if x["provision_type"] == "table_row")
                        while stack and stack[-1]["id"] != row_n["id"]:
                            stack.pop()
                        n_cols = sum(1 for ch in children_of_parent.get(row_n["id"], []) if ch["provision_type"] == "table_column" or ch["id"].split("/")[-1].startswith("COL_"))
                        _open_child(row_n["level"] + 1, "table_column", f"C{n_cols + 1}", f"Col. {n_cols + 2}", "")
                    om_it = bool(re.match(r"^\[?(?:Omitted|\*{3})", rest, re.I) and len(rest) < 120)
                    _open_child(stack[-1]["level"] + 1, "item", tok, f"({tok})", ln, is_item_omitted=om_it)
                    continue
                elif re.match(r"^[A-Z]{1,2}$", tok) and not in_sch_subtable:
                    while stack and stack[-1]["provision_type"] not in ("item", "schedule_clause", "clause", "table_row", "table_column"):
                        stack.pop()
                    _open_child(stack[-1]["level"] + 1, "item", tok, f"({tok})", ln)
                    continue
                else:
                    child_buffers[_current_parent_id()].append(ln)
                    continue

            # Exit inner Schedule sub-table if outer `(b)`/`(3)` appears
            if in_sch_subtable and re.match(r"^\([b-z]\)", f"({tok})"):
                in_sch_subtable = False

            # Pop finished `explanation`/`proviso` (and inner clauses) when an enclosing outer sibling resumes (innermost-first so nested Explanations work cleanly!)
            is_distinct_multi_roman = bool(len(tok) >= 2 and _is_roman_token(tok, True))
            if (not prev_opens) or is_distinct_multi_roman:
                for enc_i in range(len(stack) - 1, -1, -1):
                    enc = stack[enc_i]
                    enc_last_kid = last_kid_tok.get(enc["id"], "")
                    direct_match = enc["provision_type"] in ("clause", "schedule_clause", "sub_clause") and _is_expected_sibling_tok(enc["tok"], tok) and enc["tok"] != tok
                    kid_match = enc["provision_type"] in ("subsection", "definition", "clause", "schedule_clause", "sub_clause") and bool(enc_last_kid) and _is_expected_sibling_tok(enc_last_kid, tok) and enc_last_kid != tok and (enc_last_kid.isupper() == tok.isupper())
                    if direct_match or kid_match:
                        first_ep_above = next((j for j in range(enc_i + 1, len(stack)) if stack[j]["provision_type"] in ("explanation", "proviso")), None)
                        if first_ep_above is not None:
                            cont_inner = any(
                                _is_expected_sibling_tok(s_in["tok"], tok)
                                and s_in["tok"] != tok
                                and (_is_roman_token(s_in["tok"], True) == _is_roman_token(tok, True))
                                and (s_in["tok"].isupper() == tok.isupper())
                                for s_in in stack[first_ep_above + 1 :]
                            )
                            if not cont_inner:
                                while len(stack) > (enc_i if direct_match else enc_i + 1):
                                    stack.pop()
                                break

            while (
                stack
                and stack[-1]["provision_type"] in ("proviso", "explanation")
                and re.match(r"^[a-z]{1,2}$", tok)
                and tok not in ("i", "v", "x")
                and not prev_opens
            ):
                p_txt = " ".join(child_buffers.get(stack[-1]["id"], []))
                if not _OPEN_PUNCT_RE.search(p_txt) and not any(ch["provision_type"] in ("clause", "item", "schedule_clause") for ch in children_of_parent.get(stack[-1]["id"], [])):
                    stack.pop()
                else:
                    break
            if (
                is_sec2
                and sec_canon == "2"
                and stack
                and stack[-1]["provision_type"] == "explanation"
                and _is_roman_token(tok, True)
                and not prev_opens
            ):
                stack.pop()

            # In Schedules, `(1), (2), (3)` sub-clauses inside an open `schedule_paragraph` pop inner children above `schedule_paragraph`!
            if is_sch and tok.isdigit():
                sch_p_idx = next((i for i, x in enumerate(stack) if x["provision_type"] == "schedule_paragraph"), None)
                if sch_p_idx is not None:
                    while len(stack) > sch_p_idx + 1:
                        stack.pop()
                    _open_child(stack[-1]["level"] + 1, "schedule_clause", tok, f"({tok})", ln)
                    continue

            # Offset nested clauses inside Explanation / Proviso / Table Row / Schedule Paragraph using relative container stack (prevents double-adding `base_c`)!
            c_idx = next(
                (i for i in range(len(stack) - 1, -1, -1) if stack[i]["provision_type"] in ("explanation", "proviso", "table_row", "schedule_paragraph", "limb")),
                None,
            )
            container_node = stack[c_idx] if c_idx is not None else None
            if container_node is not None and c_idx is not None:
                base_c = container_node["level"]
                clf_stack = [
                    {**x, "level": 0} if i == c_idx else {**x, "level": max(1, x["level"] - base_c)}
                    for i, x in enumerate(stack)
                    if i >= c_idx
                ]
            else:
                clf_stack = stack
            classified = _classify_token_level(tok, clf_stack, is_sec2=is_sec2, is_sec10_1961=is_sec10_1961, prev_opened_child=prev_opens, last_kid_by_pid=last_kid_tok, root_id=root_id)
            if classified is not None:
                lvl, ptype = classified
                if container_node is not None and (lvl > 1 or container_node["provision_type"] in ("schedule_paragraph", "table_row")):
                    lvl = container_node["level"] + lvl
                if is_sch and ptype in ("subsection", "definition"):
                    ptype = "schedule_paragraph" if not any(x["provision_type"] == "schedule_paragraph" for x in stack) else "schedule_clause"
                elif is_sch and ptype == "clause":
                    ptype = "schedule_clause"

                extra_note = None
                cand_stack = list(stack)
                while cand_stack and cand_stack[-1]["level"] >= lvl:
                    cand_stack.pop()
                cand_pid = cand_stack[-1]["id"] if cand_stack else root_id
                existing_siblings = children_of_parent.get(cand_pid, [])
                tok_san = _sanitize_id_tok(tok)
                # Case-aware candidate ID segment so uppercase `(A)`/`(I)` NEVER collides with lowercase `(a)`/`(i)`!
                if ptype == "clause" or ptype == "schedule_clause":
                    cand_seg = f"CLAUSE_{tok_san}"
                elif ptype == "sub_clause":
                    cand_seg = f"SUBCLAUSE_L_{tok_san}" if (tok.isalpha() and tok.islower() and not _is_roman_token(tok, True)) else f"SUBCLAUSE_{tok_san}"
                elif ptype == "item":
                    cand_seg = f"LITEM_{tok_san}" if (tok.isalpha() and tok.islower()) else f"ITEM_{tok_san}"
                elif ptype == "sub_item":
                    cand_seg = f"SUBITEM_L_{tok_san}" if (tok.isalpha() and tok.islower()) else f"SUBITEM_{tok_san}"
                else:
                    cand_seg = None

                # Explicit handling ONLY for verified printing repetitions in enacted 1961 statutory text:
                # 1961 s.157A(1) prints `(b)` twice; s.194I Expl(i) prints `(c)` twice; s.276B punishment limb prints `(ii)` twice.
                if cand_seg and any(ch["id"].split("/")[-1] == cand_seg for ch in existing_siblings):
                    if act_year == 1961 and sec_canon in ("157A", "194I", "276B"):
                        extra_note = f"Enacted statutory printing repetition: label '({tok})' appears twice sequentially under same parent in 1961 Act s. {sec_canon}"
                        tok = f"{tok}_REP2"
                    elif re.search(r"(?:punishable|but\s+(?:does|shall)\s+not\s+include|allowed\s+a\s+deduction.*of)\s*(?:—|––|–|:-|:)\s*$", " ".join(child_buffers.get(cand_pid, [])), re.I):
                        p_buf_txt = " ".join(child_buffers.get(cand_pid, []))
                        limb_tok = "PUNISH" if "punishable" in p_buf_txt.lower() else ("EXCLUSION" if "not include" in p_buf_txt.lower() else "DEDUCTION")
                        _open_child(lvl, "limb", limb_tok, f"Branch: {limb_tok.title()}", "")
                        lvl += 1

                mark_inner = bool(
                    stack
                    and lvl >= 3
                    and re.match(r"^[a-z]{1,2}$", tok)
                    and not _is_roman_token(tok, True)
                    and (
                        (tok == "a" and prev_opens and stack[-1]["provision_type"] in ("sub_clause", "item", "clause", "schedule_clause"))
                        or (lvl > (container_node["level"] if container_node else 0) + 2)
                    )
                )
                if not mark_inner and stack and stack[-1].get("is_inner_alpha") and stack[-1]["level"] == lvl and _is_expected_sibling_tok(stack[-1]["tok"], tok):
                    mark_inner = True
                if tok == "a" and prev_opens and cand_stack and cand_stack[-1]["provision_type"] in ("sub_clause", "item"):
                    mark_inner = True
                if tok == "a" and prev_opens and cand_stack and cand_stack[-1]["provision_type"] in _CLAUSE_TYPES and (_is_roman_token(cand_stack[-1]["tok"], True) or cand_stack[-1]["tok"] != "a"):
                    mark_inner = True

                om_child = bool(re.match(r"^\[?(?:\*{3}|Omitted|Repealed)", rest, re.I) and len(rest) < 120)
                _open_child(lvl, ptype, tok, f"({tok})", ln, is_item_omitted=om_child, is_inner_alpha=mark_inner, note_str=extra_note)
                continue

        child_buffers[_current_parent_id()].append(ln)

    # Finalize child source_text and hashes; normalize single-proviso labels consistently
    for entry in nodes[1:]:
        txt = " ".join(child_buffers.get(entry["id"], [])).strip()
        entry["source_text"] = txt
        entry["text_hash"] = _sha256_text(txt)
        # Check empty-body anomaly
        if not txt and not entry["has_children"] and not entry["is_omitted"]:
            exceptions.append({
                "id": entry["id"],
                "act": entry["act"],
                "section": entry["section"],
                "reason": "empty_leaf_node_after_parse",
            })

    # Verify operative parent with substantial body parsed cleanly
    if not is_omitted and len(clean_body) > 400 and len(nodes) == 1 and "table" not in clean_body.lower():
        # Single long narrative section without subsections - exclude inline wrapped cross-refs like 'sub-section\n(1)'
        joined_chk = "\n".join(clean_lines)
        if re.search(r"(?:^|\n)\(\s*1\s*\)", joined_chk) and not re.search(r"sub-section\s*\n\(\s*1\s*\)", joined_chk, re.I):
            exceptions.append({
                "id": root_id,
                "act": meta["act_name"],
                "section": sec_printed,
                "reason": "suspected_unparsed_subsection_1_present",
            })

    return nodes, recovered_omitted, exceptions


def build_inventories(
    db_path: str = DEFAULT_SQLITE_PATH,
    sources_dir: str = DEFAULT_SOURCES_DIR,
    audit_dir: str = DEFAULT_AUDIT_DIR,
) -> dict:
    """Build and write `inventory_1961.json`, `inventory_2025.json`, `inventory_summary.json`, `parser_exceptions.json`."""
    sec_2025, sec_1961, loader_notes = load_statutes_from_sqlite(db_path=db_path, sources_dir=sources_dir)

    # Load 2025 chapter mapping from official Finance Act 2026 index
    idx_path = os.path.join(sources_dir, "cbdt_act2025_index.json.gz")
    idx_by_ckey: Dict[str, dict] = {}
    chap25_nodes: Dict[str, dict] = {}
    if os.path.isfile(idx_path):
        with gzip.open(idx_path, "rt", encoding="utf-8") as fh:
            for item in json.load(fh).get("items") or []:
                ck = canon_base_key(str(item.get("sectionNumber") or item.get("title") or ""))
                if not ck:
                    continue
                idx_by_ckey[ck] = item
                ch_num = (item.get("chapterNumber") or "").strip().upper()
                ch_title = (item.get("chapterTitle") or ch_num).strip()
                if ch_num and ch_num.startswith("CHAPTER"):
                    ch_tok = ch_num.split(None, 1)[1].replace("-", "_").replace(" ", "_")
                    ch_id = f"ITA2025/CH_{ch_tok}"
                    if ch_id not in chap25_nodes:
                        chap25_nodes[ch_id] = {
                            "id": ch_id,
                            "act": ACT_META[2025]["act_name"],
                            "parent_id": None,
                            "provision_type": "chapter",
                            "hierarchy": [f"CH_{ch_tok}"],
                            "canon_section": f"CH_{ch_tok}",
                            "section": ch_num,
                            "sub": None,
                            "part": None,
                            "has_children": True,
                            "is_omitted": False,
                            "is_operative": True,
                            "source_text": ch_title,
                            "editorial_notes": None,
                            "source_reference": "cbdt_act2025_index.json.gz",
                            "applicable_version": ACT_META[2025]["applicable_version"],
                            "page_locator": None,
                            "text_hash": _sha256_text(ch_title),
                        }

    # Build 1961 chapter boundaries sequentially from leaked trailing CHAPTER markers
    chap1961_by_sec: Dict[str, str] = {}
    chap61_nodes: Dict[str, dict] = {}
    ordered_1961_secs = [
        k for k in sec_1961
        if not k.startswith("SCH_")
    ]
    current_ch61_id: Optional[str] = "ITA1961/CH_I"
    chap61_nodes[current_ch61_id] = {
        "id": current_ch61_id,
        "act": ACT_META[1961]["act_name"],
        "parent_id": None,
        "provision_type": "chapter",
        "hierarchy": ["CH_I"],
        "canon_section": "CH_I",
        "section": "CHAPTER I",
        "sub": None,
        "part": None,
        "has_children": True,
        "is_omitted": False,
        "is_operative": True,
        "source_text": "CHAPTER I - PRELIMINARY",
        "editorial_notes": None,
        "source_reference": "extract.sqlite (inferred structural boundary before s. 1)",
        "applicable_version": ACT_META[1961]["applicable_version"],
        "page_locator": None,
        "text_hash": _sha256_text("CHAPTER I - PRELIMINARY"),
    }
    for ck in ordered_1961_secs:
        chap1961_by_sec[ck] = current_ch61_id
        _bl, _nl, _pl, leaked_c = extract_clean_lines(sec_1961[ck]["text"])
        for lc in leaked_c:
            m_ch = re.match(r"^(?:\[Chapter|CHAPTER)\s+([IVXLCDM]+(?:-[A-Z]+|[A-Z])?)\b", lc)
            if m_ch:
                ctok = m_ch.group(1).upper().replace("-", "_")
                cid = f"ITA1961/CH_{ctok}"
                full_ch_txt = " ".join(leaked_c)
                ch_om = ("omitted" in full_ch_txt.lower()) or ("repealed" in full_ch_txt.lower())
                if cid not in chap61_nodes:
                    chap61_nodes[cid] = {
                        "id": cid,
                        "act": ACT_META[1961]["act_name"],
                        "parent_id": None,
                        "provision_type": "chapter",
                        "hierarchy": [f"CH_{ctok}"],
                        "canon_section": f"CH_{ctok}",
                        "section": f"CHAPTER {m_ch.group(1).upper()}",
                        "sub": None,
                        "part": None,
                        "has_children": not ch_om,
                        "is_omitted": ch_om,
                        "is_operative": not ch_om,
                        "source_text": full_ch_txt,
                        "editorial_notes": None,
                        "source_reference": f"extract.sqlite (trailer of s. {ck})",
                        "applicable_version": ACT_META[1961]["applicable_version"],
                        "page_locator": None,
                        "text_hash": _sha256_text(full_ch_txt),
                    }
                current_ch61_id = cid

    inv_2025: List[dict] = list(chap25_nodes.values())
    inv_1961: List[dict] = list(chap61_nodes.values())
    all_exceptions: List[dict] = []
    for ln in loader_notes:
        all_exceptions.append({"id": "LOADER_REPAIR", "act": "shared", "section": "loader", "reason": ln})

    # Parse all 2025 sections & Schedules
    for ck, obj in sec_2025.items():
        idx_m = idx_by_ckey.get(ck)
        ch_id = None
        if idx_m and (idx_m.get("chapterNumber") or "").upper().startswith("CHAPTER"):
            ctok = idx_m["chapterNumber"].strip().upper().split(None, 1)[1].replace("-", "_").replace(" ", "_")
            ch_id = f"ITA2025/CH_{ctok}"
        nodes, _rec, excs = parse_single_statute_unit(2025, obj, chap_id=ch_id, idx_meta=idx_m)
        inv_2025.extend(nodes)
        all_exceptions.extend(excs)

    # Parse all 1961 sections & Schedules + emit recovered embedded omitted sections explicitly
    seen_1961_roots: Set[str] = set()
    recovered_1961_all: List[dict] = []
    for ck, obj in sec_1961.items():
        seen_1961_roots.add(ck)
        nodes, rec_om, excs = parse_single_statute_unit(1961, obj, chap_id=chap1961_by_sec.get(ck), idx_meta=None)
        inv_1961.extend(nodes)
        recovered_1961_all.extend(rec_om)
        all_exceptions.extend(excs)

    seen_rec_canons: Set[str] = set(seen_1961_roots)
    for rec in recovered_1961_all:
        rc = rec["canon"]
        if not rc or rc in seen_rec_canons:
            continue
        seen_rec_canons.add(rc)
        ch_p = chap1961_by_sec.get(rec["host_section"])
        inv_1961.append({
            "id": f"ITA1961/S{rc}",
            "act": ACT_META[1961]["act_name"],
            "parent_id": ch_p,
            "provision_type": rec["kind"],
            "hierarchy": ([ch_p] if ch_p else []) + [f"S{rc}"],
            "canon_section": rc,
            "section": rec["printed"],
            "sub": None,
            "part": None,
            "has_children": False,
            "is_omitted": True,
            "is_operative": False,
            "source_text": (rec["title"] + ". " + rec["text"]).strip(". "),
            "editorial_notes": rec["text"],
            "source_reference": f"extract.sqlite:sections[act='Income-tax Act, 1961', section='{rec['host_section']}'] (trailing omitted entry)",
            "applicable_version": ACT_META[1961]["applicable_version"],
            "page_locator": f"trailing block of s. {rec['host_section']}",
            "text_hash": _sha256_text(rec["text"]),
        })

    def _summarize(items: List[dict]) -> dict:
        by_type = Counter(x["provision_type"] for x in items)
        top_secs = {
            x["canon_section"]
            for x in items
            if x["provision_type"] != "chapter" and "/" not in x["id"].split("/", 1)[1]
        }
        return {
            "total_entries": len(items),
            "top_level_units_and_recovered_stubs": len(top_secs),
            "by_provision_type": dict(sorted(by_type.items())),
            "omitted_or_repealed_count": sum(1 for x in items if x["is_omitted"]),
            "leaf_operative_count": sum(1 for x in items if not x["has_children"] and not x["is_omitted"] and x["provision_type"] != "chapter"),
        }

    summary = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "act_2025": _summarize(inv_2025),
        "act_1961": _summarize(inv_1961),
        "recovered_1961_embedded_omitted_count": len(seen_rec_canons) - len(seen_1961_roots),
        "parser_exception_count": len(all_exceptions),
    }

    os.makedirs(audit_dir, exist_ok=True)
    with open(os.path.join(audit_dir, "inventory_2025.json"), "w", encoding="utf-8") as fh:
        json.dump({"metadata": summary["act_2025"], "items": inv_2025}, fh, indent=2, ensure_ascii=False)
    with open(os.path.join(audit_dir, "inventory_1961.json"), "w", encoding="utf-8") as fh:
        json.dump({"metadata": summary["act_1961"], "items": inv_1961}, fh, indent=2, ensure_ascii=False)
    with open(os.path.join(audit_dir, "inventory_summary.json"), "w", encoding="utf-8") as fh:
        json.dump(summary, fh, indent=2, ensure_ascii=False)
    with open(os.path.join(audit_dir, "parser_exceptions.json"), "w", encoding="utf-8") as fh:
        json.dump({"count": len(all_exceptions), "exceptions": all_exceptions}, fh, indent=2, ensure_ascii=False)
    return summary


def main() -> None:
    ap = argparse.ArgumentParser(description="Build hierarchical statutory provision inventories for Project 4 Part 1")
    ap.add_argument("--db", default=DEFAULT_SQLITE_PATH)
    ap.add_argument("--sources", default=DEFAULT_SOURCES_DIR)
    ap.add_argument("--audit-dir", default=DEFAULT_AUDIT_DIR)
    args = ap.parse_args()
    rep = build_inventories(db_path=args.db, sources_dir=args.sources, audit_dir=args.audit_dir)
    print(json.dumps(rep, indent=2))


if __name__ == "__main__":
    main()
