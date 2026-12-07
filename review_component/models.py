"""Structured data models and execution traces for LawgicHub V3."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional


@dataclass(frozen=True)
class PageSpan:
    """Inclusive character span of a 1-based PDF page inside normalized document text."""

    page: int
    body_start: int
    body_end: int
    raw_start: int


@dataclass
class SideResolution:
    """Structured resolution of represented side and opposing party."""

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
