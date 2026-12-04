"""OpenRouter HTTP client with mandatory model pinning, catalog check, budget guard, and secret redaction."""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Sequence

from .budget import BudgetExceededError, ModelPricing

if TYPE_CHECKING:
    from .budget import BudgetGuard

# Kept strictly as historical reference constant; NEVER auto-selected for live execution.
DEFAULT_MODEL = "openai/gpt-5.6-luna"
DEFAULT_BASE_URL = "https://openrouter.ai/api/v1"

_INVALID_MODEL_SENTINELS = {"auto", "openrouter/auto", "default", "unknown", "none", "null"}
_SECRET_PATTERNS = (
    re.compile(r"sk-or-[A-Za-z0-9\-_]{8,}", re.I),
    re.compile(r"Bearer\s+[A-Za-z0-9\-_.]{8,}", re.I),
)


class LLMError(RuntimeError):
    """Raised when OpenRouter HTTP attempts fail."""


class ModelConfigError(ValueError):
    """Raised when the configured model ID is missing, invalid, unverified, or substituted."""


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
    if (
        low in _INVALID_MODEL_SENTINELS
        or "/" not in candidate
        or candidate.startswith("/")
        or candidate.endswith("/")
        or " " in candidate
    ):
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
    """Verify configured model ID exists and exposes valid pricing metadata; never assume validity."""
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
            raise ModelConfigError(
                f"Failed to query OpenRouter /models for {clean_model!r}: {redact_secrets(str(exc))}"
            ) from exc

    if not isinstance(catalog, Sequence) or isinstance(catalog, (str, bytes)):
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


def resolve_verified_model(
    model: Optional[str],
    *,
    verified_model: Optional[Dict[str, Any]] = None,
    model_catalog: Optional[Sequence[Dict[str, Any]]] = None,
    allow_live_catalog: bool = False,
) -> Dict[str, Any]:
    """Ensure model ID is explicitly configured, valid, and verified against an authoritative catalog."""
    clean_model = validate_model_id(model, allow_env_default=False)
    if verified_model is not None:
        if not isinstance(verified_model, dict) or str(verified_model.get("id") or "").strip() != clean_model:
            raise ModelConfigError(
                f"Verified model record mismatch: expected {clean_model!r}, got {verified_model!r}."
            )
        return verified_model
    return verify_model_availability(
        clean_model,
        model_catalog,
        allow_live_catalog=allow_live_catalog,
    )


def validate_response_model(
    requested_model: str,
    resp: Any,
    *,
    allowed_aliases: Sequence[Optional[str]] = (),
) -> Optional[str]:
    """Prevent silent model substitution via provider response metadata."""
    if not isinstance(resp, dict):
        return requested_model
    raw_m = resp.get("model")
    if raw_m is None or str(raw_m).strip() == "":
        return requested_model
    resp_model = str(raw_m).strip()
    aliases = {requested_model, *(str(a).strip() for a in allowed_aliases if a)}
    if resp_model in aliases:
        return resp_model
    # Allow explicit build/date revision suffix of the exact same `provider/model` ID (never a different model or ':free'/'auto').
    if resp_model.startswith(requested_model + "-") or resp_model.startswith(requested_model + "@"):
        return resp_model
    raise ModelConfigError(
        f"Provider response silently substituted model {resp_model!r} for configured model {requested_model!r}."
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
    model: Optional[str] = None,
    reasoning_effort: str = "low",
    response_format: Optional[Dict[str, Any]] = None,
    temperature: float = 0.0,
    max_tokens: int = 8192,
    deadline: Optional[float] = None,
    max_retries: int = 2,
    require_explicit_model: bool = True,
    verified_model: Optional[Dict[str, Any]] = None,
    model_catalog: Optional[Sequence[Dict[str, Any]]] = None,
    budget_guard: Optional["BudgetGuard"] = None,
    allow_live_catalog: bool = False,
) -> Dict[str, Any]:
    """Call OpenRouter chat completions strictly with verified explicit model pinning and BudgetGuard on every attempt."""
    _ = require_explicit_model  # Implicit defaults are permanently disabled for live execution.
    chosen_model = validate_model_id(model, allow_env_default=False)
    v_meta = resolve_verified_model(
        chosen_model,
        verified_model=verified_model,
        model_catalog=model_catalog,
        allow_live_catalog=allow_live_catalog,
    )
    pricing_check = ModelPricing.from_openrouter_pricing(v_meta.get("pricing"), source="verified_catalog")
    if not pricing_check.is_valid:
        raise BudgetExceededError(
            f"Verified model {chosen_model!r} has missing or invalid pricing; refusing unpriced live execution."
        )
    if budget_guard is None:
        raise BudgetExceededError(
            "BudgetGuard with positive USD cap and pricing is mandatory before calling chat_completion."
        )
    budget_guard.validate_configured()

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
    attempt_records: List[Dict[str, Any]] = []
    aliases = [v_meta.get("canonical_slug"), v_meta.get("model_version")]

    for idx, payload in enumerate(attempts):
        # Invariant: NEVER change payload["model"] across retry attempts.
        payload["model"] = chosen_model
        remaining = (deadline - time.time()) if deadline else 60.0
        if remaining <= 3.0:
            raise LLMError(f"Deadline exceeded before attempt {idx + 1} for model {chosen_model}")

        # Enforce BudgetGuard & max_requests on EVERY individual HTTP attempt (never bypassed on retries!).
        est_usd = budget_guard.check_before_request(
            payload["messages"],
            tools=payload.get("tools"),
            max_output_tokens=max_tokens,
        )
        req_timeout = min(65.0, max(5.0, remaining - 2.0))
        try:
            resp = _post_json(url, headers, payload, timeout=req_timeout)
            validated_resp_model = validate_response_model(chosen_model, resp, allowed_aliases=aliases)
            rec_u = budget_guard.record_response(resp if isinstance(resp, dict) else None, est_usd)
            attempt_records.append(rec_u)
            if isinstance(resp, dict):
                resp["_http_attempts"] = idx + 1
                resp["_requested_model"] = chosen_model
                resp["_validated_model"] = validated_resp_model
                resp["_managed_by_budget_guard"] = True
                resp["_budget_attempt_records"] = attempt_records
            return resp
        except (ModelConfigError, BudgetExceededError):
            raise
        except urllib.error.HTTPError as e:
            attempt_records.append(budget_guard.record_response(None, est_usd))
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
            attempt_records.append(budget_guard.record_response(None, est_usd))
            last_err = LLMError(f"{type(e).__name__} on {chosen_model}: {redact_secrets(str(e))}")
            if idx + 1 < len(attempts):
                time.sleep(min(1.5 * (idx + 1), max(0.0, (deadline - time.time()) - 5.0) if deadline else 1.5))

    raise last_err or LLMError(f"Unknown OpenRouter failure for model {chosen_model}")
