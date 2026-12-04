"""Structured data models, confidence labels, and audit trails for LawgicHub."""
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
    fact_status: str = "established_fact"  # "established_fact" | "inferred_fact" | "missing_fact"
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
    subsection: str = ""
    expected_keywords: tuple[str, ...] = ()
    required_propositions: tuple[str, ...] = ()
    extension_days: int = 0
    supports_condonation: bool = False
    verification_status: str = "unverified"
    handle: Optional[str] = None


@dataclass
class CalculationRecord:
    """Auditable limitation computation result with explicit uncertainty & fact controls."""

    rule_id: str
    # Legal statuses:
    # "within_limit" | "ambiguous" | "potentially_extendable" | "condonable_expired"
    # | "expired" | "unresolved" | "laches_risk" | "applicable" | "not_applicable_saved"
    status: str
    statute_ref: str
    handle: Optional[str]
    # Authority verification statuses:
    # "verified" | "exact_match" | "partial_match" | "conflicting_text"
    # | "superseded_version" | "search_snippet_only" | "unavailable" | "unresolved"
    verification_status: str
    trigger_label: str
    trigger_date: Optional[date]
    comparison_label: str
    comparison_date: Optional[date]
    base_deadline: Optional[date]
    excluded_days: int
    exclusion_note: str
    adjusted_deadline: Optional[date]
    adjusted_deadline_max: Optional[date]
    extension_days: int = 0
    extended_deadline: Optional[date] = None
    elapsed_days: Optional[int] = None
    is_time_barred: Optional[bool] = None
    margin_days: Optional[int] = None
    ambiguity_notes: List[str] = field(default_factory=list)
    missing_facts: List[str] = field(default_factory=list)
    condonation_note: str = ""
    statutory_version: str = ""
    authority_source_status: str = ""  # "retrieved" | "unavailable" | "search_snippet_only"
    subsection: str = ""
    relevant_date: Optional[str] = None
    amendment_effective_date: Optional[str] = None
    version_applicable: Optional[bool] = None
    effective_date_status: str = ""
    savings_note: str = ""
    fact_status: str = "established_fact"  # "established_fact" | "inferred_fact" | "missing_fact"
    rule_status: str = "verified_legal_rule"  # "verified_legal_rule" | "unverified_legal_rule"
    conclusion_type: str = "calculated_result"  # "calculated_result" | "unresolved_result"
    doc_id: str = "doc1"
    page: Optional[int] = None
    quote: str = ""
    pleaded_in_draft: Optional[bool] = None

    def to_dict(self) -> Dict[str, Any]:
        """Serialize record into JSON-friendly dictionary for audit logs and metadata."""
        return {
            "rule_id": self.rule_id,
            "status": self.status,
            "statute_ref": self.statute_ref,
            "handle": self.handle,
            "verification_status": self.verification_status,
            "authority_source_status": self.authority_source_status,
            "statutory_version": self.statutory_version,
            "subsection": self.subsection,
            "relevant_date": self.relevant_date,
            "amendment_effective_date": self.amendment_effective_date,
            "version_applicable": self.version_applicable,
            "effective_date_status": self.effective_date_status,
            "savings_note": self.savings_note,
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
            "extension_days": self.extension_days,
            "extended_deadline": self.extended_deadline.isoformat() if self.extended_deadline else None,
            "elapsed_days": self.elapsed_days,
            "is_time_barred": self.is_time_barred,
            "margin_days": self.margin_days,
            "ambiguity_notes": list(self.ambiguity_notes),
            "missing_facts": list(self.missing_facts),
            "condonation_note": self.condonation_note,
            "fact_status": self.fact_status,
            "rule_status": self.rule_status,
            "conclusion_type": self.conclusion_type,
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
    fix_type: str  # "replace" | "insert_after" | "delete" | "action"
    authorities: List[Dict[str, str]] = field(default_factory=list)
    verification_status: str = "verified"  # "verified" | "fact_only" | "unresolved" | "partial_match"
    fact_status: str = "established_fact"
    rule_status: str = "verified_legal_rule"
    conclusion_type: str = "calculated_result"
    provenance: str = "deterministic"  # "deterministic" | "ai" | "both"
    impact_tags: tuple[str, ...] = ()

    def to_review_finding(self, rank: int = 1) -> Dict[str, Any]:
        """Convert to LawgicHub output finding dictionary with provenance metadata."""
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
            "provenance": self.provenance,
            "_source": self.provenance,
            "_rule_id": self.rule_id,
            "_category": self.category,
            "_impact_tags": list(self.impact_tags),
            "_verification_status": self.verification_status,
            "_fact_status": self.fact_status,
            "_rule_status": self.rule_status,
            "_conclusion_type": self.conclusion_type,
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
