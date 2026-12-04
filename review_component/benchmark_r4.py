"""Round 4 evaluation harness: strict mode isolation, model/budget guards, and complete logging.

Supports `deterministic_only`, `ai_only`, and `hybrid` modes across offline (`NullAIProvider` / `MockAIProvider`)
and future explicitly-approved OpenRouter runs without ever sharing answer keys with prompts or spending without cap.
"""
from __future__ import annotations

import copy
import glob
import json
import math
import os
import statistics
import time
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from . import MAX_TOOL_ROUNDS, TEMPERATURE, review
from .budget import BudgetExceededError, BudgetGuard, ModelPricing, estimate_message_tokens
from .llm import (
    ModelConfigError,
    chat_completion,
    redact_secrets,
    validate_model_id,
    verify_model_availability,
)
from .postprocess import normalise
from .prompts import CRITIC_SYSTEM_PROMPT, PROMPT_VERSION, SYSTEM_PROMPT, build_user_prompt
from .providers import AIProvider, MockAIProvider, NullAIProvider, OpenRouterProvider

SEV_ORD = {"minor": 0, "important": 1, "critical": 2}
ALLOWED_MODES = ("deterministic_only", "ai_only", "hybrid")


def _quote_overlap(q1: str, q2: str) -> bool:
    n1, n2 = normalise(q1), normalise(q2)
    if not n1 or not n2:
        return False
    if n1 in n2 or n2 in n1:
        return True
    w1 = {w for w in n1.split() if len(w) > 3}
    w2 = {w for w in n2.split() if len(w) > 3}
    if not w1 or not w2:
        return False
    return len(w1 & w2) / min(len(w1), len(w2)) >= 0.45


def _semantic_overlap(f: Dict[str, Any], p: Dict[str, Any]) -> bool:
    f_text = normalise(f"{f.get('problem', '')} {f.get('why_it_matters', '')} {f.get('fix', '')}")
    p_text = normalise(f"{p.get('what', '')} {p.get('why', '')}")
    stop = {
        "that", "this", "with", "from", "under", "section", "which", "have",
        "been", "does", "should", "must", "only", "when", "into", "about", "there", "their",
    }
    fw = {w for w in f_text.split() if len(w) > 4 and w not in stop}
    pw = {w for w in p_text.split() if len(w) > 4 and w not in stop}
    if len(pw) < 4 or len(fw) < 4:
        return False
    shared = fw & pw
    return len(shared) >= 4 and (len(shared) / min(len(fw), len(pw))) >= 0.40


def score_review_against_key(cid: str, out: Dict[str, Any], key: Dict[str, Any]) -> Dict[str, Any]:
    """Score one normalized review dict against a benchmark answer key (offline scoring only)."""
    findings = out.get("findings") or []
    planted = key.get("planted") or []
    traps = key.get("traps") or []

    found_ids: List[str] = []
    exact = promo = demo = crit_to_imp = imp_to_crit = matched_sev = 0
    for p in planted:
        for f in findings:
            if f.get("document") == p.get("doc") and (
                _quote_overlap(f.get("quote", ""), p.get("quote", "")) or _semantic_overlap(f, p)
            ):
                found_ids.append(p["id"])
                fs = f.get("severity")
                ps = p.get("severity")
                if fs in SEV_ORD and ps in SEV_ORD:
                    matched_sev += 1
                    if fs == ps:
                        exact += 1
                    elif SEV_ORD[fs] > SEV_ORD[ps]:
                        promo += 1
                        if fs == "critical":
                            imp_to_crit += 1
                    else:
                        demo += 1
                        if ps == "critical" and fs == "important":
                            crit_to_imp += 1
                break

    trap_ids: List[str] = []
    for t in traps:
        if any(
            f.get("document") == t.get("doc") and _quote_overlap(f.get("quote", ""), t.get("quote", ""))
            for f in findings
        ):
            trap_ids.append(t["id"])

    kind_ok = out.get("review_kind") == key.get("review_kind")
    handoff_ok = (out.get("handoff") is not None) == (key.get("handoff") is not None)
    if key.get("handoff") and out.get("handoff"):
        handoff_ok = out["handoff"].get("wanted") == key["handoff"].get("wanted")

    side_key = key.get("side") or {}
    k_how = side_key.get("how_known")
    k_correct = (side_key.get("correct") or "").lower()
    o_how = (out.get("side") or {}).get("how")
    is_no_side = "no side" in k_correct or "no party" in k_correct
    if is_no_side:
        side_ok = o_how in ("not_needed", "assumed")
    elif k_how == "clear_from_document":
        side_ok = o_how == "from_document"
    elif k_how == "stated":
        side_ok = o_how == "stated"
    elif k_how == "unclear":
        side_ok = o_how in ("assumed", "not_needed")
    else:
        side_ok = False

    return {
        "case_id": cid,
        "kind_ok": kind_ok,
        "handoff_ok": handoff_ok,
        "side_ok": side_ok,
        "planted_found": len(found_ids),
        "planted_total": len(planted),
        "found_ids": found_ids,
        "traps_hit": len(trap_ids),
        "traps_total": len(traps),
        "trap_ids": trap_ids,
        "severity": {
            "matched": matched_sev,
            "exact": exact,
            "promo": promo,
            "demo": demo,
            "crit_to_imp": crit_to_imp,
            "imp_to_crit": imp_to_crit,
        },
    }


def _percentile(values: Sequence[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return float(ordered[idx])


def build_preflight_plan(
    cases: Sequence[Dict[str, Any]],
    *,
    modes: Sequence[str],
    repeats: int = 1,
    model_id: Optional[str] = None,
    max_budget_usd: Optional[float] = None,
    model_catalog: Optional[Sequence[Dict[str, Any]]] = None,
    pricing_override: Optional[ModelPricing] = None,
    max_output_tokens_per_call: int = 8192,
    allow_live_catalog: bool = False,
    api_key_present: Optional[bool] = None,
) -> Dict[str, Any]:
    """Compute strict pre-flight request, token, model, and dollar estimate before AI calls."""
    for m in modes:
        if m not in ALLOWED_MODES:
            raise ValueError(f"Unsupported mode {m!r}; expected {ALLOWED_MODES}.")
    needs_ai = any(m in ("ai_only", "hybrid") for m in modes)
    has_key = bool(os.environ.get("OPENROUTER_API_KEY", "").strip()) if api_key_present is None else bool(api_key_present)

    ai_modes_count = sum(1 for m in modes if m in ("ai_only", "hybrid"))
    max_calls_per_review = MAX_TOOL_ROUNDS + 2  # Pass-1 tool rounds + 1 JSON repair + 1 Pass-2 Critic
    max_requests = len(cases) * max(1, repeats) * ai_modes_count * max_calls_per_review

    init_prompt_tokens = 0
    for c in cases:
        msgs = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": build_user_prompt(c, include_deterministic_hints=False)},
        ]
        init_prompt_tokens += estimate_message_tokens(msgs)

    est_max_input_tokens = init_prompt_tokens * max(1, repeats) * ai_modes_count * max_calls_per_review
    est_max_output_tokens = max_requests * max_output_tokens_per_call

    verified_info: Optional[Dict[str, Any]] = None
    pricing: Optional[ModelPricing] = pricing_override

    if needs_ai:
        clean_model = validate_model_id(model_id, allow_env_default=False)
        verified_info = verify_model_availability(
            clean_model,
            model_catalog,
            allow_live_catalog=allow_live_catalog,
        )
        if pricing is None:
            pricing = ModelPricing.from_openrouter_pricing(verified_info.get("pricing"), source="verified_catalog")
        if max_budget_usd is None or not math.isfinite(max_budget_usd) or max_budget_usd <= 0.0:
            raise BudgetExceededError(
                "No positive USD budget configured for AI evaluation; stop and request approval before spending."
            )
        if not pricing.is_valid:
            raise BudgetExceededError(
                f"Model {clean_model!r} lacks valid prompt/completion pricing; unpriced requests cannot bypass budget guard."
            )
        est_max_cost_usd = (
            est_max_input_tokens * float(pricing.prompt_per_token or 0.0)
            + est_max_output_tokens * float(pricing.completion_per_token or 0.0)
            + max_requests * float(pricing.request_cost)
        )
        if est_max_cost_usd > float(max_budget_usd):
            raise BudgetExceededError(
                f"Worst-case estimated spend ${est_max_cost_usd:.4f} exceeds configured budget cap ${float(max_budget_usd):.4f}."
            )
    else:
        clean_model = None
        est_max_cost_usd = 0.0

    return {
        "cases_count": len(cases),
        "repeats": repeats,
        "modes": list(modes),
        "api_key_present": has_key,
        "model_id": clean_model,
        "model_verified": verified_info is not None,
        "verified_model": verified_info,
        "model_version": (verified_info or {}).get("model_version"),
        "max_requests": max_requests,
        "estimated_initial_input_tokens_per_pass": init_prompt_tokens,
        "estimated_max_input_tokens": est_max_input_tokens,
        "estimated_max_output_tokens": est_max_output_tokens,
        "pricing": pricing.to_dict() if pricing else None,
        "max_budget_usd": float(max_budget_usd) if max_budget_usd is not None else (0.0 if not needs_ai else None),
        "estimated_max_cost_usd": round(est_max_cost_usd, 6),
    }


def _aggregate_mode_repeat(case_rows: List[Dict[str, Any]], mode: str) -> Dict[str, Any]:
    latencies = [float(r["trace"]["latency_ms"]) for r in case_rows]
    emitted = sum(len(r["output"].get("findings") or []) for r in case_rows)
    prov_counts = {"both": 0, "ai": 0, "deterministic": 0}
    suppressed_n = duplicated_n = conflicting_n = lost_n = 0
    det_preserved_failures = 0
    crashes = malformed = timeouts = 0
    logical_reqs = http_reqs = retries_n = 0
    in_tok_total: Optional[int] = 0
    out_tok_total: Optional[int] = 0
    est_cost_total: Optional[float] = 0.0
    actual_cost_total: Optional[float] = 0.0

    validate_pass = kind_ok = handoff_ok = side_ok = 0
    planted_found = planted_total = traps_hit = traps_total = 0
    sev_agg = {"matched": 0, "exact": 0, "promo": 0, "demo": 0, "crit_to_imp": 0, "imp_to_crit": 0}

    for r in case_rows:
        out = r["output"]
        tr = r["trace"]
        sc = r.get("score")
        for f in out.get("findings") or []:
            p = f.get("provenance") or "ai"
            if p in prov_counts:
                prov_counts[p] += 1
        suppressed_n += len(tr.get("suppressed") or [])
        duplicated_n += len(tr.get("duplicated") or [])
        conflicting_n += len(tr.get("conflicting") or [])
        lost_n += len(tr.get("lost_findings") or [])
        if tr.get("deterministic_preserved_on_ai_failure"):
            det_preserved_failures += 1
        errs = tr.get("errors") or []
        if errs:
            crashes += 1
        if any("json" in str(e).lower() for e in errs):
            malformed += 1
        timeouts += int(tr.get("timeouts") or 0)
        logical_reqs += int(tr.get("logical_requests") or 0)
        http_reqs += int(tr.get("http_requests") or 0)
        retries_n += int(tr.get("retries") or 0)

        itok = tr.get("input_tokens")
        otok = tr.get("output_tokens")
        if itok is None or in_tok_total is None:
            in_tok_total = None
        else:
            in_tok_total += int(itok)
        if otok is None or out_tok_total is None:
            out_tok_total = None
        else:
            out_tok_total += int(otok)

        ec = tr.get("estimated_max_cost_usd")
        if ec is None or est_cost_total is None:
            est_cost_total = None
        else:
            est_cost_total += float(ec)

        ac = tr.get("actual_cost_usd")
        if ac is None or tr.get("actual_cost_status") == "unknown" or actual_cost_total is None:
            actual_cost_total = None
        else:
            actual_cost_total += float(ac)

        if r.get("validate_pass"):
            validate_pass += 1
        if sc:
            kind_ok += int(sc["kind_ok"])
            handoff_ok += int(sc["handoff_ok"])
            side_ok += int(sc["side_ok"])
            planted_found += sc["planted_found"]
            planted_total += sc["planted_total"]
            traps_hit += sc["traps_hit"]
            traps_total += sc["traps_total"]
            for k in sev_agg:
                sev_agg[k] += sc["severity"][k]

    n = max(1, len(case_rows))
    return {
        "mode": mode,
        "cases": len(case_rows),
        "validate_pass": validate_pass,
        "kind_exact": kind_ok,
        "handoff_exact": handoff_ok,
        "side_accurate": side_ok,
        "emitted_findings": emitted,
        "provenance_breakdown": prov_counts,
        "planted_found": planted_found,
        "planted_total": planted_total,
        "recall": round(planted_found / max(1, planted_total), 4) if planted_total else None,
        "precision": round(planted_found / max(1, emitted), 4) if emitted else (1.0 if planted_found == 0 else 0.0),
        "traps_hit": traps_hit,
        "traps_total": traps_total,
        "trap_rate": round(traps_hit / max(1, traps_total), 4) if traps_total else None,
        "severity": sev_agg,
        "crashes_or_errors": crashes,
        "malformed_outputs": malformed,
        "timeouts": timeouts,
        "logical_requests": logical_reqs,
        "http_requests": http_reqs,
        "retries": retries_n,
        "input_tokens": in_tok_total,
        "output_tokens": out_tok_total,
        "estimated_max_cost_usd": round(est_cost_total, 6) if est_cost_total is not None else None,
        "actual_cost_usd": round(actual_cost_total, 6) if actual_cost_total is not None else None,
        "suppressed_count": suppressed_n,
        "duplicated_count": duplicated_n,
        "conflicting_count": conflicting_n,
        "lost_count": lost_n,
        "deterministic_preserved_on_ai_failure": det_preserved_failures,
        "latency_ms": {
            "mean": round(statistics.mean(latencies), 2) if latencies else 0.0,
            "median": round(statistics.median(latencies), 2) if latencies else 0.0,
            "p95": round(_percentile(latencies, 95.0), 2) if latencies else 0.0,
            "max": round(max(latencies), 2) if latencies else 0.0,
        },
        "cost_per_case_usd": (round(actual_cost_total / n, 6) if actual_cost_total is not None else None),
    }


def run_round4_evaluation(
    cases: Sequence[Dict[str, Any]],
    lookups: Any,
    *,
    modes: Sequence[str] = ALLOWED_MODES,
    repeats: int = 1,
    out_dir: str,
    run_id: Optional[str] = None,
    ai_provider_factory: Optional[Callable[[str, int, Dict[str, Any]], AIProvider]] = None,
    validator_fn: Optional[Callable[[Dict[str, Any], Dict[str, Any], set], List[str]]] = None,
    keys_by_case_id: Optional[Dict[str, Dict[str, Any]]] = None,
    model_id: Optional[str] = None,
    model_catalog: Optional[Sequence[Dict[str, Any]]] = None,
    pricing: Optional[ModelPricing] = None,
    max_budget_usd: Optional[float] = None,
    max_requests: Optional[int] = None,
    allow_live_api: bool = False,
    max_retries: int = 2,
) -> Dict[str, Any]:
    """Execute isolated Round 4 evaluation passes with strict cost, model, and logging guarantees."""
    needs_ai = any(m in ("ai_only", "hybrid") for m in modes)
    if needs_ai and ai_provider_factory is None and not allow_live_api:
        raise RuntimeError(
            "Live external API calls are disabled (`allow_live_api=False`); pass an offline provider factory or explicit live approval."
        )
    if needs_ai and allow_live_api and not os.environ.get("OPENROUTER_API_KEY", "").strip():
        raise RuntimeError(
            "OPENROUTER_API_KEY environment variable is required when `allow_live_api=True`."
        )

    plan = build_preflight_plan(
        cases,
        modes=modes,
        repeats=repeats,
        model_id=model_id,
        max_budget_usd=max_budget_usd,
        model_catalog=model_catalog,
        pricing_override=pricing,
        allow_live_catalog=bool(allow_live_api and model_catalog is None),
        api_key_present=False if not allow_live_api else None,
    )
    resolved_pricing = pricing
    if needs_ai and resolved_pricing is None and plan["pricing"]:
        resolved_pricing = ModelPricing(
            prompt_per_token=plan["pricing"]["prompt_per_token"],
            completion_per_token=plan["pricing"]["completion_per_token"],
            request_cost=plan["pricing"]["request_cost"],
            source=plan["pricing"]["source"],
        )

    budget_guard = (
        BudgetGuard(
            max_budget_usd=max_budget_usd,
            pricing=resolved_pricing,
            max_requests=max_requests or plan["max_requests"],
        )
        if needs_ai
        else None
    )
    if budget_guard is not None:
        budget_guard.validate_configured()

    rid = run_id or datetime.now(timezone.utc).strftime("r4_%Y%m%dT%H%M%SZ")
    run_root = os.path.join(out_dir, rid)
    os.makedirs(run_root, exist_ok=True)

    mode_summaries: Dict[str, Any] = {}
    used_live_provider = False
    for m in modes:
        repeat_rows: List[Dict[str, Any]] = []
        for rep_idx in range(1, max(1, repeats) + 1):
            rep_dir = os.path.join(run_root, m, f"repeat_{rep_idx}")
            os.makedirs(rep_dir, exist_ok=True)
            case_rows: List[Dict[str, Any]] = []

            for raw_case in cases:
                # Deep-copy normalized case so answer keys never touch prompts and runs stay isolated.
                case = copy.deepcopy(raw_case)
                cid = str(case.get("case_id") or "CASE")
                telemetry: Dict[str, Any] = {}

                if m == "deterministic_only":
                    provider: AIProvider = NullAIProvider()
                elif ai_provider_factory is not None:
                    provider = ai_provider_factory(m, rep_idx, case)
                    if isinstance(provider, NullAIProvider):
                        raise RuntimeError(
                            f"NullAIProvider cannot execute mode={m!r}; only deterministic_only may use NullAIProvider."
                        )
                    if allow_live_api and isinstance(provider, MockAIProvider):
                        raise RuntimeError(
                            "Offline MockAIProvider cannot satisfy live verification (`allow_live_api=True`)."
                        )
                else:
                    provider = OpenRouterProvider(
                        completion_fn=chat_completion,
                        model=plan["model_id"],
                        require_explicit_model=True,
                        verified_model=plan["verified_model"],
                        budget_guard=budget_guard,
                        max_retries=max_retries,
                    )
                    used_live_provider = True

                out = review(
                    case,
                    lookups,
                    ai_provider=provider,
                    mode=m,
                    model_id=(plan["model_id"] if m in ("ai_only", "hybrid") else None),
                    require_explicit_model=(m in ("ai_only", "hybrid")),
                    verified_model=(plan["verified_model"] if m in ("ai_only", "hybrid") else None),
                    model_catalog=model_catalog,
                    budget_guard=(budget_guard if m in ("ai_only", "hybrid") else None),
                    require_verified_model=(m in ("ai_only", "hybrid")),
                    require_budget_guard=(m in ("ai_only", "hybrid")),
                    max_retries=max_retries,
                    telemetry_out=telemetry,
                )

                handles_seen = set(telemetry.get("handles_seen") or [])
                v_errs = validator_fn(case, out, handles_seen) if validator_fn else []
                key_data = (keys_by_case_id or {}).get(cid)
                score_data = score_review_against_key(cid, out, key_data) if key_data else None

                trace_payload = {
                    **telemetry,
                    "run_id": rid,
                    "repeat": rep_idx,
                    "validate_pass": len(v_errs) == 0,
                    "validate_errors": v_errs,
                    "score": score_data,
                }
                with open(os.path.join(rep_dir, f"{cid}.json"), "w", encoding="utf-8") as fh:
                    json.dump(out, fh, ensure_ascii=False, indent=2)
                with open(os.path.join(rep_dir, f"{cid}.handles.json"), "w", encoding="utf-8") as fh:
                    json.dump(sorted(handles_seen), fh, ensure_ascii=False, indent=2)
                with open(os.path.join(rep_dir, f"{cid}.trace.json"), "w", encoding="utf-8") as fh:
                    json.dump(trace_payload, fh, ensure_ascii=False, indent=2)

                case_rows.append(
                    {
                        "case_id": cid,
                        "output": out,
                        "trace": trace_payload,
                        "validate_pass": len(v_errs) == 0,
                        "score": score_data,
                    }
                )

            agg = _aggregate_mode_repeat(case_rows, m)
            agg["repeat"] = rep_idx
            repeat_rows.append(agg)

        # Compute variance across repeats (planted_found, traps_hit, emitted_findings) cleanly.
        pf_vals = [r["planted_found"] for r in repeat_rows]
        tr_vals = [r["traps_hit"] for r in repeat_rows]
        em_vals = [r["emitted_findings"] for r in repeat_rows]
        mode_summaries[m] = {
            "repeats": repeat_rows,
            "aggregate_latest": repeat_rows[-1],
            "variance": {
                "planted_found_range": [min(pf_vals), max(pf_vals)],
                "traps_hit_range": [min(tr_vals), max(tr_vals)],
                "emitted_range": [min(em_vals), max(em_vals)],
                "exact_repeat_match": len({(r["planted_found"], r["traps_hit"], r["emitted_findings"]) for r in repeat_rows}) == 1,
            },
        }

    summary = {
        "run_id": rid,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "executed_live_api": bool(allow_live_api and needs_ai and used_live_provider),
        "historical_v3_full_separate": True,
        "prompt_version": PROMPT_VERSION,
        "temperature": TEMPERATURE,
        "preflight": plan,
        "budget_summary": budget_guard.summary() if budget_guard else None,
        "modes": mode_summaries,
        "ceo_baseline_methodology_note": (
            "Original CEO baseline reflects historical multi-run OpenRouter outputs; direct comparison applies ONLY to "
            "fresh live same-kit runs and must not treat offline MockAIProvider tests or historical replay as fresh live scores."
        ),
    }
    with open(os.path.join(run_root, "run_summary.json"), "w", encoding="utf-8") as fh:
        json.dump(summary, fh, ensure_ascii=False, indent=2)
    return summary


def main(argv: Optional[Sequence[str]] = None) -> int:
    import argparse
    from trial_kit.lookups import Lookups
    from trial_kit.validate import validate

    parser = argparse.ArgumentParser(description="Round 4 LawgicHub benchmark harness (strictly cost-guarded).")
    parser.add_argument("--cases-dir", default="cases")
    parser.add_argument("--out", default="runs")
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--mode", default="deterministic_only", choices=[*ALLOWED_MODES, "all"])
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--model", default=None)
    parser.add_argument("--max-budget-usd", type=float, default=None)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--live-approved", action="store_true")
    parser.add_argument("--catalog-json", default=None, help="Optional offline OpenRouter /models snapshot JSON path.")
    args = parser.parse_args(list(argv) if argv is not None else None)

    modes = ALLOWED_MODES if args.mode == "all" else (args.mode,)
    needs_ai = any(m in ("ai_only", "hybrid") for m in modes)
    if needs_ai and not args.dry_run and not args.live_approved:
        print("REFUSED: AI modes require --dry-run (for estimation) or explicit --live-approved + credentials + budget.", flush=True)
        return 2
    if needs_ai and args.live_approved:
        if not (args.model and str(args.model).strip()):
            print("REFUSED: --model is mandatory for live AI runs (no default model selection).", flush=True)
            return 2
        if args.max_budget_usd is None or not math.isfinite(args.max_budget_usd) or args.max_budget_usd <= 0.0:
            print("REFUSED: positive --max-budget-usd cap is mandatory for live AI runs.", flush=True)
            return 2
        if not os.environ.get("OPENROUTER_API_KEY", "").strip():
            print("REFUSED: OPENROUTER_API_KEY environment variable is required for --live-approved runs.", flush=True)
            return 2

    offline_catalog: Optional[List[Dict[str, Any]]] = None
    if args.catalog_json:
        with open(args.catalog_json, encoding="utf-8") as cfh:
            cdata = json.load(cfh)
        offline_catalog = cdata.get("data", cdata) if isinstance(cdata, dict) else cdata

    cases: List[Dict[str, Any]] = []
    keys_by_id: Dict[str, Dict[str, Any]] = {}
    for cdir in sorted(glob.glob(os.path.join(args.cases_dir, "D*"))):
        cpath = os.path.join(cdir, "case.json")
        if not os.path.exists(cpath):
            continue
        with open(cpath, encoding="utf-8") as fh:
            case = json.load(fh)
        cases.append(case)
        kpath = os.path.join(cdir, "key.json")
        if os.path.exists(kpath):
            with open(kpath, encoding="utf-8") as kfh:
                keys_by_case_id_tmp = json.load(kfh)
            keys_by_id[case["case_id"]] = keys_by_case_id_tmp

    if args.dry_run:
        try:
            plan = build_preflight_plan(
                cases,
                modes=modes,
                repeats=args.repeats,
                model_id=args.model,
                max_budget_usd=args.max_budget_usd,
                model_catalog=offline_catalog,
                allow_live_catalog=False,
            )
        except (ModelConfigError, BudgetExceededError, ValueError) as exc:
            print(f"DRY-RUN REFUSED: {redact_secrets(str(exc))}", flush=True)
            return 2
        print(json.dumps(plan, indent=2))
        return 0

    try:
        summary = run_round4_evaluation(
            cases,
            Lookups(),
            modes=modes,
            repeats=args.repeats,
            out_dir=args.out,
            run_id=args.run_id,
            validator_fn=validate,
            keys_by_case_id=keys_by_id,
            model_id=args.model,
            model_catalog=offline_catalog,
            max_budget_usd=args.max_budget_usd,
            allow_live_api=bool(args.live_approved),
        )
    except (ModelConfigError, BudgetExceededError, RuntimeError, ValueError) as exc:
        print(f"REFUSED: {redact_secrets(str(exc))}", flush=True)
        return 2
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
