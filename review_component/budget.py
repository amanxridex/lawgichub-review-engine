"""Hard pre-request USD budget guard, token estimation, and usage accounting."""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from typing import Any, Dict, List, Optional


class BudgetExceededError(RuntimeError):
    """Raised when estimated spend exceeds cap, budget is unset, or pricing is unknown."""


@dataclass(frozen=True)
class ModelPricing:
    """Per-token USD rates; None indicates unknown/unverified pricing."""

    prompt_per_token: Optional[float]
    completion_per_token: Optional[float]
    request_cost: float = 0.0
    source: str = "unknown"

    @property
    def is_valid(self) -> bool:
        return (
            self.prompt_per_token is not None
            and self.completion_per_token is not None
            and math.isfinite(self.prompt_per_token)
            and math.isfinite(self.completion_per_token)
            and math.isfinite(self.request_cost)
            and self.prompt_per_token >= 0.0
            and self.completion_per_token >= 0.0
            and self.request_cost >= 0.0
        )

    @classmethod
    def from_openrouter_pricing(
        cls,
        raw_pricing: Any,
        *,
        source: str = "openrouter_models",
    ) -> "ModelPricing":
        if not isinstance(raw_pricing, dict):
            return cls(None, None, 0.0, source="missing_pricing")
        p_raw = raw_pricing.get("prompt")
        c_raw = raw_pricing.get("completion")
        r_raw = raw_pricing.get("request", 0.0)
        try:
            if p_raw is None or c_raw is None:
                return cls(None, None, 0.0, source="missing_pricing")
            p_val = float(p_raw)
            c_val = float(c_raw)
            r_val = float(r_raw) if r_raw is not None else 0.0
        except (TypeError, ValueError):
            return cls(None, None, 0.0, source="invalid_pricing")
        if not (math.isfinite(p_val) and math.isfinite(c_val) and math.isfinite(r_val)):
            return cls(None, None, 0.0, source="invalid_pricing")
        if p_val < 0.0 or c_val < 0.0 or r_val < 0.0:
            return cls(None, None, 0.0, source="invalid_pricing")
        return cls(p_val, c_val, r_val, source=source)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "prompt_per_token": self.prompt_per_token,
            "completion_per_token": self.completion_per_token,
            "request_cost": self.request_cost,
            "source": self.source,
            "is_valid": self.is_valid,
        }


def estimate_message_tokens(
    messages: List[Dict[str, Any]],
    tools: Optional[List[Dict[str, Any]]] = None,
) -> int:
    """Conservative token count ceiling (~3.5 chars/token + message framing overhead)."""
    chars = 0
    for m in messages or []:
        chars += len(str(m.get("role") or "")) + 16
        content = m.get("content")
        if isinstance(content, str):
            chars += len(content)
        elif content is not None:
            chars += len(json.dumps(content, ensure_ascii=False))
        if m.get("tool_calls"):
            chars += len(json.dumps(m["tool_calls"], ensure_ascii=False))
    if tools:
        chars += len(json.dumps(tools, ensure_ascii=False))
    return max(1, math.ceil(chars / 3.5))


class BudgetGuard:
    """Pre-request hard USD budget and request-count enforcer (never treats missing as zero)."""

    def __init__(
        self,
        *,
        max_budget_usd: Optional[float],
        pricing: Optional[ModelPricing],
        max_requests: Optional[int] = None,
        max_output_tokens_default: int = 8192,
    ) -> None:
        self.max_budget_usd = float(max_budget_usd) if max_budget_usd is not None else None
        self.pricing = pricing
        self.max_requests = int(max_requests) if max_requests is not None else None
        self.max_output_tokens_default = max(1, int(max_output_tokens_default))

        self.requests_attempted: int = 0
        self.committed_budget_usd: float = 0.0
        self.estimated_total_usd: float = 0.0
        self.actual_known_cost_usd: float = 0.0
        self.unknown_usage_calls: int = 0
        self.prompt_tokens_total: Optional[int] = 0
        self.completion_tokens_total: Optional[int] = 0
        self.total_tokens_total: Optional[int] = 0
        self.unknown_token_calls: int = 0

    def validate_configured(self) -> None:
        """Fail closed immediately when budget or pricing is absent/invalid."""
        if self.max_budget_usd is None or not math.isfinite(self.max_budget_usd) or self.max_budget_usd <= 0.0:
            raise BudgetExceededError(
                "No positive USD budget configured; stop and obtain approval before issuing requests."
            )
        if self.pricing is None or not self.pricing.is_valid:
            raise BudgetExceededError(
                "Model pricing is missing or unknown; unpriced requests cannot bypass the budget guard."
            )

    def estimate_request_cost(
        self,
        prompt_tokens_est: int,
        max_output_tokens: Optional[int] = None,
    ) -> float:
        self.validate_configured()
        assert self.pricing is not None
        out_toks = max_output_tokens if max_output_tokens is not None else self.max_output_tokens_default
        est = (
            max(0, int(prompt_tokens_est)) * float(self.pricing.prompt_per_token or 0.0)
            + max(0, int(out_toks)) * float(self.pricing.completion_per_token or 0.0)
            + float(self.pricing.request_cost)
        )
        return est

    def check_before_request(
        self,
        messages: List[Dict[str, Any]],
        *,
        tools: Optional[List[Dict[str, Any]]] = None,
        max_output_tokens: Optional[int] = None,
    ) -> float:
        """Check request ceiling and remaining USD cap strictly BEFORE calling the model."""
        self.validate_configured()
        assert self.max_budget_usd is not None
        if self.max_requests is not None and self.requests_attempted >= self.max_requests:
            raise BudgetExceededError(
                f"Request cap reached ({self.requests_attempted}/{self.max_requests}); halting before sending request."
            )
        prompt_est = estimate_message_tokens(messages, tools)
        est_usd = self.estimate_request_cost(prompt_est, max_output_tokens=max_output_tokens)
        if self.committed_budget_usd + est_usd > self.max_budget_usd + 1e-12:
            raise BudgetExceededError(
                f"Estimated worst-case request spend ${est_usd:.6f} plus committed ${self.committed_budget_usd:.6f} "
                f"exceeds budget cap ${self.max_budget_usd:.6f}."
            )
        self.requests_attempted += 1
        self.estimated_total_usd += est_usd
        return est_usd

    def record_response(
        self,
        resp: Optional[Dict[str, Any]],
        estimated_max_usd: float,
    ) -> Dict[str, Any]:
        """Record reported usage/cost if present; missing usage/cost remains 'unknown' (not zero)."""
        usage = resp.get("usage") if isinstance(resp, dict) else None
        p_tok: Optional[int] = None
        c_tok: Optional[int] = None
        t_tok: Optional[int] = None
        actual_cost: Optional[float] = None
        cost_status = "unknown"

        if isinstance(usage, dict):
            raw_p = usage.get("prompt_tokens", usage.get("input_tokens"))
            raw_c = usage.get("completion_tokens", usage.get("output_tokens"))
            raw_t = usage.get("total_tokens")
            if isinstance(raw_p, (int, float)) and not isinstance(raw_p, bool):
                p_tok = int(raw_p)
            if isinstance(raw_c, (int, float)) and not isinstance(raw_c, bool):
                c_tok = int(raw_c)
            if isinstance(raw_t, (int, float)) and not isinstance(raw_t, bool):
                t_tok = int(raw_t)
            elif p_tok is not None and c_tok is not None:
                t_tok = p_tok + c_tok

            raw_cost = usage.get("cost")
            if raw_cost is not None and isinstance(raw_cost, (int, float)) and not isinstance(raw_cost, bool) and math.isfinite(float(raw_cost)):
                actual_cost = float(raw_cost)
                cost_status = "reported"
            elif p_tok is not None and c_tok is not None and self.pricing and self.pricing.is_valid:
                actual_cost = (
                    p_tok * float(self.pricing.prompt_per_token or 0.0)
                    + c_tok * float(self.pricing.completion_per_token or 0.0)
                    + float(self.pricing.request_cost)
                )
                cost_status = "computed_from_tokens"

        if p_tok is None or c_tok is None:
            self.unknown_token_calls += 1
            self.prompt_tokens_total = None
            self.completion_tokens_total = None
            self.total_tokens_total = None
        else:
            if self.prompt_tokens_total is not None:
                self.prompt_tokens_total += p_tok
            if self.completion_tokens_total is not None:
                self.completion_tokens_total += c_tok
            if self.total_tokens_total is not None and t_tok is not None:
                self.total_tokens_total += t_tok

        if actual_cost is None:
            # Conservative debit against budget cap so missing usage can NEVER allow overspending.
            self.unknown_usage_calls += 1
            self.committed_budget_usd += float(estimated_max_usd)
        else:
            self.actual_known_cost_usd += actual_cost
            self.committed_budget_usd += actual_cost

        return {
            "prompt_tokens": p_tok,
            "completion_tokens": c_tok,
            "total_tokens": t_tok,
            "estimated_max_cost_usd": round(estimated_max_usd, 8),
            "actual_cost_usd": round(actual_cost, 8) if actual_cost is not None else None,
            "actual_cost_status": cost_status,
        }

    def summary(self) -> Dict[str, Any]:
        return {
            "max_budget_usd": self.max_budget_usd,
            "max_requests": self.max_requests,
            "requests_attempted": self.requests_attempted,
            "estimated_total_usd": round(self.estimated_total_usd, 6),
            "committed_budget_usd": round(self.committed_budget_usd, 6),
            "actual_cost_usd": (
                round(self.actual_known_cost_usd, 6) if self.unknown_usage_calls == 0 else None
            ),
            "actual_known_partial_cost_usd": round(self.actual_known_cost_usd, 6),
            "actual_cost_status": "complete" if self.unknown_usage_calls == 0 else "unknown_partial",
            "unknown_usage_calls": self.unknown_usage_calls,
            "unknown_token_calls": self.unknown_token_calls,
            "input_tokens": self.prompt_tokens_total,
            "output_tokens": self.completion_tokens_total,
            "total_tokens": self.total_tokens_total,
            "pricing": self.pricing.to_dict() if self.pricing else None,
        }
