"""Modular AI provider interface decoupling orchestration from live HTTP calls."""
from __future__ import annotations

import copy
from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Any, Callable, Dict, List, Optional, Sequence

from .budget import BudgetExceededError
from .llm import (
    ModelConfigError,
    chat_completion,
    resolve_verified_model,
    validate_model_id,
    validate_response_model,
)

if TYPE_CHECKING:
    from .budget import BudgetGuard


class AIProvider(ABC):
    """Abstract provider interface used for AI fallback/augmentation."""

    name: str = "base"
    model_id: Optional[str] = None

    @abstractmethod
    def complete(
        self,
        messages: List[Dict[str, Any]],
        *,
        tools: Optional[List[Dict[str, Any]]] = None,
        reasoning_effort: str = "low",
        response_format: Optional[Dict[str, Any]] = None,
        deadline: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Execute a completion request and return an OpenAI-compatible payload."""


class NullAIProvider(AIProvider):
    """Offline no-op provider for deterministic-only execution without network calls."""

    name: str = "null_offline"
    model_id: Optional[str] = None

    def complete(
        self,
        messages: List[Dict[str, Any]],
        *,
        tools: Optional[List[Dict[str, Any]]] = None,
        reasoning_effort: str = "low",
        response_format: Optional[Dict[str, Any]] = None,
        deadline: Optional[float] = None,
    ) -> Dict[str, Any]:
        return {"choices": [], "usage": {"cost": 0.0, "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}}


class MockAIProvider(AIProvider):
    """Deterministic replay provider for unit tests and offline verification."""

    name: str = "mock_offline"

    def __init__(
        self,
        responses: List[Any],
        *,
        model_id: Optional[str] = "mock/offline-test-model",
    ) -> None:
        self._responses = [copy.deepcopy(r) if not callable(r) else r for r in responses]
        self._idx = 0
        self.model_id = model_id
        self.name = f"mock:{model_id or 'unspecified'}"
        self.calls: List[Dict[str, Any]] = []

    def complete(
        self,
        messages: List[Dict[str, Any]],
        *,
        tools: Optional[List[Dict[str, Any]]] = None,
        reasoning_effort: str = "low",
        response_format: Optional[Dict[str, Any]] = None,
        deadline: Optional[float] = None,
    ) -> Dict[str, Any]:
        self.calls.append(
            {
                "model": self.model_id,
                "reasoning_effort": reasoning_effort,
                "response_format": response_format,
                "deadline": deadline,
                "message_count": len(messages),
            }
        )
        if self._idx >= len(self._responses):
            return {"choices": []}
        resp = self._responses[self._idx]
        self._idx += 1
        if isinstance(resp, Exception):
            raise resp
        if callable(resp):
            return resp(
                messages,
                tools=tools,
                reasoning_effort=reasoning_effort,
                response_format=response_format,
                deadline=deadline,
            )
        return resp


class OpenRouterProvider(AIProvider):
    """Live provider delegating to `chat_completion` with mandatory explicit model, catalog check & BudgetGuard."""

    def __init__(
        self,
        completion_fn: Optional[Callable[..., Dict[str, Any]]] = None,
        *,
        model: Optional[str] = None,
        require_explicit_model: bool = True,
        verified_model: Optional[Dict[str, Any]] = None,
        model_catalog: Optional[Sequence[Dict[str, Any]]] = None,
        budget_guard: Optional["BudgetGuard"] = None,
        max_retries: int = 2,
    ) -> None:
        _ = require_explicit_model  # Implicit default models are never allowed on live providers.
        self._completion_fn = completion_fn or chat_completion
        self.model_id = validate_model_id(model, allow_env_default=False)
        self._max_retries = max_retries
        self.budget_guard = budget_guard
        self.verified_model: Optional[Dict[str, Any]] = None
        if verified_model is not None or model_catalog is not None:
            self.verified_model = resolve_verified_model(
                self.model_id,
                verified_model=verified_model,
                model_catalog=model_catalog,
                allow_live_catalog=False,
            )
        self.name = f"openrouter:{self.model_id}"

    def complete(
        self,
        messages: List[Dict[str, Any]],
        *,
        tools: Optional[List[Dict[str, Any]]] = None,
        reasoning_effort: str = "low",
        response_format: Optional[Dict[str, Any]] = None,
        deadline: Optional[float] = None,
    ) -> Dict[str, Any]:
        if self.verified_model is None:
            raise ModelConfigError(
                f"OpenRouterProvider cannot execute unverified model {self.model_id!r}; verify against /models catalog first."
            )
        if self.budget_guard is None:
            raise BudgetExceededError(
                "OpenRouterProvider requires an active BudgetGuard with positive USD cap and verified pricing."
            )
        self.budget_guard.validate_configured()

        aliases = [self.verified_model.get("canonical_slug"), self.verified_model.get("model_version")]

        # If caller injected a custom completion_fn (not chat_completion), enforce BudgetGuard around it cleanly too.
        if self._completion_fn is chat_completion:
            resp = self._completion_fn(
                messages,
                tools=tools,
                model=self.model_id,
                reasoning_effort=reasoning_effort,
                response_format=response_format,
                deadline=deadline,
                max_retries=self._max_retries,
                require_explicit_model=True,
                verified_model=self.verified_model,
                budget_guard=self.budget_guard,
            )
        else:
            est_usd = self.budget_guard.check_before_request(messages, tools=tools)
            try:
                resp = self._completion_fn(
                    messages,
                    tools=tools,
                    model=self.model_id,
                    reasoning_effort=reasoning_effort,
                    response_format=response_format,
                    deadline=deadline,
                )
            except Exception:
                self.budget_guard.record_response(None, est_usd)
                raise
            validate_response_model(self.model_id, resp, allowed_aliases=aliases)
            rec_u = self.budget_guard.record_response(resp if isinstance(resp, dict) else None, est_usd)
            if isinstance(resp, dict):
                resp["_managed_by_budget_guard"] = True
                resp["_budget_attempt_records"] = [rec_u]
                resp.setdefault("_requested_model", self.model_id)
        return resp
