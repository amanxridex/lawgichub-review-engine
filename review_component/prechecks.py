"""Pre-check hint generator built cleanly atop deterministic extractors & limitation engine."""
from __future__ import annotations

import re
from collections import Counter
from datetime import date
from typing import Any, Dict, List, Optional, Tuple

from .extractors import (
    add_months,
    end_of_quarter,
    extract_events,
    extract_unanswered_paragraphs,
    parse_date_token,
)
from .limitation import LimitationEngine
from .rule_engine import run_legal_and_consistency_rules
from .statute_rules import match_applicable_rules

_CRIMINAL_CUTOFF = date(2024, 7, 1)
_ANNEX = re.compile(r"\b(?:Annexure|Ex\.?|Exhibit)\s*[-:]?\s*([PA]-\d+|\d+)\b", re.IGNORECASE)
_PLEADING_RE = re.compile(r"\b(?:PLAINT|WRITTEN\s+STATEMENT|PETITION|APPLICATION|MEMORANDUM\s+OF)\b", re.IGNORECASE)
_JUDGMENT_RE = re.compile(r"\b(?:JUDGMENT|ORDER\s+SHEET|PRONOUNCE[D]?|PER\s+CURIAM)\b", re.IGNORECASE)
_AFFIDAVIT_RE = re.compile(r"\bAFFIDAVIT\b", re.IGNORECASE)
_VERIF_RE = re.compile(r"\bVERIFICATION\b", re.IGNORECASE)
_AMOUNT = re.compile(r"(?:\bRs\.?|\bINR|₹)\s*(\d[\d,]*(?:\.\d{1,2})?)", re.IGNORECASE)


def run_prechecks(case: Dict[str, Any], lookups: Any = None) -> str:
    """Compute factual, statutory, and limitation pre-checks (used by prompts & GUI)."""
    hints: List[str] = []
    docs = case.get("documents") or []
    ctx = case.get("context") or {}
    today = parse_date_token(str(ctx.get("today") or ""))
    events = extract_events(case)

    for doc in docs:
        did = doc.get("id", "doc")
        text = doc.get("text") or ""
        doc_hints: List[str] = []

        # 1. Criminal code cutoff & recent date spans per doc
        doc_evs = [e for e in events if e.doc_id == did]
        doc_dates = sorted({e.parsed_date for e in doc_evs})
        if doc_dates:
            has_pre = any(d < _CRIMINAL_CUTOFF for d in doc_dates)
            has_post = any(d >= _CRIMINAL_CUTOFF for d in doc_dates)
            if has_pre and has_post:
                doc_hints.append(
                    "Dates span before and on/after 01.07.2024: IPC governs pre-cutoff offences while BNSS/BSA govern post-cutoff procedural filings (verify saving clauses)."
                )
            recent = [(e.raw_text, e.parsed_date) for e in doc_evs if not today or 0 <= (today - e.parsed_date).days <= 1200]
            gaps: List[str] = []
            for (r1, d1), (r2, d2) in zip(recent, recent[1:]):
                span = abs((d2 - d1).days)
                if 1 <= span <= 730:
                    gaps.append(f"{r1} -> {r2}: {span}d")
            if gaps:
                doc_hints.append(f"Recent date spans in text: {'; '.join(gaps[-6:])}.")

        # Duration phrasing vs adjacent dates check
        for sent in re.split(r"(?<=[.!?])\s+", text):
            m_dur = re.search(r"\b(?:(\d{1,2})|eleven|ten|twelve)\s*(?:\([^)]+\)\s*)?months?\b", sent, re.I)
            if m_dur:
                sent_evs = [e for e in doc_evs if e.raw_text in sent]
                if len(sent_evs) >= 2:
                    n_months = int(m_dur.group(1)) if m_dur.group(1) else 11
                    actual_days = abs((sent_evs[-1].parsed_date - sent_evs[0].parsed_date).days)
                    if abs(actual_days - n_months * 30.4) >= 45:
                        doc_hints.append(
                            f"Duration mismatch: '{m_dur.group(0)}' stated with dates {sent_evs[0].raw_text} to {sent_evs[-1].raw_text} (actual span = {actual_days} days, ~{actual_days/30.4:.1f} months)."
                        )

        # 2. Annexure / Exhibit frequency check
        annex_counts = Counter(re.sub(r"\s+", "-", m.group(1).upper()) for m in _ANNEX.finditer(text))
        if len(annex_counts) >= 2:
            singletons = sorted(k for k, v in annex_counts.items() if v == 1)
            if singletons:
                doc_hints.append(
                    f"Annexure/Exhibit labels appearing only ONCE (check index vs body): {', '.join(singletons[:8])}."
                )

        # 3. Verification block check on pleadings
        if _PLEADING_RE.search(text[:2500]) and not _JUDGMENT_RE.search(text[:1500]):
            aff_m = _AFFIDAVIT_RE.search(text[500:])
            plaint_body = text[: 500 + aff_m.start()] if aff_m else text
            if not _VERIF_RE.search(plaint_body):
                doc_hints.append(
                    "Document appears to be a pleading, but no 'VERIFICATION' block appears at the foot of the pleading itself before the affidavit (check Order VI Rule 15 CPC)."
                )

        # 4. Prominent currency amounts & list sums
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

        # 5. Repeated identical sentences
        sentences = [re.sub(r"\s+", " ", s).strip() for s in re.split(r"(?<=[.!?])\s+", text) if len(s.strip()) >= 75]
        dup_sents = [s[:90] + "..." for s, cnt in Counter(sentences).items() if cnt >= 2]
        if dup_sents:
            doc_hints.append(f"Repeated identical sentences detected: {'; '.join(dup_sents[:3])}")

        if doc_hints:
            hints.append(f"[{did}] " + " ".join(doc_hints))

    # 6. Multi-doc unanswered paragraphs (factual structure hint; verified legally by rule_engine)
    unans_hits = extract_unanswered_paragraphs(case)
    if unans_hits:
        by_pair: Dict[str, List[Dict[str, Any]]] = {}
        for h in unans_hits:
            by_pair.setdefault(f"{h['reply_doc']}:{h['open_doc']}", []).append(h)
        for grp in by_pair.values():
            first = grp[0]
            missing_nums = ", ".join(str(x["missing_para"]) for x in grp)
            hints.append(
                f"[{first['reply_doc']}] Opposing {first['open_doc']} has paragraphs up to {first['open_max']}, "
                f"while {first['reply_doc']}'s paragraph-wise reply stops at Paragraph {first['reply_max']}, "
                f"leaving Paragraphs {missing_nums} unanswered (verify deemed admission risk)."
            )

    # 7. Verified statutory domain rules
    rules = match_applicable_rules(case)
    if rules:
        seen_r = set()
        r_lines = []
        for r in rules:
            if r.rule_text not in seen_r:
                seen_r.add(r.rule_text)
                r_lines.append("- " + r.rule_text)
        hints.append("APPLICABLE STATUTORY BENCHMARKS (verify against document dates and facts):\n" + "\n".join(r_lines[:10]))

    # 8. Deterministic timeline & quarter/FY limitation calculations
    key_evs = [e for e in events if e.event_type != "dated_event"]
    if key_evs:
        by_dt: Dict[date, Tuple[str, str]] = {}
        for e in key_evs:
            prev = by_dt.get(e.parsed_date)
            if not prev or len(e.event_type) > len(prev[0]):
                by_dt[e.parsed_date] = (e.event_type.replace("_", " "), e.raw_text)
        ordered = sorted(((ev, raw_dt, dt) for dt, (ev, raw_dt) in by_dt.items()), key=lambda x: x[2], reverse=True)
        ev_lines = []
        for ev, raw_dt, dt in ordered[:10]:
            line = f"{ev} on {raw_dt}"
            if today:
                diff = (today - dt).days
                if diff >= 0:
                    line += f" ({diff}d before today {today})"
            if any(k in ev for k in ("assessment", "penalty", "order", "demand")):
                q_end = end_of_quarter(dt)
                six_m_q = add_months(q_end, 6, keep_month_end=True)
                line += f" [Quarter ends {q_end.strftime('%d.%m.%Y')}; +6m = {six_m_q.strftime('%d.%m.%Y')}]"
            ev_lines.append(line)
        hints.append("COMPUTED EVENT TIMELINE (auditable calendar arithmetic):\n- " + "\n- ".join(ev_lines))

    # 9. Audited deterministic CalculationRecord summary (if lookups available or partial)
    lim_engine = LimitationEngine(resolver=None)
    calc_recs, _ = lim_engine.analyze_case(case, events=events)
    if calc_recs:
        c_lines = []
        for rec in calc_recs:
            c_lines.append(
                f"{rec.rule_id} ({rec.statute_ref}): status={rec.status}, trigger={rec.trigger_date}, "
                f"cmp={rec.comparison_date}, base_dl={rec.base_deadline}, adj_dl={rec.adjusted_deadline}"
                + (f"..{rec.adjusted_deadline_max}" if rec.adjusted_deadline_max else "")
                + f", excl={rec.excluded_days}d"
            )
        hints.append("AUDITED LIMITATION CALCULATIONS:\n- " + "\n- ".join(c_lines))

    if not hints:
        return ""
    return (
        "PRE-CHECK HINTS (computed deterministically; verify against text before flagging and never invent unverified claims):\n"
        + "\n".join(hints)
    )
