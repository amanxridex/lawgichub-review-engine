"""Deterministic document, date, calendar math, PDF-page, and inconsistency extractors."""
from __future__ import annotations

import calendar
import re
from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Tuple

from .models import DateEvent, PageSpan

# ── Text normalisation & PDF page mapping (matches trial_kit/validate.py semantics) ──

_PAGE_HDR_RE = re.compile(r"^=== Page (\d+)(?: ===|: NOT READ .*===)\s*$", re.MULTILINE)
_TRANSLATE = {
    **dict.fromkeys(map(ord, "\u2018\u2019\u201a\u201b\u2032\u02bc`\u00b4"), "'"),
    **dict.fromkeys(map(ord, '\u201c\u201d\u201e\u201f\u2033\u00ab\u00bb'), '"'),
    **dict.fromkeys(map(ord, "\u2010\u2011\u2012\u2013\u2014\u2015\u2212"), "-"),
}
_INVISIBLE = set("\u200b\u200c\u200d\u2060\ufeff\u00ad")
_TRAILING_SPACE_RE = re.compile(r"\s+")
_BLANK_PLACEHOLDER_RE = re.compile(r"_{3,}|\[\s*(?:INSERT|SPECIFY|DATE|NAME|AMOUNT|\.\.\.|BLANK|TO BE FILLED)[^\]]*\]|\[\s+\]")

_WORD_NUMS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
    "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17,
    "eighteen": 18, "twenty": 20, "twenty-four": 24, "thirty": 30, "thirty-six": 36,
    "forty-five": 45, "sixty": 60, "ninety": 90,
}

_MONTH_MAP = {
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

# Flexible date regex capturing DD.MM.YYYY, YYYY-MM-DD, "22nd September, 2026", etc.
_DATE_TOKEN_RE = re.compile(
    r"(?:"
    r"(?P<ymd>\d{4}-\d{2}-\d{2})"
    r"|(?P<dmy>\b\d{1,2}[./-]\d{1,2}[./-](?:19|20)\d{2}\b)"
    r"|(?P<dmy_short>\b\d{1,2}[./-]\d{1,2}[./-]\d{2}\b)"
    r"|(?P<dmony>\b\d{1,2}(?:st|nd|rd|th)?\s+(?:day\s+of\s+)?(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?),?\s+(?:19|20)\d{2}\b)"
    r"|(?P<mondy>\b(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+\d{1,2}(?:st|nd|rd|th)?,?\s+(?:19|20)\d{2}\b)"
    r")",
    re.IGNORECASE,
)


def normalise(s: str) -> str:
    """Normalise whitespace, quotes, dashes, and invisible chars identically to validate.py."""
    out: List[str] = []
    space = True
    for ch in s or "":
        if ch in _INVISIBLE:
            continue
        if ch.isspace():
            if not space:
                out.append(" ")
                space = True
            continue
        out.append(ch.translate(_TRANSLATE).lower())
        space = False
    return "".join(out).strip()


def index_pdf_pages(doc_text: str) -> List[PageSpan]:
    """Return ordered character spans for every `=== Page N ===` body in `doc_text`."""
    spans: List[PageSpan] = []
    matches = list(_PAGE_HDR_RE.finditer(doc_text or ""))
    for i, m in enumerate(matches):
        page_num = int(m.group(1))
        body_start = m.end()
        if body_start < len(doc_text) and doc_text[body_start] == "\n":
            body_start += 1
        body_end = matches[i + 1].start() if i + 1 < len(matches) else len(doc_text)
        spans.append(PageSpan(page=page_num, body_start=body_start, body_end=body_end, raw_start=m.start()))
    return spans


def page_for_offset(doc: Dict[str, Any], offset: int) -> Optional[int]:
    """Return 1-based PDF page number containing `offset`, or None for non-PDF / unfound."""
    if doc.get("format") != "pdf":
        return None
    for span in index_pdf_pages(doc.get("text") or ""):
        if span.body_start <= offset < span.body_end:
            return span.page
    return None


def locate_pdf_page(doc: Dict[str, Any], quote: str) -> Optional[int]:
    """Return exact 1-based PDF page where `quote` starts (strictly matching validate.py)."""
    if doc.get("format") != "pdf":
        return None
    nq = normalise(quote)
    if not nq:
        return None
    text = doc.get("text") or ""
    spans = index_pdf_pages(text)
    if not spans:
        return None

    for idx, span in enumerate(spans):
        body = normalise(text[span.body_start : span.body_end])
        if nq in body:
            return span.page
        if idx + 1 < len(spans):
            # Allow quotes spanning the boundary into the next page while starting on span.page.
            nxt = spans[idx + 1]
            combined = normalise(text[span.body_start : nxt.body_end])
            pos = combined.find(nq)
            if pos != -1 and pos < len(body):
                return span.page
    return None


def repair_quote_to_doc(doc: Dict[str, Any], quote: str, max_len: int = 240) -> Optional[str]:
    """Strip page markers and recover an exact verbatim substring of `doc['text']`."""
    text = doc.get("text") or ""
    if not text or not quote:
        return None
    cleaned = re.sub(r"=== Page \d+ ===\s*", "", quote).strip()
    if len(cleaned) > max_len:
        cleaned = cleaned[:max_len].rsplit(" ", 1)[0].strip() or cleaned[:max_len]
    if not cleaned:
        return None

    # Exact normalised match first.
    if normalise(cleaned) in normalise(text):
        return cleaned

    # Sub-window recovery on whitespace-collapsed document text.
    words = cleaned.split()
    ntext = normalise(text)
    for win in (min(len(words), 10), min(len(words), 6), 4):
        if win < 3 or len(words) < win:
            continue
        for start in range(0, len(words) - win + 1):
            sub = " ".join(words[start : start + win])
            if normalise(sub) in ntext:
                return sub
    return None


def make_quote_at(doc: Dict[str, Any], start: int, end: int, max_len: int = 210) -> Tuple[Optional[int], str]:
    """Extract a clean single-page quote around `[start, end]` without crossing PDF page markers."""
    text = doc.get("text") or ""
    page = page_for_offset(doc, start)
    span_lo, span_hi = 0, len(text)
    if page is not None:
        for sp in index_pdf_pages(text):
            if sp.page == page:
                span_lo, span_hi = sp.body_start, sp.body_end
                break

    line_start = max(span_lo, text.rfind("\n", span_lo, start) + 1)
    line_end = text.find("\n", end, span_hi)
    if line_end == -1:
        line_end = min(span_hi, end + 120)
    snippet = text[line_start:line_end].strip()
    snippet = re.sub(r"=== Page \d+ ===\s*", "", snippet).strip()
    if len(snippet) > max_len:
        rel_start = max(0, start - line_start - 40)
        snippet = text[line_start + rel_start : min(span_hi, line_start + rel_start + max_len)].strip()
        snippet = re.sub(r"=== Page \d+ ===\s*", "", snippet).strip()
    repaired = repair_quote_to_doc(doc, snippet, max_len=max_len)
    if repaired:
        verified_page = locate_pdf_page(doc, repaired) if doc.get("format") == "pdf" else None
        return verified_page, repaired
    fallback = text[start : min(span_hi, end + 60)].replace("\n", " ").strip()[:max_len]
    verified_page = locate_pdf_page(doc, fallback) if doc.get("format") == "pdf" else None
    return verified_page, fallback


# ── Calendar & leap-year safe date utilities ──


def parse_date_token(raw: str, default_century: int = 2000) -> Optional[date]:
    """Parse common legal date formats strictly; returns None on invalid calendar dates."""
    if not raw:
        return None
    s = raw.strip()
    # Normalize ordinal days + "day of"
    s = re.sub(r"\b(\d{1,2})(?:st|nd|rd|th)\b", r"\1", s, flags=re.IGNORECASE)
    s = re.sub(r"\bday\s+of\b", " ", s, flags=re.IGNORECASE)
    s = re.sub(r"\s+", " ", s.replace(",", " ")).strip()

    m_ymd = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", s)
    if m_ymd:
        y, mo, d = int(m_ymd.group(1)), int(m_ymd.group(2)), int(m_ymd.group(3))
        try:
            return date(y, mo, d)
        except ValueError:
            return None

    m_dmy = re.fullmatch(r"(\d{1,2})[./-](\d{1,2})[./-](\d{2,4})", s)
    if m_dmy:
        d, mo, y = int(m_dmy.group(1)), int(m_dmy.group(2)), int(m_dmy.group(3))
        if y < 100:
            y += default_century
        try:
            return date(y, mo, d)
        except ValueError:
            return None

    m_dmony = re.fullmatch(r"(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})", s)
    if m_dmony:
        d = int(m_dmony.group(1))
        mo = _MONTH_MAP.get(m_dmony.group(2).lower())
        y = int(m_dmony.group(3))
        if mo:
            try:
                return date(y, mo, d)
            except ValueError:
                return None

    m_mondy = re.fullmatch(r"([A-Za-z]+)\s+(\d{1,2})\s+(\d{4})", s)
    if m_mondy:
        mo = _MONTH_MAP.get(m_mondy.group(1).lower())
        d = int(m_mondy.group(2))
        y = int(m_mondy.group(3))
        if mo:
            try:
                return date(y, mo, d)
            except ValueError:
                return None

    return None


def add_months(dt: date, months: int, keep_month_end: bool = False) -> date:
    """Add calendar months accurately, handling 28/29/30/31-day months and leap years."""
    zero_based_month = (dt.month - 1) + months
    year = dt.year + zero_based_month // 12
    month = (zero_based_month % 12) + 1
    max_day = calendar.monthrange(year, month)[1]
    if keep_month_end and dt.day == calendar.monthrange(dt.year, dt.month)[1]:
        day = max_day
    else:
        day = min(dt.day, max_day)
    return date(year, month, day)


def add_years(dt: date, years: int) -> date:
    """Add calendar years cleanly, mapping Feb 29 -> Feb 28 in non-leap target years."""
    target_year = dt.year + years
    max_day = calendar.monthrange(target_year, dt.month)[1]
    return date(target_year, dt.month, min(dt.day, max_day))


def end_of_quarter(dt: date) -> date:
    """Return calendar quarter end date (Mar 31, Jun 30, Sep 30, Dec 31)."""
    q_month = ((dt.month - 1) // 3 + 1) * 3
    return date(dt.year, q_month, calendar.monthrange(dt.year, q_month)[1])


def financial_year_end(dt: date) -> date:
    """Return Indian financial year end (March 31) containing `dt`."""
    fy_year = dt.year + 1 if dt.month >= 4 else dt.year
    return date(fy_year, 3, 31)


def is_after_july_2024_criminal_cutoff(dt: date) -> bool:
    """Return True if date falls on or after India criminal codes enforcement date (2024-07-01)."""
    return dt >= date(2024, 7, 1)


# ── General request & document profile extraction ──


def infer_review_kind_and_handoff(case: Dict[str, Any]) -> Tuple[str, Optional[Dict[str, Any]]]:
    """Deterministically infer expected `review_kind` and `handoff` from request + context."""
    req = case.get("request") or {}
    req_text = (req.get("text") or "").strip()
    focus_norm = (req.get("focus") or "").strip().lower().replace("_", " ")
    req_low = req_text.lower()

    # Handoff rules per FORMAT.md / BRIEF.md
    handoff: Optional[Dict[str, Any]] = None
    rewrite_pats = (
        r"\b(?:redraft|rewrite|re-draft|re-write|updated\s+draft|clean\s+draft|corrected\s+draft|"
        r"draft\s+it\s+again|give\s+me\s+(?:the\s+)?(?:revised|updated|new)\s+draft|"
        r"tighten\s+this\s+agreement|do\s+the\s+necess?ary\s+changes|put\s+in\s+the\s+paper\s+book)\b"
    )
    if re.search(rewrite_pats, req_low):
        handoff = {"wanted": "rewrite", "note": "User also requested an updated/rewritten draft or direct edits after review."}
    elif re.search(
        r"\b(?:wait\s+(?:till|until|for)\s+(?:i|my|further)|hold\s+off\s+until|do\s+not\s+rewrite\s+yet|ask\s+before)\b",
        req_low,
    ):
        handoff = {"wanted": "wait", "note": "User asked to wait for further instructions before drafting."}

    # Review kind rules
    explicit_score = bool(
        re.search(
            r"\b(?:score\s+(?:it|this)|grade\s+(?:this|the)\s+memorial|give\s+(?:it\s+)?marks?\s+out\s+of\s+(?:10|100)|marks?\s+out\s+of\s+(?:10|100))\b",
            req_low,
        )
        and not re.search(r"so\s+that\s+it\s+scores", req_low)
    )
    if "score" in focus_norm or explicit_score:
        return "score", handoff
    if "client risk" in focus_norm:
        return "client_risks", handoff
    if "legal accuracy" in focus_norm or (
        re.search(r"\b(?:check|verify)\s+(?:all\s+(?:the\s+)?)?(?:sections|laws|judgements|judgments)\b", req_low)
        and not re.search(r"\b(?:review\s+it|suggest\s+changes|drafting|full\s+review)\b", req_low)
    ):
        return "law_only", handoff

    # Question-driven vs full document review:
    # A review that also asks to review/check/find loopholes/suggest changes is `full`,
    # whereas a focused targeted question without broad review wording is `direct_answer`.
    asks_question = "?" in req_text or bool(
        re.search(r"\b(?:can\s+i|can\s+we|should\s+i|should\s+we|is\s+(?:it|this)|whether|which\s+section)\b", req_low)
    )
    asks_full_review = (
        "full review" in focus_norm or focus_norm == "full"
        or bool(re.search(r"\b(?:review|analyse|analyze|check\s+the\s+document|suggest\s+changes|find\s+(?:out\s+)?(?:the\s+)?loopholes|proofread|errors\s+and\s+improvements)\b", req_low))
    )
    if asks_question and not asks_full_review and not focus_norm:
        return "direct_answer", handoff
    return "full", handoff


def _doc_is_judgment_or_order(doc: Dict[str, Any]) -> Tuple[bool, bool]:
    """Return `(is_judgment_or_order, is_supreme_court_judgment)` for a single document."""
    raw = doc.get("text") or ""
    clean = re.sub(r"(?m)^=== Page \d+(?: ===|: NOT READ .*===)\s*", "", raw).strip()
    head = clean[:2500]
    head_low = head.lower()
    tail_low = clean[-1800:].lower() if len(clean) > 1800 else head_low
    name_low = (doc.get("name") or "").lower()

    has_judgment_signal = bool(
        re.search(
            r"\b(?:j\s*u\s*d\s*g\s*m\s*e\s*n\s*t|reportable|coram\s*:|per\s+curiam|"
            r"leave\s+granted\.?|pronounced\s+in\s+(?:the\s+)?open\s+court|"
            r"called\s+on\s+for\s+pronouncement)\b",
            head_low + "\n" + tail_low,
        )
        or re.search(r"in\s+the\s+supreme\s+court\s+of\s+india", head_low)
        or re.search(r"(?:^|\n)\s*[A-Z][A-Z .]{2,30},\s*J\.\s*(?:$|\n)", head)
        or re.search(r"\b(?:appeal|appeals)\s+(?:is|are)\s+(?:allowed|dismissed|disposed\s+of)\b", tail_low)
    )
    has_court_order_header = bool(
        (any(k in head_low for k in ("order", "judgment", "decree", "pronounced in open court"))
         and any(k in head_low for k in ("hon'ble", "judge", "magistrate", "tribunal", "court of", "supreme court")))
        or ("judgment" in name_low or "order" in name_low)
    )
    looks_like_draft_pleading_or_appeal_filing = bool(
        re.search(
            r"\b(?:written\s+statement|para-?wise\s+reply|petitioner\s+most\s+respectfully\s+sheweth|"
            r"objections\s+to\s+the|first\s+appeal\s+(?:under|before)|appeal\s+under\s+section\s+96|"
            r"memorandum\s+of\s+(?:appeal|first\s+appeal)|note\s+(?:for|to)\s+counsel|"
            r"copy\s+application\s+presented)\b",
            clean.lower(),
        )
    )
    is_sc = bool(
        re.search(r"in\s+the\s+supreme\s+court\s+of\s+india", head_low)
        and (has_judgment_signal or has_court_order_header)
        and not looks_like_draft_pleading_or_appeal_filing
    )
    is_judg = bool((has_judgment_signal or has_court_order_header) and not looks_like_draft_pleading_or_appeal_filing)
    return is_judg, is_sc


def infer_document_roles(case: Dict[str, Any]) -> Dict[str, Any]:
    """Identify general legal domain and document types present in the case bundle."""
    docs = case.get("documents") or []
    combined = "\n".join((d.get("text") or "") for d in docs)
    req_text = ((case.get("request") or {}).get("text") or "")
    all_low = (combined + "\n" + req_text).lower()

    has_court_order = False
    is_sc_judgment = False
    all_docs_judgments = bool(docs)
    for d in docs:
        is_j, is_sc = _doc_is_judgment_or_order(d)
        if is_j:
            has_court_order = True
        else:
            all_docs_judgments = False
        if is_sc:
            is_sc_judgment = True

    first_raw = (docs[0].get("text") or "") if docs else ""
    first_page1 = re.split(r"(?m)^=== Page 2\b", first_raw, maxsplit=1)[0]
    first_head = re.sub(r"(?m)^=== Page \d+ ===\s*", "", first_page1)[:1200].lower()
    is_final_judgment_or_order = bool(docs and all_docs_judgments and has_court_order)

    is_civil_appeal = bool(
        re.search(
            r"\b(?:decree|first\s+appeal|section\s+96|o\.s\.|original\s+suit|"
            r"junior\s+civil\s+judge|senior\s+civil\s+judge|"
            r"civil\s+appeal(?:\s+no\.?)?|civil\s+appellate\s+jurisdiction|"
            r"arising\s+out\s+of\s+s\.?l\.?p\.?\s*\(\s*c\s*\))\b",
            all_low,
        )
    )
    # Article 116 filing limitation applies to pending lower-court / High Court first appeals,
    # NOT already-decided Supreme Court Civil Appeal judgments.
    is_decided_sc_appeal = bool(is_sc_judgment and is_final_judgment_or_order)
    is_pending_civil_appeal_limitation = bool(
        is_civil_appeal
        and not is_decided_sc_appeal
        and not (
            is_final_judgment_or_order
            and re.search(r"\b(?:appeal|appeals)\s+(?:is|are)\s+(?:allowed|dismissed|disposed\s+of)\b", all_low)
            and not re.search(r"\b(?:copy\s+application|first\s+appeal|advise\s+on\s+(?:first\s+)?appeal)\b", all_low)
        )
    )

    raw_writ_mention = bool(re.search(r"\b(?:article\s+226|article\s+227|writ\s+petition|miscellaneous\s+petition)\b", all_low))
    header_is_active_writ = bool(
        re.search(
            r"\b(?:writ\s+petition\s*(?:\([^)]+\))?\s+no\.|w\.?p\.?\s*\(?(?:c|civil|crl)?\)?\s+no\.|"
            r"miscellaneous\s+petition\s+no\.|petition\s+under\s+article\s+22[67])\b",
            first_head,
        )
    )
    # A finalized Supreme Court / Civil Appeal judgment mentioning an earlier HC writ petition is NOT an active writ!
    if is_final_judgment_or_order and (is_sc_judgment or is_civil_appeal) and not header_is_active_writ:
        is_active_writ_or_227 = False
    else:
        is_active_writ_or_227 = raw_writ_mention

    is_pleading_reply = bool(re.search(r"\b(?:written\s+statement|objections|para-?wise|parawise\s+reply|reply\s+to\s+the\s+i\.?a)\b", all_low))
    is_pleading_or_application = bool(
        not is_final_judgment_or_order
        and (
            is_pleading_reply
            or re.search(r"\b(?:plaint|petition|application|affidavit|written\s+statement|bail\s+application|discharge\s+application)\b", first_head)
        )
    )
    is_legal_notice = bool(
        not is_final_judgment_or_order
        and re.search(r"\b(?:legal\s+notice|statutory\s+notice|demand\s+notice|show\s+cause\s+notice)\b", first_head)
    )
    is_agreement = bool(
        not is_final_judgment_or_order
        and re.search(r"\b(?:this\s+(?:deed|agreement|mou|memorandum\s+of\s+understanding|lease)|executed\s+(?:at|on))\b", first_head)
    )

    return {
        "is_income_tax": bool(re.search(r"\b(?:income-tax|270a|275\(1\)|246a|249\(|cit\(a\)|faceless penalty)\b", all_low)),
        "is_civil_appeal": is_civil_appeal,
        "is_pending_civil_appeal_limitation": is_pending_civil_appeal_limitation,
        "is_supreme_court_judgment": is_sc_judgment,
        "is_final_judgment_or_order": is_final_judgment_or_order,
        "is_arbitration": bool(re.search(r"\b(?:arbitral\s+award|section\s+34[^\n]{0,40}arbitration|arbitration\s+and\s+conciliation\s+act)\b", all_low)),
        "is_writ_or_227": is_active_writ_or_227,
        "is_active_writ_or_227": is_active_writ_or_227,
        "is_criminal": bool(re.search(r"\b(?:bail|fir|cr\.?p\.?c|bnss|ipc|bns|accused|complainant|discharge|section\s+262|section\s+230|magistrate)\b", all_low)),
        "is_ni_138": bool(re.search(r"\b(?:section\s+138|negotiable\s+instruments|dishonour|cheque\s+return\s+memo)\b", all_low)),
        "is_lease": bool(re.search(r"\b(?:lease|tenancy|rent\s+agreement|lessor|lessee|landlord|tenant)\b", all_low)),
        "is_contract": bool(re.search(r"\b(?:agreement|contract\s+price|indemnify|indemnification|clause\s+\d+|distributor|contractor)\b", all_low)),
        "is_pleading_reply": is_pleading_reply,
        "is_pleading_or_application": is_pleading_or_application,
        "is_legal_notice": is_legal_notice,
        "is_agreement": is_agreement,
        "is_labour_ss": bool(re.search(r"\b(?:social\s+security|provident\s+fund|\bepf\b|\besi\b|agency\s+workers|contract\s+workers|minimum\s+number\s+of\s+employees)\b", all_low)),
        "has_pocso_signal": bool(
            re.search(r"\b(?:minor|girl\s+trainee|child|\b1[0-7]-year-old|\b(?:10|11|12|13|14|15|16|17)\s+years?\s+old)\b", all_low)
            and re.search(
                r"\b(?:touch(?:ing|es)?[^\n]{0,40}?\b(?:back|waist|body|girl|child|trainee)|"
                r"back\s+and\s+waist|molest|sexual\s+(?:assault|abuse|harassment)|"
                r"late[- ]?night\s+(?:whatsapp\s+)?messages?)\b",
                all_low,
            )
        ),
        "has_court_order": has_court_order,
    }


# ── Typed Date & Procedural Event Extraction ──


_TENANCY_CONTEXT_RE = re.compile(
    r"\b(?:lease|tenancy|tenant|landlord|lessor|lessee|rent\s+agreement|"
    r"demised\s+premises|leave\s+and\s+licen[cs]e|monthly\s+rent|leasehold|rental\s+period)\b",
    re.IGNORECASE,
)


def extract_events(case: Dict[str, Any]) -> List[DateEvent]:
    """Extract typed legal events with dates, PDF page numbers, and verbatim quotes."""
    events: List[DateEvent] = []
    docs = case.get("documents") or []

    for doc in docs:
        did = doc["id"]
        text = doc.get("text") or ""
        doc_is_judgment, _ = _doc_is_judgment_or_order(doc)
        doc_has_tenancy = bool(_TENANCY_CONTEXT_RE.search(text))
        # Evaluate line-by-line and sentence-window for clean event classification.
        for line_m in re.finditer(r"[^\n]+", text):
            line = line_m.group(0)
            line_start = line_m.start()
            # Filter out noise lines with no date tokens quickly
            date_matches = list(_DATE_TOKEN_RE.finditer(line))
            if not date_matches:
                continue
            low = line.lower()
            nearby = text[max(0, line_start - 350) : min(len(text), line_m.end() + 250)]
            has_tenancy_ctx = doc_has_tenancy and bool(_TENANCY_CONTEXT_RE.search(nearby))

            for dm in date_matches:
                raw_tok = dm.group(0)
                dt = parse_date_token(raw_tok)
                if not dt:
                    continue
                # Extract immediate preceding phrase so multi-date sentences label each date accurately.
                w_lo = max(0, dm.start() - 75)
                w_hi = min(len(line), dm.end() + 35)
                # Cut left window at previous sentence/semicolon delimiter when multiple dates appear
                pre_seg = line[w_lo : dm.start()]
                last_sep = max(pre_seg.rfind(";"), pre_seg.rfind("."), pre_seg.rfind(" and "))
                if last_sep != -1 and last_sep + 2 < len(pre_seg):
                    # Avoid splitting DD.MM.YYYY dots
                    if not (pre_seg[last_sep : last_sep + 2].startswith(".") and pre_seg[max(0, last_sep - 1) : last_sep].isdigit()):
                        w_lo = w_lo + last_sep + 1
                win = line[w_lo:w_hi].lower()
                ctx = win if (len(date_matches) > 1 and "|" not in line) else low
                local_pre = line[max(0, dm.start() - 75) : dm.start()].lower()

                ev_type = _classify_event_type(
                    ctx,
                    dm.start(),
                    line,
                    local_pre=local_pre,
                    doc_is_judgment=doc_is_judgment,
                    has_tenancy_context=has_tenancy_ctx,
                )
                if not ev_type:
                    # Keep generic dated event only when relevant to key legal transitions
                    ev_type = "dated_event"

                page, quote = make_quote_at(doc, line_start, line_m.end())
                events.append(
                    DateEvent(
                        raw_text=raw_tok,
                        parsed_date=dt,
                        event_type=ev_type,
                        doc_id=did,
                        page=page,
                        quote=quote,
                        confidence="high" if ev_type != "dated_event" else "low",
                        details=line.strip()[:160],
                    )
                )
    return events


def _classify_event_type(
    ctx: str,
    dm_pos: int,
    full_line: str,
    *,
    local_pre: Optional[str] = None,
    doc_is_judgment: bool = False,
    has_tenancy_context: Optional[bool] = None,
) -> Optional[str]:
    """Classify legal procedural role of a date token from its local window."""
    # Certified copy endorsement stamp events (Civil/High Court copies)
    if re.search(
        r"copy\s+application\s+(?:presented|filed)\s+on|"
        r"(?:certified\s+copy\s+(?:was\s+)?applied\s+for|applied\s+for\s+(?:a\s+|its\s+)?certified\s+copy)[^\n]{0,30}?\b(?:on|:)|"
        r"c\.a\.\s*(?:filed|presented)",
        ctx,
    ):
        return "copy_applied"
    if re.search(r"copy\s+(?:made\s+)?ready\s+on", ctx):
        return "copy_ready"
    if re.search(r"(?:date\s+of\s+)?delivery\s*[:\-]|copy\s+delivered\s+on", ctx):
        return "copy_delivered"
    if re.search(r"stamps?\s+(?:called|deposited)", ctx):
        return "copy_stamps"

    # Judgment / Decree pronouncement
    if re.search(r"(?:delivered\s+in\s+open\s+court|judgment\s+(?:dated|pronounced)|decree\s+(?:is\s+of|dated)|appellate\s+judgment\s+is\s+of)", ctx):
        return "decree_or_judgment"

    # Income-tax & assessment/penalty/demand events (most specific before generic "assessment order")
    if re.search(r"(?:order\s+of\s+appeal|appellate\s+order|cit\(a\)\s+order|itat\s+order)[^\n]{0,80}(?:received|communicated)", ctx):
        return "appellate_order_received"
    if not re.search(r"\bno\s+(?:further\s+)?appeal\b", ctx) and re.search(
        r"(?:present\s+)?appeal\s+(?:was\s+|has\s+been\s+|is\s+)?(?:filed|presented)\b|"
        r"date\s+of\s+filing\s+(?:of\s+)?appeal|form\s*(?:no\.?)?\s*35",
        ctx,
    ):
        return "appeal_filed"
    if re.search(r"penalty\s+order\s+(?:u/s|under\s+section)?\s*270a|270a\s+dated", ctx):
        return "penalty_order"
    if re.search(r"notice\s+(?:u/s|under\s+section)\s*274", ctx):
        return "penalty_initiation"
    if re.search(r"notice\s+of\s+demand\s+(?:u/s\s*156)?|served\s+on", ctx) and re.search(r"(?:demand|penalty\s+order|served)", ctx):
        if "served" in ctx:
            return "demand_notice_served"
        return "demand_notice_date"
    if re.search(r"(?:reassessment\s+order|order\s+(?:u/s|under\s+section)\s*(?:147|143\(3\)|144b)|assessment\s+order)", ctx):
        return "assessment_order"
    if re.search(r"arbitral\s+award\s+(?:was\s+)?(?:received|delivered|signed\s+and\s+received)|receipt\s+of\s+(?:the\s+)?(?:signed\s+)?(?:arbitral\s+)?award", ctx):
        return "award_received"
    if re.search(r"application\s+(?:under\s+section\s+34|to\s+set\s+aside[^\n]{0,30}award)\s+(?:was\s+|is\s+)?(?:filed|presented|dated)|set[- ]aside\s+(?:petition|application)\s+filed", ctx):
        return "set_aside_filed"

    # Extract signature/footer Date: DD.MM.YYYY lines on applications/petitions — NEVER on court judgments!
    if re.match(r"^\s*date\s*:\s*\d", full_line, re.I):
        if doc_is_judgment or re.search(r"\b(?:called\s+on\s+for\s+pronouncement|pronounce[d]?|supreme\s+court|coram)\b", full_line, re.I):
            return "judgment_date"
        return "application_date"

    # Criminal procedure: BNSS 230 / discharge / FIR / complaint / proceeding / incident
    if re.search(r"(?:section|sec\.?|s\.)\s*230.*suppl|copies\s+(?:were\s+)?supplied\s+(?:under\s+section\s*230)?", ctx):
        return "copies_supplied_230"
    if re.search(
        r"(?:(?:police\s+report|charge[- ]?sheet|final\s+report)[^\n]{0,45}\b(?:filed|submitted|presented)|"
        r"cognizance\s+(?:was\s+)?taken|took\s+cognizance|"
        r"(?:criminal\s+)?(?:proceeding|proceedings|prosecution|trial|inquiry|investigation)\s+(?:was\s+|were\s+|is\s+|has\s+been\s+)?(?:commenced|instituted|initiated|filed|started))",
        ctx,
    ):
        return "proceeding_commencement"
    if re.search(r"application\s+is\s+dated|discharge\s+application.*dated|dated\s+this", ctx) and not doc_is_judgment:
        return "application_date"
    if re.search(
        r"(?:alleged\s+incident|date\s+of\s+(?:incident|occurrence|offence|assault)|"
        r"incident\s+(?:took\s+place|occurred|happened|is\s+said\s+to\s+have\s+taken\s+place)|"
        r"arises\s+out\s+of\s+(?:a|an)\s+(?:quarrel|incident|dispute|occurrence)\s+on)",
        ctx,
    ):
        return "incident_date"
    if re.search(
        r"(?:(?:written\s+)?complaint\s+(?:was\s+)?(?:presented|filed|lodged)|"
        r"lodged\s+(?:a\s+)?(?:written\s+)?complaint|"
        r"\bf\.?i\.?r\.?(?:\s+no\.?[^\n]{0,30})?\s*(?:registered|dated|lodged|was\s+registered)|"
        r"criminal\s+case\s+(?:no\.?[^\n]{0,30})?(?:registered|instituted))",
        ctx,
    ):
        return "complaint_or_fir_date"

    # NI Act 138 events
    if re.search(r"cheque.*?(?:return|dishonour|bounced)|return\s+memo\s+dated", ctx):
        return "cheque_dishonour"
    if re.search(r"(?:legal|statutory|demand)\s+notice\s+(?:dated|dispatched|issued|sent)", ctx):
        return "demand_notice_dispatch"
    if re.search(r"notice\s+(?:was\s+)?(?:received|delivered|served)", ctx):
        return "demand_notice_received"

    # Lease / tenancy start and end markers — require lease/tenancy context!
    tenancy_ok = bool(_TENANCY_CONTEXT_RE.search(full_line)) if has_tenancy_context is None else bool(has_tenancy_context)
    pre_win = local_pre if local_pre is not None else (ctx[:dm_pos] if len(ctx) > dm_pos else ctx)
    if tenancy_ok and re.search(r"commenc(?:e|ing)\s+from|w\.e\.f\.|period\s+of.*from", ctx):
        return "tenancy_start"
    if tenancy_ok and re.search(r"(?:ending\s+on|expir(?:e|ing)\s+on|up\s*to|till|until)\s*$", pre_win):
        return "tenancy_end"

    # Termination / relieving / dismissal (service/limitation)
    if re.search(r"(?:reliev(?:ed|ing)|terminat(?:ed|ion)|dismiss(?:ed|al))", ctx):
        return "service_termination"

    return None


# ── Specific Deterministic Document Consistency & Mathematical Extractors ──


def extract_tenancy_date_ranges(case: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Detect stated lease duration ('eleven months', etc.) paired with concrete start/end dates."""
    results: List[Dict[str, Any]] = []
    pat = re.compile(
        r"(?:\b(?P<num>\d{1,2})\s*(?:\(\s*(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\s*\))?|"
        r"\b(?P<word>" + "|".join(_WORD_NUMS.keys()) + r")\s*(?:\(\s*\d{1,2}\s*\))?)\s*months?"
        r".{0,100}?\b(?:starting\s+on|commencing\s+(?:from|on)|w\.e\.f\.|from)\s+"
        r"(?P<start>[^,\n;]{5,35}?)\s+(?:to|till|until|and\s+ending\s+on)\s+(?P<end>[^\n.;,]{5,35})",
        re.IGNORECASE | re.DOTALL,
    )
    for doc in case.get("documents") or []:
        text = doc.get("text") or ""
        for m in pat.finditer(text):
            months_stated = int(m.group("num")) if m.group("num") else _WORD_NUMS.get(m.group("word").lower(), 0)
            s_dt = parse_date_token(m.group("start"))
            e_dt = parse_date_token(m.group("end"))
            if not s_dt or not e_dt or e_dt <= s_dt:
                continue
            actual_days = (e_dt - s_dt).days + 1  # inclusive tenancy day count
            one_year_end = add_years(s_dt, 1)
            one_year_days = (one_year_end - s_dt).days
            # Count approximate whole calendar months spanned
            months_spanned = (e_dt.year - s_dt.year) * 12 + (e_dt.month - s_dt.month)
            if e_dt.day >= s_dt.day - 1:
                months_spanned += 1
            page, quote = make_quote_at(doc, m.start(), m.end())
            results.append(
                {
                    "doc_id": doc["id"],
                    "page": page,
                    "quote": quote,
                    "stated_months": months_stated,
                    "start_date": s_dt,
                    "end_date": e_dt,
                    "actual_days": actual_days,
                    "exceeds_one_year": actual_days > one_year_days or months_spanned > 12,
                    "months_spanned": months_spanned,
                    "has_registration_clause": bool(re.search(r"need\s+not\s+be\s+registered|unregistered|not\s+compulsorily\s+registrable", text, re.I)),
                }
            )
    return results


def extract_bail_declaration_contradictions(case: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Detect sworn 'no prior bail application' declaration contradicted elsewhere in the petition."""
    decl_re = re.compile(
        r"(?:neither\s+of\s+them|petitioner(?:s)?|applicant(?:s)?|deponent)\s+(?:has|have)\s+"
        r"(?:at\s+any\s+time\s+|never\s+|not\s+(?:at\s+any\s+time\s+)?)"
        r"filed\s+(?:an?\s+|any\s+)?(?:earlier\s+|previous\s+)?(?:application\s+for\s+)?bail",
        re.IGNORECASE,
    )
    prior_re = re.compile(
        r"(?:earlier|previous|first|prior)\s+(?:moved|filed|preferred)?\s*(?:an?\s+)?(?:bail|petition\s+for\s+bail|application\s+for\s+bail)|"
        r"anticipatory\s+bail\s+(?:application|petition|order)?\s*(?:of|was|bearing|no\.?|on|rejected|dismissed|filed)|"
        r"(?:bail|recall)\s+(?:application|petition)\s+(?:was\s+)?(?:earlier\s+|previously\s+)?(?:filed|rejected|dismissed|disposed)",
        re.IGNORECASE,
    )
    findings: List[Dict[str, Any]] = []
    for doc in case.get("documents") or []:
        text = doc.get("text") or ""
        if "bail" not in text.lower():
            continue
        dm = decl_re.search(text)
        if not dm:
            continue
        for pm in prior_re.finditer(text):
            # Ignore matches overlapping inside the exact same negative declaration phrase
            if dm.start() - 20 <= pm.start() <= dm.end() + 40:
                continue
            page, quote = make_quote_at(doc, dm.start(), dm.end())
            _, prior_quote = make_quote_at(doc, pm.start(), pm.end())
            findings.append(
                {
                    "doc_id": doc["id"],
                    "page": page,
                    "quote": quote,
                    "prior_quote": prior_quote,
                }
            )
            break
    return findings


def extract_tax_clause_contradictions(case: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Detect conflicting GST/tax inclusive vs exclusive clauses inside a contract document."""
    incl_re = re.compile(
        r"(?:contract\s+price|total\s+price|consideration|fee|sum\s+of\s+rs\.?)[^\n.]{0,100}?\b(?:includes?|inclusive\s+of)\b[^\n.]{0,80}?\b(?:gst|goods\s+and\s+services\s+tax|taxes)\b",
        re.IGNORECASE,
    )
    excl_re = re.compile(
        r"(?:contract\s+price|total\s+price|consideration|fee|prices?\s+(?:are|shall\s+be))[^\n.]{0,100}?\b(?:excludes?|exclusive\s+of|plus)\b[^\n.]{0,80}?\b(?:gst|goods\s+and\s+services\s+tax|taxes)\b",
        re.IGNORECASE,
    )
    out: List[Dict[str, Any]] = []
    for doc in case.get("documents") or []:
        text = doc.get("text") or ""
        mi = incl_re.search(text)
        me = excl_re.search(text)
        if mi and me and abs(mi.start() - me.start()) > 40:
            page, quote = make_quote_at(doc, mi.start(), mi.end())
            _, other_q = make_quote_at(doc, me.start(), me.end())
            out.append({"doc_id": doc["id"], "page": page, "quote": quote, "counter_quote": other_q})
    return out


def extract_unanswered_paragraphs(case: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Identify numbered paragraphs in an opening pleading/application omitted from a parawise reply."""
    docs = case.get("documents") or []
    if len(docs) < 2:
        return []

    app_candidates: List[Tuple[Dict[str, Any], Dict[int, Tuple[int, int]]]] = []
    reply_candidates: List[Tuple[Dict[str, Any], Dict[int, Tuple[int, int]]]] = []

    for doc in docs:
        t = doc.get("text") or ""
        pwise: Dict[int, Tuple[int, int]] = {}
        for m in re.finditer(r"(?im)^\s*(?:\d+\.\s*)?Paragraph\s+(\d{1,2})\s*:", t):
            n = int(m.group(1))
            if 1 <= n <= 60:
                pwise[n] = (m.start(), m.end())
        if len(pwise) >= 3:
            reply_candidates.append((doc, pwise))
            continue

        nums: Dict[int, Tuple[int, int]] = {}
        for m in re.finditer(r"(?m)^\s*(\d{1,2})\.\s+([^\n]{10,})", t):
            n = int(m.group(1))
            if 1 <= n <= 60:
                # Prefer later/affidavit block if paragraph numbers reset (e.g. I.A. then Affidavit)
                nums[n] = (m.start(), m.end())
        if len(nums) >= 3:
            app_candidates.append((doc, nums))

    if not app_candidates or not reply_candidates:
        return []

    results: List[Dict[str, Any]] = []
    for rdoc, pwise in reply_candidates:
        rmax = max(pwise.keys())
        r_pos, r_end = pwise[rmax]
        r_page, r_quote = make_quote_at(rdoc, r_pos, r_end)
        for adoc, nums in app_candidates:
            if adoc["id"] == rdoc["id"]:
                continue
            amax = max(nums.keys())
            if 1 <= amax - rmax <= 6:
                for n in range(rmax + 1, amax + 1):
                    if n in nums:
                        o_pos, o_end = nums[n]
                        o_page, o_quote = make_quote_at(adoc, o_pos, o_end)
                        results.append(
                            {
                                "missing_para": n,
                                "open_doc": adoc["id"],
                                "open_page": o_page,
                                "open_quote": o_quote,
                                "open_max": amax,
                                "reply_doc": rdoc["id"],
                                "reply_page": r_page,
                                "reply_quote": r_quote,
                                "reply_max": rmax,
                            }
                        )
    return results


def extract_headcount_threshold_errors(case: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Detect employee headcount tallies where excluded workers push total over PF(20)/ESI(10) threshold."""
    findings: List[Dict[str, Any]] = []
    threshold_claim_re = re.compile(
        r"(?:(?:below\s+(?:each\s+of\s+)?(?:these|the)\s+thresholds?|less\s+than\s+(?:10|20|ten|twenty)\s+(?:employees|persons|workers))"
        r"[^\n]{0,240}?\b(?:no\s+registration|not\s+required|not\s+applicable|neither\s+provident\s+fund|provident\s+fund|EPF|ESI)"
        r"|(?:provident\s+fund|EPF|ESI|Social\s+Security)[^\n]{0,200}?\b(?:not\s+required|no\s+registration|not\s+applicable|below\s+the\s+(?:10|20)\s*(?:-|\s)?employee))",
        re.IGNORECASE,
    )
    count_item_re = re.compile(
        r"\b(\d{1,4}|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\s+"
        r"(?:[A-Za-z]+\s+){0,2}"
        r"(persons?|staff|employees|workers|guards|personnel|cleaners)",
        re.IGNORECASE,
    )

    for doc in case.get("documents") or []:
        text = doc.get("text") or ""
        cm = threshold_claim_re.search(text)
        if not cm:
            continue
        # Inspect document facts & local context for explicit worker category counts
        search_scope = text[:cm.end() + 500]
        items = []
        seen_labels = set()
        for km in count_item_re.finditer(search_scope):
            raw_n = km.group(1).lower()
            val = int(raw_n) if raw_n.isdigit() else _WORD_NUMS.get(raw_n, 0)
            label = km.group(0).strip()
            low_lbl = label.lower()
            # Exclude threshold definitions like "twenty employees" or "ten persons"
            near = search_scope[max(0, km.start() - 30) : km.end() + 30].lower()
            if any(w in near for w in ("threshold", "applies to", "chapter", "more persons", "or more employees", "preceding")):
                continue
            if 2 <= val <= 1000 and low_lbl not in seen_labels:
                seen_labels.add(low_lbl)
                items.append((val, label))
        if len(items) < 2:
            continue
        total_workers = sum(v for v, _ in items)
        if total_workers >= 10:
            # Anchor on the erroneous no-registration sentence itself rather than the preceding definition sentence.
            m_concl = re.search(
                r"(?:On\s+the\s+present\s+facts[^.\n]{0,160}|[^\n.]{0,120}(?:no\s+registration|not\s+required|not\s+applicable))",
                cm.group(0),
                re.I,
            )
            a_st = cm.start() + m_concl.start() if m_concl else cm.start()
            a_en = cm.start() + m_concl.end() if m_concl else cm.end()
            page, quote = make_quote_at(doc, a_st, a_en)
            findings.append(
                {
                    "doc_id": doc["id"],
                    "page": page,
                    "quote": quote,
                    "items": items,
                    "total_workers": total_workers,
                }
            )
    return findings


def extract_pleading_verification_gaps(case: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Detect civil plaints / written statements lacking a VERIFICATION block (Order VI Rule 15 CPC)."""
    findings: List[Dict[str, Any]] = []
    for doc in case.get("documents") or []:
        text = doc.get("text") or ""
        head = text[:1200].lower()
        name_low = (doc.get("name") or "").lower()
        # Exclude court judgments, orders, depositions, standalone affidavits, representations/letters, contracts.
        if any(
            k in head or k in name_low
            for k in (
                "pronounced in open court",
                "judgment",
                "deposition",
                "pw-",
                "dw-",
                "affidavit",
                "certified true copy",
                "lease deed",
                "agreement",
                "representation",
                "dear sir",
                "to the president",
            )
        ):
            continue
        is_civil_pleading = (
            any(
                k in head or k in name_low
                for k in (
                    "plaint",
                    "written statement",
                    "civil suit",
                    "matrimonial",
                    "h.m.o.p",
                    "o.p. no",
                    "divorce petition",
                    "hindu marriage act",
                )
            )
            and ("in the court of" in head or "family court" in head)
        )
        if not is_civil_pleading:
            continue
        has_verif = bool(re.search(r"\bVERIFICATION\b|\bverify\s+that\s+the\s+contents", text, re.I))
        if not has_verif:
            m_anchor = re.search(r"(?:PRAYER|ADVOCATE|PLAINTIFF|DEFENDANT|Place\s*:)", text[len(text) // 2 :], re.I)
            if m_anchor:
                off = len(text) // 2 + m_anchor.start()
                page, quote = make_quote_at(doc, off, off + 80)
            else:
                page, quote = make_quote_at(doc, max(0, len(text) - 200), len(text))
            findings.append({"doc_id": doc["id"], "page": page, "quote": quote})
    return findings


def extract_annexure_mismatches(case: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Detect singleton or conflicting annexure/exhibit references within a document."""
    findings: List[Dict[str, Any]] = []
    label_re = re.compile(r"\b(?:Annexure|Ex\.?|Exhibit)\s*[-]?\s*([PA]-\d+|\d+)\b", re.IGNORECASE)
    for doc in case.get("documents") or []:
        text = doc.get("text") or ""
        counts: Dict[str, List[int]] = {}
        for m in label_re.finditer(text):
            lbl = m.group(1).upper()
            counts.setdefault(lbl, []).append(m.start())
        singletons = [(lbl, offs[0]) for lbl, offs in counts.items() if len(offs) == 1 and re.match(r"[PA]-\d+", lbl)]
        if singletons:
            # Emit concise aggregate hint; let only clear discrepancies become findings
            lbl, off = singletons[0]
            page, quote = make_quote_at(doc, off, off + 20)
            findings.append(
                {
                    "doc_id": doc["id"],
                    "page": page,
                    "quote": quote,
                    "singleton_labels": [s[0] for s in singletons[:6]],
                }
            )
    return findings


def extract_list_sum_discrepancies(case: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Check Indian-currency total claims against contiguous itemized amounts."""
    findings: List[Dict[str, Any]] = []
    total_re = re.compile(
        r"(?:total(?:\s+amount)?(?:\s+of)?|aggregating(?:\s+to)?|in\s+all)\s*(?:\bRs\.?|\bINR|₹)?\s*(\d[\d,]*(?:\.\d{1,2})?)/?-?",
        re.IGNORECASE,
    )
    amt_re = re.compile(r"(?:\bRs\.?|\bINR|₹)\s*(\d[\d,]*(?:\.\d{1,2})?)/?-?", re.IGNORECASE)

    for doc in case.get("documents") or []:
        text = doc.get("text") or ""
        for tm in total_re.finditer(text):
            try:
                stated_total = float(tm.group(1).replace(",", ""))
            except ValueError:
                continue
            if stated_total < 100:
                continue
            win = text[max(0, tm.start() - 700) : tm.start()]
            nums: List[float] = []
            for am in amt_re.finditer(win):
                try:
                    v = float(am.group(1).replace(",", ""))
                except ValueError:
                    continue
                if v != stated_total and v > 0:
                    nums.append(v)
            if 2 <= len(nums) <= 10:
                calc = sum(nums)
                if calc > 0 and abs(calc - stated_total) >= 100 and 0.4 * stated_total <= calc <= 2.5 * stated_total:
                    page, quote = make_quote_at(doc, tm.start(), tm.end())
                    findings.append(
                        {
                            "doc_id": doc["id"],
                            "page": page,
                            "quote": quote,
                            "stated_total": stated_total,
                            "computed_sum": calc,
                            "components": nums,
                        }
                    )
    return findings


def extract_deliberate_blanks(doc_text: str) -> List[str]:
    """Return deliberate template placeholders matched in a document."""
    return [m.group(0) for m in _BLANK_PLACEHOLDER_RE.finditer(doc_text or "")]


def extract_repeated_sentences(case: Dict[str, Any], min_len: int = 90) -> List[Dict[str, Any]]:
    """Detect verbatim repeated prose sentences (>= min_len chars), excluding headings and captions."""
    out: List[Dict[str, Any]] = []
    for doc in case.get("documents") or []:
        text = doc.get("text") or ""
        seen: Dict[str, int] = {}
        for m in re.finditer(r"[A-Z][^.!?\n]{85,260}[.]", text):
            raw = m.group(0).strip()
            # Skip headings, captions, deponent intos with placeholders, and ALL-CAPS lines
            if raw.isupper() or "[" in raw or "AGED " in raw.upper() or raw.startswith("ISSUE "):
                continue
            if not re.search(r"\b(?:the|that|is|are|was|were|have|has|shall|may)\b", raw):
                continue
            norm = normalise(raw)
            if len(norm) < min_len:
                continue
            if norm in seen:
                page, quote = make_quote_at(doc, m.start(), m.end())
                out.append({"doc_id": doc["id"], "page": page, "quote": quote})
                break
            seen[norm] = m.start()
    return out


# ── Statutory Transition & Savings Fact Analyzers ──

_CRIMINAL_CUTOFF = date(2024, 7, 1)
_INCOME_TAX_2025_CUTOFF = date(2026, 4, 1)

_PRE_CUTOFF_PENDING_RE = re.compile(
    r"\b(?:proceeding|proceedings|trial|inquiry|investigation|appeal|application|case)\b[^\n.]{0,60}"
    r"\b(?:pending\s+(?:since|prior\s+to|before)|instituted\s+(?:before|prior\s+to)|commenced\s+(?:before|prior\s+to))\b[^\n.]{0,40}"
    r"(?:0?1\.0?7\.2024|1(?:st)?\s+july,?\s+2024|2023|2022|2021|2020|cr\.?p\.?c)",
    re.IGNORECASE,
)
_POST_CUTOFF_PENDING_RE = re.compile(
    r"\b(?:proceeding|proceedings|trial|inquiry|investigation)\b[^\n.]{0,60}"
    r"\b(?:commenced|instituted|initiated)\s+(?:on\s+or\s+after|after)\s+(?:0?1\.0?7\.2024|1(?:st)?\s+july,?\s+2024)",
    re.IGNORECASE,
)


def analyze_criminal_transition(events: List[DateEvent], full_text: str) -> Dict[str, Any]:
    """Classify IEA/CrPC vs BSA/BNSS transition posture strictly from procedural facts.

    Explicitly separates:
    - `incident_date` (offence/occurrence date)
    - `complaint_or_fir_date` / `proceeding_commencement` (procedural institution dates establishing regime)
    - `copies_supplied_230` (post-institution procedural event; NEVER substitutes for missing FIR/commencement date)
    - `pending` textual posture
    Ignores unrelated non-criminal dates (`service_termination`, `application_date` document signatures, `dated_event`).
    """
    init_evs = [
        e for e in events
        if e.event_type in ("complaint_or_fir_date", "proceeding_commencement")
    ]
    copy_evs = [e for e in events if e.event_type == "copies_supplied_230"]
    inc_evs = [e for e in events if e.event_type == "incident_date"]

    init_dates = sorted(e.parsed_date for e in init_evs)
    proc_dates = sorted([*(e.parsed_date for e in init_evs), *(e.parsed_date for e in copy_evs)])
    inc_dates = sorted(e.parsed_date for e in inc_evs)

    has_pre_pending_text = bool(_PRE_CUTOFF_PENDING_RE.search(full_text or ""))
    has_post_pending_text = bool(_POST_CUTOFF_PENDING_RE.search(full_text or ""))

    earliest_proc = proc_dates[0] if proc_dates else None
    latest_inc = inc_dates[-1] if inc_dates else None

    # 1. Explicit conflicting timelines MUST fail closed:
    # - Proceeding/FIR/copy-supply date precedes incident date (chronologically impossible), OR
    # - Multiple criminal institution dates straddle 01.07.2024, OR
    # - Contradictory pending-pre-cutoff vs commenced-post-cutoff assertions.
    init_pre = any(d < _CRIMINAL_CUTOFF for d in init_dates)
    init_post = any(d >= _CRIMINAL_CUTOFF for d in init_dates)

    if (
        (earliest_proc is not None and latest_inc is not None and latest_inc > earliest_proc)
        or (init_pre and init_post)
        or (has_pre_pending_text and (init_post or has_post_pending_text))
    ):
        return {
            "status": "conflicting",
            "applicable_code": "unresolved",
            "relevant_date": None,
            "reason": "Conflicting incident, FIR/proceeding commencement, or pending-status dates across the 01.07.2024 criminal transition.",
            "missing_facts": ["conflicting_incident_or_proceeding_dates"],
        }

    # 2. Pre-cutoff pending proceeding / FIR / prosecution -> saved under s.170(2) BSA / s.531(2) BNSS
    if (init_dates and init_dates[0] < _CRIMINAL_CUTOFF) or has_pre_pending_text:
        return {
            "status": "saved_pre_cutoff",
            "applicable_code": "IEA_CrPC",
            "relevant_date": init_dates[0] if init_dates else None,
            "reason": "Proceeding/FIR/investigation commenced or was pending prior to 01.07.2024; saved under prior code (s.170(2) BSA / s.531(2) BNSS).",
            "missing_facts": [],
        }

    # 3. Established post-cutoff criminal initiation (>= 2024-07-01); NEVER infer from copies_supplied_230 alone!
    if init_dates and init_dates[0] >= _CRIMINAL_CUTOFF:
        return {
            "status": "post_cutoff",
            "applicable_code": "BSA_BNSS",
            "relevant_date": init_dates[0],
            "reason": f"Criminal proceeding/FIR commenced on {init_dates[0].isoformat()} (>= 2024-07-01); BSA/BNSS applies.",
            "missing_facts": [],
        }

    # 4. Missing criminal proceeding commencement date (never substitute incident, copy-supply, application, or service_termination dates!)
    reason = (
        "Pre-01.07.2024 incident is present without an FIR/proceeding commencement date to establish whether proceedings were pending before 01.07.2024."
        if inc_dates and inc_dates[0] < _CRIMINAL_CUTOFF
        else "No criminal FIR, complaint, charge-sheet, cognizance, or proceeding commencement date extracted; cannot establish CrPC vs BNSS / IEA vs BSA transition."
    )
    return {
        "status": "missing_proceeding_date",
        "applicable_code": "unresolved",
        "relevant_date": None,
        "reason": reason,
        "missing_facts": ["proceeding_commencement_or_fir_date"],
    }


def analyze_income_tax_savings(events: List[DateEvent], full_text: str) -> Dict[str, Any]:
    """Determine whether Income-tax Act, 1961 s.536(2) savings applies from tax-year & order facts.

    Returns:
      status: "saved_pre_2026_tax_year" | "ineligible_tax_year" | "conflicting_tax_year" | "missing_tax_year"
      savings_applicable: True | False | None
    Under Income-tax Act, 2025 s.536(2)(c)-(d):
      - `Tax Year YYYY-YY` / `F.Y.` / `P.Y.` beginning `< 2026-04-01` (e.g. `2025-26`) qualifies (`True`).
      - `Assessment Year YYYY-YY` (`A.Y.`): `A.Y. 2026-27` corresponds to P.Y. `2025-26` (qualifies `True`); `A.Y. 2027-28`+ starts `2026-04-01`+ (`False`).
      - Assessment/reassessment/initiation order passed BEFORE `2026-04-01` establishes a pending/pre-cutoff proceeding (`True`).
    """
    text = full_text or ""
    pre_2026_evidence: List[str] = []
    post_2026_evidence: List[str] = []

    # 1. Tax Year / Financial Year / Previous Year mentions
    for m in re.finditer(
        r"\b(?:tax\s+year|t\.?y\.?|previous\s+year|p\.?y\.?|financial\s+year|f\.?y\.?)\s*[:\-]?\s*(\d{4})(?:\s*[-–/]\s*\d{2,4})?",
        text,
        re.IGNORECASE,
    ):
        yr = int(m.group(1))
        if yr < 2026:
            pre_2026_evidence.append(m.group(0).strip())
        else:
            post_2026_evidence.append(m.group(0).strip())

    # 2. Assessment Year mentions (`A.Y. 2026-27` == previous year `2025-26` -> start yr 2025; `A.Y. 2027-28` -> start yr 2026!)
    for m in re.finditer(
        r"\b(?:assessment\s+year|a\.?y\.?)\s*[:\-]?\s*(\d{4})(?:\s*[-–/]\s*\d{2,4})?",
        text,
        re.IGNORECASE,
    ):
        ay_yr = int(m.group(1))
        if ay_yr <= 2026:
            pre_2026_evidence.append(m.group(0).strip())
        else:
            post_2026_evidence.append(m.group(0).strip())

    # 3. Order / initiation procedural posture
    assess_evs = [e for e in events if e.event_type in ("assessment_order", "penalty_initiation")]
    pen_evs = [e for e in events if e.event_type == "penalty_order"]
    order_dates = [e.parsed_date for e in [*assess_evs, *pen_evs]]

    has_pre_2026_order = any(d < _INCOME_TAX_2025_CUTOFF for d in [*[e.parsed_date for e in assess_evs]])
    has_pre_2026_penalty = any(d < _INCOME_TAX_2025_CUTOFF for d in [e.parsed_date for e in pen_evs])
    has_explicit_pending = bool(
        re.search(r"\bpending\s+(?:on|before|prior\s+to)\s+(?:0?1\.0?4\.2026|1(?:st)?\s+april,?\s+2026)", text, re.I)
    )
    if has_pre_2026_order or has_pre_2026_penalty or has_explicit_pending:
        pre_2026_evidence.append("pre_2026_04_01_order_or_pending")

    latest_rel_dt = max(order_dates) if order_dates else None

    if pre_2026_evidence and post_2026_evidence:
        return {
            "status": "conflicting_tax_year",
            "savings_applicable": None,
            "relevant_date": latest_rel_dt,
            "reason": f"Conflicting tax-year indicators: pre-01.04.2026 ({pre_2026_evidence[:2]}) vs post-01.04.2026 ({post_2026_evidence[:2]}).",
            "missing_facts": ["conflicting_tax_year_evidence"],
        }
    if post_2026_evidence and not pre_2026_evidence:
        return {
            "status": "ineligible_tax_year",
            "savings_applicable": False,
            "relevant_date": latest_rel_dt or date(2026, 4, 1),
            "reason": f"Tax year ({post_2026_evidence[0]}) begins on or after 01.04.2026; does not qualify under s.536(2) Income-tax Act, 2025.",
            "missing_facts": [],
        }
    if pre_2026_evidence:
        return {
            "status": "saved_pre_2026_tax_year",
            "savings_applicable": True,
            "relevant_date": latest_rel_dt or date(2026, 3, 31),
            "reason": f"Qualifying pre-01.04.2026 tax year or pending proceeding established ({pre_2026_evidence[0]}).",
            "missing_facts": [],
        }
    return {
        "status": "missing_tax_year",
        "savings_applicable": None,
        "relevant_date": latest_rel_dt,
        "reason": "Neither tax year / assessment year nor pre-01.04.2026 assessment/initiation date is established.",
        "missing_facts": ["qualifying_pre_2026_tax_year_or_pending_proceeding"],
    }
