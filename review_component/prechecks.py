"""Deterministic, zero-cost pre-checks to surface date math, annexure mismatches, amounts, and formalities."""
from __future__ import annotations

import re
from collections import Counter
from datetime import date
from typing import Any, Dict, List, Optional, Tuple

from .statute_rules import match_applicable_rules

_CRIMINAL_CUTOFF = date(2024, 7, 1)

_MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}

_DATE_NUM = re.compile(r"\b(\d{1,2})[./-](\d{1,2})[./-](\d{4})\b")
_DATE_TEXT = re.compile(
    r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(?:day\s+of\s+)?("
    r"january|february|march|april|may|june|july|august|september|october|november|december|"
    r"jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec"
    r")[,\s]+(\d{4})\b",
    re.IGNORECASE,
)
_ANNEX = re.compile(r"\b(?:annexure|annex\.?|exhibit|ex\.?)\s*([A-Z]{0,3}[-\s]?\d+[A-Z]?)\b", re.IGNORECASE)
_AMOUNT = re.compile(r"(?:\bRs\.?|\bINR|₹)\s*([0-9][0-9,]*(?:\.\d{1,2})?)", re.IGNORECASE)
_PLEADING_RE = re.compile(r"\b(civil\s+suit|suit\s+for|written\s+statement|memorandum\s+of\s+appeal)\b", re.IGNORECASE)
_JUDGMENT_RE = re.compile(r"\b(supreme\s+court\s+reports|reportable|coram|caselaw\.)\b", re.IGNORECASE)
_VERIF_RE = re.compile(r"\bverification\b", re.IGNORECASE)
_AFFIDAVIT_RE = re.compile(r"(?m)^(?:#+\s*)?affidavit\b", re.IGNORECASE)
_EVENT_DATE_RE = re.compile(
    r"\b(decree|judgment|pronounced|judge|assessment\s+order|reassessment\s+order|penalty\s+order|impugned\s+order|order|notice|cheque|return\s+memo|certified\s+copy|copy\s+application\s+presented|copy\s+made\s+ready|date\s+of\s+delivery|filed|served|appeal|present)\b"
    r"[^\n]{0,60}?"
    r"\b("
    r"\d{1,2}[./-]\d{1,2}[./-]\d{4}"
    r"|\d{1,2}(?:st|nd|rd|th)?\s+(?:day\s+of\s+)?(?:january|february|march|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec)[,\s]+\d{4}"
    r")\b",
    re.IGNORECASE,
)
_JUDGE_DATE_RE = re.compile(
    r"\b(judge|court)\b[^\n]{0,40}\n[^\n]{0,30}?\b("
    r"\d{1,2}(?:st|nd|rd|th)?\s+(?:day\s+of\s+)?(?:january|february|march|april|may|june|july|august|september|october|november|december)[,\s]+\d{4}"
    r")\b",
    re.IGNORECASE,
)


def _parse_today(today_str: Optional[str]) -> Optional[date]:
    if not today_str:
        return None
    try:
        y, m, d = (int(x) for x in str(today_str).split("-")[:3])
        return date(y, m, d)
    except Exception:
        return None


def _extract_dates(text: str) -> List[Tuple[str, date]]:
    found: List[Tuple[str, date]] = []
    seen = set()
    for m in _DATE_NUM.finditer(text):
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1 <= mo <= 12 and 1 <= d <= 31 and 1950 <= y <= 2035:
            try:
                dt = date(y, mo, d)
                raw = m.group(0)
                if (raw, dt) not in seen:
                    seen.add((raw, dt))
                    found.append((raw, dt))
            except ValueError:
                pass
    for m in _DATE_TEXT.finditer(text):
        d, mo_s, y = int(m.group(1)), m.group(2).lower(), int(m.group(3))
        mo = _MONTHS.get(mo_s)
        if mo and 1 <= d <= 31 and 1950 <= y <= 2035:
            try:
                dt = date(y, mo, d)
                raw = m.group(0)
                if (raw, dt) not in seen:
                    seen.add((raw, dt))
                    found.append((raw, dt))
            except ValueError:
                pass
    return found


def run_prechecks(case: Dict[str, Any]) -> str:
    """Return a concise, factual pre-check summary for the LLM, or empty string if nothing notable."""
    docs = case.get("documents") or []
    today = _parse_today((case.get("context") or {}).get("today"))
    hints: List[str] = []

    for doc in docs:
        did = doc.get("id", "doc")
        text = doc.get("text") or ""
        doc_hints: List[str] = []

        # 1. Date & criminal cutoff check
        dates = _extract_dates(text)
        if dates:
            before_cutoff = [r for r, dt in dates if dt < _CRIMINAL_CUTOFF]
            on_after_cutoff = [r for r, dt in dates if dt >= _CRIMINAL_CUTOFF]
            if before_cutoff and on_after_cutoff:
                doc_hints.append(
                    f"Dates span both BEFORE 01-07-2024 ({', '.join(before_cutoff[:4])}) "
                    f"and ON/AFTER 01-07-2024 ({', '.join(on_after_cutoff[:4])}) — verify IPC/CrPC/IEA vs BNS/BNSS/BSA per event date."
                )
            elif on_after_cutoff and not before_cutoff and re.search(r"\b(?:IPC|CrPC|Cr\.P\.C|Evidence Act)\b", text):
                doc_hints.append(
                    f"All detected dates are >= 01-07-2024 ({', '.join(on_after_cutoff[:4])}) yet text mentions IPC/CrPC/Evidence Act — verify if BNS/BNSS/BSA should apply."
                )

            if today:
                recent = sorted(
                    ((dt, r, (today - dt).days) for r, dt in dates if 0 <= (today - dt).days <= 365),
                    reverse=True,
                )
                if recent:
                    recent_str = ", ".join(f"{r} ({days}d before today)" for _, r, days in recent[:8])
                    doc_hints.append(f"Key recent dates vs TODAY ({today}): {recent_str}.")
                future = [(r, (dt - today).days) for r, dt in dates if (dt - today).days > 0]
                if future:
                    fut_str = ", ".join(f"{r} (+{days}d after today)" for r, days in future[:3])
                    doc_hints.append(f"Future dates relative to TODAY ({today}): {fut_str}.")

            # Compute day gaps between the most recent ordered unique dates (for limitation / term checks)
            uniq_dts = sorted({dt: r for r, dt in dates}.items())[-10:]
            if len(uniq_dts) >= 2:
                gaps = []
                for (d1, r1), (d2, r2) in zip(uniq_dts, uniq_dts[1:]):
                    span = (d2 - d1).days
                    if 1 <= span <= 730:
                        gaps.append(f"{r1} -> {r2}: {span}d")
                if gaps:
                    doc_hints.append(f"Recent date spans in text: {'; '.join(gaps[-6:])}.")

            # Check sentences/clauses claiming "N months" alongside two dates whose actual span disagrees
            for sent in re.split(r"(?<=[.!?])\s+", text):
                m_dur = re.search(r"\b(\d{1,2})\s*(?:\([^)]+\)\s*)?months?\b", sent, re.I)
                if m_dur:
                    ln_dates = _extract_dates(sent)
                    if len(ln_dates) >= 2:
                        claimed_days = int(m_dur.group(1)) * 30.4
                        actual_days = abs((ln_dates[-1][1] - ln_dates[0][1]).days)
                        if abs(actual_days - claimed_days) >= 45:
                            doc_hints.append(
                                f"Duration mismatch: '{m_dur.group(0)}' stated with dates {ln_dates[0][0]} to {ln_dates[-1][0]} (actual span = {actual_days} days, ~{actual_days/30.4:.1f} months)."
                            )

        # 2. Annexure / Exhibit frequency check (singletons often indicate index-vs-body mismatch)
        annex_counts = Counter(re.sub(r"\s+", "-", m.group(1).upper()) for m in _ANNEX.finditer(text))
        if len(annex_counts) >= 2:
            singletons = sorted(k for k, v in annex_counts.items() if v == 1)
            if singletons:
                doc_hints.append(
                    f"Annexure/Exhibit labels appearing only ONCE (check index vs body): {', '.join(singletons[:8])}."
                )

        # 3. Verification block check for pleadings (check before any supporting affidavit section)
        if _PLEADING_RE.search(text[:2500]) and not _JUDGMENT_RE.search(text[:1500]):
            aff_m = _AFFIDAVIT_RE.search(text[500:])
            plaint_body = text[: 500 + aff_m.start()] if aff_m else text
            if not _VERIF_RE.search(plaint_body):
                doc_hints.append("Document appears to be a pleading, but no 'VERIFICATION' block appears at the foot of the pleading itself before the affidavit (check Order VI Rule 15 CPC).")

        # 4. Prominent amounts summary & consecutive-line list sums
        amounts = [m.group(1).replace(",", "") for m in _AMOUNT.finditer(text)]
        if len(amounts) >= 3:
            top = [f"{amt} (x{cnt})" for amt, cnt in Counter(amounts).most_common(6)]
            doc_hints.append(f"Frequent monetary figures: {', '.join(top)}.")

        run_vals: List[float] = []
        list_sums: List[str] = []
        for ln in text.splitlines():
            ln_amts = _AMOUNT.findall(ln)
            if len(ln_amts) == 1 and re.match(r"^\s*(?:[•\-\*]|\(\w+\)|\d+[.)])", ln):
                try:
                    run_vals.append(float(ln_amts[0].replace(",", "")))
                except ValueError:
                    pass
            else:
                if len(run_vals) >= 2:
                    tot = sum(run_vals)
                    list_sums.append(f"{' + '.join(f'{v:g}' for v in run_vals)} = {tot:,.0f}")
                run_vals = []
        if len(run_vals) >= 2:
            tot = sum(run_vals)
            list_sums.append(f"{' + '.join(f'{v:g}' for v in run_vals)} = {tot:,.0f}")
        if list_sums:
            doc_hints.append(f"Computed list sums: {'; '.join(list_sums[:3])}.")

        # 5. Repeated long sentences (catches accidental copy-paste duplication)
        sentences = [re.sub(r"\s+", " ", s).strip() for s in re.split(r"(?<=[.!?])\s+", text) if len(s.strip()) >= 75]
        dup_sents = [s[:90] + "..." for s, cnt in Counter(sentences).items() if cnt >= 2]
        if dup_sents:
            doc_hints.append(f"Repeated identical sentences detected: {'; '.join(dup_sents[:3])}")

        if doc_hints:
            hints.append(f"[{did}] " + " ".join(doc_hints))

    # Multi-document numbered-paragraph coverage check (e.g. "Paragraph N:" reply vs application/plaint)
    if len(docs) >= 2:
        app_paras = []
        reply_paras = []
        for doc in docs:
            t = doc.get("text") or ""
            did = doc.get("id", "doc")
            dname = doc.get("name", "")
            pwise = {int(m.group(1)) for m in re.finditer(r"(?im)^\s*(?:\d+\.\s*)?Paragraph\s+(\d{1,2})\s*:", t)}
            if len(pwise) >= 3:
                reply_paras.append((did, dname, max(pwise)))
            nums = {int(m.group(1)) for m in re.finditer(r"(?m)^\s*(\d{1,2})\.\s+", t) if 1 <= int(m.group(1)) <= 60}
            if len(nums) >= 3 and not pwise:
                app_paras.append((did, dname, max(nums)))
        for rdid, rname, rmax in reply_paras:
            for adid, aname, amax in app_paras:
                if 1 <= amax - rmax <= 5:
                    missing = [str(n) for n in range(rmax + 1, amax + 1)]
                    hints.append(
                        f"[{rdid} vs {adid}] {adid} has numbered paragraphs up to {amax}, while {rdid}'s paragraph-by-paragraph reply stops at Paragraph {rmax} — check if paragraphs {', '.join(missing)} are left unanswered (risk of deemed admission)."
                    )

    # Verified Indian statutory rules applicable to this document
    rules = match_applicable_rules(case)
    if rules:
        seen_rules = set()
        rule_lines: List[str] = []
        for r in rules:
            if r.rule_text not in seen_rules:
                seen_rules.add(r.rule_text)
                rule_lines.append("- " + r.rule_text)
        hints.append("APPLICABLE STATUTORY BENCHMARKS (verified Indian law; check against the facts/dates):\n" + "\n".join(rule_lines[:10]))

    # General event-date timeline & financial-year / elapsed-day computations
    by_dt: Dict[date, Tuple[str, str]] = {}
    for d in docs:
        dtext = d.get("text") or ""
        for pat in (_EVENT_DATE_RE, _JUDGE_DATE_RE):
            for m in pat.finditer(dtext):
                ev = re.sub(r"\s+", " ", m.group(1).lower()).strip()
                raw_dt = m.group(2)
                parsed_list = _extract_dates(raw_dt)
                if parsed_list:
                    dt = parsed_list[0][1]
                    prev = by_dt.get(dt)
                    if not prev or ("order" in ev and "order" not in prev[0]) or len(ev) > len(prev[0]):
                        by_dt[dt] = (ev, raw_dt)
    if by_dt:
        # Sort most recent event dates first so limitation-critical dates are never buried under old background dates
        ordered_evs = sorted(((ev, raw_dt, dt) for dt, (ev, raw_dt) in by_dt.items()), key=lambda x: x[2], reverse=True)
        ev_lines = []
        for ev, raw_dt, dt in ordered_evs[:10]:
            line = f"{ev} on {raw_dt}"
            if today:
                diff = (today - dt).days
                if diff >= 0:
                    line += f" ({diff}d before today {today})"
            # Financial year end + 6 months calculation (standard Indian tax/statutory FY window)
            if any(k in ev for k in ("order", "notice", "initiation")) and dt.month in (1, 2, 3):
                fy_end = date(dt.year, 3, 31)
                six_m_end = date(dt.year, 9, 30)
                line += f" [FY ends {fy_end.strftime('%d.%m.%Y')}; +6m = {six_m_end.strftime('%d.%m.%Y')}]"
            elif any(k in ev for k in ("order", "notice")) and dt.month >= 4:
                fy_end = date(dt.year + 1, 3, 31)
                six_m_end = date(dt.year, dt.month + 6, 30) if dt.month <= 6 else None
                if six_m_end:
                    line += f" [FY ends {fy_end.strftime('%d.%m.%Y')}]"
            ev_lines.append(line)
        hints.append("COMPUTED EVENT TIMELINE (check statutory limitation periods against these exact day counts):\n- " + "\n- ".join(ev_lines))

    if not hints:
        return ""
    return (
        "PRE-CHECK HINTS (computed automatically; verify against the text before flagging, do NOT flag valid items):\n"
        + "\n".join(hints)
    )
