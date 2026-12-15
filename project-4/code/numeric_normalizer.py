"""
Legally conservative numerical, date, bound-operator, and statutory context normalizer
for verifying Income-tax Act, 1961 <-> Income-tax Act, 2025 correspondences.

IMPORTANT LEGAL PRINCIPLE:
Numerical equivalence (e.g., "20%" == "twenty per cent", "ten crore rupees" == "Rs. 10,00,00,000")
NEVER automatically proves legal equivalence. Equivalence for a `same` relation requires BOTH
normalized numeric/bound agreement AND compatible statutory context (person/entity, income
category, tax base, transaction, conditions/exceptions, applicable period, statutory consequence).
"""

from __future__ import annotations

from dataclasses import dataclass, asdict
from decimal import Decimal, InvalidOperation
import re
from typing import Dict, List, Optional, Set, Tuple


_ONES: Dict[str, int] = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
}

_TENS: Dict[str, int] = {
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
    "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}

_SCALES: Dict[str, Decimal] = {
    "hundred": Decimal("100"),
    "thousand": Decimal("1000"),
    "lakh": Decimal("100000"),
    "lakhs": Decimal("100000"),
    "crore": Decimal("10000000"),
    "crores": Decimal("10000000"),
}

_FRACTIONS: Dict[str, Decimal] = {
    "half": Decimal("0.5"),
    "one-half": Decimal("0.5"),
    "one half": Decimal("0.5"),
    "a half": Decimal("0.5"),
    "quarter": Decimal("0.25"),
    "one-fourth": Decimal("0.25"),
    "one fourth": Decimal("0.25"),
    "three-fourths": Decimal("0.75"),
    "three fourths": Decimal("0.75"),
    "one-third": Decimal("0.3333"),
    "two-thirds": Decimal("0.6667"),
}

_MONTHS: Dict[str, int] = {
    "january": 1, "jan": 1, "february": 2, "feb": 2, "march": 3, "mar": 3,
    "april": 4, "apr": 4, "may": 5, "june": 6, "jun": 6,
    "july": 7, "jul": 7, "august": 8, "aug": 8, "september": 9, "sep": 9, "sept": 9,
    "october": 10, "oct": 10, "november": 11, "nov": 11, "december": 12, "dec": 12,
}


def _fmt_dec(val: Decimal) -> str:
    norm = val.normalize()
    s = format(norm, "f")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s or "0"


def words_to_number(phrase: str) -> Optional[Decimal]:
    """
    Convert English / Indian-statutory spelled numbers or digit strings to Decimal.
    Examples:
      'twenty' -> 20
      'twelve and one-half' -> 12.5
      'one lakh and twenty-five thousand' -> 125000
      'ten crore' -> 100000000
      '-15.5' -> -15.5
    """
    raw = (phrase or "").strip().lower()
    if not raw:
        return None
    neg = False
    if raw.startswith("minus "):
        neg = True
        raw = raw[6:].strip()
    elif raw.startswith("-"):
        neg = True
        raw = raw[1:].strip()

    # Pure numeric string with Indian/Western commas
    cleaned_num = raw.replace(",", "").replace(" ", "")
    if re.fullmatch(r"\d+(?:\.\d+)?", cleaned_num):
        try:
            v = Decimal(cleaned_num)
            return -v if neg else v
        except InvalidOperation:
            return None

    # Handle appended fractions such as "twelve and one-half" or "two and a half"
    frac_add = Decimal("0")
    for fk, fv in sorted(_FRACTIONS.items(), key=lambda kv: -len(kv[0])):
        m_frac = re.search(rf"(?:\band\s+)?{re.escape(fk)}$", raw)
        if m_frac:
            prefix = raw[: m_frac.start()].strip()
            if not prefix or prefix == "and":
                return -fv if neg else fv
            base_v = words_to_number(prefix)
            if base_v is not None:
                res = base_v + fv
                return -res if neg else res
            break

    # Tokenize English number words and digit chunks
    toks = [t for t in re.split(r"[\s-]+", raw.replace(",", "")) if t and t != "and"]
    if not toks:
        return None

    total = Decimal("0")
    current = Decimal("0")
    matched_any = False
    i = 0
    while i < len(toks):
        t = toks[i]
        if re.fullmatch(r"\d+(?:\.\d+)?", t):
            try:
                current += Decimal(t)
                matched_any = True
            except InvalidOperation:
                return None
        elif t in _ONES:
            current += Decimal(_ONES[t])
            matched_any = True
        elif t in _TENS:
            current += Decimal(_TENS[t])
            matched_any = True
        elif t == "hundred":
            current = (current if current > 0 else Decimal("1")) * Decimal("100")
            matched_any = True
        elif t in _SCALES:
            scale = _SCALES[t]
            current = (current if current > 0 else Decimal("1")) * scale
            total += current
            current = Decimal("0")
            matched_any = True
        else:
            return None
        i += 1

    if not matched_any:
        return None
    val = total + current + frac_add
    return -val if neg else val


_SINGLE_WORD = (
    r"(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|"
    r"eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|"
    r"twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|lakh|lakhs|"
    r"crore|crores|half|one-half|a\s+half|one-fourth|three-fourths|one-third|two-thirds)"
)

_NUM_WORD = (
    r"(?:minus\s+)?"
    rf"(?:(?:\d[\d,]*(?:\.\d+)?)|(?:{_SINGLE_WORD}(?:[\s-]+(?:and[\s-]+)?{_SINGLE_WORD}){{0,6}}))"
)


def _dehyphenate(text: str) -> str:
    """Rejoin PDF soft-wrapped hyphenated words such as 'Insti - tutional Inves- tor'."""
    s = (text or "").replace("\u201c", '"').replace("\u201d", '"').replace("\u2018", "'").replace("\u2019", "'")
    return re.sub(r"([A-Za-z])\s*-\s+([a-z])", r"\1\2", s)


def _strip_amendment_brackets(text: str) -> str:
    """Remove amendment footnote prefixes (e.g. '86[2%]' -> ' 2%') and brackets ('[Two]' -> ' Two ')."""
    s = re.sub(r"\b\d+[a-z]?\[", " ", text)
    s = re.sub(r"\b\d+[a-z]?\[", " ", s)
    s = re.sub(r"\[([^\*\]]+)\]", r" \1 ", s)
    return s


def extract_percentages(text: str) -> Set[str]:
    """Extract normalized numeric percentage strings (e.g. 'twenty per cent' -> '20', '[Two] per cent' -> '2')."""
    out: Set[str] = set()
    low = _strip_amendment_brackets(_dehyphenate(text)).lower()
    # Direct signed digits followed by % or per cent
    for m in re.finditer(r"(-?\d+(?:\.\d+)?)\s*(?:%|per\s+cent)", low):
        try:
            out.add(_fmt_dec(Decimal(m.group(1))))
        except InvalidOperation:
            pass
    # Spelled-out percentages
    for m in re.finditer(rf"\b({_NUM_WORD})\s*(?:%|per\s+cent)\b", low):
        v = words_to_number(m.group(1))
        if v is not None:
            out.add(_fmt_dec(v))
    return out


def extract_monetary_rupees(text: str) -> Set[str]:
    """
    Extract monetary expressions and normalize all INR amounts (Indian commas, lakh, crore, Rs., rupees)
    to canonical INR rupee strings, skipping non-monetary population counts and overlapping compound prefixes.
    """
    out: Set[str] = set()
    low = _strip_amendment_brackets(_dehyphenate(text)).lower()
    matched_spans: List[Tuple[int, int]] = []

    def _overlaps(a: int, b: int) -> bool:
        return any(not (b <= s or a >= e) for s, e in matched_spans)

    # Pattern 1: word/digit + rupees / lakh rupees / crore rupees
    for m in re.finditer(rf"({_NUM_WORD})\s+(?:(thousand|lakh|lakhs|crore|crores)\s+)?rupees\b", low):
        num_str = m.group(1).strip()
        scale_w = (m.group(2) or "").strip()
        v = words_to_number(f"{num_str} {scale_w}".strip())
        if v is not None and v >= 0:
            out.add(_fmt_dec(v))
            matched_spans.append((m.start(), m.end()))

    # Pattern 2: lakh / crore even without trailing 'rupees', provided context is NOT census population
    for m in re.finditer(rf"({_NUM_WORD})\s+(lakh|lakhs|crore|crores)\b", low):
        if _overlaps(m.start(), m.end()):
            continue
        ctx_win = low[max(0, m.start() - 40) : min(len(low), m.end() + 40)]
        if "population" in ctx_win or "inhabitants" in ctx_win:
            continue
        v = words_to_number(f"{m.group(1)} {m.group(2)}")
        if v is not None and v >= 0:
            out.add(_fmt_dec(v))
            matched_spans.append((m.start(), m.end()))

    # Pattern 3: currency symbol `rs.` / `₹` / standalone backtick artifact `` ` 150000 ``
    for m in re.finditer(r"(?:rs\.?|inr|₹|`)\s*(-?\d[\d,]*(?:\.\d+)?)(?:\s*(thousand|lakh|lakhs|crore|crores))?", low):
        if _overlaps(m.start(), m.end()):
            continue
        num_clean = m.group(1).replace(",", "")
        try:
            v = Decimal(num_clean)
            if m.group(2):
                v *= _SCALES[m.group(2)]
            out.add(_fmt_dec(v))
        except InvalidOperation:
            pass
    return out


def extract_periods(text: str) -> Set[str]:
    """Normalize day/month/year durations (e.g. 'sixty days' -> '60 day', 'twelve months' -> '12 month')."""
    out: Set[str] = set()
    low = (text or "").lower()
    for m in re.finditer(rf"\b({_NUM_WORD})\s+(days?|months?|years?)\b", low):
        v = words_to_number(m.group(1))
        if v is not None:
            unit = m.group(2).rstrip("s")
            out.add(f"{_fmt_dec(v)} {unit}")
    return out


def extract_dates(text: str) -> Set[str]:
    """Normalize Indian statutory dates (e.g. '1st day of April, 2026' or '1st April, 2026' -> '2026-04-01')."""
    out: Set[str] = set()
    low = (text or "").lower()
    pat = re.compile(
        r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(?:day\s+of\s+)?("
        + "|".join(_MONTHS.keys())
        + r")[,\s]+(\d{4})\b"
    )
    for m in pat.finditer(low):
        day = int(m.group(1))
        mon = _MONTHS[m.group(2)]
        yr = int(m.group(3))
        if 1 <= day <= 31:
            out.add(f"{yr:04d}-{mon:02d}-{day:02d}")
    for m in re.finditer(r"\b(\d{1,2})[-/](\d{1,2})[-/](\d{4})\b", low):
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1 <= d <= 31 and 1 <= mo <= 12:
            out.add(f"{y:04d}-{mo:02d}-{d:02d}")
    return out


_BOUND_PATTERNS: List[Tuple[str, str]] = [
    ("LTE", r"\b(?:does\s+not\s+exceed|not\s+exceeding|not\s+exceed|not\s+more\s+than|up\s*to|upto|at\s+most|not\s+being\s+more\s+than)\b"),
    # GTE MUST precede LT so "not less than" is matched as >= before "less than"!
    ("GTE", r"\b(?:at\s+least|not\s+less\s+than|minimum)\b"),
    # Skip official hierarchy rank phrasing such as "not below the rank of Commissioner"
    ("LT", r"\b(?:less\s+than|lower\s+than|fewer\s+than)\b|(?<!not\s)\bbelow\b(?!\s+the\s+rank\b)"),
    ("GT", r"\b(?:exceeds|exceeding|more\s+than|greater\s+than|in\s+excess\s+of|above)\b|(?<!not\s)\bexceed\b"),
]


def extract_bound_operators(text: str) -> Set[str]:
    """Extract strict mathematical bound comparators so LTE ('not exceeding') never conflates with LT ('less than')."""
    remaining = (text or "").lower()
    found: Set[str] = set()
    for code, pat in _BOUND_PATTERNS:
        matches = list(re.finditer(pat, remaining))
        if matches:
            found.add(code)
            # Mask matched multi-word negative/inclusive spans (e.g. 'not exceeding') so 'exceeding' isn't double-counted as GT.
            for m in matches:
                remaining = remaining[: m.start()] + (" " * (m.end() - m.start())) + remaining[m.end() :]
    return found


def extract_formulas(text: str) -> Set[str]:
    """Extract normalized mathematical formulas such as `A + B - C` or `X / Y` (avoiding hyphenated words)."""
    out: Set[str] = set()
    cleaned = _dehyphenate(text)
    for m in re.finditer(r"\b([A-Z]\s*[+*/=]\s*[A-Z0-9]+(?:\s*[+\-*/]\s*[A-Z0-9]+)*)\b", cleaned):
        out.add(re.sub(r"\s+", "", m.group(1)))
    return out


_CONTEXT_BUCKETS: Dict[str, Dict[str, Tuple[str, ...]]] = {
    "person_entity": {
        "fii": ("foreign institutional investor",),
        "specified_fund": ("specified fund",),
        "company": ("company", "domestic company", "foreign company"),
        "individual": ("individual",),
        "huf": ("hindu undivided family",),
        "non_resident": ("non-resident", "not ordinarily resident"),
        "resident": ("resident in india", "is a resident"),
        "trust_npo": ("trust", "institution", "non-profit organisation"),
        "bank": ("scheduled bank", "co-operative bank", "public financial institution"),
    },
    "income_base": {
        "dividend": ("dividend", "dividends"),
        "interest": ("interest",),
        "royalty": ("royalty",),
        "fts": ("fees for technical services",),
        "capital_gains": ("capital gains", "short-term capital gains", "long-term capital gains", "capital asset"),
        "salaries": ("salaries", "salary"),
        "book_value": ("book value",),
        "fair_market_value": ("fair market value",),
        "assets": ("assets",),
        "premium": ("premium", "premia"),
        "securities": ("securities", "security"),
    },
    "consequence": {
        "income_tax_rate": ("rate of", "income-tax", "tax payable"),
        "specified_date": ("specified date", "date of transfer"),
        "deduction": ("deduction", "allowed as a deduction"),
        "exemption": ("not be included", "not included in the total income", "exempt"),
        "penalty": ("penalty", "imposable"),
        "interest_charge": ("simple interest", "interest payable"),
    },
}


def extract_context_profile(text: str) -> Dict[str, Set[str]]:
    """Extract statutory entity, income/base, polarity, and legal-consequence anchors using strict word boundaries."""
    low = _dehyphenate(text).lower()
    profile: Dict[str, Set[str]] = {}
    for axis, mapping in _CONTEXT_BUCKETS.items():
        hits: Set[str] = set()
        for label, phrases in mapping.items():
            if any(re.search(rf"\b{re.escape(p)}\b", low) for p in phrases):
                hits.add(label)
        profile[axis] = hits
    pol: Set[str] = set()
    if re.search(r"\b(?:shall\s+not|not\s+be\s+included|no\s+deduction|no\s+penalty|does\s+not)\b", low):
        pol.add("negative")
    if re.search(r"\b(?:except|other\s+than|notwithstanding|irrespective\s+of|save\s+as\s+otherwise)\b", low):
        pol.add("exception")
    profile["polarity"] = pol
    return profile


def compare_numeric_with_context(new_text: str, old_text: str) -> dict:
    """
    Compare normalized percentages, monetary values, dates, durations, bounds, formulas,
    AND statutory context compatibility between a 2025 provision and a 1961 provision.
    """
    n_pct, o_pct = extract_percentages(new_text), extract_percentages(old_text)
    n_mon, o_mon = extract_monetary_rupees(new_text), extract_monetary_rupees(old_text)
    n_per, o_per = extract_periods(new_text), extract_periods(old_text)
    n_dat, o_dat = extract_dates(new_text), extract_dates(old_text)
    n_bnd, o_bnd = extract_bound_operators(new_text), extract_bound_operators(old_text)
    n_frm, o_frm = extract_formulas(new_text), extract_formulas(old_text)

    flags: List[str] = []
    if n_pct != o_pct:
        flags.append(f"pct_mismatch({sorted(o_pct)}->{sorted(n_pct)})")
    if n_mon != o_mon:
        flags.append(f"money_mismatch({sorted(o_mon)}->{sorted(n_mon)})")
    if n_per != o_per:
        flags.append(f"period_mismatch({sorted(o_per)}->{sorted(n_per)})")
    if n_dat != o_dat and (len(n_dat) > 0 or len(o_dat) > 0):
        # Record date difference separately (may arise from 2026-04-01 commencement dates or sunset cutoffs)
        flags.append(f"date_mismatch({sorted(o_dat)}->{sorted(n_dat)})")
    if n_bnd != o_bnd:
        flags.append(f"bound_operator_mismatch({sorted(o_bnd)}->{sorted(n_bnd)})")
    if n_frm != o_frm:
        flags.append(f"formula_mismatch({sorted(o_frm)}->{sorted(n_frm)})")

    has_numeric_or_bound = any(bool(s) for s in (n_pct, o_pct, n_mon, o_mon, n_per, o_per, n_bnd, o_bnd, n_frm, o_frm))
    ctx_n = extract_context_profile(new_text)
    ctx_o = extract_context_profile(old_text)
    ctx_diffs: List[str] = []
    if has_numeric_or_bound:
        for axis in ("person_entity", "income_base", "consequence", "polarity"):
            a_n, a_o = ctx_n[axis], ctx_o[axis]
            if a_n and a_o and not (a_n & a_o) and a_n != a_o:
                ctx_diffs.append(f"{axis}({sorted(a_o)}->{sorted(a_n)})")

    numeric_match = (n_pct == o_pct) and (n_mon == o_mon) and (n_per == o_per) and (n_bnd == o_bnd) and (n_frm == o_frm)
    context_compatible = len(ctx_diffs) == 0

    return {
        "new": {
            "pcts": sorted(n_pct),
            "money_inr": sorted(n_mon),
            "periods": sorted(n_per),
            "dates": sorted(n_dat),
            "bounds": sorted(n_bnd),
            "formulas": sorted(n_frm),
            "context": {k: sorted(v) for k, v in ctx_n.items()},
        },
        "old": {
            "pcts": sorted(o_pct),
            "money_inr": sorted(o_mon),
            "periods": sorted(o_per),
            "dates": sorted(o_dat),
            "bounds": sorted(o_bnd),
            "formulas": sorted(o_frm),
            "context": {k: sorted(v) for k, v in ctx_o.items()},
        },
        "has_numeric_or_bound": has_numeric_or_bound,
        "numeric_equal": numeric_match,
        "date_equal": (n_dat == o_dat),
        "context_compatible": context_compatible,
        "context_diffs": ctx_diffs,
        "flags": flags,
        "safe_for_same_after_norm": numeric_match and (n_dat == o_dat) and context_compatible,
    }
