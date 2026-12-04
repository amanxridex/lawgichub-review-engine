"""Structured data models for the code-first LawgicHub deterministic review engine."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Dict, List, Optional


@dataclass(frozen=True)
class PageSpan:
    """Inclusive character span of a 1-based PDF page inside normalized document text."""

    page: int
    body_start: int
    body_end: int
    raw_start: int


@dataclass
class DateEvent:
    """A parsed date paired with its extracted legal/procedural event role."""

    raw_text: str
    parsed_date: date
    event_type: str
    doc_id: str
    page: Optional[int]
    quote: str
    confidence: str = "high"  # high | medium | low
    details: str = ""


@dataclass(frozen=True)
class LimitationRule:
    """Explicit auditable statutory limitation rule definition."""

    rule_id: str
    act: str
    section: str
    unit: str  # "section" | "article" | "order"
    jurisdiction: str
    applicable_proceeding: str
    triggering_event: str
    period_value: int
    period_unit: str  # "days" | "months" | "years" | "months_from_quarter_end" | "months_from_fy_end"
    exclusions: tuple[str, ...]
    extensions: str
    condonation_rule: str
    effective_dates: str
    source_reference: str
    expected_keywords: tuple[str, ...] = ()
    verification_status: str = "unverified"
    handle: Optional[str] = None


@dataclass
class CalculationRecord:
    """Auditable limitation computation result produced deterministically."""

    rule_id: str
    status: str  # "expired" | "within_limit" | "condonable_expired" | "ambiguous" | "unresolved" | "laches_risk"
    statute_ref: str
    handle: Optional[str]
    verification_status: str  # "verified" | "partial_match" | "unresolved"
    trigger_label: str
    trigger_date: Optional[date]
    comparison_label: str
    comparison_date: Optional[date]
    base_deadline: Optional[date]
    excluded_days: int
    exclusion_note: str
    adjusted_deadline: Optional[date]
    adjusted_deadline_max: Optional[date]
    elapsed_days: Optional[int]
    is_time_barred: Optional[bool]
    margin_days: Optional[int]  # positive => days remaining, negative => days overdue
    ambiguity_notes: List[str] = field(default_factory=list)
    condonation_note: str = ""
    doc_id: str = "doc1"
    page: Optional[int] = None
    quote: str = ""
    pleaded_in_draft: Optional[bool] = None

    def to_dict(self) -> Dict[str, Any]:
        """Serialize record into JSON-friendly dictionary for trace/audit output."""
        return {
            "rule_id": self.rule_id,
            "status": self.status,
            "statute_ref": self.statute_ref,
            "handle": self.handle,
            "verification_status": self.verification_status,
            "trigger_label": self.trigger_label,
            "trigger_date": self.trigger_date.isoformat() if self.trigger_date else None,
            "comparison_label": self.comparison_label,
            "comparison_date": self.comparison_date.isoformat() if self.comparison_date else None,
            "base_deadline": self.base_deadline.isoformat() if self.base_deadline else None,
            "excluded_days": self.excluded_days,
            "exclusion_note": self.exclusion_note,
            "adjusted_deadline": self.adjusted_deadline.isoformat() if self.adjusted_deadline else None,
            "adjusted_deadline_max": (
                self.adjusted_deadline_max.isoformat() if self.adjusted_deadline_max else None
            ),
            "elapsed_days": self.elapsed_days,
            "is_time_barred": self.is_time_barred,
            "margin_days": self.margin_days,
            "ambiguity_notes": list(self.ambiguity_notes),
            "condonation_note": self.condonation_note,
            "doc_id": self.doc_id,
            "page": self.page,
            "quote": self.quote,
            "pleaded_in_draft": self.pleaded_in_draft,
        }


@dataclass
class DeterministicFinding:
    """Candidate legal/consistency finding emitted deterministically by Python engines."""

    rule_id: str
    category: str
    severity: str  # "critical" | "important" | "minor"
    document: str
    page: Optional[int]
    quote: str
    problem: str
    why_it_matters: str
    fix: str
    fix_type: str  # "replace" | "insert_after" | "insert_before" | "delete" | "action"
    authorities: List[Dict[str, str]] = field(default_factory=list)
    verification_status: str = "verified"  # "verified" | "fact_only" | "unresolved"
    impact_tags: tuple[str, ...] = ()

    def to_review_finding(self, rank: int = 1) -> Dict[str, Any]:
        """Convert to public LawgicHub output finding dictionary."""
        return {
            "rank": rank,
            "severity": self.severity,
            "document": self.document,
            "page": self.page,
            "quote": self.quote,
            "problem": self.problem,
            "why_it_matters": self.why_it_matters,
            "fix": self.fix,
            "fix_type": self.fix_type,
            "authorities": list(self.authorities),
            "_source": "deterministic",
            "_rule_id": self.rule_id,
            "_category": self.category,
            "_impact_tags": list(self.impact_tags),
            "_verification_status": self.verification_status,
        }


@dataclass
class SideResolution:
    """Deterministic resolution of represented side and opposing party."""

    reviewed_for: Optional[str]
    how: str  # "stated" | "from_document" | "assumed" | "not_needed"
    other_side: Optional[str]
    reason: str
    evidence: str = ""
    is_neutral: bool = False

    def to_dict(self) -> Dict[str, Any]:
        """Convert to schema-compliant `side` dict."""
        return {
            "reviewed_for": self.reviewed_for,
            "how": self.how,
            "other_side": self.other_side,
            "reason": self.reason,
        }


@dataclass
class ExecutionTrace:
    """Reproducibility and performance trace recorded for a review execution."""

    mode: str
    seed: Optional[int]
    temperature: float
    extraction_ms: float = 0.0
    limitation_ms: float = 0.0
    rule_engine_ms: float = 0.0
    total_ms: float = 0.0
    lookup_calls: int = 0
    verified_handles_count: int = 0
    llm_calls: int = 0
    deterministic_findings_count: int = 0
    ai_findings_count: int = 0
    calculations_count: int = 0

    def to_dict(self) -> Dict[str, Any]:
        """Serialize execution metadata."""
        return {
            "mode": self.mode,
            "seed": self.seed,
            "temperature": self.temperature,
            "extraction_ms": round(self.extraction_ms, 2),
            "limitation_ms": round(self.limitation_ms, 2),
            "rule_engine_ms": round(self.rule_engine_ms, 2),
            "total_ms": round(self.total_ms, 2),
            "lookup_calls": self.lookup_calls,
            "verified_handles_count": self.verified_handles_count,
            "llm_calls": self.llm_calls,
            "deterministic_findings_count": self.deterministic_findings_count,
            "ai_findings_count": self.ai_findings_count,
            "calculations_count": self.calculations_count,
        }
