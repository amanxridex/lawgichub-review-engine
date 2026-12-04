"""Modular AI provider interface decoupling orchestration from live HTTP calls."""
from __future__ import annotations

import copy
from abc import ABC, abstractmethod
from typing import Any, Callable, Dict, List, Optional

from .llm import DEFAULT_MODEL, chat_completion


class AIProvider(ABC):
    """Abstract provider interface used for AI fallback/augmentation."""

    name: str = "base"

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

    def complete(
        self,
        messages: List[Dict[str, Any]],
        *,
        tools: Optional[List[Dict[str, Any]]] = None,
        reasoning_effort: str = "low",
        response_format: Optional[Dict[str, Any]] = None,
        deadline: Optional[float] = None,
    ) -> Dict[str, Any]:
        return {"choices": [], "usage": {"cost": 0.0}}


class MockAIProvider(AIProvider):
    """Deterministic replay provider for unit tests and offline verification."""

    name: str = "mock_offline"

    def __init__(self, responses: List[Dict[str, Any]]) -> None:
        self._responses = [copy.deepcopy(r) for r in responses]
        self._idx = 0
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
        return resp


class OpenRouterProvider(AIProvider):
    """Production provider delegating to `chat_completion` (OpenRouter / Bedrock)."""

    name: str = f"openrouter:{DEFAULT_MODEL}"

    def __init__(self, completion_fn: Optional[Callable[..., Dict[str, Any]]] = None) -> None:
        self._completion_fn = completion_fn or chat_completion

    def complete(
        self,
        messages: List[Dict[str, Any]],
        *,
        tools: Optional[List[Dict[str, Any]]] = None,
        reasoning_effort: str = "low",
        response_format: Optional[Dict[str, Any]] = None,
        deadline: Optional[float] = None,
    ) -> Dict[str, Any]:
        return self._completion_fn(
            messages,
            tools=tools,
            reasoning_effort=reasoning_effort,
            response_format=response_format,
            deadline=deadline,
        )
