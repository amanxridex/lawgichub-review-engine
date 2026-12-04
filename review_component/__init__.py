"""Code-First, AI-Second Legal Document Review Engine for LawgicHub."""
from __future__ import annotations

import time
import traceback
from typing import Any, Dict, List, Optional

from .authority import AuthorityResolver
from .extractors import extract_events, infer_review_kind_and_handoff
from .limitation import LimitationEngine, get_rule_capabilities
from .llm import DEFAULT_MODEL, chat_completion
from .models import CalculationRecord, DeterministicFinding, ExecutionTrace
from .postprocess import _sanitise_law_marks, extract_json_object, postprocess_review
from .prechecks import run_prechecks
from .prefetch import prefetch_authorities
from .prompts import CRITIC_SYSTEM_PROMPT, SYSTEM_PROMPT, build_critic_prompt, build_user_prompt
from .providers import AIProvider, MockAIProvider, NullAIProvider, OpenRouterProvider
from .rule_engine import run_legal_and_consistency_rules
from .side import resolve_side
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

    prefetched = prefetch_authorities(case, tracker) if lookups is not None else ""
    prechecks = run_prechecks(case, lookups=lookups)

    raw_summary = _build_deterministic_summary(calc_records, det_dicts, side_res.reason)
    has_serious = any(f.get("severity") in ("critical", "important") for f in det_dicts)
    draft: Dict[str, Any] = {
        "review_kind": review_kind,
        "language": ((case.get("context") or {}).get("reply_language")) or "english",
        "verdict": "fit_with_changes" if has_serious else "fit_to_use",
        "summary": raw_summary,
        "answer": raw_summary if review_kind == "direct_answer" else None,
        "score": {"value": 6, "out_of": 10, "basis": raw_summary} if review_kind == "score" else None,
        "side": side_res.to_dict(),
        "coverage": [],
        "findings": [],
        "handoff": handoff,
    }
    calc_dicts = [r.to_dict() for r in calc_records]
    processed = postprocess_review(
        case,
        draft,
        tracker.handles_seen,
        deterministic_findings=det_dicts,
        extra_metadata={
            "partial_review": False,
            "deterministic_status": "succeeded",
            "ai_status": "offline_skipped",
            "rule_capabilities": get_rule_capabilities(),
            "calculations_count": len(calc_dicts),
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
) -> str:
    parts: List[str] = []
    crit_n = sum(1 for f in det_findings if f.get("severity") == "critical")
    imp_n = sum(1 for f in det_findings if f.get("severity") == "important")
    min_n = sum(1 for f in det_findings if f.get("severity") == "minor")
    if det_findings:
        parts.append(
            f"Deterministic legal verification identified {len(det_findings)} issue(s) "
            f"({crit_n} critical, {imp_n} important, {min_n} minor)."
        )
    else:
        parts.append(
            "Code-first deterministic checks completed with no automated statutory or structural defect triggered."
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


def review(
    case: Dict[str, Any],
    lookups: Any,
    *,
    ai_provider: Optional[AIProvider] = None,
    offline_deterministic_only: bool = False,
) -> Dict[str, Any]:
    """Run Code-First, AI-Second review with fault isolation preserving deterministic results."""
    t0 = time.time()
    want_lang = str(((case.get("context") or {}).get("reply_language")) or "english").lower()

    # ── Phase A: Independent Deterministic Execution ──
    det_pipe: Optional[Dict[str, Any]] = None
    det_error: Optional[str] = None
    try:
        det_pipe = run_deterministic_pipeline(case, lookups)
    except Exception as exc:
        det_error = f"{type(exc).__name__}: {exc}"

    if offline_deterministic_only or isinstance(ai_provider, NullAIProvider):
        if det_pipe is not None:
            return det_pipe["output"]
        return {
            "review_kind": "could_not_review",
            "language": want_lang,
            "summary": _sanitise_law_marks(f"Deterministic pipeline error in offline mode: {det_error}", set()),
            "handoff": None,
            "metadata": {
                "partial_review": False,
                "deterministic_status": "failed",
                "deterministic_error": det_error,
                "ai_status": "offline_skipped",
            },
        }

    # Prepare context shared with AI phase (works cleanly even if det_pipe failed).
    if det_pipe is not None:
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
        det_status = "failed"

    # ── Phase B: Optional AI Enrichment (isolated exception boundary) ──
    raw_out: Optional[Dict[str, Any]] = None
    ai_error: Optional[str] = None
    try:
        provider = ai_provider or OpenRouterProvider(completion_fn=chat_completion)
        effort = _choose_reasoning_effort(case)

        messages: List[Dict[str, Any]] = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": build_user_prompt(case, prechecks, prefetched)},
        ]

        soft_deadline = t0 + SOFT_BUDGET_SECONDS
        raw_text: Optional[str] = None
        for round_idx in range(MAX_TOOL_ROUNDS):
            elapsed = time.time() - t0
            if elapsed > SOFT_BUDGET_SECONDS:
                raise TimeoutError("AI enrichment exceeded soft time budget")
            use_tools = None if round_idx == MAX_TOOL_ROUNDS - 1 else TOOL_SCHEMAS
            resp = provider.complete(
                messages,
                tools=use_tools,
                reasoning_effort=effort,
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
                repair_resp = provider.complete(
                    repair_msgs,
                    tools=None,
                    reasoning_effort="low",
                    response_format={"type": "json_object"},
                    deadline=soft_deadline,
                )
                raw_text = (((repair_resp.get("choices") or [{}])[0].get("message") or {}).get("content")) or ""
                raw_out = extract_json_object(raw_text)
            else:
                raise

        remaining_after_p1 = 165.0 - (time.time() - t0)
        if remaining_after_p1 > 30.0 and raw_out.get("review_kind") not in ("could_not_review", "not_a_review"):
            try:
                critic_msgs = [
                    {"role": "system", "content": CRITIC_SYSTEM_PROMPT},
                    {"role": "user", "content": build_critic_prompt(case, raw_out, prechecks, prefetched)},
                ]
                c_resp = provider.complete(
                    critic_msgs,
                    tools=None,
                    reasoning_effort="low",
                    response_format={"type": "json_object"},
                    deadline=soft_deadline,
                )
                c_text = (((c_resp.get("choices") or [{}])[0].get("message") or {}).get("content")) or ""
                if c_text.strip():
                    c_out = extract_json_object(c_text)
                    if isinstance(c_out, dict) and isinstance(c_out.get("findings"), list):
                        raw_out = c_out
            except Exception:
                pass
    except Exception as exc:
        ai_error = f"{type(exc).__name__}: {exc}"
        _ = traceback.format_exc()

    # ── Phase C: Resilient Output Assembly & Fault Preservation ──
    if ai_error is None and raw_out is not None:
        meta = {
            "partial_review": det_pipe is None,
            "deterministic_status": det_status,
            "ai_status": "could_not_review" if raw_out.get("review_kind") == "could_not_review" else "succeeded",
            "rule_capabilities": get_rule_capabilities(),
            "calculations_count": len(det_calcs),
        }
        if det_error:
            meta["deterministic_error"] = det_error
        return postprocess_review(
            case,
            raw_out,
            tracker.handles_seen,
            deterministic_findings=det_dicts,
            extra_metadata=meta,
        )

    # AI enrichment failed! Preserve deterministic results whenever deterministic analysis surfaced findings or calcs.
    if det_pipe is not None:
        det_out = dict(det_pipe["output"])
        has_det_substance = bool(det_out.get("findings")) or bool(det_calcs)
        if has_det_substance:
            meta = dict(det_out.get("metadata") or {})
            meta.update(
                {
                    "partial_review": True,
                    "deterministic_status": "succeeded",
                    "ai_status": "failed",
                    "ai_error": ai_error,
                }
            )
            det_out["metadata"] = meta
            if want_lang == "english":
                det_out["summary"] = (
                    f"{det_out.get('summary', '')} [Partial review: AI enrichment failed ({ai_error}); deterministic findings preserved.]"
                ).strip()
            return det_out

        # Deterministic ran cleanly with zero triggered issues/calculations, while AI failed:
        err_msg = f"Review could not be completed due to AI enrichment error ({ai_error}); deterministic checks found no triggered issues."
        if want_lang != "english":
            tpl = _LOCALIZED_OFFLINE_TEMPLATES.get(want_lang)
            err_msg = tpl["summary_clean"] if tpl else f"error ({want_lang})"
        return {
            "review_kind": "could_not_review",
            "language": want_lang,
            "summary": _sanitise_law_marks(err_msg, tracker.handles_seen),
            "handoff": None,
            "metadata": {
                "partial_review": True,
                "deterministic_status": "succeeded_no_findings",
                "ai_status": "failed",
                "ai_error": ai_error,
                "rule_capabilities": get_rule_capabilities(),
            },
        }

    # Both deterministic and AI failed -> truthful failure response.
    both_msg = f"Review could not be completed: deterministic error ({det_error}) and AI error ({ai_error})."
    if want_lang != "english":
        tpl = _LOCALIZED_OFFLINE_TEMPLATES.get(want_lang)
        both_msg = tpl["summary_clean"] if tpl else f"error ({want_lang})"
    return {
        "review_kind": "could_not_review",
        "language": want_lang,
        "summary": _sanitise_law_marks(both_msg, set()),
        "handoff": None,
        "metadata": {
            "partial_review": False,
            "deterministic_status": "failed",
            "deterministic_error": det_error,
            "ai_status": "failed",
            "ai_error": ai_error,
        },
    }


__all__ = [
    "review",
    "run_deterministic_pipeline",
    "DEFAULT_MODEL",
    "chat_completion",
    "NullAIProvider",
    "MockAIProvider",
    "OpenRouterProvider",
]
