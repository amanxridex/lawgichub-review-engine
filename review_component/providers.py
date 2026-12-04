"""Modular AI provider interface decoupling orchestration from live HTTP calls."""
from __future__ import annotations

import copy
from abc import ABC, abstractmethod
from typing import Any, Callable, Dict, List, Optional

from .llm import DEFAULT_MODEL, chat_completion, validate_model_id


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
        model_id: str = "mock/offline-test-model",
    ) -> None:
        self._responses = [copy.deepcopy(r) if not callable(r) else r for r in responses]
        self._idx = 0
        self.model_id = model_id
        self.name = f"mock:{model_id}"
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
            return resp(messages, tools=tools, reasoning_effort=reasoning_effort, response_format=response_format, deadline=deadline)
        return resp


class OpenRouterProvider(AIProvider):
    """Production provider delegating to `chat_completion` with strict model pinning."""

    def __init__(
        self,
        completion_fn: Optional[Callable[..., Dict[str, Any]]] = None,
        *,
        model: Optional[str] = None,
        require_explicit_model: bool = False,
        max_retries: int = 2,
    ) -> None:
        self._completion_fn = completion_fn or chat_completion
        self._require_explicit_model = require_explicit_model
        self._max_retries = max_retries
        if require_explicit_model or model is not None:
            self.model_id = validate_model_id(model, allow_env_default=False)
        else:
            self.model_id = DEFAULT_MODEL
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
        kwargs: Dict[str, Any] = {
            "tools": tools,
            "reasoning_effort": reasoning_effort,
            "response_format": response_format,
            "deadline": deadline,
        }
        # Only forward new kwargs when explicit/non-default so legacy test mocks accepting narrow signatures work cleanly.
        if self._require_explicit_model or self.model_id != DEFAULT_MODEL:
            kwargs["model"] = self.model_id
        if self._require_explicit_model:
            kwargs["require_explicit_model"] = True
        if self._max_retries != 2:
            kwargs["max_retries"] = self._max_retries
        return self._completion_fn(messages, **kwargs)
