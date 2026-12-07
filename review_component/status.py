"""Execution-driven 9-dimension review-status report (NO regex document classification)."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

REVIEW_STATUS_VALUES = (
    "substantively_reviewed",
    "partially_reviewed",
    "parsed_only",
    "review_incomplete",
)


def _strip_page_markers(text: str) -> str:
    return re.sub(r"(?m)^=== Page \d+(?: ===|: NOT READ .*===)\s*", "", text or "").strip()


def classify_case_documents(
    case: Dict[str, Any],
    roles: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Build non-semantic metadata summary per document (format, router hint, readability)."""
    _ = roles
    docs = case.get("documents") or []
    router = ((case.get("context") or {}).get("router")) or {}
    router_kind = router.get("kind") if isinstance(router, dict) else None

    per_doc: List[Dict[str, Any]] = []
    for d in docs:
        readable = bool(_strip_page_markers(d.get("text") or ""))
        per_doc.append(
            {
                "document": d.get("id"),
                "filename": d.get("name"),
                "format": d.get("format"),
                "provenance": d.get("provenance"),
                "primary_type": str(router_kind or d.get("format") or "document"),
                "readable": readable,
                "unread_pages_count": len(d.get("unread_pages") or []),
            }
        )

    if not per_doc:
        return {
            "primary_type": "no_documents",
            "sub_type": "empty",
            "classification_basis": "0 documents attached.",
            "per_document": [],
        }

    return {
        "primary_type": str(router_kind or per_doc[0].get("format") or "document"),
        "sub_type": "model_interpreted",
        "classification_basis": "Document format/readability from ingestion; semantic classification handled by model.",
        "per_document": per_doc,
    }


def _collect_cited_handles(
    findings: Sequence[Dict[str, Any]],
    calc_dicts: Sequence[Dict[str, Any]],
) -> Tuple[Set[str], int]:
    cited: Set[str] = set()
    unresolved_cnt = 0
    for f in findings or []:
        for a in f.get("authorities") or []:
            if isinstance(a, dict) and a.get("handle"):
                cited.add(str(a["handle"]))
    for c in calc_dicts or []:
        if not isinstance(c, dict):
            continue
        if isinstance(c.get("handle"), str) and c["handle"]:
            cited.add(c["handle"])
        res = c.get("result")
        if isinstance(res, dict) and res.get("error"):
            unresolved_cnt += 1
    return cited, unresolved_cnt


def build_review_status_report(
    case: Dict[str, Any],
    *,
    roles: Optional[Dict[str, Any]] = None,
    calc_records: Sequence[Any] = (),
    det_findings: Sequence[Dict[str, Any]] = (),
    public_findings: Sequence[Dict[str, Any]] = (),
    handles_seen: Optional[Set[str]] = None,
    det_enabled: bool = False,
    det_status: str = "retired_no_rule_findings",
    ai_enabled: bool = False,
    ai_status: str = "offline_skipped",
    ai_error: Optional[str] = None,
    mode: str = "hybrid",
    intended_review_kind: str = "full",
    actual_verdict: Optional[str] = None,
    skipped_docs_count: int = 0,
    total_uploaded_docs: Optional[int] = None,
) -> Dict[str, Any]:
    """Assemble the machine-readable status breakdown strictly from execution telemetry."""
    _ = roles, det_enabled, det_status, mode
    docs = case.get("documents") or []
    classification = classify_case_documents(case)
    calcs = [dict(c) if isinstance(c, dict) else (c.to_dict() if hasattr(c, "to_dict") else {}) for c in (calc_records or ())]
    handles_seen_set = set(handles_seen or ())

    # 1. Ingestion completeness
    processed_cnt = len(docs)
    uploaded_cnt = total_uploaded_docs if total_uploaded_docs is not None else (processed_cnt + skipped_docs_count)
    if processed_cnt == 0:
        ingestion_status = "failed"
    elif skipped_docs_count > 0:
        ingestion_status = "partial"
    else:
        ingestion_status = "complete"

    # 2. Text extraction completeness (strictly page-level)
    pages_total = 0
    pages_unread = 0
    readable_docs = 0
    ocr_failures_cnt = 0
    for d in docs:
        unread = list(d.get("unread_pages") or [])
        pages_unread += len(unread)
        ocr_failures_cnt += len(unread)
        if d.get("format") == "pdf" and isinstance(d.get("pages"), int):
            pages_total += int(d["pages"])
        if _strip_page_markers(d.get("text") or ""):
            readable_docs += 1

    pages_read = max(0, pages_total - pages_unread)
    if readable_docs == 0:
        text_status = "empty_or_unreadable"
    elif pages_unread > 0 or skipped_docs_count > 0:
        text_status = "partial"
    else:
        text_status = "complete"

    checks_executed = {
        "tool_calculations_run": [str(c.get("tool") or "tool") for c in calcs],
        "calculations_count": len(calcs),
        "deterministic_findings_count": len(det_findings),
        "quote_and_page_verification": "active" if readable_docs > 0 else "skipped",
    }

    ai_succeeded = ai_status == "succeeded"
    ai_skip_reason: Optional[str] = None
    if not ai_succeeded:
        ai_skip_reason = (
            "ai_status=offline_skipped (deterministic_only / offline mode; external AI disabled)"
            if ai_status == "offline_skipped"
            else (ai_error or f"AI layer did not complete (ai_status={ai_status})")
        )

    # Authority retrieval status from real lookup tool calls
    cited_handles, unresolved_auth_cnt = _collect_cited_handles(public_findings, calcs)
    if len(cited_handles) > 0:
        auth_status = "verified_and_cited"
        auth_detail = f"{len(cited_handles)} lookup handle(s) cited directly in verified findings."
    elif len(handles_seen_set) > 0:
        auth_status = "looked_up_unused"
        auth_detail = f"{len(handles_seen_set)} lookup handle(s) retrieved by model tools during review."
    else:
        auth_status = "not_performed"
        auth_detail = "No external/SQLite lookup handles relied upon."

    disclosure_reasons: List[str] = []
    if text_status == "empty_or_unreadable" or ingestion_status == "failed":
        review_status = "review_incomplete"
        substantive_complete = False
        disclosure_reasons.append("No readable text could be extracted; legal review could not run.")
    elif not ai_succeeded:
        review_status = "review_incomplete" if ai_status in ("failed", "budget_exhausted", "could_not_review", "model_config_error") else "parsed_only"
        substantive_complete = False
        disclosure_reasons.append(ai_skip_reason or "AI substantive review did not run.")
    elif text_status != "complete" or ingestion_status != "complete":
        review_status = "partially_reviewed"
        substantive_complete = False
        if text_status != "complete":
            disclosure_reasons.append("Partial document coverage: unreadable page(s) were excluded from review.")
        if ingestion_status != "complete":
            disclosure_reasons.append(f"{skipped_docs_count} uploaded file(s) could not be ingested.")
    else:
        review_status = "substantively_reviewed"
        substantive_complete = True

    return {
        "review_status": review_status,
        "substantive_review_complete": substantive_complete,
        "intended_review_kind": intended_review_kind,
        "verdict_claimed": actual_verdict,
        "verdict_trustworthy": bool(
            substantive_complete or (len(public_findings) > 0 and actual_verdict in ("fit_with_changes", "not_fit"))
        ),
        "disclosure_reasons": disclosure_reasons,
        "ingestion": {
            "status": ingestion_status,
            "documents_uploaded": uploaded_cnt,
            "documents_processed": processed_cnt,
            "documents_skipped": skipped_docs_count,
        },
        "text_extraction": {
            "status": text_status,
            "pages_total": pages_total,
            "pages_read_count": pages_read,
            "pages_unread_count": pages_unread,
            "ocr_failures_count": ocr_failures_cnt,
        },
        "document_classification": classification,
        "checks_applicable": [],
        "checks_executed": checks_executed,
        "checks_skipped": [{"rule_id": "AI_SUBSTANTIVE_REVIEW", "reason": ai_skip_reason}] if ai_skip_reason else [],
        "authority_verification": {
            "status": auth_status,
            "handles_seen_count": len(handles_seen_set),
            "handles_seen": sorted(handles_seen_set),
            "handles_cited_count": len(cited_handles),
            "handles_cited": sorted(cited_handles),
            "unresolved_authority_count": unresolved_auth_cnt,
            "detail": auth_detail,
        },
        "ai_execution": {
            "ai_enabled": bool(ai_enabled),
            "ai_status": ai_status,
            "reason": ai_skip_reason,
        },
    }
