"""OpenRouter HTTP client with strict model validation, retries, and secret redaction."""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional, Sequence

DEFAULT_MODEL = "openai/gpt-5.6-luna"
DEFAULT_BASE_URL = "https://openrouter.ai/api/v1"

_INVALID_MODEL_SENTINELS = {"auto", "openrouter/auto", "default", "unknown", "none", "null"}
_SECRET_PATTERNS = (
    re.compile(r"sk-or-[A-Za-z0-9\-_]{8,}", re.I),
    re.compile(r"Bearer\s+[A-Za-z0-9\-_.]{8,}", re.I),
)


class LLMError(RuntimeError):
    """Raised when all OpenRouter HTTP attempts fail."""


class ModelConfigError(ValueError):
    """Raised when the configured model ID is missing, invalid, or unverified."""


def redact_secrets(text: str) -> str:
    """Scrub API keys or bearer tokens from error strings and audit logs."""
    out = str(text or "")
    for pat in _SECRET_PATTERNS:
        out = pat.sub("[REDACTED_SECRET]", out)
    api_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if api_key and len(api_key) >= 6:
        out = out.replace(api_key, "[REDACTED_KEY]")
    return out


def validate_model_id(model: Optional[str], *, allow_env_default: bool = False) -> str:
    """Strictly validate an explicit OpenRouter model ID (never silently substituting)."""
    candidate = (model or "").strip()
    if not candidate and allow_env_default:
        candidate = os.environ.get("OPENROUTER_MODEL", "").strip()
    if not candidate:
        raise ModelConfigError(
            "An explicit model ID (e.g. 'provider/model-name') is required; refusing empty/unspecified model."
        )
    low = candidate.lower()
    if low in _INVALID_MODEL_SENTINELS or "/" not in candidate or candidate.startswith("/") or candidate.endswith("/") or " " in candidate:
        raise ModelConfigError(
            f"Invalid or auto-routed model ID {candidate!r}; supply an explicit 'provider/model-name' ID without silent routing."
        )
    return candidate


def verify_model_availability(
    model: Optional[str],
    available_models: Optional[Sequence[Dict[str, Any]]] = None,
    *,
    base_url: Optional[str] = None,
    api_key: Optional[str] = None,
    allow_live_catalog: bool = False,
) -> Dict[str, Any]:
    """Verify configured model ID exists and exposes pricing metadata; never assume validity."""
    clean_model = validate_model_id(model, allow_env_default=False)

    catalog = available_models
    if catalog is None:
        if not allow_live_catalog:
            raise ModelConfigError(
                f"Cannot verify model {clean_model!r} offline without a catalog; never assume validity without checking /models."
            )
        key = (api_key or os.environ.get("OPENROUTER_API_KEY", "")).strip()
        if not key:
            raise ModelConfigError("OPENROUTER_API_KEY is not set; cannot verify model against OpenRouter catalog.")
        burl = (base_url or os.environ.get("OPENROUTER_BASE_URL", DEFAULT_BASE_URL)).rstrip("/")
        req = urllib.request.Request(
            f"{burl}/models",
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            method="GET",
        )
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            catalog = data.get("data") if isinstance(data, dict) else None
        except Exception as exc:
            raise ModelConfigError(f"Failed to query OpenRouter /models for {clean_model!r}: {redact_secrets(str(exc))}") from exc

    if not isinstance(catalog, Sequence):
        raise ModelConfigError(f"Model catalog unavailable or invalid when checking {clean_model!r}.")

    for entry in catalog:
        if not isinstance(entry, dict):
            continue
        eid = str(entry.get("id") or "").strip()
        if eid == clean_model:
            return {
                "id": eid,
                "canonical_slug": entry.get("canonical_slug") or entry.get("name") or eid,
                "model_version": entry.get("canonical_slug") or entry.get("created") or eid,
                "context_length": entry.get("context_length"),
                "pricing": entry.get("pricing"),
            }

    raise ModelConfigError(
        f"Configured model {clean_model!r} is unavailable in the verified model catalog (no silent model fallback permitted)."
    )


def _post_json(url: str, headers: Dict[str, str], payload: Dict[str, Any], timeout: float) -> Dict[str, Any]:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def chat_completion(
    messages: List[Dict[str, Any]],
    *,
    tools: Optional[List[Dict[str, Any]]] = None,
    model: Optional[str] = DEFAULT_MODEL,
    reasoning_effort: str = "low",
    response_format: Optional[Dict[str, Any]] = None,
    temperature: float = 0.0,
    max_tokens: int = 8192,
    deadline: Optional[float] = None,
    max_retries: int = 2,
    require_explicit_model: bool = False,
) -> Dict[str, Any]:
    """Call OpenRouter chat completions with strict model pinning (zero silent model substitution)."""
    if require_explicit_model:
        chosen_model = validate_model_id(model, allow_env_default=False)
    else:
        chosen_model = validate_model_id(model or os.environ.get("OPENROUTER_MODEL") or DEFAULT_MODEL)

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
        "model": chosen_model,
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

    total_attempts = 1 + max(0, int(max_retries))
    attempts: List[Dict[str, Any]] = [
        dict(base_payload) if idx < 2 else {**base_payload, "provider": {"allow_fallbacks": True, "data_collection": "deny"}}
        for idx in range(total_attempts)
    ]

    last_err: Optional[Exception] = None
    for idx, payload in enumerate(attempts):
        # Invariant: NEVER change payload["model"] across retry attempts.
        payload["model"] = chosen_model
        remaining = (deadline - time.time()) if deadline else 60.0
        if remaining <= 3.0:
            raise LLMError(f"Deadline exceeded before attempt {idx + 1} for model {chosen_model}")
        req_timeout = min(65.0, max(5.0, remaining - 2.0))
        try:
            resp = _post_json(url, headers, payload, timeout=req_timeout)
            if isinstance(resp, dict):
                resp.setdefault("_http_attempts", idx + 1)
                resp.setdefault("_requested_model", chosen_model)
            return resp
        except urllib.error.HTTPError as e:
            body = ""
            try:
                body = redact_secrets(e.read().decode("utf-8", errors="replace")[:400])
            except Exception:
                pass
            last_err = LLMError(f"HTTP {e.code} on {chosen_model}: {body}")
            if e.code in (401, 403, 404):
                raise last_err
            if e.code == 400 and idx + 1 < len(attempts):
                attempts[idx + 1] = {
                    k: v for k, v in payload.items() if k not in ("reasoning", "provider", "seed")
                }
                attempts[idx + 1]["model"] = chosen_model
            time.sleep(min(2.0 * (idx + 1), max(0.0, (deadline - time.time()) - 5.0) if deadline else 2.0))
        except Exception as e:
            last_err = LLMError(f"{type(e).__name__} on {chosen_model}: {redact_secrets(str(e))}")
            if idx + 1 < len(attempts):
                time.sleep(min(1.5 * (idx + 1), max(0.0, (deadline - time.time()) - 5.0) if deadline else 1.5))

    raise last_err or LLMError(f"Unknown OpenRouter failure for model {chosen_model}")
