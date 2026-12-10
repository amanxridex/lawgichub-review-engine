"""Pure-stdlib OpenRouter JSON client with strict provider routing, verification & privacy guard."""
from __future__ import annotations

import json
import os
import random
import re
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

DEFAULT_MODEL = "openai/gpt-5.6-luna"
DEFAULT_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_PROVIDER_ORDER: Tuple[str, ...] = ("amazon-bedrock",)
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
    provider: str = ""
    response_id: str = ""
    finish_reason: str = ""


def _provider_matches(returned: str, allowed_order: Sequence[str]) -> bool:
    """Verify returned OpenRouter provider string matches an allowed provider slug."""
    norm = re.sub(r"[^a-z0-9]+", "", (returned or "").lower())
    if not norm:
        return False
    for slug in allowed_order:
        sn = re.sub(r"[^a-z0-9]+", "", (slug or "").lower())
        if sn and (norm == sn or sn in norm or norm in sn):
            return True
    return False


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
        provider_order: Optional[Sequence[str]] = None,
        allow_fallbacks: Optional[bool] = None,
    ) -> None:
        self.api_key = (api_key if api_key is not None else os.environ.get("OPENROUTER_API_KEY", "")).strip()
        self.base_url = (base_url or os.environ.get("OPENROUTER_BASE_URL") or DEFAULT_BASE_URL).strip().rstrip("/")
        self.model = (model or os.environ.get("FACT_READER_MODEL") or DEFAULT_MODEL).strip()
        self.reasoning_effort = reasoning_effort
        self._transport = transport
        if provider_order is not None:
            self.provider_order: Tuple[str, ...] = tuple(str(p).strip() for p in provider_order if str(p).strip())
        else:
            env_order = os.environ.get("FACT_READER_PROVIDER_ORDER", "").strip()
            self.provider_order = (
                tuple(p.strip() for p in env_order.split(",") if p.strip())
                if env_order
                else DEFAULT_PROVIDER_ORDER
            )
        if allow_fallbacks is not None:
            self.allow_fallbacks = bool(allow_fallbacks)
        else:
            env_fb = os.environ.get("FACT_READER_ALLOW_FALLBACKS", "").strip().lower()
            self.allow_fallbacks = env_fb in ("1", "true", "yes")
        self._lock = threading.Lock()
        self.request_log: List[Dict[str, Any]] = []

    def _record_request(self, entry: Dict[str, Any]) -> None:
        with self._lock:
            self.request_log.append(entry)

    def call_json(
        self,
        system_prompt: str,
        user_prompt: str,
        max_tokens: Optional[int] = None,
        deadline_ts: Optional[float] = None,
        call_label: str = "",
        reasoning_effort: Optional[str] = None,
    ) -> LLMResult:
        t0 = time.perf_counter()
        if self._transport is None and not self.api_key:
            return LLMResult(data=None, error="missing OPENROUTER_API_KEY", elapsed_s=time.perf_counter() - t0)

        eff = reasoning_effort if reasoning_effort is not None else self.reasoning_effort
        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.0,
            "response_format": {"type": "json_object"},
            "provider": {
                "order": list(self.provider_order),
                "allow_fallbacks": self.allow_fallbacks,
                "data_collection": "deny",
            },
        }
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        if eff:
            payload["reasoning"] = {"effort": eff}

        last_err = "unknown error"
        for attempt in range(5):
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
                cost_reported = cost is not None
                if cost is None:
                    cost = (in_tok * DEFAULT_IN_USD_PER_M + out_tok * DEFAULT_OUT_USD_PER_M) / 1_000_000.0
                provider = str(resp.get("provider") or "")
                resp_id = str(resp.get("id") or "")
                choices = resp.get("choices") or []
                content = ""
                finish_reason = ""
                if choices and isinstance(choices[0], dict):
                    finish_reason = str(choices[0].get("finish_reason") or "")
                    msg = choices[0].get("message") or {}
                    content = str(msg.get("content") or "")
                elapsed = time.perf_counter() - t0
                # Enforce strict provider verification on live calls when fallbacks are disabled
                if self._transport is None and not self.allow_fallbacks and self.provider_order:
                    if not _provider_matches(provider, self.provider_order):
                        last_err = (
                            f"provider verification failed: got {provider!r}, "
                            f"expected {list(self.provider_order)}"
                        )
                        self._record_request(
                            {
                                "call": call_label,
                                "id": resp_id,
                                "provider": provider,
                                "finish_reason": finish_reason,
                                "usage": usage,
                                "cost_reported": cost_reported,
                                "seconds": round(elapsed, 3),
                                "valid_json": False,
                                "error": last_err,
                            }
                        )
                        break
                parsed = extract_json_object(content)
                self._record_request(
                    {
                        "call": call_label,
                        "id": resp_id,
                        "provider": provider,
                        "finish_reason": finish_reason,
                        "usage": usage,
                        "cost_reported": cost_reported,
                        "seconds": round(elapsed, 3),
                        "valid_json": parsed is not None,
                    }
                )
                if finish_reason == "length":
                    return LLMResult(
                        data=None,
                        prompt_tokens=in_tok,
                        completion_tokens=out_tok,
                        cost_usd=float(cost),
                        error="model reply truncated (finish_reason=length)",
                        elapsed_s=elapsed,
                        provider=provider,
                        response_id=resp_id,
                        finish_reason=finish_reason,
                    )
                if parsed is not None:
                    return LLMResult(
                        data=parsed,
                        prompt_tokens=in_tok,
                        completion_tokens=out_tok,
                        cost_usd=float(cost),
                        elapsed_s=elapsed,
                        provider=provider,
                        response_id=resp_id,
                        finish_reason=finish_reason,
                    )
                last_err = f"invalid JSON in model response (finish_reason={finish_reason!r})"
            except urllib.error.HTTPError as e:
                body = e.read().decode("utf-8", errors="ignore")
                last_err = f"HTTP {e.code}: {body[:200]}"
                if e.code == 400 and ("response_format" in payload or "reasoning" in payload):
                    # Retry without optional reasoning/response_format only; NEVER strip provider/data_collection guard!
                    if "reasoning" in body.lower():
                        payload.pop("reasoning", None)
                        continue
                    if "response_format" in body.lower():
                        payload.pop("response_format", None)
                        continue
                if e.code in (401, 403):
                    break
            except Exception as e:
                last_err = f"{type(e).__name__}: {e}"
            if attempt < 4:
                sleep_s = min(12.0, (1.2 * (2**attempt)) + random.uniform(0.3, 1.1))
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
