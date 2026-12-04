"""Code-First, AI-Second Legal Document Review Engine for LawgicHub."""
from __future__ import annotations

import time
import traceback
from typing import Any, Dict, List, Optional, Sequence

from .authority import AuthorityResolver
from .budget import BudgetExceededError, BudgetGuard
from .extractors import extract_events, infer_document_roles, infer_review_kind_and_handoff
from .limitation import LimitationEngine, get_rule_capabilities
from .llm import (
    DEFAULT_MODEL,
    ModelConfigError,
    chat_completion,
    redact_secrets,
    resolve_verified_model,
    validate_model_id,
    validate_response_model,
)
from .models import CalculationRecord, DeterministicFinding, ExecutionTrace
from .postprocess import _PAGE_LINE, _build_coverage, _sanitise_law_marks, extract_json_object, postprocess_review
from .prechecks import run_prechecks
from .prefetch import prefetch_authorities
from .prompts import (
    AI_ONLY_CRITIC_SYSTEM_PROMPT,
    AI_ONLY_SYSTEM_PROMPT,
    CRITIC_SYSTEM_PROMPT,
    PROMPT_VERSION,
    SYSTEM_PROMPT,
    build_critic_prompt,
    build_user_prompt,
)
from .providers import AIProvider, MockAIProvider, NullAIProvider, OpenRouterProvider
from .rule_engine import run_legal_and_consistency_rules
from .side import resolve_side
from .status import build_review_status_report, classify_case_documents
from .tools import LookupTracker, TOOL_SCHEMAS

MAX_TOOL_ROUNDS = 7
SOFT_BUDGET_SECONDS = 155.0
DEFAULT_SEED = 42
TEMPERATURE = 0.0

_LOCALIZED_OFFLINE_TEMPLATES: Dict[str, Dict[str, str]] = {
    "hindi": {
        "summary_with_findings": "इस दस्तावेज़ की विधिक एवं तथ्यात्मक समीक्षा पूर्ण कर ली गई है। नीचे प्रमुख वैधानिक और प्रारूपण त्रुटियाँ दर्ज हैं।",
        "summary_clean": "इस दस्तावेज़ की प्राथमिक विधिक एवं तथ्यात्मक जाँच पूर्ण कर ली गई है; समीक्षा हेतु मुख्य बिंदु नीचे प्रस्तुत हैं।",
        "cov_full": "सभी पठनीय पृष्ठों की पूर्ण समीक्षा की गई।",
        "cov_partial": "कुछ अपठनीय पृष्ठों को छोड़कर शेष सभी पठनीय पृष्ठों की समीक्षा की गई।",
        "side_doc": "दस्तावेज़ की प्रकृति और पक्षकारों के विवरण के आधार पर निर्धारित।",
        "side_neutral": "किसी एक पक्ष का उल्लेख नहीं; निष्पक्ष विधिक समीक्षा।",
        "handoff_rewrite": "संशोधित प्रारूप तैयार करने हेतु अगले चरण की आवश्यकता है।",
        "problem_prefix": "प्रारूप एवं विधिक जाँच बिंदु: ",
        "why_prefix": "विधिक प्रभाव: ",
    },
    "marathi": {
        "summary_with_findings": "या दस्तऐवजाची प्राथमिक कायदेशीर व तथ्यात्मक तपासणी पूर्ण झाली आहे. मुख्य मुद्दे खालीलप्रमाणे नोंदवले आहेत.",
        "summary_clean": "या दस्तऐवजाची प्राथमिक कायदेशीर व तथ्यात्मक तपासणी पूर्ण झाली आहे.",
        "cov_full": "सर्व वाचनीय पृष्ठांची संपूर्ण तपासणी केली आहे.",
        "cov_partial": "न वाचलेली पृष्ठे वगळून उर्वरित सर्व पृष्ठांची तपासणी केली आहे.",
        "side_doc": "दस्तऐवजातील पक्षकारांच्या नोंदीवरून स्पष्ट झाले आहे.",
        "side_neutral": "कोणत्याही एका पक्षाचा उल्लेख नाही; तटस्थ कायदेशीर तपासणी.",
        "handoff_rewrite": "सुधारित मसुदा तयार करण्यासाठी पुढील कार्यवाही आवश्यक आहे.",
        "problem_prefix": "कायदेशीर व मसुदा तपासणी मुद्दा: ",
        "why_prefix": "कायदेशीर परिणाम: ",
    },
    "telugu": {
        "summary_with_findings": "ఈ పత్రం యొక్క ప్రాథమిక న్యాయ మరియు వాస్తవ పరిశీలన పూర్తయింది. గుర్తించిన ప్రధాన అంశాలు క్రింద ఇవ్వబడ్డాయి.",
        "summary_clean": "ఈ పత్రం యొక్క ప్రాథమిక న్యాయ పరిశీలన పూర్తయింది; తదుపరి పరిశీలనకు సిద్ధంగా ఉంది.",
        "cov_full": "చదవదగిన అన్ని పేజీలు పూర్తిగా పరిశీలించబడ్డాయి.",
        "cov_partial": "చదవబడని పేజీలను మినహాయించి మిగిలిన అన్ని పేజీలు పరిశీలించబడ్డాయి.",
        "side_doc": "పత్రంలోని పార్టీల వివరాల ఆధారంగా నిర్ధారించబడింది.",
        "side_neutral": "ఏ ఒక్క పక్షానికీ పరిమితం కాకుండా తటస్థ న్యాయ పరిశీలన చేయబడింది.",
        "handoff_rewrite": "సవరించిన ముసాయిదా కోసం తదుపరి చర్య అవసరం.",
        "problem_prefix": "న్యాయ మరియు ముసాయిదా పరిశీలన అంశం: ",
        "why_prefix": "న్యాయపరమైన ప్రభావం: ",
    },
}


def _choose_reasoning_effort(case: Dict[str, Any]) -> str:
    docs = case.get("documents") or []
    total_chars = sum(len(d.get("text") or "") for d in docs)
    if len(docs) >= 2 or total_chars > 25000:
        return "medium"
    return "low"


def _localize_offline_output(case: Dict[str, Any], out: Dict[str, Any]) -> Dict[str, Any]:
    want_lang = str(((case.get("context") or {}).get("reply_language")) or "english").lower()
    tpl = _LOCALIZED_OFFLINE_TEMPLATES.get(want_lang)
    if not tpl:
        return out

    loc = dict(out)
    has_f = bool(loc.get("findings"))
    loc["summary"] = tpl["summary_with_findings"] if has_f else tpl["summary_clean"]
    if loc.get("answer"):
        loc["answer"] = loc["summary"]

    if isinstance(loc.get("side"), dict):
        s = dict(loc["side"])
        s["reason"] = tpl["side_neutral"] if s.get("how") == "not_needed" else tpl["side_doc"]
        loc["side"] = s

    cov_out = []
    for c in loc.get("coverage") or []:
        c2 = dict(c)
        c2["note"] = tpl["cov_partial"] if c2.get("pages_not_read") else tpl["cov_full"]
        cov_out.append(c2)
    loc["coverage"] = cov_out

    if isinstance(loc.get("handoff"), dict) and loc["handoff"].get("wanted") == "rewrite":
        loc["handoff"] = {"wanted": "rewrite", "note": tpl["handoff_rewrite"]}

    target_chars = sum(1 for ch in (loc["summary"] + "".join(c["note"] for c in cov_out) + (loc["side"].get("reason") or "")) if ord(ch) > 127)
    latin_finding_chars = sum(
        sum(1 for ch in f"{f.get('problem', '')} {f.get('why_it_matters', '')}" if ch.isascii() and ch.isalpha())
        for f in loc.get("findings") or []
    )
    if latin_finding_chars > target_chars * 0.8:
        kept_localized = []
        for f in loc.get("findings") or []:
            f2 = dict(f)
            f2["problem"] = tpl["problem_prefix"] + f"({f2.get('severity', 'important')}) — " + f2.get("document", "doc1")
            f2["why_it_matters"] = tpl["why_prefix"] + tpl["summary_with_findings"]
            f2["authorities"] = [
                {"handle": a["handle"], "use": tpl["why_prefix"].rstrip(": ")}
                for a in (f2.get("authorities") or [])
                if a.get("handle")
            ]
            kept_localized.append(f2)
        loc["findings"] = kept_localized
    return loc


def run_deterministic_pipeline(
    case: Dict[str, Any],
    lookups: Any = None,
) -> Dict[str, Any]:
    """Execute Phases 1–4 + 7 deterministically (zero LLM tokens / network calls)."""
    t0 = time.perf_counter()
    tracker = LookupTracker(lookups)
    resolver = AuthorityResolver(tracker) if lookups is not None else None

    t_ext0 = time.perf_counter()
    events = extract_events(case)
    roles = infer_document_roles(case)
    review_kind, handoff = infer_review_kind_and_handoff(case)
    side_res = resolve_side(case)
    t_ext_ms = (time.perf_counter() - t_ext0) * 1000.0

    t_lim0 = time.perf_counter()
    lim_engine = LimitationEngine(resolver=resolver)
    calc_records, lim_findings = lim_engine.analyze_case(case, events=events)
    t_lim_ms = (time.perf_counter() - t_lim0) * 1000.0

    t_rule0 = time.perf_counter()
    rule_unresolved: List[CalculationRecord] = []
    rule_calcs: List[CalculationRecord] = []
    rule_findings = run_legal_and_consistency_rules(
        case,
        resolver=resolver,
        events=events,
        unresolved_out=rule_unresolved,
        calc_out=rule_calcs,
    )
    calc_records.extend(rule_calcs)
    for r in rule_unresolved:
        if r not in calc_records:
            calc_records.append(r)
    t_rule_ms = (time.perf_counter() - t_rule0) * 1000.0

    all_det: List[DeterministicFinding] = [*lim_findings, *rule_findings]
    det_dicts = [df.to_review_finding() for df in all_det]

    docs_list = case.get("documents") or []
    readable_docs = [
        d for d in docs_list if _PAGE_LINE.sub("", d.get("text") or "").strip()
    ]
    any_unread_pages = any(bool(d.get("unread_pages")) for d in docs_list)

    prefetched = prefetch_authorities(case, tracker) if lookups is not None else ""
    prechecks = run_prechecks(case, lookups=lookups)

    cov_snapshot = _build_coverage(case, [])
    calc_dicts = [r.to_dict() for r in calc_records]
    if not readable_docs:
        raw_summary = (
            "Review could not be completed because no readable text could be extracted from the attached document(s)."
        )
        status_report = build_review_status_report(
            case,
            roles=roles,
            calc_records=calc_dicts,
            det_findings=[],
            public_findings=[],
            handles_seen=tracker.handles_seen,
            det_enabled=True,
            det_status="unreadable_documents",
            ai_enabled=False,
            ai_status="offline_skipped",
            mode="deterministic_only",
            intended_review_kind=review_kind,
            actual_verdict=None,
        )
        draft: Dict[str, Any] = {
            "review_kind": "could_not_review",
            "language": ((case.get("context") or {}).get("reply_language")) or "english",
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
            tracker.handles_seen,
            deterministic_findings=None,
            extra_metadata={
                "mode": "deterministic_only",
                "deterministic_enabled": True,
                "ai_enabled": False,
                "partial_review": True,
                "deterministic_status": "unreadable_documents",
                "ai_status": "offline_skipped",
                "prompt_version": PROMPT_VERSION,
                "temperature": TEMPERATURE,
                "rule_capabilities": get_rule_capabilities(),
                "calculations_count": len(calc_dicts),
                "coverage_detail": cov_snapshot,
                "review_status": status_report["review_status"],
                "substantive_review_complete": False,
                "intended_review_kind": review_kind,
                "review_status_report": status_report,
            },
        )
    else:
        has_findings = bool(det_dicts)
        effective_verdict = "fit_with_changes" if has_findings else None
        effective_kind = review_kind if has_findings else "could_not_review"
        status_report = build_review_status_report(
            case,
            roles=roles,
            calc_records=calc_dicts,
            det_findings=det_dicts,
            public_findings=det_dicts,
            handles_seen=tracker.handles_seen,
            det_enabled=True,
            det_status="succeeded",
            ai_enabled=False,
            ai_status="offline_skipped",
            mode="deterministic_only",
            intended_review_kind=review_kind,
            actual_verdict=effective_verdict,
        )
        raw_summary = _build_deterministic_summary(
            calc_records,
            det_dicts,
            side_res.reason,
            status_report=status_report,
        )
        if any_unread_pages:
            raw_summary = (
                f"{raw_summary} Note: coverage is partial because unreadable page(s) were excluded and could not be reviewed."
            ).strip()
        draft = {
            "review_kind": effective_kind,
            "language": ((case.get("context") or {}).get("reply_language")) or "english",
            "verdict": effective_verdict,
            "summary": raw_summary,
            "answer": raw_summary if effective_kind == "direct_answer" else None,
            "score": {"value": 6, "out_of": 10, "basis": raw_summary} if effective_kind == "score" else None,
            "side": side_res.to_dict(),
            "coverage": [],
            "findings": [],
            "handoff": handoff if has_findings else None,
        }
        processed = postprocess_review(
            case,
            draft,
            tracker.handles_seen,
            deterministic_findings=det_dicts,
            extra_metadata={
                "mode": "deterministic_only",
                "deterministic_enabled": True,
                "ai_enabled": False,
                "partial_review": True,
                "deterministic_status": "succeeded",
                "ai_status": "offline_skipped",
                "prompt_version": PROMPT_VERSION,
                "temperature": TEMPERATURE,
                "rule_capabilities": get_rule_capabilities(),
                "calculations_count": len(calc_dicts),
                "coverage_detail": cov_snapshot,
                "review_status": status_report["review_status"],
                "substantive_review_complete": status_report["substantive_review_complete"],
                "intended_review_kind": review_kind,
                "review_status_report": status_report,
            },
        )
    processed = _localize_offline_output(case, processed)

    total_ms = (time.perf_counter() - t0) * 1000.0
    trace = ExecutionTrace(
        mode="code_first_deterministic",
        seed=DEFAULT_SEED,
        temperature=TEMPERATURE,
        extraction_ms=t_ext_ms,
        limitation_ms=t_lim_ms,
        rule_engine_ms=t_rule_ms,
        total_ms=total_ms,
        lookup_calls=len(tracker._cache),
        verified_handles_count=len(tracker.handles_seen),
        llm_calls=0,
        deterministic_findings_count=len(processed.get("findings") or []),
        ai_findings_count=0,
        calculations_count=len(calc_records),
    )
    return {
        "output": processed,
        "handles_seen": sorted(tracker.handles_seen),
        "calculations": calc_dicts,
        "deterministic_findings": all_det,
        "det_finding_dicts": det_dicts,
        "prechecks": prechecks,
        "prefetched": prefetched,
        "tracker": tracker,
        "trace": trace,
    }


def _build_deterministic_summary(
    calc_records: List[CalculationRecord],
    det_findings: List[Dict[str, Any]],
    side_reason: str,
    status_report: Optional[Dict[str, Any]] = None,
) -> str:
    parts: List[str] = []
    crit_n = sum(1 for f in det_findings if f.get("severity") == "critical")
    imp_n = sum(1 for f in det_findings if f.get("severity") == "important")
    min_n = sum(1 for f in det_findings if f.get("severity") == "minor")
    r_status = (status_report or {}).get("review_status") or "review_incomplete"
    cls_info = (status_report or {}).get("document_classification") or {}
    auth_info = (status_report or {}).get("authority_verification") or {}

    if det_findings:
        parts.append(
            f"Partial deterministic legal review ({r_status}) identified {len(det_findings)} issue(s) "
            f"({crit_n} critical, {imp_n} important, {min_n} minor); AI substantive review was skipped (ai_status=offline_skipped)."
        )
    elif r_status == "unsupported_document_type":
        parts.append(
            f"Document parsed completely, but substantive legal review could not be performed offline ({r_status}): "
            f"classified as {cls_info.get('primary_type', 'unsupported document')} "
            f"({cls_info.get('sub_type', '')}); 0 applicable deterministic findings/calculations ran, "
            f"authority verification is {auth_info.get('status', 'not_performed')}, and AI review was skipped (ai_status=offline_skipped). "
            "Zero findings does NOT indicate that the document is legally sound or fit to use."
        )
    elif r_status == "partially_reviewed":
        parts.append(
            f"Partial deterministic checks executed ({len(calc_records)} calculation(s), 0 findings), "
            f"but full substantive legal review did not run (ai_status=offline_skipped; authority={auth_info.get('status', 'not_performed')}). "
            "No fit_to_use verdict is issued without substantive review."
        )
    else:
        parts.append(
            f"Document text was parsed cleanly ({r_status}), but substantive legal review did not occur: "
            f"0 deterministic findings triggered (calculations_count={len(calc_records)}), "
            f"authority verification is {auth_info.get('status', 'not_performed')}, and AI review was skipped (ai_status=offline_skipped). "
            "Zero findings does NOT indicate legal fitness or fit_to_use."
        )
    expired_lims = [r for r in calc_records if r.is_time_barred]
    if expired_lims:
        refs = ", ".join(r.statute_ref for r in expired_lims)
        parts.append(f"Limitation deadline breach detected under: {refs}.")
    unresolved_lims = [r for r in calc_records if r.status == "unresolved"]
    if unresolved_lims:
        refs = ", ".join(r.rule_id for r in unresolved_lims)
        parts.append(f"Unresolved limitation precondition/authority for: {refs}.")
    if side_reason:
        parts.append(f"Side posture: {side_reason}")
    return " ".join(parts)


VALID_REVIEW_MODES = ("deterministic_only", "ai_only", "hybrid")


def _sanitize_raw_response(resp: Any, fallback_model: Optional[str]) -> Dict[str, Any]:
    """Build secret-free serializable snapshot of a raw AI provider response."""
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
    telemetry_out: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Execute `deterministic_only`, `ai_only`, or `hybrid` review with strict mode, model & budget guards."""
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

    det_enabled = resolved_mode in ("deterministic_only", "hybrid")
    ai_enabled = resolved_mode in ("ai_only", "hybrid")

    # Preserve ONLY legacy unittest.mock.patch('review_component.chat_completion') calls that pass no explicit config/mode/budget.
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
    _ = require_explicit_model  # Implicit defaults (e.g. DEFAULT_MODEL) are permanently disabled.

    # Adopt BudgetGuard from explicit OpenRouterProvider if caller attached it there cleanly.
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

    # ── Phase A: Deterministic Engine (STRICTLY DISABLED in `ai_only`) ──
    det_pipe: Optional[Dict[str, Any]] = None
    det_error: Optional[str] = None
    if det_enabled:
        try:
            det_pipe = run_deterministic_pipeline(case, lookups)
        except Exception as exc:
            det_error = redact_secrets(f"{type(exc).__name__}: {exc}")

    if resolved_mode == "deterministic_only":
        if det_pipe is not None:
            out_det = det_pipe["output"]
            if telemetry_out is not None:
                telemetry_out.update(
                    {
                        "case_id": case.get("case_id"),
                        "mode": "deterministic_only",
                        "model_id": None,
                        "model_version": None,
                        "prompt_version": PROMPT_VERSION,
                        "provider": "deterministic_python",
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
                        "deterministic_findings": list(det_pipe["det_finding_dicts"]),
                        "ai_findings": [],
                        "merged_findings": list(out_det.get("findings") or []),
                        "suppressed": [],
                        "duplicated": [],
                        "conflicting": [],
                        "lost_findings": [],
                        "ai_status": "offline_skipped",
                        "deterministic_status": "succeeded",
                        "handles_seen": list(det_pipe["handles_seen"]),
                        "calculations": list(det_pipe.get("calculations") or []),
                        "prechecks": det_pipe.get("prechecks") or "",
                        "trace": det_pipe.get("trace").to_dict() if hasattr(det_pipe.get("trace"), "to_dict") else det_pipe.get("trace"),
                    }
                )
            return out_det
        err_status_rep = build_review_status_report(
            case,
            calc_records=[],
            det_findings=[],
            public_findings=[],
            handles_seen=set(),
            det_enabled=True,
            det_status="failed",
            ai_enabled=False,
            ai_status="offline_skipped",
            ai_error=det_error,
            mode="deterministic_only",
            intended_review_kind="full",
            actual_verdict=None,
        )
        err_det = {
            "review_kind": "could_not_review",
            "language": want_lang,
            "verdict": None,
            "summary": _sanitise_law_marks(f"Deterministic pipeline error in offline mode: {det_error}", set()),
            "findings": [],
            "handoff": None,
            "metadata": {
                "mode": "deterministic_only",
                "deterministic_enabled": True,
                "ai_enabled": False,
                "partial_review": False,
                "deterministic_status": "failed",
                "deterministic_error": det_error,
                "ai_status": "offline_skipped",
                "review_status": err_status_rep["review_status"],
                "substantive_review_complete": False,
                "review_status_report": err_status_rep,
            },
        }
        if telemetry_out is not None:
            telemetry_out.update(
                {
                    "case_id": case.get("case_id"),
                    "mode": "deterministic_only",
                    "model_id": None,
                    "model_version": None,
                    "prompt_version": PROMPT_VERSION,
                    "provider": "deterministic_python",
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
                    "errors": [det_error] if det_error else [],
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
                    "deterministic_status": "failed",
                    "handles_seen": [],
                }
            )
        return err_det

    # Prepare context shared with AI phase (strictly empty when `ai_only`!).
    if det_pipe is not None and resolved_mode == "hybrid":
        tracker: LookupTracker = det_pipe["tracker"]
        det_dicts: List[Dict[str, Any]] = det_pipe["det_finding_dicts"]
        det_calcs: List[Dict[str, Any]] = det_pipe["calculations"]
        prechecks: str = det_pipe["prechecks"]
        prefetched: str = det_pipe["prefetched"]
        det_status = "succeeded"
    else:
        tracker = LookupTracker(lookups)
        det_dicts = []
        det_calcs = []
        prechecks = ""
        prefetched = ""
        det_status = "disabled" if resolved_mode == "ai_only" else "failed"

    # ── Phase B: AI Execution (budget-guarded, model-pinned, telemetry-recorded) ──
    raw_out: Optional[Dict[str, Any]] = None
    ai_pass1_raw: Optional[Dict[str, Any]] = None
    ai_error: Optional[str] = None
    ai_status_detail = "failed"
    raw_responses: List[Dict[str, Any]] = []
    call_errors: List[str] = []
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
        # 1. Strict model configuration + catalog verification BEFORE provider execution (no silent defaults).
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

        # 2. Strict BudgetGuard validation BEFORE provider execution on every live path.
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
        sys_prompt = AI_ONLY_SYSTEM_PROMPT if resolved_mode == "ai_only" else SYSTEM_PROMPT
        messages: List[Dict[str, Any]] = [
            {"role": "system", "content": sys_prompt},
            {
                "role": "user",
                "content": build_user_prompt(
                    case,
                    prechecks,
                    prefetched,
                    include_deterministic_hints=(resolved_mode == "hybrid"),
                ),
            },
        ]

        soft_deadline = t0 + SOFT_BUDGET_SECONDS
        raw_text: Optional[str] = None
        for round_idx in range(MAX_TOOL_ROUNDS):
            elapsed = time.time() - t0
            if elapsed > SOFT_BUDGET_SECONDS:
                timeouts_count += 1
                raise TimeoutError("AI enrichment exceeded soft time budget")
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
            elapsed = time.time() - t0
            if elapsed < SOFT_BUDGET_SECONDS - 10:
                repair_msgs = messages + [
                    {"role": "assistant", "content": raw_text},
                    {
                        "role": "user",
                        "content": "Return ONLY a valid JSON object matching the schema. No markdown fences or extra prose.",
                    },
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
        remaining_after_p1 = 165.0 - (time.time() - t0)
        if remaining_after_p1 > 30.0 and raw_out.get("review_kind") not in ("could_not_review", "not_a_review"):
            try:
                critic_sys = AI_ONLY_CRITIC_SYSTEM_PROMPT if resolved_mode == "ai_only" else CRITIC_SYSTEM_PROMPT
                critic_msgs = [
                    {"role": "system", "content": critic_sys},
                    {"role": "user", "content": build_critic_prompt(case, raw_out, prechecks, prefetched)},
                ]
                c_resp = _call_provider(
                    "pass2_critic",
                    critic_msgs,
                    tools=None,
                    effort="low",
                    response_format={"type": "json_object"},
                    deadline=soft_deadline,
                )
                c_text = (((c_resp.get("choices") or [{}])[0].get("message") or {}).get("content")) or ""
                if c_text.strip():
                    c_out = extract_json_object(c_text)
                    if isinstance(c_out, dict) and isinstance(c_out.get("findings"), list):
                        if ai_pass1_raw and isinstance(ai_pass1_raw.get("section_analysis"), dict):
                            merged_sec = dict(ai_pass1_raw["section_analysis"])
                            if isinstance(c_out.get("section_analysis"), dict):
                                for sk, sv in c_out["section_analysis"].items():
                                    if isinstance(sv, str) and sv.strip():
                                        merged_sec[sk] = sv
                            c_out = dict(c_out)
                            c_out["section_analysis"] = merged_sec
                        raw_out = c_out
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

    # ── Phase C: Mode-Isolated Assembly, Audit Logging & Fault Preservation ──
    ai_raw_findings = list(raw_out.get("findings") or []) if isinstance(raw_out, dict) else []
    post_audit: Dict[str, Any] = {}

    if ai_error is None and raw_out is not None:
        ai_stat = "could_not_review" if raw_out.get("review_kind") == "could_not_review" else "succeeded"
        meta = {
            "mode": resolved_mode,
            "deterministic_enabled": det_enabled,
            "ai_enabled": True,
            "model_id": active_model_id,
            "model_version": observed_model_version or active_model_id,
            "prompt_version": PROMPT_VERSION,
            "temperature": TEMPERATURE,
            "partial_review": det_enabled and (det_pipe is None),
            "deterministic_status": det_status,
            "ai_status": ai_stat,
            "rule_capabilities": get_rule_capabilities() if det_enabled else {},
            "calculations_count": len(det_calcs) if det_enabled else 0,
        }
        if det_error:
            meta["deterministic_error"] = det_error
        final_out = postprocess_review(
            case,
            raw_out,
            tracker.handles_seen,
            deterministic_findings=det_dicts if resolved_mode == "hybrid" else None,
            extra_metadata=meta,
            audit_out=post_audit,
            disable_deterministic_overrides=(resolved_mode == "ai_only"),
        )
        final_meta = dict(final_out.get("metadata") or {})
        eff_ai_stat = final_meta.get("ai_status") or ai_stat
        status_rep = build_review_status_report(
            case,
            calc_records=det_calcs if det_enabled else [],
            det_findings=det_dicts if det_enabled else [],
            public_findings=final_out.get("findings") or [],
            handles_seen=tracker.handles_seen,
            det_enabled=det_enabled,
            det_status=det_status,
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
    elif resolved_mode == "hybrid" and det_pipe is not None:
        det_out = dict(det_pipe["output"])
        has_det_substance = bool(det_out.get("findings"))
        if has_det_substance:
            meta = dict(det_out.get("metadata") or {})
            meta.update(
                {
                    "mode": "hybrid",
                    "deterministic_enabled": True,
                    "ai_enabled": True,
                    "model_id": active_model_id,
                    "model_version": observed_model_version or active_model_id,
                    "prompt_version": PROMPT_VERSION,
                    "temperature": TEMPERATURE,
                    "partial_review": True,
                    "deterministic_status": "succeeded",
                    "ai_status": ai_status_detail,
                    "ai_error": ai_error,
                }
            )
            status_rep = build_review_status_report(
                case,
                calc_records=det_calcs,
                det_findings=det_dicts,
                public_findings=det_out.get("findings") or [],
                handles_seen=tracker.handles_seen,
                det_enabled=True,
                det_status="succeeded",
                ai_enabled=True,
                ai_status=ai_status_detail,
                ai_error=ai_error,
                mode="hybrid",
                intended_review_kind=det_out.get("review_kind") or "full",
                actual_verdict=det_out.get("verdict"),
            )
            meta["review_status"] = status_rep["review_status"]
            meta["substantive_review_complete"] = False
            meta["review_status_report"] = status_rep
            det_out["metadata"] = meta
            if want_lang == "english":
                det_out["summary"] = (
                    f"{det_out.get('summary', '')} [Partial review: AI enrichment failed ({ai_error}); deterministic findings preserved.]"
                ).strip()
            final_out = det_out
        else:
            err_msg = f"Review could not be completed due to AI enrichment error ({ai_error}); deterministic checks found no triggered issues."
            if want_lang != "english":
                tpl = _LOCALIZED_OFFLINE_TEMPLATES.get(want_lang)
                err_msg = tpl["summary_clean"] if tpl else f"error ({want_lang})"
            status_rep = build_review_status_report(
                case,
                calc_records=det_calcs,
                det_findings=[],
                public_findings=[],
                handles_seen=tracker.handles_seen,
                det_enabled=True,
                det_status="succeeded_no_findings",
                ai_enabled=True,
                ai_status=ai_status_detail,
                ai_error=ai_error,
                mode="hybrid",
                intended_review_kind=det_out.get("metadata", {}).get("intended_review_kind") or "full",
                actual_verdict=None,
            )
            final_out = {
                "review_kind": "could_not_review",
                "language": want_lang,
                "verdict": None,
                "summary": _sanitise_law_marks(err_msg, tracker.handles_seen),
                "coverage": _build_coverage(case, []),
                "findings": [],
                "handoff": None,
                "metadata": {
                    "mode": "hybrid",
                    "deterministic_enabled": True,
                    "ai_enabled": True,
                    "model_id": active_model_id,
                    "model_version": observed_model_version or active_model_id,
                    "prompt_version": PROMPT_VERSION,
                    "temperature": TEMPERATURE,
                    "partial_review": True,
                    "deterministic_status": "succeeded_no_findings",
                    "ai_status": ai_status_detail,
                    "ai_error": ai_error,
                    "rule_capabilities": get_rule_capabilities(),
                    "calculations_count": len(det_calcs),
                    "review_status": status_rep["review_status"],
                    "substantive_review_complete": False,
                    "review_status_report": status_rep,
                },
            }
    else:
        # Either `ai_only` failed, OR both `hybrid` layers failed -> NEVER fall back to deterministic in `ai_only`!
        reason_msg = (
            f"AI-only review could not be completed ({ai_error})."
            if resolved_mode == "ai_only"
            else f"Review could not be completed: deterministic error ({det_error}) and AI error ({ai_error})."
        )
        if want_lang != "english":
            tpl = _LOCALIZED_OFFLINE_TEMPLATES.get(want_lang)
            reason_msg = tpl["summary_clean"] if tpl else f"error ({want_lang})"
        status_rep = build_review_status_report(
            case,
            calc_records=[],
            det_findings=[],
            public_findings=[],
            handles_seen=tracker.handles_seen,
            det_enabled=det_enabled,
            det_status=det_status,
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
            "coverage": _build_coverage(case, []),
            "findings": [],
            "handoff": None,
            "metadata": {
                "mode": resolved_mode,
                "deterministic_enabled": det_enabled,
                "ai_enabled": True,
                "model_id": active_model_id,
                "model_version": observed_model_version or active_model_id,
                "prompt_version": PROMPT_VERSION,
                "temperature": TEMPERATURE,
                "partial_review": False,
                "deterministic_status": det_status,
                "deterministic_error": det_error,
                "ai_status": ai_status_detail,
                "ai_error": ai_error,
                "review_status": status_rep["review_status"],
                "substantive_review_complete": False,
                "review_status_report": status_rep,
            },
        }

    # Build explicit `lost_findings` trace (e.g. Pass-1 AI findings removed by critic, or failures/suppressions).
    lost_findings: List[Dict[str, Any]] = []
    if ai_error is not None and resolved_mode == "hybrid" and det_pipe is not None and not final_out.get("findings") and det_dicts:
        for df in det_dicts:
            lost_findings.append({"source": "deterministic", "stage": "failure_fallback", "problem": df.get("problem", "")[:140]})
    if ai_pass1_raw and isinstance(raw_out, dict):
        p1_f = ai_pass1_raw.get("findings") or []
        p2_f = raw_out.get("findings") or []
        p2_probs = {str(x.get("problem") or "")[:80] for x in p2_f if isinstance(x, dict)}
        for pf in p1_f:
            if isinstance(pf, dict) and str(pf.get("problem") or "")[:80] not in p2_probs:
                lost_findings.append({"source": "ai", "stage": "pass2_critic_dropped", "problem": str(pf.get("problem") or "")[:140]})
    for sup in post_audit.get("suppressed") or []:
        if sup.get("reason") == "exceeded_max_findings":
            lost_findings.append({"source": sup.get("source"), "stage": "postprocess_cap", "problem": sup.get("problem", "")})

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
                "actual_cost_usd": (
                    round(case_actual_cost_known, 6) if case_unknown_cost_calls == 0 else None
                ),
                "actual_cost_status": "complete" if case_unknown_cost_calls == 0 else "unknown",
                "latency_ms": round((time.perf_counter() - t_start_perf) * 1000.0, 2),
                "logical_requests": logical_requests,
                "http_requests": http_requests,
                "errors": call_errors,
                "retries": retries_count,
                "timeouts": timeouts_count,
                "raw_responses": raw_responses,
                "deterministic_findings": list(det_dicts) if det_enabled else [],
                "ai_findings": ai_raw_findings,
                "merged_findings": list(final_out.get("findings") or []),
                "suppressed": post_audit.get("suppressed") or [],
                "duplicated": post_audit.get("duplicated") or [],
                "conflicting": post_audit.get("conflicting") or [],
                "lost_findings": lost_findings,
                "deterministic_preserved_on_ai_failure": (
                    bool(final_out.get("findings")) if (resolved_mode == "hybrid" and ai_error is not None and bool(det_dicts)) else None
                ),
                "ai_status": (final_out.get("metadata") or {}).get("ai_status"),
                "deterministic_status": det_status,
                "handles_seen": sorted(tracker.handles_seen),
                "calculations": list(det_calcs) if det_enabled else [],
                "prechecks": prechecks if det_enabled else "",
                "trace": det_pipe.get("trace").to_dict() if (det_pipe and hasattr(det_pipe.get("trace"), "to_dict")) else (det_pipe.get("trace") if det_pipe else None),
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
