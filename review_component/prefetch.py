"""General domain-driven statutory pre-fetcher backed by AuthorityResolver."""
from __future__ import annotations

import time
from typing import Any, Dict, List, Set, Tuple

from .authority import AuthorityResolver
from .limitation import LIMITATION_RULES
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
    "registration",
    "labour",
)

# General mapping from statutory domain to related co-applicable procedural/limitation rules.
_RELATED_DOMAIN_LAWS: Dict[str, Tuple[Tuple[str, str, str], ...]] = {
    "income_tax": (
        ("Income-tax Act, 1961", "275", "section"),
        ("Income-tax Act, 1961", "270A", "section"),
        ("Income-tax Act, 2025", "536", "section"),
    ),
    "civil_appeal": (
        ("Limitation Act, 1963", "116", "article"),
        ("Limitation Act, 1963", "12", "section"),
        ("Limitation Act, 1963", "5", "section"),
    ),
    "registration": (
        ("Registration Act, 1908", "17", "section"),
        ("Registration Act, 1908", "49", "section"),
        ("Transfer of Property Act, 1882", "107", "section"),
    ),
    "pocso": (
        ("POCSO", "19", "section"),
        ("POCSO", "21", "section"),
    ),
}


def prefetch_authorities(
    case: Dict[str, Any],
    tracker: LookupTracker,
    max_items: int = 5,
    time_budget_s: float = 6.0,
) -> str:
    """Resolve up to `max_items` domain-matched statutory texts via `AuthorityResolver`."""
    full_text = "\n".join((d.get("text") or "") for d in (case.get("documents") or []))
    if not full_text.strip():
        return ""

    t0 = time.time()
    resolver = AuthorityResolver(tracker)
    blocks: List[str] = []
    seen_queries: Set[Tuple[str, str, str]] = set()

    matched_rules = match_applicable_rules(case)
    matched_rules.sort(
        key=lambda r: _PRIORITY_DOMAINS.index(r.domain) if r.domain in _PRIORITY_DOMAINS else len(_PRIORITY_DOMAINS)
    )

    candidate_specs: List[Tuple[str, str, str]] = []
    for rule in matched_rules:
        candidate_specs.append((rule.act, rule.section, rule.unit))
        for rel in _RELATED_DOMAIN_LAWS.get(rule.domain, ()):
            candidate_specs.append(rel)

    # Also ensure relevant limitation rules matching domain keywords are queued.
    low_txt = full_text.lower()
    for lrule in LIMITATION_RULES:
        if any(kw.lower() in low_txt for kw in lrule.expected_keywords[:2]):
            candidate_specs.append((lrule.act, lrule.section, lrule.unit))

    for act, section, unit in candidate_specs:
        if len(blocks) >= max_items or (time.time() - t0) >= time_budget_s:
            break
        qkey = (act.lower(), section.lower(), unit.lower())
        if qkey in seen_queries:
            continue
        seen_queries.add(qkey)

        vs = resolver.verify_section(act, section, unit=unit)
        if vs.handle and vs.text:
            blocks.append(
                f"[sec:{vs.handle}] {vs.act} {vs.unit} {vs.section} ({vs.binding_level}):\n"
                f"{vs.text[:3000]}"
            )

    if not blocks:
        return ""
    return (
        "PRE-FETCHED STATUTORY TEXTS (database-verified; cite exact handles and check conditions/saving clauses):\n"
        + "\n---\n".join(blocks)
    )
