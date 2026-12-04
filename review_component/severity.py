"""Deterministic severity calibration and critical-first ranking engine."""
from __future__ import annotations

import re
from typing import Any, Dict, List

_SEVERITY_ORDER = {"critical": 0, "important": 1, "minor": 2}

# Strict general critical criteria: statutory time bar, lack of jurisdiction/maintainability,
# fatal sworn/contractual contradiction, uncapped liability, overruled authority presented as good law,
# or omission of a mandatory statutory/criminal reporting duty.
_STRICT_CRITICAL_SIGNALS = (
    "time-barred",
    "time barred",
    "barred by limitation",
    "limitation expired",
    "without jurisdiction",
    "lack of jurisdiction",
    "pecuniary jurisdiction",
    "compulsory registration",
    "inadmissible in evidence",
    "unanswered",
    "deemed admission",
    "mandatory reporting",
    "pocso",
    "unlimited",
    "personal liability",
    "personal exposure",
    "pay when paid",
    "pay-when-paid",
    "uncapped",
    "conflicting tax",
    "inclusive of gst",
    "exclusive of gst",
    "laches",
    "opposite of what",
    "overruled",
    "excluded from the definition",
    "prior application",
    "earlier application",
    "sworn declaration",
    "admission of execution",
    "admission against",
    "retrospective deprivation",
    "vested pension",
    "fallback plea",
    "void order",
    "quashed",
)

# Clear minor/important patterns that MUST NOT be inflated to critical.
_NON_CRITICAL_PATTERNS = (
    re.compile(r"\b(?:page\s+(?:range|number)|index\s+(?:lists|says)|contents\s+page|annexure\s+number)\b", re.I),
    re.compile(r"\b(?:neutral\s+citation|typo|typographical|spelling|garbled\s+sentence|repeated\s+(?:identical\s+)?sentence|numbering\s+polish|formatting)\b", re.I),
    re.compile(r"\b(?:verification\s+clause|unverified\s+affidavit|order\s+vi\s+rule\s+15)\b", re.I),
    re.compile(r"\b(?:section\s+249\(3\)|249\(2\)\(b\)|condonation\s+of\s+brief\s+delay)\b", re.I),
    re.compile(r"\b(?:itemized\s+sum|list\s+sum|arithmetical\s+slip)\b", re.I),
)


def calibrate_severity(finding: Dict[str, Any]) -> str:
    """Enforce calibrated `critical` / `important` / `minor` levels deterministically."""
    raw = str(finding.get("severity") or "important").strip().lower()
    if raw not in _SEVERITY_ORDER:
        raw = "important"

    impact_tags = set(finding.get("_impact_tags") or [])
    text = f"{finding.get('problem', '')} {finding.get('why_it_matters', '')} {finding.get('fix', '')}".lower()

    # 1. Explicit deterministic critical impact tags ALWAYS stay/promote to critical.
    if impact_tags & {
        "time_bar",
        "void_order",
        "critical_statutory_bar",
        "registration_bar",
        "mandatory_criminal_duty",
        "fatal_contradiction",
        "uncapped_client_exposure",
        "laches_risk",
        "deemed_admission_critical",
    }:
        return "critical"

    if impact_tags & {"condonable_delay", "index_mismatch", "formatting_typo", "drafting_duplication"}:
        return "minor" if "index_mismatch" in impact_tags or "drafting_duplication" in impact_tags else "important"

    # 2. Prevent minor/procedural formatting/index slips from inflating to critical.
    if any(p.search(text) for p in _NON_CRITICAL_PATTERNS):
        if raw == "critical":
            # Typo/index/repeated-sentence/list-sum are minor or important, never critical
            if re.search(r"\b(?:index|contents\s+page|page\s+range|neutral\s+citation|garbled|repeated\s+(?:identical\s+)?sentence)\b", text):
                return "minor"
            return "important"
        return raw

    # 3. Promote genuine fatal legal defects that LLM mistakenly demoted to `important`.
    if raw == "important" and any(sig in text for sig in _STRICT_CRITICAL_SIGNALS):
        return "critical"

    # 4. Demote over-inflated LLM `critical` findings unless they show clear fatal consequence.
    if raw == "critical":
        fatal_consequence = any(
            sig in text
            for sig in _STRICT_CRITICAL_SIGNALS
        ) or bool(
            re.search(
                r"\b(?:void|quashed|dismissed\s+in\s+limine|barred|no\s+jurisdiction|returned\s+for\s+presentation|"
                r"inadmissible|unlimited\s+(?:personal\s+)?liability|fatal|destroy|collapses|self[- ]?defeating|"
                r"child(?:ren)?\s+(?:stay|remain)\s+exposed|non[- ]?reporting\s+is\s+an\s+offence)\b",
                text,
            )
        )
        if not fatal_consequence:
            return "important"

    return raw


def rank_and_sort_findings(findings: List[Dict[str, Any]], max_findings: int = 12) -> List[Dict[str, Any]]:
    """Sort findings strictly `critical -> important -> minor` with deterministic tie-breakers."""
    calibrated: List[Dict[str, Any]] = []
    for f in findings:
        item = dict(f)
        item["severity"] = calibrate_severity(item)
        calibrated.append(item)

    calibrated.sort(
        key=lambda f: (
            _SEVERITY_ORDER.get(f["severity"], 1),
            0 if f.get("_source") == "deterministic" else 1,
            str(f.get("document") or ""),
            f.get("page") if isinstance(f.get("page"), int) else 0,
            str(f.get("quote") or "").lower(),
        )
    )

    out = calibrated[:max_findings]
    for idx, f in enumerate(out, 1):
        f["rank"] = idx
    return out
