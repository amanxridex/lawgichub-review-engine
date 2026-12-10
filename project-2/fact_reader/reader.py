"""Part 1: Model-led end-to-end fact extraction with deterministic quote, value & page verification."""
from __future__ import annotations

import concurrent.futures
import re
import time
from typing import Any, Dict, List, Optional, Tuple

from .llm import OpenRouterClient
from .normalise import (
    _ACT_ALIAS_MAP,
    _ACT_ALIAS_RE,
    _CANONICAL_ACT_DISPLAY,
    ACT_ALIASES,
    devanagari_digits,
    extract_mentions,
    flat_text,
    law_canonical_key,
    number_core_key,
    parse_indian_number_words,
    squash_text,
)
from .reader_helpers import (
    FastTextVerifier,
    quote_amounts_set,
    quote_dates_set,
    split_file_pages,
    value_in_quote,
    words_cover,
)
from .prompts import (
    CHUNK_SYSTEM_PROMPT,
    CONFLICT_AUDIT_SYSTEM_PROMPT,
    SYNTHESIS_SYSTEM_PROMPT,
    build_chunk_user_prompt,
    build_conflict_audit_user_prompt,
    build_synthesis_user_prompt,
)

VALID_KINDS = {"party", "event", "amount", "number", "law", "court_case", "deadline", "property", "statement"}
VALID_IMPORTANCE = {"critical", "important", "minor"}
IMP_RANK = {"critical": 3, "important": 2, "minor": 1}

_DATE_NORM_RE = re.compile(r"^\d{4}(-\d{2}(-\d{2})?)?$")
_AMT_NORM_RE = re.compile(r"^([A-Z]{3} )?\d+(\.\d+)?$|^\d+(\.\d+)?% per ")
_PIN_OR_PHONE_RE = re.compile(r"^(?:\+?\d[\d\s\-]{8,14}\d|\d{6})$")
_JUNK_LABEL_RE = re.compile(
    r"^(?:annexure|form|schedule|table|para(?:graph)?s?|pages?|item|sl\.?\s*no\.?|sr\.?\s*no\.?|"
    r"complaint|letter|resolution|exhibit|ex\.?|clause|point|notice|meeting|representation|ground|issue|prayer)"
    r"[\s.\-:]*(?:nos?\.?\s*)?(?:[ivxlcdm]+|[a-z][/\-]?\d{1,3}|\d{1,3}[a-z]?(?:\s*(?:,|to|of|-|&|and)\s*\d{1,3}[a-z]?)*)$"
    r"|^(?:[pr]|ex\.?)\s*[/\-]\s*\d{1,3}$"
    r"|^\d{1,2}(?:st|nd|rd|th)\s+edition$",
    re.I,
)
_GENERIC_ROLE_PARTY_RE = re.compile(
    r"^(?:(?:the|unnamed|unknown|alleged|other)\s+)*(?:petitioners?|respondents?|applicants?|complainants?|plaintiffs?|defendants?|"
    r"accused(?:\s+persons?)?|appellants?|deponents?|opposite\s+part(?:y|ies)|claimants?|informants?|tenants?|landlords?|"
    r"prosecution|defence|defense|witness(?:es)?)(?:\s+nos?\.?\s*\d+(?:\s*(?:to|and|&|,)\s*\d+)*)?$"
    r"|^(?:unnamed|unknown)\s+\S+(?:\s+\S+){0,8}$",
    re.I,
)
_NON_LEGAL_TRAINING_CODE_RE = re.compile(
    r"\b(?:training\s+institute|computer\s+training|dca\s+statement|statement\s+of\s+marks|mark[\s\-]?sheet|coaching\s+(?:centre|center|institute)|academy\s+reg)\b",
    re.I,
)
_DEADLINE_MIN_SEC_RE = re.compile(r"^\d+(?:\.\d+)?\s*(?:seconds?|secs?|minutes?|mins?|hours?|hrs?)$", re.I)
_DEADLINE_ACTION_KW_RE = re.compile(
    r"\b(?:within|deadline|limitation|time\s+limit|last\s+date|due\s+date|notice(?:\s+period)?|reply|comply|compliance|"
    r"pay(?:ment)?|appeal|challenge|expiry|expire|delay|condonation|next\s+date|grace\s+period|filing)\b",
    re.I,
)
_DEADLINE_QUAL_AGE_RE = re.compile(
    r"\b(?:age(?:d)?\b|years?\s+old|years?\s+of\s+age|date\s+of\s+birth|upper\s+age|lower\s+age|"
    r"imprisonment|sentence|default\s+of\s+payment|exam(?:ination)?\s+duration|written\s+test\s+duration|"
    r"lock[\s\-]?in|lease\s+period|rent\s+cheques|service\s+period|accessible[\s\-]?area|remote[\s\-]?area|"
    r"period\s+between|interval|served\s+for|elapsed|"
    r"work\s+experience|minimum\s+experience|years?\s+(?:of\s+)?experience|"
    r"(?:computer|certificate|diploma|training|degree)\s+course)\b",
    re.I,
)
_SPACED_PIN_RE = re.compile(r"^[1-9]\d{2}\s+\d{3}$")
_FOOTER_TIMESTAMP_RE = re.compile(r"^\d{1,2}[-./]\d{1,2}[-./](?:19|20)\d{2}\s+\d{1,2}:\d{2}(?::\d{2})?(?:\s*[ap]m)?$", re.I)
_BARE_SMALL_COUNT_RE = re.compile(r"^\d{1,3}$")
_MONEY_SIGNAL_RE = re.compile(
    r"(?:₹|रु\.?|रुपय|\$|/-|%|\b(?:rs\.?|inr|usd|eur|gbp|sgd|aed|lakhs?|lacs?|crores?|thousand|million|percent|per\s+(?:annum|month|day|year)|p\.?\s*[am]\.?|rupees?|paise|fee|fees|rent|fine|deposit|sum|amount|cost|price|salary|compensation|interest|premium|bonus|penalty|tax)\b)",
    re.I,
)
_STANDARD_SHORT_ACT_KEYS = {
    "bns", "bnss", "bsa", "ipc", "crpc", "cpc", "ni", "dpa", "iea",
    "constitution", "cmvr", "mva", "sra", "tpa", "lima", "ica", "rega",
    "hma", "hsa", "aca", "isa", "prmla",
}
_STANDARD_SHORT_ACT_DISPLAY = {
    "bns": "BNS", "bnss": "BNSS", "bsa": "BSA", "ipc": "IPC", "crpc": "CRPC",
    "cpc": "CPC", "ni": "NI ACT", "dpa": "DPA", "iea": "IEA",
    "constitution": "CONSTITUTION", "cmvr": "CMVR", "mva": "MVA", "sra": "SRA",
    "tpa": "TPA", "lima": "LIMITATION ACT", "ica": "INDIAN CONTRACT ACT",
    "rega": "REGISTRATION ACT", "hma": "HINDU MARRIAGE ACT",
    "hsa": "HINDU SUCCESSION ACT", "aca": "ARBITRATION AND CONCILIATION ACT",
    "isa": "INDIAN STAMP ACT", "prmla": "PRMLA",
}
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
_HONORIFIC_RE = re.compile(
    r"^(?:(?:shri|smt|sri|sh|mr|mrs|ms|miss|mst|dr|prof|late|adv|advocate|ld|learned|hon'?ble|m/s)\b\.?\s*)+",
    re.I,
)
_LAW_CITATION_RE = re.compile(
    r"\b(?:SCC|AIR|INSC|SCR|Supp|SCALE|OnLine|CrLJ|MLJ|DLT|KLT|BomCR|SCW|SLP)\b"
    r"|\b\d{4}:BHC-|\sv\.?\s|\svs\.?\s|विरुद्ध",
    re.I,
)
_DURATION_ONLY_RE = re.compile(
    r"^(?:about\s+|approx\.?\s*)?\d+(?:\.\d+)?\s*(seconds?|secs?|minutes?|mins?|hours?|hrs?|days?|weeks?|months?|years?)$",
    re.I,
)
_PROPERTY_PHYSICAL_RE = re.compile(
    r"\b(?:survey|gat|hissa|cts|khasra|khata|patta|plot|flat|house|shop|building|premises|bungalow|"
    r"land|acre|hectare|guntha|guntas|bigha|sq\.?\s*(?:ft|m|mtr|yard)|square\s+(?:feet|metres|meters|yards)|"
    r"vehicle|truck|car|motorcycle|scooter|chasis|chassis|engine|gold|ornament|jewellery|cash|weapon|knife|pistol|"
    r"account\s*(?:no|number)?|shares|muddemal|seized|property|boundary|boundaries|godown|warehouse)\b",
    re.I,
)
_PROPERTY_NON_ASSET_STATEMENT_RE = re.compile(
    r"\b(?:vacanc(?:y|ies)|post\s+of|recruitment|selection|tentatively\s+agreed|bank\s+guarantee\s+(?:has\s+been\s+)?secured|states\s+that|computer\s+test\s+at)\b",
    re.I,
)
_PROPERTY_VENUE_RE = re.compile(
    r"\b(?:(?:exam(?:ination)?|test|meeting|interview|arbitration)\s+venue|venue\s+(?:for|of|specified))\b|^venue$",
    re.I,
)
_PURE_DATE_VAL_RE = re.compile(
    r"^\s*\d{1,2}\s*[./-]\s*\d{1,2}\s*[./-]\s*(?:(?:19|20)\d{2}|\d{2})\s*$"
    r"|^\s*(?:19|20)\d{2}-\d{2}-\d{2}\s*$"
)


def _page_batch(pages_map: Dict[int, str], pages: List[int]) -> Tuple[str, str, List[int]]:
    label = f"Pages {pages[0]}-{pages[-1]}" if len(pages) > 1 else f"Page {pages[0]}"
    body = "\n".join(f"=== Page {page} ===\n{pages_map[page].strip()}" for page in pages)
    return label, body, pages


def _split_into_batches(
    text: str,
    pages_map: Dict[int, str],
    readable_pages: List[int],
) -> List[Tuple[str, str, List[int]]]:
    """Build full-coverage text batches: [(label, batch_text, page_nums)]."""
    if pages_map:
        if not readable_pages:
            return []
        total_words = sum(len(pages_map[p].split()) for p in readable_pages)
        if len(readable_pages) > 120 or total_words > 40000:
            max_words, max_pages = 5000, 14
        elif len(readable_pages) > 45 or total_words > 18000:
            max_words, max_pages = 2600, 7
        else:
            max_words, max_pages = 2000, 6

        table_page_set = set(_detect_table_pages(pages_map, readable_pages))
        batches: List[Tuple[str, str, List[int]]] = []
        cur_p: List[int] = []
        cur_w = 0
        cur_tbls = 0
        for p in readable_pages:
            w = len(pages_map[p].split())
            is_tbl = p in table_page_set
            # Prevent dense consecutive table/marksheet pages from exhausting output budget in a single batch
            table_cap_hit = bool(cur_p and cur_tbls >= 2 and (is_tbl or len(cur_p) >= 4))
            if cur_p and (cur_w + w > max_words or len(cur_p) >= max_pages or table_cap_hit):
                batches.append(_page_batch(pages_map, cur_p))
                cur_p, cur_w, cur_tbls = [], 0, 0
            cur_p.append(p)
            cur_w += w
            if is_tbl:
                cur_tbls += 1
        if cur_p:
            batches.append(_page_batch(pages_map, cur_p))
        return batches

    # Unpaginated document: split safely along newlines without truncating any paragraph
    clean = text.strip()
    if not clean:
        return []
    words = clean.split()
    if len(words) <= 1950:
        return [("Full Document", clean, [])]
    paras = [p for p in re.split(r"\n{2,}", clean) if p.strip()]
    if len(paras) <= 1:
        paras = [p for p in clean.splitlines() if p.strip()]
    batches = []
    cur_lines: List[str] = []
    cur_w = 0
    idx = 1
    for pr in paras:
        w = len(pr.split())
        if cur_lines and cur_w + w > 1750:
            batches.append((f"Section {idx}", "\n\n".join(cur_lines), []))
            idx += 1
            cur_lines, cur_w = [], 0
        cur_lines.append(pr)
        cur_w += w
    if cur_lines:
        batches.append((f"Section {idx}", "\n\n".join(cur_lines), []))
    return batches


def _detect_table_pages(pages_map: Dict[int, str], page_nums: List[int]) -> List[int]:
    """Deterministically identify pages with likely tabular structure so the batch prompt flags them."""
    flagged: List[int] = []
    hdr_re = re.compile(
        r"\b(?:sl\.?\s*no\.?|sr\.?\s*no\.?|s\.?\s*no\.?|roll\s*no\.?|particulars|subject|marks|grade|terminal|"
        r"debit|credit|balance|exhibits?|annexures?|remarks)\b",
        re.I,
    )
    multi_col_re = re.compile(r"(?:\S+[ \t]{2,}\S+[ \t]{2,}\S+|\S+\t\S+)")
    numbered_row_re = re.compile(r"^\s*(?:\d{1,2}[.)\s]+|[123](?:st|nd|rd)\s+terminal\b|total\b)", re.I | re.M)
    for p in page_nums:
        body = pages_map.get(p) or ""
        if not body:
            continue
        pipe_lines = sum(1 for ln in body.splitlines() if ln.count("|") >= 2)
        if pipe_lines >= 2:
            flagged.append(p)
            continue
        hdr_hits = len(set(m.group(0).lower().split()[0] for m in hdr_re.finditer(body)))
        col_lines = sum(1 for ln in body.splitlines() if multi_col_re.search(ln))
        num_rows = len(numbered_row_re.findall(body))
        if (hdr_hits >= 2 and (col_lines >= 2 or num_rows >= 3)) or col_lines >= 6:
            flagged.append(p)
    return flagged


def _is_likely_non_fact(kind: str, val: str, quote: str, about: str, raw_norm: str = "") -> bool:
    """Reject unmistakable non-facts defined in FACTS.md (phone numbers, PIN codes, emails, counts, internal labels)."""
    v_s = val.strip()
    n_s = (raw_norm or "").strip()
    q_l = quote.lower()
    a_l = about.lower()
    if _EMAIL_RE.search(v_s):
        return True
    if kind == "party":
        cand_p = _HONORIFIC_RE.sub("", n_s or v_s).strip(" ,.;:()[]")
        if _GENERIC_ROLE_PARTY_RE.fullmatch(cand_p):
            return True
        if cand_p.lower() in {"respondent society", "petitioner society", "applicant society", "the society"}:
            return True
    if kind == "property":
        if re.search(r"\b(?:hospital|police\s+station|battalion|attendance\s+register)\b|हॉस्पीटल|पोलीस\s*ठाणे|बटालियन|रजिस्टर", f"{v_s} {n_s}", re.I) and not re.search(r"\b(?:survey|gat|cts|flat|shop|plot|seized|brick|sari|saree)\b", f"{v_s} {n_s}", re.I):
            return True
    if kind == "deadline":
        cand_d = n_s or v_s
        if _DEADLINE_MIN_SEC_RE.fullmatch(cand_d):
            return True
        if _DEADLINE_QUAL_AGE_RE.search(a_l) and not _DEADLINE_ACTION_KW_RE.search(a_l):
            return True
    if kind == "event":
        if _FOOTER_TIMESTAMP_RE.fullmatch(v_s) and any(w in a_l for w in ("print", "footer", "timestamp", "generated", "downloaded")):
            return True
    if kind == "number":
        if _JUNK_LABEL_RE.fullmatch(v_s) or (n_s and _JUNK_LABEL_RE.fullmatch(n_s)):
            return True
        if not re.search(r"\d", devanagari_digits(n_s or v_s)):
            return True
        if _BARE_SMALL_COUNT_RE.fullmatch(devanagari_digits(n_s or v_s)):
            return True
        if _SPACED_PIN_RE.fullmatch(v_s) or _SPACED_PIN_RE.fullmatch(n_s):
            return True
        if "stamp paper" in a_l and "serial" in f"{v_s} {a_l}".lower() and not any(w in a_l for w in ("dispute", "forged", "fake", "contradict", "mismatch", "conflict")):
            return True
        if re.fullmatch(r"(?:survey|cts|hissa)\s+[a-z0-9/\-]+", n_s or v_s, re.I) and not any(w in a_l for w in ("dispute", "conflict", "mismatch")):
            return True
        if _NON_LEGAL_TRAINING_CODE_RE.search(f"{quote} {about}") and not any(w in a_l for w in ("dispute", "forged", "fake", "contradict", "mismatch", "conflict", "fir", "case", "cheque")):
            return True
        digs = re.sub(r"\D", "", v_s)
        if len(digs) == 10 and re.fullmatch(r"[+\d\s\-()]+", v_s):
            if any(w in q_l or w in a_l for w in ("mobile", "phone", "tel", "contact", "call", "mob", "whatsapp")):
                return True
            if not any(w in q_l or w in a_l for w in ("account", "a/c", "cheque", "policy", "chasis", "chassis", "fir", "cnr", "case")):
                return True
        if len(digs) == 6 and re.fullmatch(r"(?:pin(?:\s*code)?[\s:\-]*)?\d{3}\s*\d{3}", v_s, re.I):
            if any(w in q_l or w in a_l for w in ("pin", "pincode", "postal", "zip", "road", "street", "sector", "nagar", "kolkata", "mumbai", "delhi", "chennai", "bengaluru", "pune", "ahmedabad")) and not any(w in q_l or w in a_l for w in ("cheque", "account", "memo", "fir", "case", "suit", "order")):
                return True
    if kind == "amount":
        # Reject non-monetary counts (e.g. vote counts "25", "19") misclassified as `amount`
        n_clean = n_s.replace(",", "").strip()
        if n_clean.isdigit() and int(n_clean) < 1000:
            if not _MONEY_SIGNAL_RE.search(f"{v_s} {quote} {about}"):
                return True
    return False


_OCR_TRANS = str.maketrans("OoIlS", "00115")


def _subseq(a: str, b: str) -> bool:
    it = iter(b)
    return all(ch in it for ch in a)


def _number_digits_wrong(norm_str: str, quote: str) -> bool:
    """Mirror trial_kit.score._number_wrong: every digit group in normalised number must appear in quote."""
    q_ascii = devanagari_digits(quote or "").translate(_OCR_TRANS)
    n_ascii = devanagari_digits(norm_str or "")
    clusters = [re.sub(r"\D", "", c) for c in re.findall(r"\d[\d\s/\-.,]*\d|\d", q_ascii)]
    groups = re.findall(r"\d+", n_ascii)
    if not groups or not clusters:
        return False
    whole = "".join(groups)
    if any(len(c) <= len(whole) + 3 and _subseq(whole, c) for c in clusters):
        return False
    return any(not any(len(c) <= len(g) + 3 and _subseq(g, c) for c in clusters) for g in groups)


def _normalise_law_single(s: str) -> Optional[str]:
    """Normalise a single statutory provision or case citation WITHOUT stripping subsection parens or over-abbreviating state Acts."""
    s = devanagari_digits(re.sub(r"\s+", " ", (s or ""))).strip(" ,.;:")
    if not s:
        return None
    if _LAW_CITATION_RE.search(s):
        return s
    # Normalize "X law Section N" -> "X Act Section N" so trailing "law" never pollutes Act matching
    s = re.sub(r"\blaw\b(?=\s+(?:section|sec|s\.|rule|appendix|\d))", "Act", s, flags=re.I)
    # Drop bare Act names with no provision/section/article/rule/year digits (keep e.g. "Army Act, 1950" -> pruned later if section exists)
    if not re.search(r"\d", s):
        return None
    low = flat_text(s)
    m_act = _ACT_ALIAS_RE.search(low)
    if m_act:
        short = _ACT_ALIAS_MAP[m_act.group(1)]
        if short in _STANDARD_SHORT_ACT_KEYS:
            disp = _STANDARD_SHORT_ACT_DISPLAY.get(short, _CANONICAL_ACT_DISPLAY.get(short, short.upper()))
            # Remove matched act phrase, year, and boilerplate words while preserving subsections like 192(1), 63(4)(c), O39 R1
            rest = low[: m_act.start()] + " " + low[m_act.end() :]
            rest = re.sub(r"\b(18|19|20)\d{2}\b", " ", rest)
            is_art = bool(re.search(r"\b(articles?|art\.?)\b", rest))
            rest = re.sub(r"\b(sections?|secs?|s|u/ss?|r/w|read|with|of|the|act|articles?|art|clause|sub-section|under|in|धारा|कलम|अनुच्छेद)\b\.?", " ", rest)
            rest = re.sub(r"\border\s+", "O", rest)
            rest = re.sub(r"\brule\s+", "R", rest)
            rest = re.sub(r"\s*\(\s*", "(", rest)
            rest = re.sub(r"\s*\)\s*", ")", rest)
            rest = re.sub(r"\s+", " ", rest).strip(" ,.;:-/")
            if rest and re.search(r"\d", rest):
                prov = rest.upper()
                if short == "constitution" and not prov.startswith(("ART", "SCHEDULE")):
                    return f"{disp} ART {prov}"
                return f"{disp} {prov}"
            return None
        # Non-standard/state/sector Acts & Rules: preserve spelled-out title + Section/Rule/Clause
        clean_full = re.sub(r"\b(?:u/ss?\.?|under\s+sections?)\s*", "Section ", s, flags=re.I)
        clean_full = re.sub(r"\s*\(\s*", "(", clean_full)
        clean_full = re.sub(r"\s*\)\s*", ")", clean_full)
        return re.sub(r"\s+", " ", clean_full).strip(" ,.;:")
    return re.sub(r"\s+", " ", s).strip(" ,.;:")


_SECTION_TOKEN_RE = re.compile(r"\b\d+[a-z]?(?:\([a-z0-9]+\)|-[a-z0-9]+)*\b", re.I)


def _split_multi_law_norms(raw_norm: str, val: str) -> List[str]:
    """Split multi-section statutory citations (for BOTH standard codes AND named State/Central Acts) into separate provisions."""
    src = devanagari_digits(re.sub(r"\s+", " ", (raw_norm or val or ""))).strip()
    val_clean = devanagari_digits(re.sub(r"\s+", " ", (val or ""))).strip()
    if not src:
        return []
    if _LAW_CITATION_RE.search(src):
        one = _normalise_law_single(src)
        return [one] if one else []
    # Split semicolon-delimited multi-law expressions (e.g. "CONSTITUTION ART 14; CONSTITUTION 16") recursively
    if ";" in src and len([seg for seg in src.split(";") if re.search(r"\d", seg)]) >= 2:
        out_semi: List[str] = []
        for seg in src.split(";"):
            seg = seg.strip()
            if seg:
                out_semi.extend(_split_multi_law_norms(seg, val))
        if out_semi:
            return list(dict.fromkeys(out_semi))
    # Preserve paired Constitutional equality shorthand ("Articles 14 and 16" / "Arts. 14 and 16") when explicitly cited together
    if re.search(r"\b(?:articles?|arts?\.?)\s+14\s*(?:&|and)\s*16\b", src, re.I) and "constitution" in src.lower():
        return ["Constitution of India Arts. 14 and 16"]

    # Check if raw_norm collapsed a multi-section `val` (e.g. val="BNS Section :- 125,118(1),118(2),117(2),3(5)" while raw_norm="BNS 125")
    low = flat_text(src)
    m_act = _ACT_ALIAS_RE.search(low)
    if m_act and _ACT_ALIAS_MAP[m_act.group(1)] in _STANDARD_SHORT_ACT_KEYS:
        short = _ACT_ALIAS_MAP[m_act.group(1)]
        disp = _STANDARD_SHORT_ACT_DISPLAY.get(short, _CANONICAL_ACT_DISPLAY.get(short, short.upper()))
        rest = low[: m_act.start()] + " " + low[m_act.end() :]
        val_low = flat_text(val_clean)
        if not re.search(r"[,;&]|एवं|तथा|और|\band\b", rest) and re.search(r"[,;&]|एवं|तथा|और|\band\b", val_low):
            m_val_act = _ACT_ALIAS_RE.search(val_low)
            val_rest = (val_low[: m_val_act.start()] + " " + val_low[m_val_act.end() :]) if m_val_act else val_low
            if re.search(r"\d", val_rest) and not re.search(r"\b(?:order|rule|o\d+)\b", val_rest):
                rest = val_rest
        rest = re.sub(r"\b(18|19|20)\d{2}\b", " ", rest)
        if not re.search(r"\b(?:order|rule|o\d+)\b", rest):
            is_art = bool(re.search(r"\b(articles?|art\.?|अनुच्छेद)\b", rest))
            cleaned = re.sub(
                r"\b(sections?|secs?|ss?|u/ss?|of|the|act|articles?|art|under|in|धारा|कलम|कलमे|अनुच्छेद)\b\.?",
                " ",
                rest,
            )
            cleaned = re.sub(r"\s*\(\s*", "(", cleaned)
            cleaned = re.sub(r"\s*\)\s*", ")", cleaned)
            parts = [
                p.strip(" ,.;:-/")
                for p in re.split(r"\s*(?:;|,|&|/|\+|\band\b|\bread\s+with\b|\br/w\b|एवं|तथा|और|(?:^|\s)व(?=\s))\s*", cleaned)
                if p.strip(" ,.;:-/") and re.search(r"\d", p)
            ]
            if len(parts) >= 2:
                out: List[str] = []
                for p in parts:
                    prov = re.sub(r"\s+", "", p).upper()
                    if short == "constitution" and (is_art or not prov.startswith(("ART", "SCHEDULE"))):
                        out.append(f"{disp} ART {prov}" if not prov.startswith("ART") else f"{disp} {prov}")
                    else:
                        out.append(f"{disp} {prov}")
                return list(dict.fromkeys(out))

    # Generic named Act multi-section splitter (e.g., "Right to Information Act, 2005 Sections 5, 7 and 20", "Tenancy Act s.32(1), 32-G and 32-M")
    m_gen = re.match(
        r"^(?P<prefix>.+?)\b(?P<kw>Sections?|Secs?\.?|ss?\.?|Rules?|धारा|कलम|कलमे)\s*(?:Nos?\.?|क्र\.?)?\s*(?P<list>\d+[A-Za-z0-9()\-]*(?:\s*(?:,|;|&|\band\b|एवं|तथा|व)\s*\d+[A-Za-z0-9()\-]*)+)$",
        src,
        re.I,
    )
    if m_gen:
        prefix = re.sub(r"\blaw\b\s*$", "Act", m_gen.group("prefix").strip(" ,.;:"), flags=re.I)
        kw = "Rule" if m_gen.group("kw").lower().startswith("rule") else "Section"
        raw_items = [
            re.sub(r"\s+", "", it)
            for it in re.split(r"\s*(?:,|;|&|\band\b|एवं|तथा|व)\s*", m_gen.group("list"))
            if re.search(r"\d", it)
        ]
        if len(raw_items) >= 2:
            out_gen = []
            for it in raw_items:
                norm_one = _normalise_law_single(f"{prefix} {kw} {it}")
                if norm_one:
                    out_gen.append(norm_one)
            if out_gen:
                return list(dict.fromkeys(out_gen))

    one = _normalise_law_single(src)
    return [one] if one else []


_ASCII_TO_DEV = str.maketrans("0123456789", "०१२३४५६७८९")


def _raw_score_number_wrong(norm_str: str, quote: str) -> bool:
    """Exact mirror of trial_kit.score._number_wrong (without Devanagari digit translation)."""
    clusters = [re.sub(r"\D", "", c) for c in re.findall(r"\d[\d\s/\-.,]*\d|\d", (quote or "").translate(_OCR_TRANS))]
    groups = re.findall(r"\d+", norm_str or "")
    if not groups or not clusters:
        return False
    whole = "".join(groups)
    if any(len(c) <= len(whole) + 3 and _subseq(whole, c) for c in clusters):
        return False
    return any(not any(len(c) <= len(g) + 3 and _subseq(g, c) for c in clusters) for g in groups)


def _align_number_digit_script(cand: str, quote: str) -> str:
    """Keep digits in Devanagari script when quote uses Devanagari digits so trial_kit._number_wrong never false-fires."""
    if not cand or not quote or not re.search(r"[\u0966-\u096f]", quote):
        return cand
    if not _raw_score_number_wrong(cand, quote):
        return cand
    cand_dev = re.sub(r"[0-9]+", lambda m: m.group(0).translate(_ASCII_TO_DEV), cand)
    if not _raw_score_number_wrong(cand_dev, quote):
        return cand_dev
    return cand


def _expand_law_val_from_quote(val: str, quote: str) -> str:
    """If `val` starts a contiguous section list in `quote` (e.g. val='125', quote='125, 118(1), 118(2), 3(5) B.N.S.'), expand it."""
    if not val or not quote:
        return val
    pos = quote.find(val)
    if pos < 0:
        return val
    tail = quote[pos + len(val) :]
    m = re.match(
        r"^((?:\s*(?:,|&|\band\b|एवं|तथा|व)\s*\d+[A-Za-z0-9\u0966-\u096f\(\)\-]*)+(?:\s*(?:\)|B\.?N\.?S\.?(?:\s*S\.?)?|I\.?P\.?C\.?|B\.?S\.?A\.?|Cr\.?P\.?C\.?|C\.?P\.?C\.?))?)",
        tail,
        re.I,
    )
    if not m or not m.group(1).strip():
        return val
    return val + m.group(1)


def _normalise_fact_value(kind: str, raw_norm: str, val: str, quote: str) -> Optional[str]:
    """Repair and strictly enforce FORMAT.md & score._value_wrong normalisation rules."""
    n = str(raw_norm or "").strip()
    if kind in ("event", "deadline"):
        if _DATE_NORM_RE.fullmatch(n):
            if len(n) == 10:
                qd = quote_dates_set(quote)
                if qd and n not in qd:
                    # Check if verbatim value itself parses to a date inside quote
                    for m in extract_mentions(val):
                        if m.kind == "event" and m.normalised in qd:
                            return m.normalised
                    return None
            return n
        if kind == "deadline":
            for m in extract_mentions(n or val):
                if m.kind == "deadline" or m.kind == "event":
                    return m.normalised
            # Plain English period e.g. "15 days"
            if re.search(r"\b\d+\s+(?:days?|months?|years?|weeks?)\b", n, re.I):
                return re.sub(r"\s+", " ", n.lower())
        for m in extract_mentions(val):
            if m.kind == "event":
                return m.normalised
        return None

    if kind == "amount":
        n_clean = re.sub(r",", "", devanagari_digits(n)).strip()
        n_clean = re.sub(r"^(?:INR|RS\.?)\s+", "", n_clean, flags=re.I).strip()
        # Handle rates cleanly
        rm = re.fullmatch(r"(\d+(?:\.\d+)?)\s*%.*", n_clean)
        if rm:
            nl = n_clean.lower()
            if "month" in nl:
                return f"{rm.group(1)}% per month"
            if "week" in nl:
                return f"{rm.group(1)}% per week"
            if "day" in nl:
                return f"{rm.group(1)}% per day"
            return f"{rm.group(1)}% per annum"
        if _AMT_NORM_RE.fullmatch(n_clean):
            if n_clean.replace(".", "", 1).isdigit():
                qa = quote_amounts_set(quote)
                n_int = int(float(n_clean))
                if qa and n_int not in qa:
                    for m in extract_mentions(val):
                        if m.kind == "amount" and m.normalised.replace(".", "", 1).isdigit():
                            if int(float(m.normalised)) in qa:
                                return m.normalised
                    return None
                if n_clean.endswith(".0") or n_clean.endswith(".00"):
                    return str(int(round(float(n_clean))))
            return n_clean
        for m in extract_mentions(n or val):
            if m.kind == "amount":
                if m.normalised.replace(".", "", 1).isdigit():
                    qa = quote_amounts_set(quote)
                    if qa and int(float(m.normalised)) not in qa:
                        continue
                return m.normalised
        return None

    if kind == "number":
        raw_num = devanagari_digits(n or val).upper()
        raw_num = re.sub(r"\bNO\.?(?!\w)", " ", raw_num)
        raw_num = re.sub(r"(\d)\s*(?:/|OF)\s*(\d)", r"\1/\2", raw_num)
        cand = re.sub(r"\s+", " ", raw_num).strip(" ,.;:") or number_core_key(n or val)
        if cand and (_BARE_SMALL_COUNT_RE.fullmatch(cand) or _JUNK_LABEL_RE.fullmatch(cand)):
            return None
        if cand and _number_digits_wrong(cand, quote):
            cand2 = number_core_key(val)
            if cand2 and not _number_digits_wrong(cand2, quote):
                return _align_number_digit_script(cand2, quote)
            return None
        return _align_number_digit_script(cand, quote) if cand else cand

    if kind == "law":
        return _normalise_law_single(n or val)

    if kind == "party":
        cleaned = _HONORIFIC_RE.sub("", n or val).strip(" ,.;:")
        return cleaned or (n or val).strip()

    return (n or val).strip()


def _verify_and_repair_facts(
    raw: Dict[str, Any],
    verifier: FastTextVerifier,
    batch_pages: List[int],
) -> List[Dict[str, Any]]:
    """Verify a raw model fact, returning 0, 1, or (for split multi-section laws) multiple verified facts."""
    if not isinstance(raw, dict):
        return []
    kind = str(raw.get("kind") or "").strip().lower()
    if kind not in VALID_KINDS:
        return []
    imp = str(raw.get("importance") or "important").strip().lower()
    if imp not in VALID_IMPORTANCE:
        imp = "important"
    raw_val = str(raw.get("value") or "").strip()
    raw_q = str(raw.get("quote") or "").strip()
    raw_norm_str = str(raw.get("normalised") or "").strip()
    about = str(raw.get("about") or raw_norm_str or raw_val).strip()
    if not raw_val or not about:
        return []
    if _is_likely_non_fact(kind, raw_val, raw_q, about, raw_norm_str):
        return []

    # Guard against model misclassifying calendar dates/durations as `number`, bare FIRs as `court_case`, or assertions/vacancies/venues as `property`
    if kind == "court_case":
        c_norm = raw_norm_str or raw_val
        if re.match(r"^(?:FIR|CR\.?|Crime|GD|DD|DDR)\s*(?:No\.?|न\.?|क्र\.?)?\s*\d", c_norm, re.I) and not re.search(
            r"\b(?:court|tribunal|magistrate|judge|jmfc|sessions|bench|forum|commission|minister|high\s+court|supreme\s+court)\b",
            c_norm,
            re.I,
        ):
            kind = "number"
    if kind == "property":
        p_txt = f"{raw_norm_str} {about}"
        if _PROPERTY_VENUE_RE.search(about.strip()) and not re.search(r"\b(?:land|plot|flat|house|survey|gat|cts|disputed|suit|property)\b", p_txt, re.I):
            return []
        if _PROPERTY_NON_ASSET_STATEMENT_RE.search(p_txt):
            if any(w in p_txt.lower() for w in ("venue", "school", "centre", "center")) and not any(w in p_txt.lower() for w in ("agreed", "secured", "lien", "guarantee", "security", "states", "alleges")):
                return []
            kind = "statement"
    if kind == "number":
        if _DURATION_ONLY_RE.fullmatch(raw_norm_str) or _DURATION_ONLY_RE.fullmatch(raw_val):
            about_low = about.lower()
            if any(w in about_low for w in ("deadline", "limitation", "period", "within", "notice", "lock-in", "limit", "compliance")) and not re.search(r"\b(seconds?|secs?|minutes?|mins?)\b", raw_norm_str or raw_val, re.I):
                kind = "deadline"
            else:
                return []
        elif _PURE_DATE_VAL_RE.fullmatch(devanagari_digits(raw_val)) and quote_dates_set(raw_val):
            # Pure calendar date accidentally labelled `number` -> reclassify to `event`
            dt_cands = [m.normalised for m in extract_mentions(raw_val) if m.kind == "event"]
            if dt_cands:
                kind = "event"
                raw_norm_str = dt_cands[0]

    has_pages = verifier.has_pages
    verified_pair: Optional[Tuple[str, str]] = None
    hint_page = raw.get("page")
    search_keys: List[int] = []
    if has_pages:
        if isinstance(hint_page, int) and hint_page in verifier.pages_map and hint_page in batch_pages:
            search_keys.append(hint_page)
        for bp in batch_pages:
            if bp != hint_page and bp in verifier.pages_map:
                search_keys.append(bp)
    else:
        search_keys.append(-1)

    for pk in search_keys:
        res = verifier.locate_on(pk, raw_val, raw_q)
        if res is not None:
            verified_pair = res
            break
    if verified_pair is None:
        return []

    ver_val, ver_q = verified_pair
    if not (4 <= len(ver_q) <= 300) or not value_in_quote(ver_val, ver_q) or not verifier.quote_in_full(ver_q):
        return []

    # Enforce strict page invariants matching validate_sheet
    other_pages: List[int] = []
    final_page: Optional[int] = None
    if has_pages:
        pgs = verifier.pages_of_quote(ver_q)
        if not pgs:
            return []
        preferred = [p for p in pgs if p in batch_pages]
        if isinstance(hint_page, int) and hint_page in preferred:
            final_page = hint_page
        elif preferred:
            final_page = preferred[0]
        else:
            final_page = pgs[0]
        other_pages = [p for p in pgs if p != final_page]

    # Multi-section law splitting (e.g. "BNS 79, 351(2)" -> ["BNS 79", "BNS 351(2)"])
    if kind == "law":
        expanded_val = _expand_law_val_from_quote(ver_val, ver_q)
        law_norms = _split_multi_law_norms(raw_norm_str, expanded_val)
        if not law_norms:
            return []
        sure_raw = raw.get("sure", 90)
        try:
            sure = max(0, min(100, int(round(float(sure_raw)))))
        except (TypeError, ValueError):
            sure = 85
        doubt = raw.get("doubt")
        doubt_str = str(doubt).strip() if isinstance(doubt, str) and doubt.strip() else None
        if "[illegible" in ver_q.lower() or "???" in ver_q:
            sure = min(sure, 75)
            doubt_str = doubt_str or "illegible/OCR uncertainty near quote"
        elif ver_val != raw_val and squash_text(ver_val) != squash_text(raw_val):
            sure = min(sure, 85)
        return [
            {
                "kind": "law",
                "value": ver_val,
                "normalised": ln,
                "about": about,
                "page": final_page,
                "other_pages": sorted(set(other_pages)),
                "quote": ver_q,
                "importance": imp,
                "sure": sure,
                "doubt": doubt_str,
            }
            for ln in law_norms
        ]

    # Normalise & enforce _value_wrong compatibility (retrying tighter verbatim windows around distractions)
    norm_val = _normalise_fact_value(kind, raw_norm_str, ver_val, ver_q)
    if not norm_val:
        pk = final_page if (has_pages and final_page is not None and final_page in verifier.pages_map) else -1
        for cand_v, cand_q in verifier.candidate_tight_pairs(pk, ver_val, ver_q, kind):
            if not (4 <= len(cand_q) <= 300) or not value_in_quote(cand_v, cand_q) or not verifier.quote_in_full(cand_q):
                continue
            cand_pg = final_page
            cand_other = other_pages
            if has_pages:
                cpgs = verifier.pages_of_quote(cand_q)
                if not cpgs:
                    continue
                if cand_pg not in cpgs:
                    pref = [p for p in cpgs if p in batch_pages]
                    cand_pg = pref[0] if pref else cpgs[0]
                cand_other = [p for p in cpgs if p != cand_pg]
            if kind == "amount" and re.fullmatch(r"\d+(?:\.\d+)?", raw_norm_str.replace(",", "").strip()):
                target_num = float(raw_norm_str.replace(",", "").strip())
                parsed_w = parse_indian_number_words(cand_v)
                cand_digits = re.sub(r"\D", "", devanagari_digits(cand_v).translate(_OCR_TRANS))
                tgt_digits = re.sub(r"\D", "", str(int(target_num)))
                same_val = (
                    (parsed_w is not None and abs(parsed_w - target_num) < 1.0)
                    or (cand_v == ver_val and tgt_digits and (tgt_digits in cand_digits or cand_digits in tgt_digits))
                )
                if not same_val:
                    continue
            cand_norm = _normalise_fact_value(kind, raw_norm_str, cand_v, cand_q)
            if cand_norm:
                ver_val, ver_q, norm_val = cand_v, cand_q, cand_norm
                final_page, other_pages = cand_pg, cand_other
                break
    if not norm_val:
        return []

    sure_raw = raw.get("sure", 90)
    try:
        sure = max(0, min(100, int(round(float(sure_raw)))))
    except (TypeError, ValueError):
        sure = 85
    doubt = raw.get("doubt")
    doubt_str = str(doubt).strip() if isinstance(doubt, str) and doubt.strip() else None

    if "[illegible" in ver_q.lower() or "???" in ver_q:
        sure = min(sure, 75)
        doubt_str = doubt_str or "illegible/OCR uncertainty near quote"
    elif ver_val != raw_val and squash_text(ver_val) != squash_text(raw_val):
        sure = min(sure, 85)

    return [
        {
            "kind": kind,
            "value": ver_val,
            "normalised": norm_val,
            "about": about,
            "page": final_page,
            "other_pages": sorted(set(other_pages)),
            "quote": ver_q,
            "importance": imp,
            "sure": sure,
            "doubt": doubt_str,
        }
    ]


def _verify_and_repair_fact(
    raw: Dict[str, Any],
    verifier: FastTextVerifier,
    batch_pages: List[int],
) -> Optional[Dict[str, Any]]:
    """Backward-compatible single-fact wrapper used by unit tests."""
    res = _verify_and_repair_facts(raw, verifier, batch_pages)
    return res[0] if res else None


def _party_dedup_norm(s: str) -> str:
    base = flat_text(_HONORIFIC_RE.sub("", s))
    base = re.sub(r"\b(?:pvt|private|ltd|limited|co|company|corp|corporation)\b\.?", " ", base)
    return re.sub(r"\s+", " ", base).strip(" ,.;:()[]")


def _dedup_key(f: Dict[str, Any]) -> Tuple[str, str]:
    k = f["kind"]
    n = f["normalised"]
    if k == "law":
        return k, law_canonical_key(n)
    if k == "number":
        return k, number_core_key(n) or squash_text(n)
    if k == "party":
        return k, _party_dedup_norm(n)
    # Dated deadlines and events share the same date comparison group in SCORING.md (`GROUP`)
    if k == "deadline" and _DATE_NORM_RE.fullmatch(n):
        return "event", squash_text(n)
    return k, squash_text(n)


def _number_prefix(norm_str: str) -> str:
    toks = re.findall(r"[A-Z]+", (norm_str or "").upper())
    return toks[0] if toks and not re.search(r"\d", toks[0]) else ""


def _resolve_merged(obj: Dict[str, Any], merged_into: Dict[int, Dict[str, Any]]) -> Dict[str, Any]:
    cur = obj
    seen: set[int] = set()
    while id(cur) in merged_into and id(cur) not in seen:
        seen.add(id(cur))
        cur = merged_into[id(cur)]
    return cur


def _deduplicate_facts(
    facts: List[Dict[str, Any]],
    merged_into: Dict[int, Dict[str, Any]],
    protected_pairs: Optional[set[Tuple[int, int]]] = None,
) -> List[Dict[str, Any]]:
    """Merge identical repeated facts across pages without merging distinct same-date events or conflicting facts."""
    prot = protected_pairs or set()
    out: List[Dict[str, Any]] = []
    by_key: Dict[Tuple[str, str], List[int]] = {}
    for f in facts:
        dk = _dedup_key(f)
        merged = False
        for existing_idx in by_key.get(dk, []):
            ex = out[existing_idx]
            pair_key = (min(id(ex), id(f)), max(id(ex), id(f)))
            if pair_key in prot:
                continue
            k = f["kind"]
            cov_ef = words_cover(ex["about"], f["about"])
            cov_fe = words_cover(f["about"], ex["about"])
            k_eff = "event" if (k in ("event", "deadline") and _DATE_NORM_RE.fullmatch(f["normalised"])) else k
            if k in ("law", "party"):
                same_meaning = True
            elif k == "number":
                p1, p2 = _number_prefix(ex["normalised"]), _number_prefix(f["normalised"])
                same_meaning = (not p1 or not p2 or p1 == p2 or max(cov_ef, cov_fe) >= 0.35)
            elif k_eff in ("event", "deadline", "amount"):
                digs_e = set(re.findall(r"\d+", ex["about"]))
                digs_f = set(re.findall(r"\d+", f["about"]))
                shared_long = len(
                    {w for w in re.findall(r"[a-z0-9]{4,}", flat_text(ex["about"]))}
                    & {w for w in re.findall(r"[a-z0-9]{4,}", flat_text(f["about"]))}
                )
                doc_kw = {"notice", "advertisement", "order", "complaint", "letter", "memo", "application", "minutes", "hearing", "examination"}
                tok_e_kw = {w for w in re.findall(r"[a-z]{4,}", flat_text(ex["about"]))} & doc_kw
                tok_f_kw = {w for w in re.findall(r"[a-z]{4,}", flat_text(f["about"]))} & doc_kw
                ex_pgs = ({ex["page"]} if ex["page"] is not None else set()) | set(ex["other_pages"])
                adj_page_doc = bool(
                    k_eff == "event"
                    and f["page"] is not None
                    and tok_e_kw
                    and (tok_e_kw & tok_f_kw or ("notice" in tok_e_kw | tok_f_kw and "advertisement" in tok_e_kw | tok_f_kw))
                    and any(abs(f["page"] - ep) <= 1 for ep in ex_pgs)
                )
                same_meaning = (
                    squash_text(ex["about"]) == squash_text(f["about"])
                    or max(cov_ef, cov_fe) >= 0.36
                    or (k_eff == "event" and (shared_long >= 2 or adj_page_doc) and not (digs_e and digs_f and digs_e != digs_f))
                )
            else:
                same_meaning = (
                    squash_text(ex["about"]) == squash_text(f["about"])
                    or max(cov_ef, cov_fe) >= 0.55
                )
            if same_meaning:
                # Merge page metadata cleanly and prefer richer/clearer description (prefer `event` over `deadline` on identical ISO dates)
                all_pages = set(ex["other_pages"])
                if ex["page"] is not None:
                    all_pages.add(ex["page"])
                if f["page"] is not None:
                    all_pages.add(f["page"])
                all_pages.update(f["other_pages"])
                prefer_new = (
                    (ex["kind"] == "deadline" and f["kind"] == "event")
                    or (
                        not (ex["kind"] == "event" and f["kind"] == "deadline")
                        and (
                            IMP_RANK[f["importance"]] > IMP_RANK[ex["importance"]]
                            or (
                                IMP_RANK[f["importance"]] == IMP_RANK[ex["importance"]]
                                and (f["sure"] > ex["sure"] or (f["sure"] == ex["sure"] and len(f["about"]) > len(ex["about"]) + 10))
                            )
                        )
                    )
                )
                best_about = ex["about"] if len(ex["about"]) >= len(f["about"]) else f["about"]
                if prefer_new:
                    ex.update(f)
                ex["about"] = best_about
                if ex["page"] is not None:
                    all_pages.discard(ex["page"])
                ex["other_pages"] = sorted(all_pages)
                merged_into[id(f)] = ex
                merged = True
                break
        if not merged:
            idx = len(out)
            out.append(f)
            by_key.setdefault(dk, []).append(idx)

    # Second pass: conflict-safe cross-page deduplication for `statement` and `court_case` paraphrases
    final_out: List[Dict[str, Any]] = []
    for f in out:
        k = f["kind"]
        if k not in ("statement", "court_case"):
            final_out.append(f)
            continue
        txt_f = f"{f['normalised']} {f['about']}"
        digs_f = set(re.findall(r"\d+", flat_text(txt_f)))
        toks_f = {w for w in re.findall(r"[a-z0-9\u0900-\u0d7f]{3,}", flat_text(txt_f))}
        merged_sem = False
        for ex in final_out:
            if ex["kind"] != k:
                continue
            pair_key = (min(id(ex), id(f)), max(id(ex), id(f)))
            if pair_key in prot:
                continue
            same_page = (ex["page"] == f["page"] and ex["page"] is not None)
            txt_e = f"{ex['normalised']} {ex['about']}"
            digs_e = set(re.findall(r"\d+", flat_text(txt_e)))
            # Never merge two statements that give different numbers/dates/durations/counts!
            if digs_e and digs_f and digs_e != digs_f:
                continue
            cov1 = words_cover(txt_e, txt_f)
            cov2 = words_cover(txt_f, txt_e)
            toks_e = {w for w in re.findall(r"[a-z0-9\u0900-\u0d7f]{3,}", flat_text(txt_e))}
            jacc = len(toks_e & toks_f) / max(1, len(toks_e | toks_f))
            should_merge = False
            if k == "court_case":
                should_merge = max(cov1, cov2) >= (0.75 if same_page else 0.60)
            else:
                should_merge = (
                    (max(cov1, cov2) >= 0.80 and jacc >= 0.65)
                    if same_page
                    else (max(cov1, cov2) >= 0.66 and jacc >= 0.44)
                )
            if should_merge:
                all_pages = set(ex["other_pages"])
                if ex["page"] is not None:
                    all_pages.add(ex["page"])
                if f["page"] is not None:
                    all_pages.add(f["page"])
                all_pages.update(f["other_pages"])
                if IMP_RANK[f["importance"]] > IMP_RANK[ex["importance"]]:
                    ex["importance"] = f["importance"]
                if len(f["about"]) > len(ex["about"]):
                    ex["about"] = f["about"]
                if len(f["normalised"]) > len(ex["normalised"]):
                    ex["normalised"] = f["normalised"]
                if ex["page"] is not None:
                    all_pages.discard(ex["page"])
                ex["other_pages"] = sorted(all_pages)
                merged_into[id(f)] = ex
                merged_sem = True
                break
        if not merged_sem:
            final_out.append(f)
    return final_out


def _coerce_row_page(raw_pg: Any, table_pages: List[int], batch_pages: List[int]) -> Optional[int]:
    if type(raw_pg) is int and raw_pg in batch_pages:
        return raw_pg
    if isinstance(raw_pg, str) and raw_pg.strip().isdigit():
        iv = int(raw_pg.strip())
        if iv in batch_pages:
            return iv
    for tp in table_pages:
        if tp in batch_pages:
            return tp
    return batch_pages[0] if batch_pages else None


_CELL_DMY_RE = re.compile(r"^(\d{1,2})[./-](\d{1,2})[./-]((?:19|20)\d{2})$")
_CELL_CURR_RE = re.compile(r"^(?:Rs\.?|INR|₹|रु\.?|रुपये)\s*([\d,]+(?:\.\d+)?)\s*(?:/-)?$", re.I)


_BILINGUAL_CELL_GLOSS_RE = re.compile(r"^[^\x00-\x7f][^\n()]{1,100}\(([A-Za-z][A-Za-z0-9\s,&/\-]{2,60})\)$")


_SYNTH_COL_HEADERS = {("item", "details"), ("field", "details"), ("field", "value"), ("particulars", "details"), ("para", "plaintiff's allegation"), ("para", "plaintiff’s allegation"), ("no.", "document")}


def _norm_table_cell(c: str) -> str:
    s = re.sub(r"\s+", " ", str(c or "")).strip()
    if not s:
        return ""
    bg = _BILINGUAL_CELL_GLOSS_RE.fullmatch(s)
    if bg:
        s = bg.group(1).strip()
    s_asc = devanagari_digits(s)
    md = _CELL_DMY_RE.fullmatch(s_asc)
    if md:
        d, m, y = int(md.group(1)), int(md.group(2)), int(md.group(3))
        if 1 <= m <= 12 and 1 <= d <= 31:
            return f"{y:04d}-{m:02d}-{d:02d}"
    mc = _CELL_CURR_RE.fullmatch(s_asc)
    if mc:
        num = mc.group(1).replace(",", "")
        try:
            vf = float(num)
            return str(int(round(vf))) if abs(vf - round(vf)) < 1e-4 else num
        except ValueError:
            pass
    # Strip trailing period on prose labels inside cells unless abbreviation ("Pvt.", "Ltd.", "Nos.")
    if s.endswith(".") and not re.search(r"(?:pvt|ltd|ors|nos|st|dr|mr|mrs|km|sq|etc|no)\.$", s, re.I):
        s = s[:-1].strip()
    return s


def _clean_tables(
    raw_tables: List[Tuple[Dict[str, Any], List[int]]],
    has_pages: bool,
    verifier: Optional[FastTextVerifier] = None,
) -> List[Dict[str, Any]]:
    cleaned: List[Dict[str, Any]] = []
    total_rows = 0
    for t, batch_pages in raw_tables:
        if not isinstance(t, dict) or total_rows >= 1000:
            continue
        what = str(t.get("what") or "").strip()
        rows_raw = t.get("rows") or []
        if not what or not isinstance(rows_raw, list):
            continue
        cols_pre = [re.sub(r"\s+", " ", str(c)).strip() for c in _list_field(t, "columns")]
        # Reject synthetic prose-summary tables (e.g. "Item | Details") when those headers do not actually appear together in source text
        if len(cols_pre) >= 2 and (cols_pre[0].lower(), cols_pre[1].lower()) in _SYNTH_COL_HEADERS and verifier is not None:
            hdr_pat = re.compile(rf"{re.escape(cols_pre[0])}\s*\|\s*{re.escape(cols_pre[1])}", re.I)
            if not hdr_pat.search(verifier.raw_full if hasattr(verifier, "raw_full") else ""):
                continue
        t_pages = [
            int(p) for p in _list_field(t, "pages")
            if isinstance(p, int) or (isinstance(p, str) and p.strip().isdigit())
        ]
        rows_clean: List[Dict[str, Any]] = []
        pages_set: set[int] = set()
        for r in rows_raw:
            if total_rows >= 1000:
                break
            if not isinstance(r, dict):
                continue
            cells_raw = r.get("cells") or []
            if not isinstance(cells_raw, list) or not any(str(c).strip() for c in cells_raw):
                continue
            cells = [_norm_table_cell(c) for c in cells_raw]
            pg = _coerce_row_page(r.get("page"), t_pages, batch_pages) if has_pages else None
            if has_pages and pg is None:
                continue
            if pg is not None:
                pages_set.add(pg)
            try:
                sr = max(0, min(100, int(r.get("sure", 90))))
            except (TypeError, ValueError):
                sr = 90
            rows_clean.append({"page": pg, "cells": cells, "sure": sr})
            total_rows += 1
        if rows_clean:
            cols = [re.sub(r"\s+", " ", str(c)).strip() for c in _list_field(t, "columns")]
            first_pg = rows_clean[0]["page"]
            # If the printed column header row is verbatim on the table's first page and not already row 0, prepend it cleanly
            if (
                verifier is not None
                and len(cols) >= 2
                and len(cols) == len(rows_clean[0]["cells"])
                and total_rows < 950
                and flat_text(cols[0]) != flat_text(rows_clean[0]["cells"][0])
            ):
                pg_sq = verifier.squashed_pages.get(first_pg, "") if (has_pages and first_pg is not None) else verifier.squashed_full
                non_empty_cols = [c for c in cols if squash_text(c)]
                if len(non_empty_cols) >= 2 and all(squash_text(c) in pg_sq for c in non_empty_cols):
                    rows_clean.insert(0, {"page": first_pg, "cells": cols, "sure": 95})
                    total_rows += 1
            # Merge continuation tables from adjacent batches when columns/structure match and pages are contiguous
            same_cols = bool(
                cleaned
                and cols
                and (
                    [c.lower() for c in cleaned[-1]["columns"]] == [c.lower() for c in cols]
                    or (len(cols) >= 3 and len(cols) == len(cleaned[-1]["columns"]) and words_cover(cleaned[-1]["what"], what) >= 0.4)
                )
            )
            if (
                cleaned
                and same_cols
                and cleaned[-1]["pages"]
                and pages_set
                and min(pages_set) <= max(cleaned[-1]["pages"]) + 1
            ):
                # Drop repeated header row on continuation slice if identical to parent columns
                ext_rows = [
                    rw for rw in rows_clean
                    if [c.lower() for c in rw["cells"]] != [c.lower() for c in cleaned[-1]["columns"]]
                ]
                total_rows -= (len(rows_clean) - len(ext_rows))
                cleaned[-1]["rows"].extend(ext_rows)
                cleaned[-1]["pages"] = sorted(set(cleaned[-1]["pages"]) | pages_set)
            else:
                cleaned.append(
                    {
                        "id": f"t{len(cleaned) + 1}",
                        "what": what,
                        "pages": sorted(pages_set),
                        "columns": cols,
                        "rows": rows_clean,
                    }
                )
    return cleaned


_NON_CONFLICT_RE = re.compile(
    r"\b(?:there\s+is\s+no\s+contradiction|no\s+actual\s+contradiction|not\s+contradictory|rather\s+than\s+(?:necessarily\s+)?contradictory|consistent\s+with\s+each\s+other)\b",
    re.I,
)


def _norm_conflicts(
    raw_confs: List[Dict[str, Any]],
    valid_ids: set[str],
) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    seen_pairs: set[Tuple[str, ...]] = set()
    for c in raw_confs or []:
        if not isinstance(c, dict):
            continue
        about = str(c.get("about") or c.get("why") or "Conflicting values found in document").strip()
        if _NON_CONFLICT_RE.search(about):
            continue
        fids = [str(x) for x in _list_field(c, "facts") if str(x) in valid_ids]
        # Unique preserving order
        uniq = list(dict.fromkeys(fids))
        if len(uniq) < 2:
            continue
        key = tuple(sorted(uniq))
        if key in seen_pairs:
            continue
        seen_pairs.add(key)
        out.append({"facts": uniq, "about": about})
    return out


def _list_field(obj: Dict[str, Any], field: str) -> List[Any]:
    value = obj.get(field)
    return value if isinstance(value, list) else []


def read(file: Dict[str, Any], client: Optional[OpenRouterClient] = None) -> Dict[str, Any]:
    """Read an uploaded legal file end-to-end and return a validated fact sheet."""
    file_id = str(file.get("file_id") or "")
    text = str(file.get("text") or "")
    pages_map, marker_unreadable = split_file_pages(text)
    has_pages = bool(pages_map)

    unreadable_set = set(marker_unreadable)
    unreadable_set.update(
        page for page in (file.get("unreadable_pages") or []) if type(page) is int and page > 0
    )
    readable_pages = sorted(p for p in pages_map if p not in unreadable_set and pages_map[p].strip())

    batches = _split_into_batches(text, pages_map, readable_pages)
    if not batches:
        return {
            "file_id": file_id,
            "what_it_is": "Empty or unreadable document.",
            "documents": [],
            "facts": [],
            "tables": [],
            "conflicts": [],
            "unreadable_pages": sorted(unreadable_set),
            "could_not_read": "Document contains no readable text.",
            "checked": {"model_calls": 0, "pages_read": 0},
        }

    llm = client or OpenRouterClient()
    deadline_ts = time.monotonic() + 255.0
    is_long_doc = (len(readable_pages) > 50) or (len(text.split()) > 16000)

    def _run_batch(b: Tuple[str, str, List[int]]):
        lbl, btxt, pnums = b
        tbl_pgs = _detect_table_pages(pages_map, pnums) if has_pages else []
        uprompt = build_chunk_user_prompt(file, btxt, lbl, has_pages, is_long_doc, table_pages=tbl_pgs)
        res = llm.call_json(CHUNK_SYSTEM_PROMPT, uprompt, deadline_ts=deadline_ts, call_label=lbl)
        if res.finish_reason != "length" or len(pnums) <= 1:
            return [(b, res)], 1
        middle = len(pnums) // 2
        left, left_count = _run_batch(_page_batch(pages_map, pnums[:middle]))
        right, right_count = _run_batch(_page_batch(pages_map, pnums[middle:]))
        return left + right, 1 + left_count + right_count

    if len(batches) == 1:
        grouped_results = [_run_batch(batches[0])]
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(5, len(batches))) as pool:
            grouped_results = list(pool.map(_run_batch, batches))

    model_calls = sum(count for _, count in grouped_results)
    batch_results = [item for results, _ in grouped_results for item in results]
    errors: List[str] = []
    verified_facts: List[Dict[str, Any]] = []
    raw_tables: List[Tuple[Dict[str, Any], List[int]]] = []
    doc_hints: List[Dict[str, str]] = []
    local_conflicts: List[Dict[str, Any]] = []
    protected_pairs: set[Tuple[int, int]] = set()
    failed_batches: List[Dict[str, Any]] = []
    pages_read: set[int] = set()

    verifier = FastTextVerifier(text, pages_map)

    for (lbl, _, bpnums), res in batch_results:
        if res.error or not isinstance(res.data, dict) or not isinstance(res.data.get("facts"), list):
            reason = res.error or "model response did not contain a facts array"
            errors.append(f"{lbl}: {reason}")
            failed_batches.append({"batch": lbl, "pages": bpnums, "error": reason})
            unreadable_set.update(bpnums)
            continue
        pages_read.update(bpnums)
        batch_facts_by_pos: Dict[int, Dict[str, Any]] = {}
        batch_facts_by_id: Dict[str, Dict[str, Any]] = {}
        for position, rf in enumerate(res.data["facts"], 1):
            vfs = _verify_and_repair_facts(rf, verifier, bpnums)
            if vfs:
                verified_facts.extend(vfs)
                batch_facts_by_pos[position] = vfs[0]
                if isinstance(rf, dict) and rf.get("id"):
                    batch_facts_by_id[str(rf["id"]).strip()] = vfs[0]
        for tb in _list_field(res.data, "tables"):
            if isinstance(tb, dict):
                raw_tables.append((tb, bpnums))
        for ds in _list_field(res.data, "document_sections"):
            if isinstance(ds, dict) and ds.get("what"):
                doc_hints.append({"pages": str(ds.get("pages") or lbl), "what": str(ds.get("what"))})
        for lc in _list_field(res.data, "local_conflicts"):
            if not isinstance(lc, dict):
                continue
            facts_linked: List[Dict[str, Any]] = []
            # Prefer explicit local string IDs ("b1", "b2"); fall back to 1-based fact_positions
            for ref in _list_field(lc, "facts"):
                ref_s = str(ref).strip()
                if ref_s in batch_facts_by_id:
                    facts_linked.append(batch_facts_by_id[ref_s])
                elif type(ref) is int and ref in batch_facts_by_pos:
                    facts_linked.append(batch_facts_by_pos[ref])
            if len(facts_linked) < 2:
                facts_linked = [
                    batch_facts_by_pos[pos] for pos in _list_field(lc, "fact_positions")
                    if type(pos) is int and pos in batch_facts_by_pos
                ]
            # Deduplicate by object identity while preserving order
            uniq_objs: List[Dict[str, Any]] = []
            seen_obj_ids: set[int] = set()
            for fo in facts_linked:
                if id(fo) not in seen_obj_ids:
                    seen_obj_ids.add(id(fo))
                    uniq_objs.append(fo)
            if len(uniq_objs) >= 2:
                local_conflicts.append({"facts": uniq_objs, "about": str(lc.get("about") or "")})
                for i_a in range(len(uniq_objs)):
                    for i_b in range(i_a + 1, len(uniq_objs)):
                        a_id, b_id = id(uniq_objs[i_a]), id(uniq_objs[i_b])
                        protected_pairs.add((min(a_id, b_id), max(a_id, b_id)))

    merged_into: Dict[int, Dict[str, Any]] = {}
    deduped = _deduplicate_facts(verified_facts, merged_into, protected_pairs=protected_pairs)

    # Assign temporary IDs for synthesis & cross-document conflict resolution
    for i, f in enumerate(deduped, 1):
        f["id"] = f"f{i}"

    what_it_is = str(file.get("name") or "Legal document")
    if doc_hints:
        what_it_is = "; ".join(list(dict.fromkeys(d["what"] for d in doc_hints[:4])))[:220]
    documents = doc_hints[:25]
    fact_ids = {f["id"] for f in deduped}
    local_links = _norm_conflicts(
        [
            {"facts": [_resolve_merged(f, merged_into)["id"] for f in c["facts"]], "about": c["about"]}
            for c in local_conflicts
        ],
        fact_ids,
    )
    conflicts_raw = list(local_links)

    if len(deduped) >= 2 and time.monotonic() < deadline_ts - 8.0:
        compact = [
            {
                "id": f["id"],
                "kind": f["kind"],
                "page": f["page"],
                "other_pages": f.get("other_pages") or [],
                "importance": f["importance"],
                "normalised": f["normalised"][:180],
                "about": f["about"][:220],
                "quote": f["quote"][:140],
            }
            for f in deduped
        ]
        sprompt = build_synthesis_user_prompt(file, compact, doc_hints, local_links)
        sres = llm.call_json(
            SYNTHESIS_SYSTEM_PROMPT,
            sprompt,
            deadline_ts=deadline_ts,
            call_label="synthesis",
            reasoning_effort="medium",
        )
        model_calls += 1
        if sres.data and isinstance(sres.data, dict):
            if sres.data.get("what_it_is"):
                what_it_is = str(sres.data["what_it_is"]).strip()
            if isinstance(sres.data.get("documents"), list) and sres.data["documents"]:
                documents = [
                    {"pages": str(d.get("pages") or ""), "what": str(d.get("what") or "")}
                    for d in sres.data["documents"]
                    if isinstance(d, dict) and d.get("what")
                ]
            conflicts_raw.extend(_norm_conflicts(_list_field(sres.data, "conflicts"), fact_ids))

            # Collect direct conflict pairs so merge_groups never merges two contradicting facts together
            conflict_pairs_id: set[Tuple[str, str]] = set()
            for c in conflicts_raw:
                cf = c.get("facts") or []
                for ia in range(len(cf)):
                    for ib in range(ia + 1, len(cf)):
                        a_s, b_s = cf[ia], cf[ib]
                        conflict_pairs_id.add((min(a_s, b_s), max(a_s, b_s)))

            # 1. Apply semantic cross-batch merge_groups (combining pages & remapping conflict links!)
            by_id: Dict[str, Dict[str, Any]] = {f["id"]: f for f in deduped}
            synth_remap: Dict[str, str] = {}
            merged_away: set[str] = set()
            kept_targets: set[str] = set()

            def _resolve_synth_id(fid: str) -> str:
                cur = fid
                seen: set[str] = set()
                while cur in synth_remap and cur not in seen:
                    seen.add(cur)
                    cur = synth_remap[cur]
                return cur

            for grp in _list_field(sres.data, "merge_groups"):
                if not isinstance(grp, dict):
                    continue
                keep_id = _resolve_synth_id(str(grp.get("keep") or "").strip())
                if keep_id not in by_id or keep_id in merged_away:
                    continue
                keep_f = by_id[keep_id]
                keep_k = keep_f["kind"]
                any_merged = False
                for raw_mid in _list_field(grp, "merge"):
                    mid = _resolve_synth_id(str(raw_mid).strip())
                    if mid == keep_id or mid not in by_id or mid in merged_away:
                        continue
                    mf = by_id[mid]
                    mk = mf["kind"]
                    compatible = (keep_k == mk) or ({keep_k, mk} <= {"event", "deadline"})
                    if not compatible:
                        continue
                    # Never merge typed facts with different normalised values (e.g. 3600 vs 37500000) or distinct party people!
                    if keep_k in ("amount", "event", "deadline", "number", "law") and _dedup_key(keep_f) != _dedup_key(mf):
                        continue
                    if keep_k == "party" and _dedup_key(keep_f) != _dedup_key(mf) and max(words_cover(keep_f["normalised"], mf["normalised"]), words_cover(mf["normalised"], keep_f["normalised"])) < 0.45:
                        continue
                    # Never merge two facts directly linked in a contradiction!
                    if (min(keep_id, mid), max(keep_id, mid)) in conflict_pairs_id:
                        continue
                    all_pages = set(keep_f["other_pages"])
                    if keep_f["page"] is not None:
                        all_pages.add(keep_f["page"])
                    if mf["page"] is not None:
                        all_pages.add(mf["page"])
                    all_pages.update(mf["other_pages"])
                    if keep_f["page"] is not None:
                        all_pages.discard(keep_f["page"])
                    keep_f["other_pages"] = sorted(all_pages)
                    if IMP_RANK[mf["importance"]] > IMP_RANK[keep_f["importance"]]:
                        keep_f["importance"] = mf["importance"]
                    synth_remap[mid] = keep_id
                    merged_away.add(mid)
                    any_merged = True
                if any_merged:
                    kept_targets.add(keep_id)
                    new_about = str(grp.get("about") or "").strip()
                    if new_about and len(new_about) >= 12:
                        keep_f["about"] = new_about

            if merged_away:
                deduped = [f for f in deduped if f["id"] not in merged_away]
                # Remap all conflict IDs onto surviving canonical keep IDs
                remapped_conflicts: List[Dict[str, Any]] = []
                for c in conflicts_raw:
                    remapped_fids = [_resolve_synth_id(x) for x in c["facts"]]
                    remapped_conflicts.append({"facts": remapped_fids, "about": c["about"]})
                conflicts_raw = _norm_conflicts(remapped_conflicts, {f["id"] for f in deduped})

            # 2. Apply importance updates (both upgrades & downgrades) + legacy critical_ids
            imp_updates = sres.data.get("importance_updates")
            if isinstance(imp_updates, dict):
                upd_map = {
                    _resolve_synth_id(str(k)): str(v).strip().lower()
                    for k, v in imp_updates.items()
                    if str(v).strip().lower() in VALID_IMPORTANCE
                }
                for f in deduped:
                    if f["id"] in upd_map:
                        f["importance"] = upd_map[f["id"]]
            crit_ids = {_resolve_synth_id(str(x)) for x in _list_field(sres.data, "critical_ids")}
            for f in deduped:
                if f["id"] in crit_ids and f["importance"] != "critical":
                    f["importance"] = "critical"

            # 3. Apply drop_ids (protecting conflict-linked facts and merge targets; NOT blocked by inflated critical!)
            protected_ids = {fid for c in conflicts_raw for fid in c["facts"]} | kept_targets
            drop_ids = {_resolve_synth_id(str(x)) for x in _list_field(sres.data, "drop_ids")} - protected_ids
            if drop_ids:
                retained = [f for f in deduped if f["id"] not in drop_ids]
                if retained:
                    deduped = retained
        else:
            errors.append(f"Synthesis: {sres.error or 'empty model response'}")

    valid_ids_pre = {f["id"] for f in deduped}
    # Drop redundant bare Act facts (with year but no section/article/rule/case digits) when specific sections of that same Act exist & not conflicted
    in_conflict_pre = {fid for c in conflicts_raw for fid in c.get("facts") or []}
    sect_acts: set[str] = set()
    for f in deduped:
        if f["kind"] == "law":
            ln = f["normalised"]
            no_yr = re.sub(r"\b(18|19|20)\d{2}\b", "", ln)
            if re.search(r"\d", no_yr) or _LAW_CITATION_RE.search(ln):
                low_ln = flat_text(ln)
                ma = _ACT_ALIAS_RE.search(low_ln)
                if ma:
                    sect_acts.add(_ACT_ALIAS_MAP[ma.group(1)])
    deduped_clean: List[Dict[str, Any]] = []
    for f in deduped:
        if f["kind"] == "law" and f["id"] not in in_conflict_pre and not _LAW_CITATION_RE.search(f["normalised"]):
            no_yr = re.sub(r"\b(18|19|20)\d{2}\b", "", f["normalised"])
            if not re.search(r"\d", no_yr):
                ma = _ACT_ALIAS_RE.search(flat_text(f["normalised"]))
                if ma and _ACT_ALIAS_MAP[ma.group(1)] in sect_acts:
                    continue
        deduped_clean.append(f)
    if deduped_clean:
        deduped = deduped_clean
        valid_ids_pre = {f["id"] for f in deduped}
    conflicts_clean = _norm_conflicts(conflicts_raw, valid_ids_pre)

    # Cap deterministically at <= 400 facts preserving all conflict-linked & highest-importance items
    if len(deduped) > 400:
        in_conflict = {fid for c in conflicts_clean for fid in c["facts"]}
        ranked = sorted(
            enumerate(deduped),
            key=lambda pair: (
                0 if pair[1]["id"] in in_conflict else 1,
                -IMP_RANK[pair[1]["importance"]],
                -pair[1]["sure"],
                pair[0],
            ),
        )[:400]
        # Restore reading order
        deduped = [pair[1] for pair in sorted(ranked, key=lambda pair: pair[0])]

    # Final sequential renumbering f1..fN and remapped conflict IDs
    id_remap: Dict[str, str] = {}
    final_facts: List[Dict[str, Any]] = []
    for new_i, f in enumerate(deduped, 1):
        new_id = f"f{new_i}"
        id_remap[f["id"]] = new_id
        f_copy = dict(f)
        f_copy["id"] = new_id
        final_facts.append(f_copy)

    final_conflicts: List[Dict[str, Any]] = []
    for c in conflicts_clean:
        mapped = [id_remap[x] for x in c["facts"] if x in id_remap]
        if len(mapped) >= 2:
            final_conflicts.append({"facts": mapped, "about": c["about"]})

    # Final dedicated contradiction-only audit over exact final f1..fN IDs (no post-hoc renumbering drift)
    if len(final_facts) >= 2 and time.monotonic() < deadline_ts - 6.0:
        ca_prompt = build_conflict_audit_user_prompt(file, final_facts, final_conflicts)
        ca_res = llm.call_json(
            CONFLICT_AUDIT_SYSTEM_PROMPT,
            ca_prompt,
            deadline_ts=deadline_ts,
            call_label="conflict_audit",
            reasoning_effort="low",
        )
        model_calls += 1
        if ca_res.data and isinstance(ca_res.data, dict):
            final_ids_set = {f["id"] for f in final_facts}
            merged_confs = _norm_conflicts(final_conflicts + _list_field(ca_res.data, "conflicts"), final_ids_set)
            final_conflicts = merged_confs

    tables_clean = _clean_tables(raw_tables, has_pages, verifier=verifier)
    could_not_read: Optional[str] = None
    if not final_facts:
        err_note = f" ({errors[0]})" if errors else ""
        could_not_read = f"Could not extract verified facts{err_note}."

    return {
        "file_id": file_id,
        "what_it_is": what_it_is,
        "documents": documents,
        "facts": final_facts,
        "tables": tables_clean,
        "conflicts": final_conflicts,
        "unreadable_pages": sorted(unreadable_set),
        "could_not_read": could_not_read,
        "checked": {
            "model_calls": model_calls,
            "pages_read": len(pages_read) if has_pages else int(not failed_batches),
            "errors": errors,
            "failed_batches": failed_batches,
        },
    }
