"""Time-bounded statutory pre-fetcher for limitation & core domain rules (0 LLM tokens)."""
from __future__ import annotations

import re
import time
from typing import Any, Dict, List, Set, Tuple

from .statute_rules import match_applicable_rules
from .tools import LookupTracker

_PRIORITY_DOMAINS = (
    "income_tax",
    "civil_appeal",
    "cheque_bounce",
    "discharge",
    "limitation_decl",
    "consumer",
    "arbitration",
    "pocso",
)

_SEC_ACT_RE = re.compile(
    r"\b(?:Sections?|Sec\.?|s\.)\s*(\d+[A-Z]?)\b(?:\s*\([^)]+\)){0,3}\s+(?:of\s+(?:the\s+)?)?"
    r"([A-Z][A-Za-z0-9,\s&-]{2,45}?(?:Act(?:,\s*\d{4})?|Code(?:,\s*\d{4})?|Sanhita(?:,\s*\d{4})?|Adhiniyam(?:,\s*\d{4})?|BNSS|BNS|BSA|CPC|CrPC|IPC|NI Act|TPA|HMA|IBC|RERA|RTI))",
    re.IGNORECASE,
)


def prefetch_authorities(
    case: Dict[str, Any],
    tracker: LookupTracker,
    max_items: int = 2,
    time_budget_s: float = 6.0,
) -> str:
    """Look up up to `max_items` high-priority statutory sections within `time_budget_s`."""
    full_text = "\n".join((d.get("text") or "") for d in (case.get("documents") or []))
    if not full_text.strip():
        return ""

    t0 = time.time()
    blocks: List[str] = []
    seen_queries: Set[Tuple[str, str]] = set()

    matched_rules = match_applicable_rules(case)
    # Sort so limitation/deadline-bearing domains come first
    matched_rules.sort(
        key=lambda r: _PRIORITY_DOMAINS.index(r.domain) if r.domain in _PRIORITY_DOMAINS else len(_PRIORITY_DOMAINS)
    )

    for rule in matched_rules:
        if len(blocks) >= max_items or (time.time() - t0) >= time_budget_s:
            break
        key = (rule.act.lower(), rule.section.lower())
        if key in seen_queries:
            continue
        seen_queries.add(key)
        res = tracker._lookups.get_section(rule.act, rule.section, unit=rule.unit)
        if res and res.get("handle"):
            tracker._record(res)
            blocks.append(
                f"[sec:{res['handle']}] {res.get('act')} {res.get('unit')} {res.get('section')}:\n"
                f"{(res.get('text') or '')[:3000]}"
            )

    # Also fetch Income-tax s.275 if s.249 was fetched in an income-tax case (covers both appeal & penalty limits)
    if ("income-tax act, 1961", "249") in seen_queries and len(blocks) < max_items + 1 and (time.time() - t0) < time_budget_s:
        res275 = tracker._lookups.get_section("Income-tax Act, 1961", "275", unit="section")
        if res275 and res275.get("handle"):
            tracker._record(res275)
            blocks.append(
                f"[sec:{res275['handle']}] {res275.get('act')} {res275.get('unit')} {res275.get('section')}:\n"
                f"{(res275.get('text') or '')[:3000]}"
            )

    if not blocks:
        return ""
    return (
        "PRE-FETCHED STATUTORY TEXTS (fetched from database; use these exact handles and verify limits/provisos against computed dates):\n"
        + "\n---\n".join(blocks)
    )
