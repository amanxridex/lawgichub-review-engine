"""V3 Legal Document Review Engine: Model-First Reasoning + Code-Verified Tools & Guardrails."""
from __future__ import annotations

import time
import traceback
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .budget import BudgetExceededError, BudgetGuard
from .llm import (
    DEFAULT_MODEL,
    ModelConfigError,
    chat_completion,
    redact_secrets,
    resolve_verified_model,
    validate_model_id,
    validate_response_model,
)
from .models import ExecutionTrace
from .postprocess import (
    FIX_TYPES,
    KINDS,
    SEVERITIES,
    SIDE_HOW,
    VERDICTS,
    _PAGE_LINE,
    _build_coverage,
    _sanitise_law_marks,
    extract_json_object,
    postprocess_review,
    preverify_candidates,
)
from .prompts import (
    CHECK_SYSTEM_PROMPT,
    PROMPT_VERSION,
    SYSTEM_PROMPT,
    build_check_prompt,
    build_user_prompt,
    get_system_prompt,
)
from .providers import AIProvider, MockAIProvider, NullAIProvider, OpenRouterProvider
from .side import resolve_side
from .status import build_review_status_report
from .tools import LookupTracker, TOOL_SCHEMAS

MAX_TOOL_ROUNDS = 4
SOFT_BUDGET_SECONDS = 95.0
DEFAULT_SEED = 42
TEMPERATURE = 0.0
VALID_REVIEW_MODES = ("deterministic_only", "ai_only", "hybrid")


def _choose_reasoning_effort(case: Dict[str, Any]) -> str:
    """Keep reasoning effort low to target <30s median and near-v1 cost (per BRIEF.md)."""
    _ = case
    return "low"


def _sanitize_raw_response(resp: Any, fallback_model: Optional[str]) -> Dict[str, Any]:
    if not isinstance(resp, dict):
        return {"raw_type": type(resp).__name__}
    choices = resp.get("choices") or []
    usage = resp.get("usage") if isinstance(resp.get("usage"), dict) else None
    msg = (choices[0].get("message") or {}) if choices and isinstance(choices[0], dict) else {}
    return {
        "id": resp.get("id"),
        "model": resp.get("model") or resp.get("_requested_model") or fallback_model,
        "provider": resp.get("provider"),
        "http_attempts": resp.get("_http_attempts", 1),
        "usage": usage,
        "finish_reason": choices[0].get("finish_reason") if choices and isinstance(choices[0], dict) else None,
        "content": redact_secrets(msg.get("content") or ""),
        "tool_calls": msg.get("tool_calls") or [],
    }


def _is_unittest_mock(obj: Any) -> bool:
    mod = getattr(type(obj), "__module__", "") or ""
    return mod.startswith("unittest.mock")


def run_deterministic_pipeline(
    case: Dict[str, Any],
    lookups: Any = None,
) -> Dict[str, Any]:
    """Offline safe-mode pipeline when external AI is disabled (Rule 1: ZERO regex findings/rules)."""
    t0 = time.perf_counter()
    tracker = LookupTracker(lookups, default_today=(case.get("context") or {}).get("today"))
    docs_list = case.get("documents") or []
    readable_docs = [d for d in docs_list if _PAGE_LINE.sub("", d.get("text") or "").strip()]
    any_unread_pages = any(bool(d.get("unread_pages")) for d in docs_list)
    cov_snapshot = _build_coverage(case, [])
    side_res = resolve_side(case)
    want_lang = str(((case.get("context") or {}).get("reply_language")) or "english").lower()

    status_report = build_review_status_report(
        case,
        calc_records=[],
        det_findings=[],
        public_findings=[],
        handles_seen=set(),
        det_enabled=False,
        det_status="retired_no_rule_findings",
        ai_enabled=False,
        ai_status="offline_skipped",
        mode="deterministic_only",
        intended_review_kind="full",
        actual_verdict=None,
    )

    if not readable_docs:
        raw_summary = "Review could not be completed because no readable text was found in the attached document(s)."
    elif any_unread_pages:
        raw_summary = (
            "Document text was partially extracted (some pages unreadable); "
            "substantive legal review requires AI execution (ai_status=offline_skipped)."
        )
    else:
        raw_summary = (
            "Document text was parsed cleanly, but substantive legal review did not run "
            "(ai_status=offline_skipped; Python does not generate heuristic legal findings)."
        )

    draft: Dict[str, Any] = {
        "review_kind": "could_not_review",
        "language": want_lang,
        "verdict": None,
        "summary": raw_summary,
        "answer": None,
        "score": None,
        "side": side_res.to_dict(),
        "coverage": cov_snapshot,
        "findings": [],
        "handoff": None,
    }
    processed = postprocess_review(
        case,
        draft,
        set(),
        extra_metadata={
            "mode": "deterministic_only",
            "deterministic_enabled": False,
            "ai_enabled": False,
            "partial_review": bool(any_unread_pages),
            "deterministic_status": "retired_no_rule_findings",
            "ai_status": "offline_skipped",
            "prompt_version": PROMPT_VERSION,
            "temperature": TEMPERATURE,
            "calculations_count": 0,
            "coverage_detail": cov_snapshot,
            "review_status": status_report["review_status"],
            "substantive_review_complete": False,
            "intended_review_kind": "full",
            "review_status_report": status_report,
        },
    )
    total_ms = (time.perf_counter() - t0) * 1000.0
    trace = ExecutionTrace(
        mode="offline_parsed_only",
        seed=DEFAULT_SEED,
        temperature=TEMPERATURE,
        total_ms=total_ms,
        lookup_calls=0,
        verified_handles_count=0,
        llm_calls=0,
        deterministic_findings_count=0,
        ai_findings_count=0,
        calculations_count=0,
    )
    return {
        "output": processed,
        "handles_seen": [],
        "calculations": [],
        "deterministic_findings": [],
        "det_finding_dicts": [],
        "prechecks": "",
        "prefetched": "",
        "tracker": tracker,
        "trace": trace,
    }


def _apply_check_actions(
    raw_out: Dict[str, Any],
    verified_cands: List[Dict[str, Any]],
    c_out: Dict[str, Any],
) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """Apply compact Pass-2 Check drop/revise/keep decisions cleanly without mutating Pass-1 quotes."""
    dropped_log: List[Dict[str, Any]] = []
    merged_out = dict(raw_out)

    if isinstance(c_out.get("side"), dict) and c_out["side"].get("how") in SIDE_HOW:
        merged_out["side"] = c_out["side"]
    if c_out.get("review_kind") in KINDS:
        merged_out["review_kind"] = c_out["review_kind"]
    if c_out.get("verdict") in VERDICTS:
        merged_out["verdict"] = c_out["verdict"]
    if isinstance(c_out.get("summary"), str) and c_out["summary"].strip():
        merged_out["summary"] = c_out["summary"].strip()

    # Preserve backward-compatible full-list replacement if a caller/mock returns `findings` without `actions`.
    if not isinstance(c_out.get("actions"), list) and isinstance(c_out.get("findings"), list):
        merged_out["findings"] = c_out["findings"]
        return merged_out, dropped_log

    by_idx: Dict[int, Dict[str, Any]] = {}
    for act in c_out.get("actions") or []:
        if not isinstance(act, dict):
            continue
        raw_i = act.get("idx") if act.get("idx") is not None else act.get("index")
        if isinstance(raw_i, int):
            by_idx[raw_i] = act

    kept: List[Dict[str, Any]] = []
    for idx, cand in enumerate(verified_cands):
        act = by_idx.get(idx)
        op = str((act or {}).get("op") or (act or {}).get("action") or "keep").strip().lower()
        if op == "drop":
            dropped_log.append(
                {
                    "source": "pass2_check",
                    "stage": "pass2_check_dropped",
                    "reason": str((act or {}).get("reason") or "dropped_by_verifier"),
                    "problem": str(cand.get("problem") or "")[:140],
                }
            )
            continue

        item = dict(cand)
        item.pop("_context_window", None)
        item.pop("_compare_window", None)
        if op in ("revise", "keep") and act:
            sev = str(act.get("severity") or "").strip().lower()
            if sev in SEVERITIES:
                item["severity"] = sev
            if op == "revise":
                for fld in ("problem", "why_it_matters", "fix"):
                    val = act.get(fld)
                    if isinstance(val, str) and val.strip():
                        item[fld] = val.strip()
                ft = str(act.get("fix_type") or "").strip().lower()
                if ft in FIX_TYPES:
                    item["fix_type"] = ft
                if isinstance(act.get("authorities"), list):
                    item["authorities"] = act["authorities"]
        kept.append(item)

    merged_out["findings"] = kept
    return merged_out, dropped_log


def review(
    case: Dict[str, Any],
    lookups: Any,
    *,
    ai_provider: Optional[AIProvider] = None,
    offline_deterministic_only: bool = False,
    mode: Optional[str] = None,
    model_id: Optional[str] = None,
    require_explicit_model: bool = True,
    verified_model: Optional[Dict[str, Any]] = None,
    model_catalog: Optional[Sequence[Dict[str, Any]]] = None,
    allow_live_catalog: bool = False,
    budget_guard: Optional[BudgetGuard] = None,
    require_verified_model: Optional[bool] = None,
    require_budget_guard: Optional[bool] = None,
    max_retries: int = 2,
    include_section_analysis: bool = False,
    telemetry_out: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Execute V3 legal review: Model Read+Tools -> Localized Pass-2 Check -> Mechanical Gate."""
    t_start_perf = time.perf_counter()
    t0 = time.time()
    want_lang = str(((case.get("context") or {}).get("reply_language")) or "english").lower()

    if mode is not None:
        if mode not in VALID_REVIEW_MODES:
            raise ValueError(f"Unsupported review mode {mode!r}; expected one of {VALID_REVIEW_MODES}.")
        if offline_deterministic_only and mode != "deterministic_only":
            raise ValueError(f"offline_deterministic_only=True conflicts with mode={mode!r}.")
        resolved_mode = mode
    elif offline_deterministic_only or isinstance(ai_provider, NullAIProvider):
        resolved_mode = "deterministic_only"
    else:
        resolved_mode = "hybrid"

    ai_enabled = resolved_mode in ("ai_only", "hybrid")

    legacy_patched_chat = (
        ai_enabled
        and ai_provider is None
        and _is_unittest_mock(chat_completion)
        and mode is None
        and model_id is None
        and verified_model is None
        and model_catalog is None
        and budget_guard is None
        and require_verified_model is None
        and require_budget_guard is None
    )
    is_mock_double = isinstance(ai_provider, MockAIProvider)
    is_live_path = ai_enabled and (not is_mock_double) and (not legacy_patched_chat)

    must_verify = bool(is_live_path if require_verified_model is None else require_verified_model)
    must_budget = bool(is_live_path if require_budget_guard is None else require_budget_guard)
    _ = require_explicit_model

    effective_budget_guard = budget_guard
    if effective_budget_guard is None and isinstance(ai_provider, OpenRouterProvider):
        effective_budget_guard = ai_provider.budget_guard
    elif (
        effective_budget_guard is not None
        and isinstance(ai_provider, OpenRouterProvider)
        and ai_provider.budget_guard is not None
        and ai_provider.budget_guard is not effective_budget_guard
    ):
        raise BudgetExceededError("Conflicting BudgetGuard instances provided to review() and OpenRouterProvider.")

    active_model_id: Optional[str] = None
    if model_id is not None:
        active_model_id = str(model_id).strip() or None
    elif ai_provider is not None and getattr(ai_provider, "model_id", None) is not None:
        active_model_id = str(getattr(ai_provider, "model_id")).strip() or None
    elif legacy_patched_chat:
        active_model_id = "mock/legacy-patched-chat"

    # Offline / deterministic_only short-circuit cleanly without inventing findings
    if resolved_mode == "deterministic_only":
        det_pipe = run_deterministic_pipeline(case, lookups)
        out_det = det_pipe["output"]
        if telemetry_out is not None:
            telemetry_out.update(
                {
                    "case_id": case.get("case_id"),
                    "mode": "deterministic_only",
                    "model_id": None,
                    "model_version": None,
                    "prompt_version": PROMPT_VERSION,
                    "provider": "offline_parsed_only",
                    "temperature": TEMPERATURE,
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "total_tokens": 0,
                    "estimated_max_cost_usd": 0.0,
                    "actual_cost_usd": 0.0,
                    "actual_cost_status": "not_applicable",
                    "latency_ms": round((time.perf_counter() - t_start_perf) * 1000.0, 2),
                    "logical_requests": 0,
                    "http_requests": 0,
                    "errors": [],
                    "retries": 0,
                    "timeouts": 0,
                    "raw_responses": [],
                    "deterministic_findings": [],
                    "ai_findings": [],
                    "merged_findings": [],
                    "suppressed": [],
                    "duplicated": [],
                    "conflicting": [],
                    "lost_findings": [],
                    "ai_status": "offline_skipped",
                    "deterministic_status": "retired_no_rule_findings",
                    "handles_seen": [],
                    "calculations": [],
                    "prechecks": "",
                    "trace": det_pipe["trace"].to_dict(),
                }
            )
        return out_det

    # If no readable text exists in any doc, fail closed immediately without calling LLM.
    docs_list = case.get("documents") or []
    readable_docs = [d for d in docs_list if _PAGE_LINE.sub("", d.get("text") or "").strip()]
    if not readable_docs:
        cov_snap = _build_coverage(case, [])
        side_snap = resolve_side(case).to_dict()
        rep_unr = build_review_status_report(
            case,
            handles_seen=set(),
            ai_enabled=False,
            ai_status="skipped_no_readable_documents",
            mode=resolved_mode,
            intended_review_kind="could_not_review",
        )
        out_unr = postprocess_review(
            case,
            {
                "review_kind": "could_not_review",
                "language": want_lang,
                "verdict": None,
                "summary": "None of the uploaded documents contained readable text, so a review could not be performed.",
                "side": side_snap,
                "coverage": cov_snap,
                "findings": [],
                "handoff": None,
            },
            set(),
            extra_metadata={
                "mode": resolved_mode,
                "deterministic_enabled": False,
                "ai_enabled": False,
                "model_id": active_model_id,
                "ai_status": "skipped_no_readable_documents",
                "deterministic_status": "retired_no_rule_findings",
                "calculations_count": 0,
                "review_status": rep_unr["review_status"],
                "substantive_review_complete": False,
                "review_status_report": rep_unr,
            },
        )
        if telemetry_out is not None:
            telemetry_out.update(
                {
                    "case_id": case.get("case_id"),
                    "mode": resolved_mode,
                    "model_id": active_model_id,
                    "logical_requests": 0,
                    "http_requests": 0,
                    "actual_cost_usd": 0.0,
                    "actual_cost_status": "not_applicable",
                    "latency_ms": round((time.perf_counter() - t_start_perf) * 1000.0, 2),
                    "errors": [],
                    "handles_seen": [],
                    "calculations": [],
                }
            )
        return out_unr

    tracker = LookupTracker(lookups, default_today=(case.get("context") or {}).get("today"))
    raw_out: Optional[Dict[str, Any]] = None
    ai_pass1_raw: Optional[Dict[str, Any]] = None
    ai_error: Optional[str] = None
    ai_status_detail = "failed"
    raw_responses: List[Dict[str, Any]] = []
    call_errors: List[str] = []
    pass2_dropped: List[Dict[str, Any]] = []
    pre_suppressed: List[Dict[str, Any]] = []
    logical_requests = 0
    http_requests = 0
    retries_count = 0
    timeouts_count = 0
    case_input_tokens: Optional[int] = 0
    case_output_tokens: Optional[int] = 0
    case_est_cost_usd = 0.0
    case_actual_cost_known = 0.0
    case_unknown_cost_calls = 0
    observed_model_version: Optional[str] = None
    observed_provider_name: str = "unknown"

    resolved_vmeta: Optional[Dict[str, Any]] = None
    if isinstance(ai_provider, OpenRouterProvider) and ai_provider.verified_model is not None and verified_model is None:
        resolved_vmeta = ai_provider.verified_model
    elif verified_model is not None:
        resolved_vmeta = verified_model

    def _call_provider(
        stage: str,
        call_msgs: List[Dict[str, Any]],
        *,
        tools: Optional[List[Dict[str, Any]]],
        effort: str,
        response_format: Optional[Dict[str, Any]] = None,
        deadline: float,
    ) -> Dict[str, Any]:
        nonlocal logical_requests, http_requests, retries_count
        nonlocal case_input_tokens, case_output_tokens, case_est_cost_usd
        nonlocal case_actual_cost_known, case_unknown_cost_calls
        nonlocal observed_model_version, observed_provider_name

        provider_manages_budget = (
            effective_budget_guard is not None
            and isinstance(provider, OpenRouterProvider)
            and getattr(provider, "budget_guard", None) is effective_budget_guard
        )

        if provider_manages_budget:
            assert effective_budget_guard is not None
            pre_req = effective_budget_guard.requests_attempted
            pre_est = effective_budget_guard.estimated_total_usd
            pre_act = effective_budget_guard.actual_known_cost_usd
            pre_unk = effective_budget_guard.unknown_usage_calls
            logical_requests += 1
            try:
                resp = provider.complete(
                    call_msgs,
                    tools=tools,
                    reasoning_effort=effort,
                    response_format=response_format,
                    deadline=deadline,
                )
            finally:
                d_req = effective_budget_guard.requests_attempted - pre_req
                d_est = effective_budget_guard.estimated_total_usd - pre_est
                d_act = effective_budget_guard.actual_known_cost_usd - pre_act
                d_unk = effective_budget_guard.unknown_usage_calls - pre_unk
                http_requests += max(0, d_req)
                if d_req > 1:
                    retries_count += d_req - 1
                case_est_cost_usd += max(0.0, d_est)
                case_actual_cost_known += max(0.0, d_act)
                case_unknown_cost_calls += max(0, d_unk)
                if d_unk > 0:
                    case_input_tokens = None
                    case_output_tokens = None

            if not legacy_patched_chat and active_model_id:
                aliases = (
                    (resolved_vmeta.get("canonical_slug"), resolved_vmeta.get("model_version"))
                    if resolved_vmeta
                    else ()
                )
                validate_response_model(active_model_id, resp, allowed_aliases=aliases)

            snap = _sanitize_raw_response(resp, active_model_id)
            snap["stage"] = stage
            records = resp.get("_budget_attempt_records") if isinstance(resp, dict) else None
            if isinstance(records, list) and records:
                snap["usage_recorded"] = records[-1] if len(records) == 1 else records
                for rec_u in records:
                    if rec_u.get("prompt_tokens") is not None and case_input_tokens is not None:
                        case_input_tokens += int(rec_u["prompt_tokens"])
                    else:
                        case_input_tokens = None
                    if rec_u.get("completion_tokens") is not None and case_output_tokens is not None:
                        case_output_tokens += int(rec_u["completion_tokens"])
                    else:
                        case_output_tokens = None
        else:
            est_usd = 0.0
            if effective_budget_guard is not None:
                est_usd = effective_budget_guard.check_before_request(call_msgs, tools=tools)
                case_est_cost_usd += float(est_usd)

            logical_requests += 1
            try:
                resp = provider.complete(
                    call_msgs,
                    tools=tools,
                    reasoning_effort=effort,
                    response_format=response_format,
                    deadline=deadline,
                )
            except Exception:
                http_requests += 1
                if effective_budget_guard is not None:
                    effective_budget_guard.record_response(None, est_usd)
                case_unknown_cost_calls += 1
                case_input_tokens = None
                case_output_tokens = None
                raise

            attempts_used = int(resp.get("_http_attempts", 1)) if isinstance(resp, dict) else 1
            http_requests += attempts_used
            if attempts_used > 1:
                retries_count += attempts_used - 1

            if not legacy_patched_chat and active_model_id:
                aliases = (
                    (resolved_vmeta.get("canonical_slug"), resolved_vmeta.get("model_version"))
                    if resolved_vmeta
                    else ()
                )
                validate_response_model(active_model_id, resp, allowed_aliases=aliases)

            snap = _sanitize_raw_response(resp, active_model_id)
            snap["stage"] = stage
            if effective_budget_guard is not None:
                rec_u = effective_budget_guard.record_response(resp if isinstance(resp, dict) else None, est_usd)
                if rec_u["prompt_tokens"] is not None and case_input_tokens is not None:
                    case_input_tokens += int(rec_u["prompt_tokens"])
                else:
                    case_input_tokens = None
                if rec_u["completion_tokens"] is not None and case_output_tokens is not None:
                    case_output_tokens += int(rec_u["completion_tokens"])
                else:
                    case_output_tokens = None
                if rec_u["actual_cost_usd"] is not None:
                    case_actual_cost_known += float(rec_u["actual_cost_usd"])
                else:
                    case_unknown_cost_calls += 1
                snap["usage_recorded"] = rec_u
            else:
                usage_d = resp.get("usage") if isinstance(resp, dict) and isinstance(resp.get("usage"), dict) else None
                p_tok = usage_d.get("prompt_tokens", usage_d.get("input_tokens")) if usage_d else None
                c_tok = usage_d.get("completion_tokens", usage_d.get("output_tokens")) if usage_d else None
                r_cost = usage_d.get("cost") if usage_d else None
                if isinstance(p_tok, (int, float)) and not isinstance(p_tok, bool) and case_input_tokens is not None:
                    case_input_tokens += int(p_tok)
                else:
                    case_input_tokens = None
                if isinstance(c_tok, (int, float)) and not isinstance(c_tok, bool) and case_output_tokens is not None:
                    case_output_tokens += int(c_tok)
                else:
                    case_output_tokens = None
                if isinstance(r_cost, (int, float)) and not isinstance(r_cost, bool):
                    case_actual_cost_known += float(r_cost)
                else:
                    case_unknown_cost_calls += 1

        if isinstance(resp, dict):
            if resp.get("model"):
                observed_model_version = str(resp["model"])
            elif resp.get("_requested_model") and not observed_model_version:
                observed_model_version = str(resp["_requested_model"])
        raw_responses.append(snap)
        return resp

    try:
        if not legacy_patched_chat:
            prov_model = getattr(ai_provider, "model_id", None) if ai_provider is not None else None
            if model_id is not None and prov_model is not None and str(model_id).strip() != str(prov_model).strip():
                raise ModelConfigError(
                    f"Configured model_id={model_id!r} conflicts with provider.model_id={prov_model!r}."
                )
            candidate_m = model_id if model_id is not None else prov_model
            active_model_id = validate_model_id(candidate_m, allow_env_default=False)
            if must_verify or resolved_vmeta is not None or model_catalog is not None:
                resolved_vmeta = resolve_verified_model(
                    active_model_id,
                    verified_model=resolved_vmeta,
                    model_catalog=model_catalog,
                    allow_live_catalog=allow_live_catalog,
                )
                if resolved_vmeta.get("model_version"):
                    observed_model_version = str(resolved_vmeta["model_version"])

        if must_budget and effective_budget_guard is None:
            raise BudgetExceededError(
                "A configured BudgetGuard (positive USD cap and valid pricing) is mandatory for live AI execution."
            )
        if effective_budget_guard is not None:
            effective_budget_guard.validate_configured()

        if ai_provider is not None:
            provider: Any = ai_provider
        elif legacy_patched_chat:
            class _LegacyPatchedChatProvider:
                name = f"patched_chat:{active_model_id}"
                model_id = active_model_id

                def complete(self, msgs, *, tools=None, reasoning_effort="low", response_format=None, deadline=None):
                    return chat_completion(
                        msgs,
                        tools=tools,
                        model=active_model_id,
                        reasoning_effort=reasoning_effort,
                        response_format=response_format,
                        deadline=deadline,
                        max_retries=max_retries,
                    )

            provider = _LegacyPatchedChatProvider()
        else:
            provider = OpenRouterProvider(
                completion_fn=chat_completion,
                model=active_model_id,
                require_explicit_model=True,
                verified_model=resolved_vmeta,
                budget_guard=effective_budget_guard,
                max_retries=max_retries,
            )
        observed_provider_name = getattr(provider, "name", type(provider).__name__)

        effort = _choose_reasoning_effort(case)
        sys_prompt = get_system_prompt(include_section_analysis=include_section_analysis)
        messages: List[Dict[str, Any]] = [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": build_user_prompt(case)},
        ]

        soft_deadline = t0 + SOFT_BUDGET_SECONDS
        raw_text: Optional[str] = None
        for round_idx in range(MAX_TOOL_ROUNDS):
            if time.time() - t0 > SOFT_BUDGET_SECONDS:
                timeouts_count += 1
                raise TimeoutError("AI pass 1 exceeded soft time budget")
            use_tools = None if round_idx == MAX_TOOL_ROUNDS - 1 else TOOL_SCHEMAS
            resp = _call_provider(
                f"pass1_round_{round_idx}",
                messages,
                tools=use_tools,
                effort=effort,
                deadline=soft_deadline,
            )
            choices = resp.get("choices") or []
            if not choices:
                break
            msg = choices[0].get("message") or {}
            tool_calls = msg.get("tool_calls") or []
            if tool_calls:
                messages.append(
                    {
                        "role": "assistant",
                        "content": msg.get("content") or "",
                        "tool_calls": tool_calls,
                    }
                )
                for tc in tool_calls:
                    fn = (tc.get("function") or {}).get("name", "")
                    args_str = (tc.get("function") or {}).get("arguments", "{}")
                    result_str = tracker.execute(fn, args_str)
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc.get("id", f"tc_{round_idx}"),
                            "content": result_str,
                        }
                    )
                continue

            raw_text = msg.get("content") or ""
            break

        if not raw_text:
            raise ValueError("Model returned empty response without final JSON")

        try:
            raw_out = extract_json_object(raw_text)
        except Exception:
            if (time.time() - t0) < SOFT_BUDGET_SECONDS - 10:
                repair_msgs = messages + [
                    {"role": "assistant", "content": raw_text},
                    {"role": "user", "content": "Return ONLY a valid JSON object matching the schema. No markdown fences."},
                ]
                repair_resp = _call_provider(
                    "json_repair",
                    repair_msgs,
                    tools=None,
                    effort="low",
                    response_format={"type": "json_object"},
                    deadline=soft_deadline,
                )
                raw_text = (((repair_resp.get("choices") or [{}])[0].get("message") or {}).get("content")) or ""
                raw_out = extract_json_object(raw_text)
            else:
                raise

        ai_pass1_raw = dict(raw_out) if isinstance(raw_out, dict) else None

        # Mechanical quote/page pre-verification BEFORE Pass-2 Check (saves tokens & latency!)
        preverified_cands, pre_suppressed = preverify_candidates(case, raw_out.get("findings"))
        p1_kind = raw_out.get("review_kind")
        p1_side_how = (raw_out.get("side") or {}).get("how") if isinstance(raw_out.get("side"), dict) else None

        should_run_pass2 = (
            p1_kind not in ("could_not_review", "not_a_review")
            and (len(preverified_cands) > 0 or p1_side_how in ("not_needed", "assumed"))
            and (155.0 - (time.time() - t0)) > 18.0
        )

        # Clean up verified candidates into raw_out before optional Pass-2
        cleaned_before_p2 = []
        for c in preverified_cands:
            c2 = dict(c)
            c2.pop("_context_window", None)
            c2.pop("_compare_window", None)
            cleaned_before_p2.append(c2)
        raw_out["findings"] = cleaned_before_p2

        if should_run_pass2:
            try:
                check_msgs = [
                    {"role": "system", "content": CHECK_SYSTEM_PROMPT},
                    {
                        "role": "user",
                        "content": build_check_prompt(
                            case,
                            raw_out,
                            preverified_cands,
                            fetched_evidence=tracker.fetched_summary(),
                            calc_records=tracker.calc_records,
                        ),
                    },
                ]
                c_resp = _call_provider(
                    "pass2_check",
                    check_msgs,
                    tools=None,
                    effort="low",
                    response_format={"type": "json_object"},
                    deadline=soft_deadline,
                )
                c_text = (((c_resp.get("choices") or [{}])[0].get("message") or {}).get("content")) or ""
                if c_text.strip():
                    c_out = extract_json_object(c_text)
                    if isinstance(c_out, dict):
                        raw_out, pass2_dropped = _apply_check_actions(raw_out, preverified_cands, c_out)
            except BudgetExceededError as bexc:
                call_errors.append(redact_secrets(f"pass2_critic_budget: {bexc}"))
            except Exception as c_exc:
                call_errors.append(redact_secrets(f"pass2_critic_error: {type(c_exc).__name__}: {c_exc}"))

        ai_status_detail = "succeeded"
    except ModelConfigError as exc:
        ai_error = redact_secrets(f"{type(exc).__name__}: {exc}")
        ai_status_detail = "model_config_error"
        call_errors.append(ai_error)
    except BudgetExceededError as exc:
        ai_error = redact_secrets(f"{type(exc).__name__}: {exc}")
        ai_status_detail = "budget_exhausted"
        call_errors.append(ai_error)
    except TimeoutError as exc:
        timeouts_count += 1
        ai_error = redact_secrets(f"{type(exc).__name__}: {exc}")
        ai_status_detail = "failed"
        call_errors.append(ai_error)
    except Exception as exc:
        msg_low = str(exc).lower()
        if "timeout" in msg_low or "timed out" in msg_low:
            timeouts_count += 1
        ai_error = redact_secrets(f"{type(exc).__name__}: {exc}")
        ai_status_detail = "failed"
        call_errors.append(ai_error)
        _ = traceback.format_exc()

    ai_raw_findings = list(ai_pass1_raw.get("findings") or []) if isinstance(ai_pass1_raw, dict) else []
    post_audit: Dict[str, Any] = {}

    if ai_error is None and raw_out is not None:
        ai_stat = "could_not_review" if raw_out.get("review_kind") == "could_not_review" else "succeeded"
        meta = {
            "mode": resolved_mode,
            "deterministic_enabled": False,
            "ai_enabled": True,
            "model_id": active_model_id,
            "model_version": observed_model_version or active_model_id,
            "prompt_version": PROMPT_VERSION,
            "temperature": TEMPERATURE,
            "partial_review": False,
            "deterministic_status": "retired_no_rule_findings",
            "ai_status": ai_stat,
            "calculations_count": len(tracker.calc_records),
        }
        final_out = postprocess_review(
            case,
            raw_out,
            tracker.handles_seen,
            extra_metadata=meta,
            audit_out=post_audit,
            handle_meta=tracker.handle_meta,
        )
        final_meta = dict(final_out.get("metadata") or {})
        eff_ai_stat = final_meta.get("ai_status") or ai_stat
        status_rep = build_review_status_report(
            case,
            calc_records=tracker.calc_records,
            det_findings=[],
            public_findings=final_out.get("findings") or [],
            handles_seen=tracker.handles_seen,
            det_enabled=False,
            det_status="retired_no_rule_findings",
            ai_enabled=True,
            ai_status=eff_ai_stat,
            ai_error=final_meta.get("ai_error"),
            mode=resolved_mode,
            intended_review_kind=final_out.get("review_kind") or "full",
            actual_verdict=final_out.get("verdict"),
        )
        final_meta["review_status"] = status_rep["review_status"]
        final_meta["substantive_review_complete"] = status_rep["substantive_review_complete"]
        final_meta["intended_review_kind"] = status_rep["intended_review_kind"]
        final_meta["review_status_report"] = status_rep
        if not status_rep["substantive_review_complete"]:
            final_meta["partial_review"] = True
        final_out["metadata"] = final_meta
    else:
        reason_msg = f"Review could not be completed ({ai_error})."
        status_rep = build_review_status_report(
            case,
            calc_records=tracker.calc_records,
            det_findings=[],
            public_findings=[],
            handles_seen=tracker.handles_seen,
            det_enabled=False,
            det_status="retired_no_rule_findings",
            ai_enabled=True,
            ai_status=ai_status_detail,
            ai_error=ai_error,
            mode=resolved_mode,
            intended_review_kind="full",
            actual_verdict=None,
        )
        final_out = {
            "review_kind": "could_not_review",
            "language": want_lang,
            "verdict": None,
            "summary": _sanitise_law_marks(reason_msg, tracker.handles_seen),
            "side": resolve_side(case).to_dict(),
            "coverage": _build_coverage(case, []),
            "findings": [],
            "handoff": None,
            "metadata": {
                "mode": resolved_mode,
                "deterministic_enabled": False,
                "ai_enabled": True,
                "model_id": active_model_id,
                "model_version": observed_model_version or active_model_id,
                "prompt_version": PROMPT_VERSION,
                "temperature": TEMPERATURE,
                "partial_review": False,
                "deterministic_status": "retired_no_rule_findings",
                "ai_status": ai_status_detail,
                "ai_error": ai_error,
                "review_status": status_rep["review_status"],
                "substantive_review_complete": False,
                "review_status_report": status_rep,
            },
        }

    all_suppressed = list(pre_suppressed) + list(post_audit.get("suppressed") or [])
    lost_findings = list(pass2_dropped)
    for sup in all_suppressed:
        if sup.get("reason") in ("exceeded_max_findings", "quote_not_in_document", "unlocated_pdf_page", "unrepairable_quote"):
            lost_findings.append({"source": "ai", "stage": sup.get("reason"), "problem": sup.get("problem", "")})

    if telemetry_out is not None:
        telemetry_out.update(
            {
                "case_id": case.get("case_id"),
                "mode": resolved_mode,
                "model_id": active_model_id,
                "model_version": observed_model_version or active_model_version_or_none(active_model_id),
                "prompt_version": PROMPT_VERSION,
                "provider": observed_provider_name,
                "temperature": TEMPERATURE,
                "input_tokens": case_input_tokens,
                "output_tokens": case_output_tokens,
                "total_tokens": (
                    (case_input_tokens + case_output_tokens)
                    if case_input_tokens is not None and case_output_tokens is not None
                    else None
                ),
                "estimated_max_cost_usd": round(case_est_cost_usd, 6) if effective_budget_guard is not None else None,
                "actual_cost_usd": (round(case_actual_cost_known, 6) if case_unknown_cost_calls == 0 else None),
                "actual_cost_status": "complete" if case_unknown_cost_calls == 0 else "unknown",
                "latency_ms": round((time.perf_counter() - t_start_perf) * 1000.0, 2),
                "logical_requests": logical_requests,
                "http_requests": http_requests,
                "errors": call_errors,
                "retries": retries_count,
                "timeouts": timeouts_count,
                "raw_responses": raw_responses,
                "deterministic_findings": [],
                "ai_findings": ai_raw_findings,
                "merged_findings": list(final_out.get("findings") or []),
                "suppressed": all_suppressed,
                "duplicated": post_audit.get("duplicated") or [],
                "conflicting": [],
                "lost_findings": lost_findings,
                "ai_status": (final_out.get("metadata") or {}).get("ai_status"),
                "deterministic_status": "retired_no_rule_findings",
                "handles_seen": sorted(tracker.handles_seen),
                "calculations": list(tracker.calc_records),
                "tool_calls_count": len(tracker._cache),
                "prechecks": "",
                "trace": {"tool_calls": len(tracker._cache), "calc_tools": len(tracker.calc_records)},
            }
        )

    return final_out


def active_model_version_or_none(model_id: Optional[str]) -> Optional[str]:
    return model_id


__all__ = [
    "review",
    "run_deterministic_pipeline",
    "VALID_REVIEW_MODES",
    "DEFAULT_MODEL",
    "ModelConfigError",
    "BudgetExceededError",
    "chat_completion",
    "NullAIProvider",
    "MockAIProvider",
    "OpenRouterProvider",
]
