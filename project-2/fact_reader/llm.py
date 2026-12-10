"""Pure-stdlib OpenRouter JSON client with Bedrock/Azure/OpenAI routing & privacy guard."""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable, Dict, Optional

DEFAULT_MODEL = "openai/gpt-5.6-luna"
DEFAULT_BASE_URL = "https://openrouter.ai/api/v1"
# Fallback token rates if provider omits usage cost field ($0.20/M in, $1.20/M out)
DEFAULT_IN_USD_PER_M = 0.20
DEFAULT_OUT_USD_PER_M = 1.20


@dataclass
class LLMResult:
    data: Optional[Dict[str, Any]]
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0
    error: Optional[str] = None
    elapsed_s: float = 0.0


def extract_json_object(raw: str) -> Optional[Dict[str, Any]]:
    """Parse JSON object from model text, stripping code fences and repairing minor wrappers."""
    if not raw or not isinstance(raw, str):
        return None
    s = raw.strip()
    if s.startswith("```"):
        s = re.sub(r"^```(?:json)?\s*", "", s)
        s = re.sub(r"\s*```$", "", s).strip()
    try:
        obj = json.loads(s)
        if isinstance(obj, dict):
            return obj
    except json.JSONDecodeError:
        pass
    first = s.find("{")
    last = s.rfind("}")
    if first != -1 and last > first:
        try:
            obj = json.loads(s[first : last + 1])
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            pass
    return None


class OpenRouterClient:
    """Thread-safe pure-urllib client for OpenRouter chat completions."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        model: Optional[str] = None,
        reasoning_effort: str = "low",
        transport: Optional[Callable[[Dict[str, Any], float], Dict[str, Any]]] = None,
    ) -> None:
        self.api_key = (api_key if api_key is not None else os.environ.get("OPENROUTER_API_KEY", "")).strip()
        self.base_url = (base_url or os.environ.get("OPENROUTER_BASE_URL") or DEFAULT_BASE_URL).strip().rstrip("/")
        self.model = (model or os.environ.get("FACT_READER_MODEL") or DEFAULT_MODEL).strip()
        self.reasoning_effort = reasoning_effort
        self._transport = transport

    def call_json(
        self,
        system_prompt: str,
        user_prompt: str,
        max_tokens: Optional[int] = None,
        deadline_ts: Optional[float] = None,
    ) -> LLMResult:
        t0 = time.perf_counter()
        if self._transport is None and not self.api_key:
            return LLMResult(data=None, error="missing OPENROUTER_API_KEY", elapsed_s=time.perf_counter() - t0)

        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.0,
            "response_format": {"type": "json_object"},
            "provider": {
                "order": ["amazon-bedrock", "azure", "openai"],
                "allow_fallbacks": True,
                "data_collection": "deny",
            },
        }
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        if self.reasoning_effort:
            payload["reasoning"] = {"effort": self.reasoning_effort}

        last_err = "unknown error"
        for attempt in range(3):
            if deadline_ts is not None and time.monotonic() >= deadline_ts:
                return LLMResult(data=None, error="wall-clock deadline reached", elapsed_s=time.perf_counter() - t0)
            req_timeout = 75.0
            if deadline_ts is not None:
                req_timeout = max(5.0, min(75.0, deadline_ts - time.monotonic()))
            try:
                if self._transport is not None:
                    resp = self._transport(payload, req_timeout)
                else:
                    resp = self._http_post(payload, req_timeout)
                usage = resp.get("usage") or {}
                in_tok = int(usage.get("prompt_tokens") or 0)
                out_tok = int(usage.get("completion_tokens") or 0)
                cost = usage.get("cost")
                if cost is None:
                    cost = (in_tok * DEFAULT_IN_USD_PER_M + out_tok * DEFAULT_OUT_USD_PER_M) / 1_000_000.0
                choices = resp.get("choices") or []
                content = ""
                if choices and isinstance(choices[0], dict):
                    msg = choices[0].get("message") or {}
                    content = str(msg.get("content") or "")
                parsed = extract_json_object(content)
                if parsed is not None:
                    return LLMResult(
                        data=parsed,
                        prompt_tokens=in_tok,
                        completion_tokens=out_tok,
                        cost_usd=float(cost),
                        elapsed_s=time.perf_counter() - t0,
                    )
                last_err = "invalid JSON in model response"
            except urllib.error.HTTPError as e:
                body = e.read().decode("utf-8", errors="ignore")
                last_err = f"HTTP {e.code}: {body[:200]}"
                if e.code == 400 and ("provider" in payload or "response_format" in payload or "reasoning" in payload):
                    # Retry without optional fields if a proxy/fallback rejects them
                    payload.pop("reasoning", None)
                    if "provider" in body.lower():
                        payload.pop("provider", None)
                    if "response_format" in body.lower():
                        payload.pop("response_format", None)
                    continue
                if e.code in (401, 403):
                    break
            except Exception as e:
                last_err = f"{type(e).__name__}: {e}"
            if attempt < 2:
                sleep_s = 1.0 * (2**attempt)
                if deadline_ts is not None:
                    sleep_s = min(sleep_s, max(0.0, deadline_ts - time.monotonic() - 1.0))
                if sleep_s > 0:
                    time.sleep(sleep_s)
        return LLMResult(data=None, error=last_err, elapsed_s=time.perf_counter() - t0)

    def _http_post(self, payload: Dict[str, Any], timeout: float) -> Dict[str, Any]:
        req = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
                "HTTP-Referer": "https://lawgichub.com",
                "X-Title": "LawgicHub Fact Reader",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
