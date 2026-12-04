"""OpenRouter HTTP client with retries, provider routing, and timeout budgeting."""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional

DEFAULT_MODEL = "openai/gpt-5.6-luna"
FALLBACK_MODEL = "openai/gpt-5.6-luna"
DEFAULT_BASE_URL = "https://openrouter.ai/api/v1"


class LLMError(RuntimeError):
    """Raised when all OpenRouter attempts fail."""


def _post_json(url: str, headers: Dict[str, str], payload: Dict[str, Any], timeout: float) -> Dict[str, Any]:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def chat_completion(
    messages: List[Dict[str, Any]],
    *,
    tools: Optional[List[Dict[str, Any]]] = None,
    model: str = DEFAULT_MODEL,
    reasoning_effort: str = "low",
    response_format: Optional[Dict[str, Any]] = None,
    temperature: float = 0.0,
    max_tokens: int = 8192,
    deadline: Optional[float] = None,
) -> Dict[str, Any]:
    """Call OpenRouter chat completions with Amazon Bedrock preferred and retries on transient errors."""
    api_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if not api_key:
        raise LLMError("OPENROUTER_API_KEY is not set")
    base_url = os.environ.get("OPENROUTER_BASE_URL", DEFAULT_BASE_URL).rstrip("/")
    url = f"{base_url}/chat/completions"

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://lawgichub.com",
        "X-Title": "LawgicHub Review Component",
    }

    base_payload: Dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "seed": 42,
        "max_tokens": max_tokens,
        "reasoning": {"effort": reasoning_effort},
        "provider": {
            "order": ["amazon-bedrock"],
            "allow_fallbacks": True,
            "data_collection": "deny",
        },
    }
    if tools:
        base_payload["tools"] = tools
        base_payload["tool_choice"] = "auto"
    if response_format:
        base_payload["response_format"] = response_format

    last_err: Optional[Exception] = None
    attempts = [
        base_payload,
        base_payload,
        {**base_payload, "model": FALLBACK_MODEL, "provider": {"allow_fallbacks": True, "data_collection": "deny"}},
    ]

    for idx, payload in enumerate(attempts):
        remaining = (deadline - time.time()) if deadline else 60.0
        if remaining <= 3.0:
            raise LLMError(f"Deadline exceeded before attempt {idx + 1}")
        req_timeout = min(65.0, max(5.0, remaining - 2.0))
        try:
            return _post_json(url, headers, payload, timeout=req_timeout)
        except urllib.error.HTTPError as e:
            body = ""
            try:
                body = e.read().decode("utf-8", errors="replace")[:400]
            except Exception:
                pass
            last_err = LLMError(f"HTTP {e.code}: {body}")
            # Do not retry 400/401/403 unless provider routing failed
            if e.code in (401, 403):
                raise last_err
            if e.code == 400 and idx == 0:
                # Retry without reasoning/provider/seed extras in case a fallback model rejects them
                attempts[idx + 1] = {
                    k: v for k, v in payload.items() if k not in ("reasoning", "provider", "seed")
                }
            time.sleep(min(2.0 * (idx + 1), max(0.0, (deadline - time.time()) - 5.0) if deadline else 2.0))
        except Exception as e:
            last_err = LLMError(f"{type(e).__name__}: {e}")
            time.sleep(min(1.5 * (idx + 1), max(0.0, (deadline - time.time()) - 5.0) if deadline else 1.5))

    raise last_err or LLMError("Unknown OpenRouter failure")
