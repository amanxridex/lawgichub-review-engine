"""Database-backed statutory and case-law authority verification & version-control checks."""
from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any, Callable, Dict, Iterable, List, Optional, Pattern, Sequence, Set, Tuple, Union

from .tools import LookupTracker

_BARE_CASE_RE = re.compile(
    r"\b([A-Z][A-Za-z0-9.&'\-]+(?:\s+[A-Z][A-Za-z0-9.&'\-]+){0,5})\s+(?:v\.|vs\.?)\s+"
    r"([A-Z][A-Za-z0-9.&'\-]+(?:\s+[A-Z][A-Za-z0-9.&'\-]+){0,5})"
)
_REPORTER_RE = re.compile(
    r"\(\d{4}\)\s+\d+\s+SCC\s+\d+|\[\d{4}\]\s+\d+\s+SCR\s+\d+|\d{4}\s+INSC\s+\d+|"
    r"AIR\s+\d{4}\s+(?:SC|Bom|Del|Mad|Cal|Kar|All|AP|Ker)\s+\d+"
)
_CITE_TAG_RE = re.compile(r"\[(?:cite|sec):([A-Za-z0-9_-]+)\]")
_SUBSTANTIVE_LAW_RE = re.compile(
    r"\b(?:Section|Sec\.|s\.|Article|Art\.|Order\s+[IVX]+|Rule\s+\d+|"
    r"Income-tax\s+Act|Limitation\s+Act|BNS|BNSS|BSA|CPC|CrPC|IPC|NI\s+Act|"
    r"POCSO|Registration\s+Act|Transfer\s+of\s+Property\s+Act|HMA|"
    r"Arbitration\s+Act|CGST|Companies\s+Act|Social\s+Security\s+Code|OSH\s+Code)\b",
    re.IGNORECASE,
)

# Statuses considered safe to rely on as authoritative statutory grounding.
VERIFIED_AUTHORITY_STATUSES = {"verified", "exact_match"}

# Canonical Act names mapped from common legal abbreviations/variants.
_ACT_ALIASES: Dict[str, str] = {
    "bns": "bharatiya nyaya sanhita",
    "bharatiya nyaya sanhita": "bharatiya nyaya sanhita",
    "bnss": "bharatiya nagarik suraksha sanhita",
    "bharatiya nagarik suraksha sanhita": "bharatiya nagarik suraksha sanhita",
    "bsa": "bharatiya sakshya adhiniyam",
    "bharatiya sakshya adhiniyam": "bharatiya sakshya adhiniyam",
    "ipc": "indian penal code",
    "indian penal code": "indian penal code",
    "crpc": "code of criminal procedure",
    "cr p c": "code of criminal procedure",
    "code of criminal procedure": "code of criminal procedure",
    "cpc": "code of civil procedure",
    "c p c": "code of civil procedure",
    "code of civil procedure": "code of civil procedure",
    "iea": "indian evidence act",
    "evidence act": "indian evidence act",
    "indian evidence act": "indian evidence act",
    "ni act": "negotiable instruments act",
    "negotiable instruments": "negotiable instruments act",
    "negotiable instruments act": "negotiable instruments act",
    "cgst": "central goods and services tax act",
    "cgst act": "central goods and services tax act",
    "gst": "central goods and services tax act",
    "central goods and services tax": "central goods and services tax act",
    "central goods and services tax act": "central goods and services tax act",
    "tpa": "transfer of property act",
    "transfer of property": "transfer of property act",
    "transfer of property act": "transfer of property act",
    "hma": "hindu marriage act",
    "hindu marriage": "hindu marriage act",
    "hindu marriage act": "hindu marriage act",
    "ibc": "insolvency and bankruptcy code",
    "pocso": "protection of children from sexual offences act",
    "pocso act": "protection of children from sexual offences act",
    "protection of children from sexual offences": "protection of children from sexual offences act",
    "protection of children from sexual offences act": "protection of children from sexual offences act",
    "rti": "right to information act",
    "rti act": "right to information act",
    "right to information act": "right to information act",
    "cpa": "consumer protection act",
    "consumer protection act": "consumer protection act",
    "contract act": "indian contract act",
    "indian contract act": "indian contract act",
    "sra": "specific relief act",
    "specific relief": "specific relief act",
    "specific relief act": "specific relief act",
    "arbitration act": "arbitration and conciliation act",
    "arbitration and conciliation": "arbitration and conciliation act",
    "arbitration and conciliation act": "arbitration and conciliation act",
    "registration act": "registration act",
    "companies act": "companies act",
    "limitation act": "limitation act",
    "income tax act": "income tax act",
    "social security code": "code on social security",
    "code on social security": "code on social security",
    "constitution": "constitution of india",
    "constitution of india": "constitution of india",
}

_PART_HDR_RE = re.compile(r"\[ACT:[^\n\]]*\|[^\n\]]*PART:[^\n\]]*\]")
_FOOTNOTE_LN_RE = re.compile(
    r"(?m)^\s*(?:\d+\.|\*)\s*(?:Subs?\.|Ins\.|Omitted|Added|Renumbered|Substituted|The\s+words?|Explanation\s+subs)[^\n]*"
)
_NOTES_HDR_RE = re.compile(r"(?ms)\nNotes:\s*\n.*$")
_XREF_PRE_RE = re.compile(
    r"(?:\b(?:sub-?sections?|sections?|clauses?|sub-?clauses?|items?|articles?|rules?|under|of|to|in|and|or)\s*)$",
    re.I,
)
_RULE_NEGATION_RE = re.compile(
    r"(?:"
    r"\b(?:this\s+(?:section|sub-?section|article|clause|period|limit|limitation)|period\s+of\s+(?:six\s+months|thirty\s+days|sixty\s+days|ninety\s+days|three\s+months)|time\s+limit|statutory\s+bar)[^\n.]{0,60}\b(?:shall\s+not\s+apply|does\s+not\s+apply|is\s+excluded)\b"
    r"|\bshall\s+not\s+be\s+barred\b"
    r"|\bis\s+not\s+barred\b"
    r"|\bnot\s+barred\s+by\b"
    r"|\bno\s+longer\s+in\s+force\b"
    r"|\bceases?\s+to\s+have\s+effect\b"
    r"|\bstands?\s+omitted\b"
    r"|\bhereby\s+omitted\b"
    r"|\bmerely\s+illustrative\b"
    r"|\bnot\s+limited\s+to\s+(?:thirty|sixty|ninety)\s+days\b"
    r")",
    re.IGNORECASE,
)

_MONTH_NUMS = {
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


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _collapse_ws(val: str) -> str:
    return re.sub(r"\s+", " ", val or "").strip()


def _canonical_act_core(act_name: str) -> str:
    """Normalize an Act name to its canonical core title (independent of enactment year)."""
    s = (act_name or "").lower().strip()
    s = re.sub(r"\(\s*\d+\s+of\s+\d{4}\s*\)", " ", s)
    s = re.sub(r",?\s*\b(?:18|19|20)\d{2}\b", " ", s)
    s = re.sub(r"[^a-z0-9]+", " ", s).strip()
    if s.startswith("the "):
        s = s[4:].strip()
    return _ACT_ALIASES.get(s, s)


def _extract_year(act_name: str) -> Optional[int]:
    m = re.search(r"\b(18\d{2}|19\d{2}|20\d{2})\b", act_name or "")
    return int(m.group(1)) if m else None


def _parse_date_value(raw: Any) -> Optional[date]:
    """Parse date object or common ISO / DMY / month-name strings into `date`."""
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return raw.date()
    if isinstance(raw, date):
        return raw
    s = str(raw).strip()
    if not s:
        return None
    s = re.sub(r"\b(\d{1,2})(?:st|nd|rd|th)\b", r"\1", s, flags=re.I)
    s = re.sub(r"\bday\s+of\b", " ", s, flags=re.I)
    s = re.sub(r"\s+", " ", s.replace(",", " ")).strip()

    m_ymd = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", s)
    if m_ymd:
        try:
            return date(int(m_ymd.group(1)), int(m_ymd.group(2)), int(m_ymd.group(3)))
        except ValueError:
            return None

    m_dmy = re.fullmatch(r"(\d{1,2})[./-](\d{1,2})[./-](\d{4})", s)
    if m_dmy:
        try:
            return date(int(m_dmy.group(3)), int(m_dmy.group(2)), int(m_dmy.group(1)))
        except ValueError:
            return None

    m_dmony = re.fullmatch(r"(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})", s)
    if m_dmony:
        mo = _MONTH_NUMS.get(m_dmony.group(2).lower())
        if mo:
            try:
                return date(int(m_dmony.group(3)), mo, int(m_dmony.group(1)))
            except ValueError:
                return None
    return None


def _parse_section_spec(section: str, subsection: Optional[str] = None) -> Tuple[str, Tuple[str, ...]]:
    """Split section/article/order identifier into `(base_num, sub_tokens)` cleanly."""
    sec_raw = str(section or "").strip()
    sec_raw = re.sub(r"^(?:section|sec\.?|s\.?|article|art\.?|order)\s+", "", sec_raw, flags=re.I).strip()

    extracted_sub = ""
    # Handle inputs like "VIII Rule 3" or "Order VIII Rule 15"
    m_ord_rule = re.match(r"^([ivxlcdm]+)\s+(rules?\s+.+)$", sec_raw, flags=re.I)
    if m_ord_rule:
        base_str = m_ord_rule.group(1).lower()
        extracted_sub = m_ord_rule.group(2).strip()
    else:
        m_base = re.match(r"^([0-9]+[a-z]?|[ivxlcdm]+)(.*)$", sec_raw, flags=re.I)
        if m_base:
            base_str = m_base.group(1).lower()
            extracted_sub = (m_base.group(2) or "").strip()
        else:
            base_str = sec_raw.lower()

    sub_spec = (subsection or "").strip() or extracted_sub
    tokens = _parse_sub_tokens(sub_spec)
    return base_str, tokens


def _parse_sub_tokens(spec: str) -> Tuple[str, ...]:
    s = (spec or "").strip()
    if not s:
        return ()
    tokens: List[str] = []
    if re.search(r"\bproviso\b", s, re.I):
        tokens.append("proviso")
        s = re.sub(r"\bproviso\b", "", s, flags=re.I).strip()
    if s and re.match(r"^rules?\s+", s, re.I):
        for rtok in re.findall(r"\d+[a-z]?", s, re.I):
            tokens.append(f"rule:{rtok.lower()}")
        return tuple(tokens)
    for m in re.finditer(r"\(\s*([0-9]+[a-z]?|[a-z]+)\s*\)", s, re.I):
        tokens.append(m.group(1).lower())
    m_rule = re.match(r"^(?:rules?\s+)?(\d+[a-z]?)$", s, re.I)
    if not tokens and m_rule:
        tokens.append(f"rule:{m_rule.group(1).lower()}")
    return tuple(tokens)


def _clean_text_and_notes(text: str) -> Tuple[str, str]:
    notes: List[str] = []
    t = text or ""
    m_notes = _NOTES_HDR_RE.search(t)
    if m_notes:
        notes.append(m_notes.group(0).strip())
        t = t[: m_notes.start()]
    t = _PART_HDR_RE.sub("", t)
    for fm in _FOOTNOTE_LN_RE.finditer(t):
        notes.append(fm.group(0).strip())
    t = _FOOTNOTE_LN_RE.sub("", t)
    return t, "\n".join(notes)


def _slice_clause_token(scope: str, tok: str) -> Optional[Tuple[str, str]]:
    prefix_pat = r"(?:\[\*\]|\[\d+\]|\d+\[|\*\[)?"
    if tok == "proviso":
        m = re.search(r"(?m)(?:^|\n)\s*" + prefix_pat + r"Provided\s+that\b", scope)
        if not m:
            return None
        rest = scope[m.end() :]
        m_end = re.search(r"(?m)\n\s*" + prefix_pat + r"(?:Explanation\b|\(\s*\d+\s*\))", rest)
        end_pos = m.end() + m_end.start() if m_end else len(scope)
        return scope[m.start() : end_pos], ""

    if tok.startswith("rule:"):
        rnum = tok.split(":", 1)[1]
        pat = re.compile(r"(?m)(?:^|\n)\s*" + prefix_pat + re.escape(rnum) + r"\.\s+[A-Z]")
        m = pat.search(scope)
        if not m:
            return None
        next_pat = re.compile(r"(?m)\n\s*" + prefix_pat + r"(\d+[A-Za-z]?)\.\s+[A-Z]")
        end_pos = len(scope)
        for nm in next_pat.finditer(scope, m.end()):
            if nm.group(1).lower() != rnum:
                end_pos = nm.start()
                break
        return scope[m.start() : end_pos], ""

    if re.fullmatch(r"\d+[a-z]?", tok):
        pat = re.compile(prefix_pat + r"\(\s*" + re.escape(tok) + r"\s*\)")
        start_m = None
        for m in pat.finditer(scope):
            pre = scope[max(0, m.start() - 30) : m.start()]
            line_pre = scope[scope.rfind("\n", 0, m.start()) + 1 : m.start()]
            is_line_start = bool(re.fullmatch(r"\s*" + prefix_pat, line_pre))
            is_title_dash = bool(
                re.search(r"(?:—|\.-|^\s*\d+[A-Z]?\.|\bSchedule\b|\bArticle\b)\s*" + prefix_pat + r"$", line_pre)
            )
            if (is_line_start or is_title_dash) and not _XREF_PRE_RE.search(pre):
                start_m = m
                break
        if not start_m:
            return None
        num_boundary_re = re.compile(r"(?m)\n\s*" + prefix_pat + r"\(\s*(\d+[A-Za-z]?)\s*\)")
        end_pos = len(scope)
        for nm in num_boundary_re.finditer(scope, start_m.end()):
            cand = nm.group(1).lower()
            if cand != tok and not _XREF_PRE_RE.search(scope[max(0, nm.start() - 30) : nm.start()]):
                end_pos = nm.start()
                break
        return scope[start_m.start() : end_pos], ""

    pat = re.compile(r"(?m)(?:^|\n)\s*" + prefix_pat + r"\(\s*" + re.escape(tok) + r"\s*\)")
    m = pat.search(scope)
    if not m:
        return None
    is_roman = bool(re.fullmatch(r"(?:i{1,3}|iv|vi{0,3}|i{1,3}[a-z])", tok))
    sib_pat = (
        re.compile(r"(?m)(?:^|\n)\s*" + prefix_pat + r"\(\s*(i{1,3}|iv|vi{0,3}|i{1,3}[a-z])\s*\)")
        if is_roman
        else re.compile(r"(?m)(?:^|\n)\s*" + prefix_pat + r"\(\s*([a-z])\s*\)")
    )
    first_sib = sib_pat.search(scope)
    chapeau = scope[: first_sib.start()].strip() if first_sib else ""
    end_pos = len(scope)
    for nm in sib_pat.finditer(scope, m.end()):
        end_pos = nm.start()
        break
    return scope[m.start() : end_pos], chapeau


def extract_clause_text(full_text: str, sub_tokens: Tuple[str, ...]) -> Tuple[Optional[str], str]:
    """Isolate hierarchical clause/subsection text plus section/clause footnotes."""
    cleaned, notes = _clean_text_and_notes(full_text)
    if not sub_tokens:
        return cleaned.strip(), notes
    scope = cleaned
    chapeaux: List[str] = []
    for tok in sub_tokens:
        res = _slice_clause_token(scope, tok)
        if res is None:
            return None, notes
        scope, chap = res
        if chap:
            chapeaux.append(chap)
    isolated = "\n".join([*chapeaux, scope.strip()]).strip() if chapeaux else scope.strip()
    return isolated, notes


def _extract_scoped_effective_date(
    raw_res: Dict[str, Any],
    clause_text: str,
    full_text: str,
    notes_text: str,
    sub_tokens: Tuple[str, ...],
) -> Tuple[Optional[date], Optional[date], str, str]:
    """Extract `(effective_from, effective_to, status_label, version_summary)` scoped to the target clause."""
    # 1. Explicit structured dates take precedence.
    eff_to = _parse_date_value(raw_res.get("effective_to") or raw_res.get("repealed_on"))
    explicit_eff_key_present = "effective_from" in raw_res or "amendment_effective_date" in raw_res
    if explicit_eff_key_present:
        eff_from = _parse_date_value(raw_res.get("effective_from") or raw_res.get("amendment_effective_date"))
        ver_lbl = str(raw_res.get("statutory_version") or raw_res.get("version_label") or "")
        if eff_from is not None:
            return eff_from, eff_to, "explicit_w_e_f", ver_lbl or f"w.e.f. {eff_from.isoformat()}"
        return None, eff_to, "missing", ver_lbl

    # 2. Scope footnotes/notes ONLY to notes affecting this clause or whole-section substitution.
    relevant_notes: List[str] = []
    notes_only_block = ""
    m_notes = _NOTES_HDR_RE.search(full_text or "")
    if m_notes:
        notes_only_block = m_notes.group(0)

    markers_in_clause = set(re.findall(r"(?<![A-Za-z0-9])(\d+|\*)\[", clause_text or ""))
    has_trailing_sub_bracket = bool(re.search(r"\]\s*$", (full_text.split("\nNotes:", 1)[0] or "").strip()))

    if not sub_tokens:
        relevant_notes.append(notes_text or "")
        relevant_notes.append(clause_text or "")
    else:
        for ln in (notes_text or "").splitlines():
            s_ln = ln.strip()
            if not s_ln:
                continue
            m_tag = re.match(r"^(?:Note\s+(\d+)\s*:|(\d+)\.\s+|(\*)\s+)", s_ln, re.I)
            if m_tag:
                note_num, foot_num, star = m_tag.group(1), m_tag.group(2), m_tag.group(3)
                if foot_num and foot_num in markers_in_clause:
                    relevant_notes.append(s_ln)
                elif star and "*" in markers_in_clause:
                    relevant_notes.append(s_ln)
                elif note_num and has_trailing_sub_bracket and re.search(r"\bSub\.\s+by\b", s_ln, re.I):
                    # Whole block/sub-section substitution Note (e.g. IT s.275 Note 22 w.e.f. 1-4-2025)
                    relevant_notes.append(s_ln)
        relevant_notes.append(clause_text or "")

    scoped_hay = "\n".join(relevant_notes)
    # Match explicit `w.e.f.` or `effective from` dates inside scoped notes/clause text.
    wef_dates: List[Tuple[date, str]] = []
    for m in re.finditer(
        r"(?:w\.e\.f\.?\s*|with\s+effect\s+from\s+|effective\s+from\s+|shall\s+come\s+into\s+force\s+on\s+(?:the\s+)?)"
        r"([0-9]{1,2}\s*[-./]\s*[0-9]{1,2}\s*[-./]\s*(?:19|20)\d{2}|"
        r"[0-9]{4}-[0-9]{1,2}-[0-9]{1,2}|"
        r"\d{1,2}(?:st|nd|rd|th)?\s+(?:day\s+of\s+)?[A-Za-z]+,?\s+(?:19|20)\d{2})",
        scoped_hay,
        re.I,
    ):
        raw_d = re.sub(r"\s*([-./])\s*", r"\1", m.group(1)).strip()
        dt = _parse_date_value(raw_d)
        if dt:
            ctx_m = _collapse_ws(scoped_hay[max(0, m.start() - 55) : m.end() + 10])
            wef_dates.append((dt, ctx_m))

    if wef_dates:
        # Latest applicable amendment effective date for the scoped block
        wef_dates.sort(key=lambda x: x[0])
        latest_dt, latest_ctx = wef_dates[-1]
        return latest_dt, eff_to, "explicit_w_e_f", latest_ctx

    # Check if clause carries an amendment marker `[...]` whose note lacks an effective date.
    if markers_in_clause or re.search(r"\b(?:Subs?\.|Ins\.)\s+by\b", scoped_hay, re.I):
        return None, eff_to, "footnote_date_missing", ""

    # Fallback: check Act-level explicit statutory commencement in text (e.g. "come into force on the 1st April, 2026")
    return None, eff_to, "unamended_act_baseline", ""


@dataclass
class VerifiedSection:
    """Result of verifying a statutory rule against the lookups database."""

    handle: Optional[str]
    act: str
    section: str
    unit: str
    title: str
    text: str
    verification_status: str
    binding_level: str = "statutory_primary"
    matched_keywords: Tuple[str, ...] = ()
    missing_keywords: Tuple[str, ...] = ()
    contradicting_phrases: Tuple[str, ...] = ()
    source_id: Optional[str] = None
    retrieved_at: str = ""
    statutory_version: str = ""
    matched_excerpt: str = ""
    is_authoritative: bool = False
    subsection: str = ""
    isolated_clause_text: str = ""
    relevant_date: Optional[str] = None
    amendment_effective_date: Optional[str] = None
    effective_to_date: Optional[str] = None
    version_applicable: Optional[bool] = None
    effective_date_status: str = ""
    savings_note: str = ""
    verification_notes: Tuple[str, ...] = ()


class AuthorityResolver:
    """Grounded verifier for statutes, sections, articles, clauses, versions, and precedents."""

    def __init__(self, tracker: Optional[LookupTracker] = None) -> None:
        self.tracker = tracker
        self._section_cache: Dict[tuple, VerifiedSection] = {}

    def verify_section(
        self,
        act: str,
        section: str,
        unit: str = "section",
        expected_keywords: Sequence[str] = (),
        effective_year_hint: Optional[int] = None,
        forbidden_contradictions: Sequence[str] = (),
        allow_search_fallback: bool = False,
        *,
        subsection: Optional[str] = None,
        relevant_date: Optional[date] = None,
        require_effective_date: bool = False,
        required_propositions: Sequence[Union[str, Pattern[str], Callable[[str], bool]]] = (),
        savings_applicable: Optional[bool] = None,
        allow_missing_subsection_fallback: bool = False,
        require_savings_when_undated: bool = False,
        savings_conflict: bool = False,
    ) -> VerifiedSection:
        """Fetch bare-act provision and independently verify Act, unit, section, clause, version, and proposition."""
        normalized_act = act.strip()
        eff_year = effective_year_hint if effective_year_hint is not None else (relevant_date.year if relevant_date else None)
        if (
            normalized_act.lower() in {"income-tax act", "income tax act"}
            and eff_year is not None
            and eff_year < 2026
        ):
            normalized_act = "Income-tax Act, 1961"

        req_base, sub_tokens = _parse_section_spec(section, subsection)
        sub_label = subsection or ("".join(f"({t})" if not t.startswith("rule:") else t for t in sub_tokens))
        rel_iso = relevant_date.isoformat() if relevant_date else None

        prop_key = tuple(
            p.pattern if isinstance(p, re.Pattern) else (getattr(p, "__name__", str(p)) if callable(p) else str(p))
            for p in required_propositions
        )
        key = (
            normalized_act.lower(),
            req_base,
            sub_tokens,
            unit.strip().lower(),
            tuple(expected_keywords),
            tuple(forbidden_contradictions),
            effective_year_hint,
            rel_iso,
            require_effective_date,
            prop_key,
            savings_applicable,
            allow_search_fallback,
            allow_missing_subsection_fallback,
            require_savings_when_undated,
            savings_conflict,
        )
        if key in self._section_cache:
            return self._section_cache[key]

        ts = _utc_now_iso()
        if self.tracker is None or getattr(self.tracker, "_lookups", None) is None:
            out = VerifiedSection(
                handle=None,
                act=normalized_act,
                section=section,
                unit=unit,
                title="",
                text="",
                verification_status="unavailable",
                missing_keywords=tuple(expected_keywords),
                retrieved_at=ts,
                subsection=sub_label,
                relevant_date=rel_iso,
                is_authoritative=False,
            )
            self._section_cache[key] = out
            return out

        lookups = self.tracker._lookups
        raw_res = lookups.get_section(normalized_act, section, unit=unit)
        if not raw_res and req_base and req_base != str(section).strip().lower():
            raw_res = lookups.get_section(normalized_act, req_base, unit=unit)

        if not raw_res:
            if allow_search_fallback and hasattr(lookups, "search_statutes"):
                snippets = lookups.search_statutes(f"{normalized_act} {section}", limit=3)
                if snippets:
                    self.tracker._record(snippets)
                    first_s = snippets[0] if isinstance(snippets, list) else {}
                    snip_only = VerifiedSection(
                        handle=first_s.get("handle"),
                        act=first_s.get("act") or normalized_act,
                        section=str(first_s.get("section") or section),
                        unit=str(first_s.get("unit") or unit),
                        title=first_s.get("title") or "",
                        text=first_s.get("snippet") or "",
                        verification_status="search_snippet_only",
                        missing_keywords=tuple(expected_keywords),
                        source_id=first_s.get("handle"),
                        retrieved_at=ts,
                        subsection=sub_label,
                        relevant_date=rel_iso,
                        is_authoritative=False,
                    )
                    self._section_cache[key] = snip_only
                    return snip_only

            unavail = VerifiedSection(
                handle=None,
                act=normalized_act,
                section=section,
                unit=unit,
                title="",
                text="",
                verification_status="unavailable",
                missing_keywords=tuple(expected_keywords),
                retrieved_at=ts,
                subsection=sub_label,
                relevant_date=rel_iso,
                is_authoritative=False,
            )
            self._section_cache[key] = unavail
            return unavail

        # ── Step 1: Conflicting multi-version records handling ──
        resolved_res, conflict_status, conflict_note = self._resolve_version_candidates(raw_res, relevant_date)
        if conflict_status:
            sample = resolved_res if isinstance(resolved_res, dict) else {}
            conf_out = VerifiedSection(
                handle=sample.get("handle"),
                act=str(sample.get("act") or normalized_act),
                section=str(sample.get("section") or section),
                unit=str(sample.get("unit") or unit),
                title=str(sample.get("title") or ""),
                text=str(sample.get("text") or ""),
                verification_status=conflict_status,
                missing_keywords=tuple(expected_keywords),
                source_id=sample.get("handle"),
                retrieved_at=ts,
                subsection=sub_label,
                relevant_date=rel_iso,
                version_applicable=False,
                effective_date_status="conflicting",
                verification_notes=(conflict_note,) if conflict_note else (),
                is_authoritative=False,
            )
            self._section_cache[key] = conf_out
            return conf_out

        raw_res = resolved_res
        if not isinstance(raw_res, dict) or not raw_res.get("handle"):
            unavail = VerifiedSection(
                handle=None,
                act=normalized_act,
                section=section,
                unit=unit,
                title="",
                text="",
                verification_status="unavailable",
                missing_keywords=tuple(expected_keywords),
                retrieved_at=ts,
                subsection=sub_label,
                relevant_date=rel_iso,
                is_authoritative=False,
            )
            self._section_cache[key] = unavail
            return unavail

        text = str(raw_res.get("text") or "")
        if not text.strip():
            snip_only = VerifiedSection(
                handle=raw_res.get("handle"),
                act=str(raw_res.get("act") or normalized_act),
                section=str(raw_res.get("section") or section),
                unit=str(raw_res.get("unit") or unit),
                title=str(raw_res.get("title") or ""),
                text=str(raw_res.get("snippet") or ""),
                verification_status="search_snippet_only" if raw_res.get("snippet") else "unavailable",
                missing_keywords=tuple(expected_keywords),
                source_id=raw_res.get("handle"),
                retrieved_at=ts,
                subsection=sub_label,
                relevant_date=rel_iso,
                is_authoritative=False,
            )
            self._section_cache[key] = snip_only
            return snip_only

        # ── Step 2: Independent Act, Unit, Section & Subsection Identity Verification ──
        returned_act = str(raw_res.get("act") or "")
        returned_sec = str(raw_res.get("section") or "")
        returned_unit = str(raw_res.get("unit") or "")
        title = str(raw_res.get("title") or "")

        if _canonical_act_core(normalized_act) != _canonical_act_core(returned_act):
            out = self._fail(
                raw_res, returned_act, returned_sec, returned_unit, title, text,
                "wrong_act", expected_keywords, ts, sub_label, rel_iso,
                note=f"Requested Act {normalized_act!r} does not match returned Act {returned_act!r}.",
            )
            self._section_cache[key] = out
            return out

        want_unit = (unit or "section").strip().lower()
        if not returned_unit or returned_unit.strip().lower() != want_unit:
            out = self._fail(
                raw_res, returned_act, returned_sec, returned_unit or "unknown", title, text,
                "wrong_unit", expected_keywords, ts, sub_label, rel_iso,
                note=f"Requested unit {want_unit!r} does not match returned unit {returned_unit!r}.",
            )
            self._section_cache[key] = out
            return out

        ret_base, ret_sub_tokens = _parse_section_spec(returned_sec, None)
        if ret_base != req_base:
            out = self._fail(
                raw_res, returned_act, returned_sec, returned_unit, title, text,
                "wrong_section", expected_keywords, ts, sub_label, rel_iso,
                note=f"Requested base {req_base!r} != returned {ret_base!r}.",
            )
            self._section_cache[key] = out
            return out

        if ret_sub_tokens and sub_tokens and ret_sub_tokens != sub_tokens:
            out = self._fail(
                raw_res, returned_act, returned_sec, returned_unit, title, text,
                "wrong_subsection", expected_keywords, ts, sub_label, rel_iso,
                note=f"Requested subsection {sub_tokens} != returned {ret_sub_tokens}.",
            )
            self._section_cache[key] = out
            return out

        # ── Step 3: Subsection / Clause-Level Isolation ──
        if sub_tokens and not (ret_sub_tokens and ret_sub_tokens == sub_tokens):
            isolated_clause, notes_text = extract_clause_text(text, sub_tokens)
            if isolated_clause is None:
                if not allow_missing_subsection_fallback:
                    out = self._fail(
                        raw_res, returned_act, returned_sec, returned_unit, title, text,
                        "clause_not_isolated", expected_keywords, ts, sub_label, rel_iso,
                        note=f"Target clause {sub_label or sub_tokens} could not be isolated from {returned_act} {returned_unit} {returned_sec}.",
                    )
                    self._section_cache[key] = out
                    return out
                isolated_clause = text
        else:
            _, notes_text = _clean_text_and_notes(text)
            isolated_clause = text

        # ── Step 4: Statutory Version, Repeal/Savings & Amendment Effective-Date Verification ──
        eff_from, eff_to, eff_status, parsed_ver = _extract_scoped_effective_date(
            raw_res, isolated_clause, text, notes_text, sub_tokens
        )
        req_year = _extract_year(normalized_act)
        ret_year = _extract_year(returned_act)
        stat_ver = parsed_ver or (str(ret_year) if ret_year else returned_act)
        eff_iso = eff_from.isoformat() if eff_from else None
        eff_to_iso = eff_to.isoformat() if eff_to else None
        raw_vstatus = str(raw_res.get("version_status") or raw_res.get("amendment_status") or "").strip().lower()

        ver_fail, ver_note, sav_note = self._check_version_applicability(
            normalized_act=normalized_act,
            returned_act=returned_act,
            req_year=req_year,
            ret_year=ret_year,
            eff_year=eff_year,
            relevant_date=relevant_date,
            eff_from=eff_from,
            eff_to=eff_to,
            eff_status=eff_status,
            raw_vstatus=raw_vstatus,
            require_effective_date=require_effective_date,
            savings_applicable=savings_applicable,
            require_savings_when_undated=require_savings_when_undated,
            savings_conflict=savings_conflict,
        )
        if ver_fail:
            fail_eff_status = (
                "outdated" if ver_fail in ("outdated_version", "superseded_version")
                else "future_effective" if ver_fail == "future_effective_amendment"
                else "repealed_not_saved" if ver_fail in ("repealed_not_saved", "not_applicable_due_to_savings")
                else eff_status
            )
            out = self._fail(
                raw_res, returned_act, returned_sec, returned_unit, title, text,
                ver_fail, expected_keywords, ts, sub_label, rel_iso,
                note=ver_note,
                statutory_version=stat_ver,
                isolated_clause=isolated_clause,
                amendment_eff=eff_iso,
                eff_to=eff_to_iso,
                eff_status=fail_eff_status,
                version_applicable=None if ver_fail in ("missing_effective_date", "conflicting_versions") else False,
                savings_note=sav_note,
            )
            self._section_cache[key] = out
            return out

        # ── Step 5: Record handle in tracker ONLY AFTER identity & version verification pass ──
        cache_args = {"act": normalized_act, "section": returned_sec, "unit": returned_unit}
        self.tracker._record(raw_res)
        self.tracker._cache[("get_section", str(sorted(cache_args.items())))] = raw_res

        # ── Step 6: Clause-Scoped Keyword, Contradiction & Proposition Verification ──
        # CRITICAL: search ONLY `isolated_clause` when subsection/clause was requested (or `title + "\n" + text` when whole unit requested)!
        search_raw = isolated_clause if sub_tokens else f"{title}\n{text}"
        search_norm = _collapse_ws(search_raw)
        hay = search_norm.lower()

        contradicting = tuple(fc for fc in forbidden_contradictions if _collapse_ws(fc).lower() in hay)
        matched = tuple(kw for kw in expected_keywords if _collapse_ws(kw).lower() in hay)
        missing = tuple(kw for kw in expected_keywords if _collapse_ws(kw).lower() not in hay)

        notes_out: List[str] = []
        if contradicting:
            status = "conflicting_text"
            is_auth = False
            notes_out.append(f"Contradicting wording found: {', '.join(contradicting)}")
        elif expected_keywords and missing:
            status = "partial_match"
            is_auth = False
            notes_out.append(f"Expected keywords missing inside target clause {sub_label or '(full unit)'}: {', '.join(missing)}")
        else:
            prop_ok, prop_msg = self._check_propositions(search_norm, expected_keywords, required_propositions)
            if not prop_ok:
                status = "proposition_not_established"
                is_auth = False
                notes_out.append(prop_msg)
            else:
                status = "verified"
                is_auth = True

        excerpt = ""
        if matched:
            first_k = _collapse_ws(matched[0]).lower()
            idx = hay.find(first_k)
            if idx != -1:
                excerpt = search_norm[max(0, idx - 50) : idx + 150].strip()
        if not excerpt:
            excerpt = _collapse_ws(isolated_clause)[:180].strip()

        verified = VerifiedSection(
            handle=raw_res["handle"],
            act=returned_act,
            section=returned_sec,
            unit=returned_unit,
            title=title,
            text=text,
            verification_status=status,
            binding_level="statutory_primary",
            matched_keywords=matched,
            missing_keywords=missing,
            contradicting_phrases=contradicting,
            source_id=f"{raw_res['handle']} ({returned_act} {returned_unit} {returned_sec}{sub_label})",
            retrieved_at=ts,
            statutory_version=stat_ver,
            matched_excerpt=excerpt,
            is_authoritative=is_auth,
            subsection=sub_label,
            isolated_clause_text=isolated_clause,
            relevant_date=rel_iso,
            amendment_effective_date=eff_iso,
            effective_to_date=eff_to_iso,
            version_applicable=True if is_auth else False,
            effective_date_status=eff_status,
            savings_note=sav_note,
            verification_notes=tuple(notes_out),
        )
        self._section_cache[key] = verified
        return verified

    def _resolve_version_candidates(
        self, raw_res: Any, relevant_date: Optional[date]
    ) -> Tuple[Any, Optional[str], str]:
        """Resolve multi-version lists or flag genuine conflicting/ambiguous version records."""
        if isinstance(raw_res, dict) and raw_res.get("version_conflict"):
            return raw_res, "conflicting_versions", "Lookup returned explicit version conflict flag."

        candidates: Optional[List[Dict[str, Any]]] = None
        if isinstance(raw_res, list):
            candidates = [c for c in raw_res if isinstance(c, dict)]
        elif isinstance(raw_res, dict) and isinstance(raw_res.get("versions"), list):
            candidates = [c for c in raw_res["versions"] if isinstance(c, dict)]

        if not candidates:
            return raw_res, None, ""
        if len(candidates) == 1:
            return candidates[0], None, ""

        # Multiple version records supplied: try exact non-overlapping date selection when `relevant_date` is known.
        if relevant_date is None:
            texts = {_collapse_ws(str(c.get("text") or "")) for c in candidates}
            if len(texts) > 1:
                return candidates[0], "conflicting_versions", "Multiple differing versions returned without relevant_date."
            return candidates[0], None, ""

        applicable: List[Dict[str, Any]] = []
        future_only: List[Dict[str, Any]] = []
        outdated_only: List[Dict[str, Any]] = []
        undated: List[Dict[str, Any]] = []

        for c in candidates:
            ef = _parse_date_value(c.get("effective_from") or c.get("amendment_effective_date"))
            et = _parse_date_value(c.get("effective_to") or c.get("repealed_on"))
            if ef is None and et is None:
                undated.append(c)
                continue
            if ef is not None and relevant_date < ef:
                future_only.append(c)
            elif et is not None and relevant_date >= et:
                outdated_only.append(c)
            else:
                applicable.append(c)

        if len(applicable) == 1 and not undated:
            return applicable[0], None, ""
        if len(applicable) > 1 or undated:
            texts = {_collapse_ws(str(c.get("text") or "")) for c in (applicable or undated)}
            if len(texts) > 1:
                return (applicable or undated)[0], "conflicting_versions", "Overlapping or un-dated conflicting versions apply on relevant_date."
            return (applicable or undated)[0], None, ""
        if future_only and not outdated_only:
            return future_only[0], "future_effective_amendment", "All returned amendment versions take effect after relevant_date."
        if outdated_only and not future_only:
            return outdated_only[-1], "outdated_version", "All returned versions expired prior to relevant_date."
        return candidates[0], "conflicting_versions", "Version timeline has gap or conflicting effective intervals."

    def _check_version_applicability(
        self,
        *,
        normalized_act: str,
        returned_act: str,
        req_year: Optional[int],
        ret_year: Optional[int],
        eff_year: Optional[int],
        relevant_date: Optional[date],
        eff_from: Optional[date],
        eff_to: Optional[date],
        eff_status: str,
        raw_vstatus: str,
        require_effective_date: bool,
        savings_applicable: Optional[bool],
        require_savings_when_undated: bool = False,
        savings_conflict: bool = False,
    ) -> Tuple[Optional[str], str, str]:
        """Verify version applicability against effective dates, repeal, and savings rules."""
        if savings_conflict:
            return (
                "conflicting_versions",
                "Conflicting tax-year or transition-date indicators prevent determining whether the prior or current statute applies.",
                "",
            )
        if raw_vstatus in ("outdated", "superseded", "archived"):
            return "outdated_version", f"Retrieved provision marks version_status={raw_vstatus!r}.", ""
        if raw_vstatus == "repealed" and not savings_applicable:
            return "repealed_not_saved", "Retrieved provision is marked repealed with no active savings basis.", ""

        if req_year is not None and ret_year is not None and req_year != ret_year:
            return "superseded_version", f"Requested Act year {req_year} != returned Act year {ret_year}.", ""

        if (
            eff_year is not None
            and "income-tax act" in returned_act.lower()
            and eff_year < 2026
            and ret_year == 2025
        ):
            return "superseded_version", "Income-tax Act, 2025 does not govern pre-2026-04-01 periods.", ""

        if eff_to is not None and relevant_date is not None and relevant_date >= eff_to:
            return (
                "outdated_version",
                f"Retrieved text ceased to apply on {eff_to.isoformat()} prior to relevant_date {relevant_date.isoformat()}.",
                "",
            )

        if eff_from is not None and relevant_date is not None and relevant_date < eff_from:
            return (
                "future_effective_amendment",
                f"Retrieved amendment takes effect w.e.f. {eff_from.isoformat()}, after relevant_date {relevant_date.isoformat()}.",
                "",
            )

        # Statutory repeal/commencement checks for Income-tax Act, 1961 vs 2025 and BNSS/BSA/BNS vs CrPC/IEA
        act_core = _canonical_act_core(returned_act)
        savings_note = ""

        if act_core == "income tax act" and ret_year == 1961:
            # Income-tax Act, 2025 commences 2026-04-01; s.536(2)(c)-(d) saves pre-2026-04-01 tax years ONLY.
            needs_s536_check = (
                savings_applicable is False
                or (relevant_date is not None and relevant_date >= date(2026, 4, 1))
            )
            s536_valid = False
            if needs_s536_check and self.tracker is not None:
                s536 = self.tracker._lookups.get_section("Income-tax Act, 2025", "536", unit="section")
                s536_valid = bool(s536 and "continue to apply" in (s536.get("text") or "").lower())
                if s536_valid:
                    self.tracker._record(s536)

            if savings_applicable is False:
                s536_msg = (
                    "Income-tax Act, 2025 s.536(2) verified, but this matter's tax year does not qualify for 1961 Act savings."
                    if s536_valid
                    else "Income-tax Act, 1961 excluded by explicit ineligible tax year."
                )
                return "repealed_not_saved", s536_msg, s536_msg

            if relevant_date is not None and relevant_date >= date(2026, 4, 1):
                if savings_applicable is True:
                    if s536_valid:
                        savings_note = "Saved under Income-tax Act, 2025 s.536(2)(c)-(d) for pre-01.04.2026 tax year."
                    else:
                        return "repealed_not_saved", "Unable to verify Income-tax Act, 2025 s.536 savings clause in database.", ""
                else:
                    return (
                        "repealed_not_saved",
                        f"Income-tax Act, 1961 repealed w.e.f. 2026-04-01 (s.536 IT Act 2025) and no pre-01.04.2026 tax-year savings established for relevant_date {relevant_date.isoformat()}.",
                        "",
                    )
            elif relevant_date is None and require_savings_when_undated and savings_applicable is not True:
                return (
                    "missing_effective_date",
                    "Income-tax Act, 1961 applicability cannot be assumed without a pre-01.04.2026 event date or established qualifying tax-year savings.",
                    "",
                )

        if act_core in ("bharatiya nagarik suraksha sanhita", "bharatiya sakshya adhiniyam", "bharatiya nyaya sanhita"):
            if savings_applicable is False:
                sav_ref = ""
                if self.tracker is not None:
                    sav_sec = "531" if act_core == "bharatiya nagarik suraksha sanhita" else ("170" if act_core == "bharatiya sakshya adhiniyam" else None)
                    if sav_sec:
                        sav_row = self.tracker._lookups.get_section(returned_act, sav_sec, unit="section")
                        if sav_row and "pending" in (sav_row.get("text") or "").lower():
                            self.tracker._record(sav_row)
                            sav_ref = f" (verified {returned_act} s.{sav_sec}(2))"
                return (
                    "not_applicable_due_to_savings",
                    f"Pre-01.07.2024 pending proceeding saved under CrPC/IEA via BNSS s.531(2) / BSA s.170(2){sav_ref}; {returned_act} inapplicable.",
                    f"Saved prior-code regime u/s 531(2) BNSS / 170(2) BSA{sav_ref}.",
                )
            if relevant_date is not None and relevant_date < date(2024, 7, 1):
                return (
                    "future_effective_amendment",
                    f"{returned_act} was not in force prior to 2024-07-01 (relevant_date={relevant_date.isoformat()}).",
                    "",
                )
            if relevant_date is None and require_savings_when_undated and savings_applicable is not True:
                return (
                    "missing_effective_date",
                    f"{returned_act} applicability (vs. prior-code savings) cannot be established without a verified FIR/proceeding commencement date.",
                    "",
                )

        if require_effective_date and eff_status != "explicit_w_e_f":
            return (
                "missing_effective_date",
                f"Effective-date evidence is required ({eff_status}) and could not be established from source text or metadata.",
                savings_note,
            )

        return None, "", savings_note

    @staticmethod
    def _check_propositions(
        search_norm: str,
        expected_keywords: Sequence[str],
        required_propositions: Sequence[Union[str, Pattern[str], Callable[[str], bool]]],
    ) -> Tuple[bool, str]:
        """Verify that statutory text establishes the required legal proposition, not mere keyword co-occurrence."""
        if _RULE_NEGATION_RE.search(search_norm):
            # Reject when negation target wasn't explicitly expected as statutory exception/prohibition wording
            low_exp = " ".join(k.lower() for k in expected_keywords)
            if "not apply" not in low_exp and "not be" not in low_exp and "nothing in" not in search_norm.lower():
                return False, "Statutory clause contains an explicit negation/exclusion defeating the asserted rule."

        for prop in required_propositions:
            if callable(prop):
                if not prop(search_norm):
                    return False, "Custom statutory proposition predicate failed inside target clause."
            elif isinstance(prop, re.Pattern):
                if not prop.search(search_norm):
                    return False, f"Required statutory proposition pattern /{prop.pattern}/ not established in clause."
            else:
                if not re.search(str(prop), search_norm, re.I | re.S):
                    return False, f"Required statutory proposition '{prop}' not established in clause."
        return True, ""

    @staticmethod
    def _fail(
        raw_res: Dict[str, Any],
        returned_act: str,
        returned_sec: str,
        returned_unit: str,
        title: str,
        text: str,
        status: str,
        expected_keywords: Sequence[str],
        ts: str,
        sub_label: str,
        rel_iso: Optional[str],
        *,
        note: str = "",
        statutory_version: str = "",
        isolated_clause: str = "",
        amendment_eff: Optional[str] = None,
        eff_to: Optional[str] = None,
        eff_status: str = "",
        version_applicable: Optional[bool] = None,
        savings_note: str = "",
    ) -> VerifiedSection:
        return VerifiedSection(
            handle=raw_res.get("handle"),
            act=returned_act,
            section=returned_sec,
            unit=returned_unit,
            title=title,
            text=text,
            verification_status=status,
            missing_keywords=tuple(expected_keywords),
            source_id=raw_res.get("handle"),
            retrieved_at=ts,
            statutory_version=statutory_version,
            matched_excerpt=_collapse_ws(isolated_clause or text)[:180],
            is_authoritative=False,
            subsection=sub_label,
            isolated_clause_text=isolated_clause,
            relevant_date=rel_iso,
            amendment_effective_date=amendment_eff,
            effective_to_date=eff_to,
            version_applicable=version_applicable,
            effective_date_status=eff_status,
            savings_note=savings_note,
            verification_notes=(note,) if note else (),
        )

    def search_supporting_judgment(
        self,
        query: str,
        court: Optional[str] = None,
        limit: int = 3,
    ) -> Optional[Dict[str, Any]]:
        """Query judgment lookup safely and retrieve full text before accepting."""
        if self.tracker is None or getattr(self.tracker, "_lookups", None) is None:
            return None
        hits = self.tracker._lookups.search_judgments(query, court=court, limit=limit)
        if not hits:
            return None
        self.tracker._record(hits)
        first = hits[0] if isinstance(hits, list) else None
        if first and first.get("handle"):
            full = self.tracker._lookups.get_judgment(first["handle"])
            if full and (full.get("text") or "").strip():
                self.tracker._record(full)
                return full
        return None

    @property
    def handles_seen(self) -> Set[str]:
        if self.tracker is None:
            return set()
        return set(self.tracker.handles_seen)


def sanitize_citation_prose(
    text: str,
    valid_handles: Set[str],
    authoritative_handle_by_name: Optional[Dict[str, str]] = None,
) -> str:
    """Enforce strict handle provenance on prose (no invented handles or untagged citations)."""
    if not text:
        return text

    def _check_tag(m: re.Match[str]) -> str:
        handle = m.group(1)
        if handle in valid_handles:
            return m.group(0)
        return f"[unverified: {handle}]"

    out = _CITE_TAG_RE.sub(_check_tag, text)

    def _tag_case_match(m: re.Match[str]) -> str:
        tail = out[m.end() : m.end() + 160].split("\n", 1)[0]
        if "[cite:" in tail or "[sec:" in tail or "[unverified:" in tail:
            return m.group(0)
        if authoritative_handle_by_name:
            name_low = m.group(0).lower()
            for cand_name, h in authoritative_handle_by_name.items():
                if cand_name in name_low and h in valid_handles:
                    return f"{m.group(0)} [cite:{h}]"
        return f"{m.group(0)} [unverified: {m.group(0)}]"

    pieces: List[str] = []
    pos = 0
    for m in _BARE_CASE_RE.finditer(out):
        if m.start() < pos:
            continue
        pieces.append(out[pos : m.start()])
        pieces.append(_tag_case_match(m))
        pos = m.end()
    pieces.append(out[pos:])
    out = "".join(pieces)

    pieces = []
    pos = 0
    for m in _REPORTER_RE.finditer(out):
        if m.start() < pos:
            continue
        tail = out[m.end() : m.end() + 160].split("\n", 1)[0]
        pieces.append(out[pos : m.start()])
        if "[cite:" in tail or "[sec:" in tail or "[unverified:" in tail:
            pieces.append(m.group(0))
        else:
            pieces.append(f"{m.group(0)} [unverified: {m.group(0)}]")
        pos = m.end()
    pieces.append(out[pos:])
    return "".join(pieces)


def assert_finding_provenance(
    finding: Dict[str, Any],
    valid_handles: Set[str],
) -> Dict[str, Any]:
    """Validate and clean finding authorities; keep uncertainty visible if rule authority failed verification."""
    out = dict(finding)
    raw_auths = out.get("authorities") or []
    cleaned_auths: List[Dict[str, str]] = []
    seen_handles: Set[str] = set()

    for auth in raw_auths:
        if not isinstance(auth, dict):
            continue
        handle = str(auth.get("handle") or "").strip()
        use = str(auth.get("use") or "").strip()
        if handle and handle in valid_handles and handle not in seen_handles:
            seen_handles.add(handle)
            cleaned_auths.append({"handle": handle, "use": use})

    out["authorities"] = cleaned_auths

    for fld in ("problem", "why_it_matters", "fix"):
        if isinstance(out.get(fld), str):
            out[fld] = sanitize_citation_prose(out[fld], valid_handles)

    vstat = out.get("_verification_status")
    body = f"{out.get('problem', '')} {out.get('why_it_matters', '')}"
    if (
        vstat not in (*VERIFIED_AUTHORITY_STATUSES, "fact_only", None)
        and _SUBSTANTIVE_LAW_RE.search(body)
        and not cleaned_auths
        and "[unverified:" not in body
    ):
        out["why_it_matters"] = (
            f"{out['why_it_matters']} [unverified: statutory authority ({vstat})]"
        ).strip()

    return out


def ensure_verified_list(handles: Iterable[str], valid_handles: Set[str]) -> List[str]:
    """Return sorted deduplicated subset of handles that are actually verified in handles_seen."""
    return sorted({h for h in handles if h in valid_handles})
