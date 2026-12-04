"""Localhost LawgicHub Legal Document Review Server (Round 4.2).

Integrates the real Python review engine (`review_component`), document ingestion
(`review_component.ingestion`), SQLite statutory/judgment library (`trial_kit.lookups`),
and strict schema validator (`trial_kit.validate`) behind a local web API while
preserving strict Round 4.1 model and USD budget safety controls.
"""
from __future__ import annotations

import base64
from datetime import datetime, timezone
from email.parser import BytesParser
import glob
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import os
import sys
import threading
import uuid
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, unquote, urlparse

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from review_component import (
    BudgetExceededError,
    BudgetGuard,
    ModelConfigError,
    VALID_REVIEW_MODES,
    review,
)
from review_component.budget import ModelPricing
from review_component.ingestion import (
    MAX_UPLOAD_BYTES,
    build_case_from_uploads,
    ingest_uploaded_file,
)
from review_component.llm import redact_secrets, resolve_verified_model, validate_model_id
from review_component.prechecks import run_prechecks
from review_component.status import build_review_status_report
from tests.score_runs import score_case
from trial_kit.lookups import Lookups
from trial_kit.validate import validate

STATIC_DIR = os.path.join(ROOT, "gui_static")
MAX_REQUEST_BODY_BYTES = 45 * 1024 * 1024  # 45 MB max HTTP POST body


def _load_json(path: str) -> Any:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _list_runs() -> List[str]:
    runs_dir = os.path.join(ROOT, "runs")
    if not os.path.isdir(runs_dir):
        return []
    return sorted(
        d
        for d in os.listdir(runs_dir)
        if os.path.isdir(os.path.join(runs_dir, d)) and d != "gui_reviews"
    )


def _list_cases() -> List[str]:
    cids = sorted(
        os.path.basename(d) for d in glob.glob(os.path.join(ROOT, "cases", "D*")) if os.path.isdir(d)
    )
    if os.path.exists(os.path.join(ROOT, "example", "EX01.case.json")):
        cids.append("EX01")
    return cids


def _get_case_and_key(cid: str) -> Dict[str, Any]:
    if cid == "EX01":
        case = _load_json(os.path.join(ROOT, "example", "EX01.case.json"))
        return {"case": case, "key": None}
    cpath = os.path.join(ROOT, "cases", cid, "case.json")
    kpath = os.path.join(ROOT, "cases", cid, "key.json")
    case = _load_json(cpath)
    key = _load_json(kpath) if os.path.exists(kpath) else None
    return {"case": case, "key": key}


def _get_run_payload(run_name: str, cid: str) -> Dict[str, Any]:
    if cid == "EX01" and not os.path.exists(os.path.join(ROOT, "runs", run_name, "EX01.json")):
        out_path = os.path.join(ROOT, "example", "EX01.review.json")
        if os.path.exists(out_path):
            out = _load_json(out_path)
            case = _load_json(os.path.join(ROOT, "example", "EX01.case.json"))
            errs = validate(case, out, {"S-3235e9d49f", "S-2765715293"})
            return {"output": out, "handles": ["S-3235e9d49f", "S-2765715293"], "validate_errs": errs, "score": None}
        return {"output": None, "handles": [], "validate_errs": [], "score": None}

    out_path = os.path.join(ROOT, "runs", run_name, f"{cid}.json")
    if not os.path.exists(out_path):
        return {"output": None, "handles": [], "validate_errs": [], "score": None}

    out = _load_json(out_path)
    hpath = os.path.join(ROOT, "runs", run_name, f"{cid}.handles.json")
    handles = _load_json(hpath) if os.path.exists(hpath) else None
    ck = _get_case_and_key(cid)
    errs = validate(ck["case"], out, set(handles) if handles is not None else None)
    sc = score_case(cid, out, ck["key"]) if ck["key"] else None
    return {"output": out, "handles": handles or [], "validate_errs": errs, "score": sc}


def _build_run_overview(run_name: str) -> Dict[str, Any]:
    cases = _list_cases()
    summary_path = os.path.join(ROOT, "runs", run_name, "summary.json")
    raw_summary = _load_json(summary_path) if os.path.exists(summary_path) else {}
    row_meta = {r["case_id"]: r for r in raw_summary.get("rows", []) if isinstance(r, dict)}

    items = []
    for cid in cases:
        ck = _get_case_and_key(cid)
        case = ck["case"]
        key = ck["key"]
        rp = _get_run_payload(run_name, cid)
        meta = row_meta.get(cid, {})
        items.append(
            {
                "case_id": cid,
                "reply_language": (case.get("context") or {}).get("reply_language", "english"),
                "doc_count": len(case.get("documents") or []),
                "req_via": (case.get("request") or {}).get("via"),
                "req_focus": (case.get("request") or {}).get("focus"),
                "key_kind": key.get("review_kind") if key else None,
                "key_profile": key.get("profile") if key else None,
                "has_output": rp["output"] is not None,
                "fits": (len(rp["validate_errs"]) == 0) if rp["output"] is not None else None,
                "seconds": meta.get("seconds"),
                "usd": meta.get("usd"),
                "lookups": meta.get("lookups"),
                "score": rp["score"],
            }
        )

    return {
        "run": run_name,
        "summary": {
            "usd_total": raw_summary.get("usd_total"),
            "usd_mean": raw_summary.get("usd_mean"),
            "seconds_mean": raw_summary.get("seconds_mean"),
            "seconds_max": raw_summary.get("seconds_max"),
        },
        "items": items,
    }


def _sanitize_upload_public(rec: Dict[str, Any]) -> Dict[str, Any]:
    """Return UI-safe upload summary without internal server paths or raw bytes."""
    return {
        "upload_id": rec["upload_id"],
        "filename": rec["filename"],
        "extension": rec["extension"],
        "size_bytes": rec["size_bytes"],
        "sha256": rec["sha256"],
        "supported": rec["supported"],
        "parsing_status": rec["parsing_status"],
        "format": rec["format"],
        "pages_total": rec["pages_total"],
        "pages_read": rec["pages_read"],
        "pages_not_read": rec["pages_not_read"],
        "ocr_failures": rec["ocr_failures"],
        "ocr_capability": rec["ocr_capability"],
        "parsing_warnings": rec["parsing_warnings"],
        "parsing_errors": rec["parsing_errors"],
        "text_preview": rec["text_preview"],
        "pdf_revisions_count": rec.get("pdf_revisions_count"),
        "acroform_present": rec.get("acroform_present"),
        "annotations_count": rec.get("annotations_count"),
        "pdf_signatures": rec.get("pdf_signatures") or [],
    }


def _resolve_handle_metadata(lookups: Lookups, handle: str) -> Optional[Dict[str, Any]]:
    """Read-only lookup of citation/statute metadata for handles returned by the engine."""
    if not handle:
        return None
    try:
        if handle.startswith("J-"):
            j = lookups.get_judgment(handle)
            if j:
                return {
                    "handle": handle,
                    "kind": "judgment",
                    "label": j.get("title") or handle,
                    "court": j.get("court"),
                    "date": j.get("date"),
                    "citations": j.get("citations"),
                }
        con = getattr(lookups, "_con", None)
        if con is not None:
            row = con.execute(
                "select handle, act, unit, section, title from sections where handle = ?",
                (handle,),
            ).fetchone()
            if row:
                r = dict(row)
                sec_lbl = f"{r.get('act')} {r.get('unit', 'section')} {r.get('section')}"
                if r.get("title"):
                    sec_lbl += f" — {r['title']}"
                return {
                    "handle": handle,
                    "kind": "statute",
                    "label": sec_lbl.strip(),
                }
    except Exception:
        return None
    return None


class AppState:
    """Thread-safe in-memory state holding uploaded documents, Lookups DB, and completed reviews."""

    def __init__(self, lookups: Optional[Lookups] = None) -> None:
        self.lock = threading.RLock()
        self.lookups = lookups or Lookups()
        self.uploads: Dict[str, Dict[str, Any]] = {}
        self.reviews: Dict[str, Dict[str, Any]] = {}

    def add_upload(self, filename: str, data: bytes) -> Dict[str, Any]:
        uid = f"upl_{uuid.uuid4().hex[:12]}"
        rec = ingest_uploaded_file(filename, data, doc_id="doc_pending", upload_id=uid)
        with self.lock:
            self.uploads[uid] = rec
        return _sanitize_upload_public(rec)

    def remove_upload(self, upload_id: str) -> bool:
        with self.lock:
            return self.uploads.pop(upload_id, None) is not None

    def get_uploads(self, upload_ids: List[str]) -> List[Dict[str, Any]]:
        with self.lock:
            missing = [u for u in upload_ids if u not in self.uploads]
            if missing:
                raise KeyError(f"Unknown or removed upload_id(s): {missing}")
            return [self.uploads[u] for u in upload_ids]

    def save_review(self, payload: Dict[str, Any]) -> None:
        rid = payload["review_id"]
        with self.lock:
            self.reviews[rid] = payload

    def get_review(self, review_id: str) -> Optional[Dict[str, Any]]:
        with self.lock:
            return self.reviews.get(review_id)


def _execute_review_request(state: AppState, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
    raw_ids = body.get("upload_ids")
    if not isinstance(raw_ids, list) or not raw_ids or not all(isinstance(x, str) and x.strip() for x in raw_ids):
        return HTTPStatus.BAD_REQUEST, {
            "error": "upload_ids must be a non-empty list of uploaded document IDs.",
            "code": "invalid_upload_ids",
        }

    upload_ids = [x.strip() for x in raw_ids]
    try:
        upload_recs = state.get_uploads(upload_ids)
    except KeyError as exc:
        return HTTPStatus.NOT_FOUND, {"error": str(exc), "code": "upload_not_found"}

    mode = str(body.get("mode") or "deterministic_only").strip()
    if mode not in VALID_REVIEW_MODES:
        return HTTPStatus.BAD_REQUEST, {
            "error": f"Unsupported review mode {mode!r}; expected one of {VALID_REVIEW_MODES}.",
            "code": "invalid_mode",
        }

    request_text = body.get("request_text")
    acting_for = body.get("acting_for")
    reply_language = str(body.get("reply_language") or "english").strip().lower() or "english"

    # Strict Round 4.1 Safety & Cost Controls BEFORE any engine or OpenRouter call!
    budget_guard: Optional[BudgetGuard] = None
    verified_model: Optional[Dict[str, Any]] = None
    clean_model_id: Optional[str] = None
    model_catalog = body.get("model_catalog")

    if mode in ("ai_only", "hybrid"):
        if not bool(body.get("live_confirmed")):
            return HTTPStatus.BAD_REQUEST, {
                "error": (
                    "Live AI execution is disabled by default. To run AI-Only or Hybrid mode, "
                    "explicitly confirm live external API execution along with a verified model ID and positive USD budget cap."
                ),
                "code": "live_confirmation_required",
            }
        if not os.environ.get("OPENROUTER_API_KEY", "").strip():
            return HTTPStatus.BAD_REQUEST, {
                "error": "OPENROUTER_API_KEY is not configured on the backend; live OpenRouter calls cannot run.",
                "code": "missing_api_key",
            }
        raw_cap = body.get("max_budget_usd")
        try:
            cap_val = float(raw_cap) if raw_cap is not None else float("nan")
        except (TypeError, ValueError):
            cap_val = float("nan")
        if not math.isfinite(cap_val) or cap_val <= 0.0:
            return HTTPStatus.BAD_REQUEST, {
                "error": "A positive max_budget_usd cap is mandatory before executing live AI calls.",
                "code": "invalid_budget_cap",
            }
        try:
            clean_model_id = validate_model_id(body.get("model_id"), allow_env_default=False)
            verified_model = resolve_verified_model(
                clean_model_id,
                model_catalog=model_catalog if isinstance(model_catalog, list) else None,
                allow_live_catalog=bool(body.get("allow_live_catalog")),
            )
            pricing = ModelPricing.from_openrouter_pricing(
                verified_model.get("pricing"),
                source="verified_catalog",
            )
            budget_guard = BudgetGuard(max_budget_usd=cap_val, pricing=pricing)
            budget_guard.validate_configured()
        except (ModelConfigError, BudgetExceededError, ValueError) as exc:
            return HTTPStatus.BAD_REQUEST, {
                "error": redact_secrets(str(exc)),
                "code": "model_or_budget_guard_rejected",
            }

    review_id = f"rev_{uuid.uuid4().hex[:12]}"
    created_at = datetime.now(timezone.utc).isoformat()
    case, skipped_docs = build_case_from_uploads(
        upload_recs,
        case_id=review_id,
        request_text=request_text if isinstance(request_text, str) else None,
        acting_for=acting_for if isinstance(acting_for, str) else None,
        reply_language=reply_language,
    )

    doc_map_by_id: Dict[str, Dict[str, Any]] = {}
    usable_idx = 1
    for rec in upload_recs:
        if rec.get("document") is not None:
            doc_map_by_id[f"doc{usable_idx}"] = rec
            usable_idx += 1

    # If NO uploaded file produced readable text, fail closed honestly without calling any LLM.
    if not case["documents"]:
        reasons = "; ".join(
            d.get("reason") or "Unreadable" for d in skipped_docs
        ) or "No readable uploaded document."
        status_rep = build_review_status_report(
            case,
            calc_records=[],
            det_findings=[],
            public_findings=[],
            handles_seen=set(),
            det_enabled=mode != "ai_only",
            det_status="no_readable_documents",
            ai_enabled=False,
            ai_status="skipped_no_readable_documents",
            mode=mode,
            intended_review_kind="full",
            actual_verdict=None,
            skipped_docs_count=len(skipped_docs),
            total_uploaded_docs=len(upload_recs),
        )
        out = {
            "review_kind": "could_not_review",
            "language": reply_language,
            "verdict": None,
            "summary": f"Review could not run because no attached file yielded readable document text ({reasons}).",
            "findings": [],
            "handoff": None,
            "metadata": {
                "mode": mode,
                "deterministic_enabled": mode != "ai_only",
                "ai_enabled": False,
                "model_id": clean_model_id,
                "ai_status": "skipped_no_readable_documents",
                "deterministic_status": "no_readable_documents",
                "calculations_count": 0,
                "review_status": status_rep["review_status"],
                "substantive_review_complete": False,
                "intended_review_kind": "full",
                "review_status_report": status_rep,
            },
        }
        tel: Dict[str, Any] = {
            "case_id": review_id,
            "mode": mode,
            "model_id": clean_model_id,
            "model_version": (verified_model or {}).get("model_version"),
            "logical_requests": 0,
            "http_requests": 0,
            "retries": 0,
            "timeouts": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "total_tokens": 0,
            "estimated_max_cost_usd": 0.0,
            "actual_cost_usd": 0.0,
            "actual_cost_status": "not_applicable",
            "latency_ms": 0.0,
            "errors": [],
            "handles_seen": [],
        }
        v_errs = validate(case, out, set())
    else:
        tel = {}
        with state.lock:
            if mode == "deterministic_only":
                out = review(
                    case,
                    state.lookups,
                    mode="deterministic_only",
                    telemetry_out=tel,
                )
            else:
                out = review(
                    case,
                    state.lookups,
                    mode=mode,
                    model_id=clean_model_id,
                    verified_model=verified_model,
                    budget_guard=budget_guard,
                    require_explicit_model=True,
                    require_verified_model=True,
                    require_budget_guard=True,
                    telemetry_out=tel,
                )
            handles_seen = set(tel.get("handles_seen") or [])
            v_errs = validate(case, out, handles_seen)

    # Enrich findings strictly read-only for UI readability (keeping exact engine fields intact).
    rich_findings: List[Dict[str, Any]] = []
    with state.lock:
        for f in out.get("findings") or []:
            did = f.get("document")
            src_rec = doc_map_by_id.get(did or "", {})
            ev_refs = []
            for a in f.get("authorities") or []:
                h = a.get("handle")
                meta_h = _resolve_handle_metadata(state.lookups, h) if h else None
                ev_refs.append(
                    {
                        "handle": h,
                        "use": a.get("use"),
                        "label": (meta_h or {}).get("label"),
                        "kind": (meta_h or {}).get("kind"),
                        "court": (meta_h or {}).get("court"),
                        "date": (meta_h or {}).get("date"),
                        "citations": (meta_h or {}).get("citations"),
                    }
                )
            rich_findings.append(
                {
                    **f,
                    "document_name": src_rec.get("filename") or did,
                    "evidence_refs": ev_refs,
                }
            )

    # Build unified Coverage Report combining engine coverage[] and per-file parser telemetry.
    engine_cov = out.get("coverage") or (out.get("metadata") or {}).get("coverage_detail") or []
    cov_by_id = {c["document"]: c for c in engine_cov if isinstance(c, dict) and c.get("document")}

    coverage_docs: List[Dict[str, Any]] = []
    all_ocr_failures: List[Dict[str, Any]] = []
    all_warnings: List[str] = []
    total_pages_read = 0
    total_pages_unread = 0

    for rec in upload_recs:
        if rec.get("document") is None:
            for w in rec.get("parsing_warnings") or []:
                all_warnings.append(f"{rec['filename']}: {w}")
            continue
        matched_did = next((k for k, v in doc_map_by_id.items() if v is rec), None)
        ec = cov_by_id.get(matched_did or "", {})
        p_read = list(rec.get("pages_read") or [])
        p_unread_objs = list(rec.get("pages_not_read") or [])
        total_pages_read += len(p_read) if rec.get("format") == "pdf" else 1
        total_pages_unread += len(p_unread_objs)
        for of in rec.get("ocr_failures") or []:
            all_ocr_failures.append({"filename": rec["filename"], **of})
        for w in rec.get("parsing_warnings") or []:
            all_warnings.append(f"{rec['filename']}: {w}")
        coverage_docs.append(
            {
                "upload_id": rec["upload_id"],
                "document": matched_did,
                "filename": rec["filename"],
                "size_bytes": rec["size_bytes"],
                "format": rec["format"],
                "parsing_status": rec["parsing_status"],
                "read": ec.get("read") or ("not_read" if rec["parsing_status"] == "unreadable" else "partial" if p_unread_objs else "full"),
                "pages_total": rec.get("pages_total"),
                "pages_read": p_read,
                "pages_not_read": ec.get("pages_not_read") or [u.get("page") for u in p_unread_objs],
                "unread_reasons": p_unread_objs,
                "note": ec.get("note") or "",
                "pdf_revisions_count": rec.get("pdf_revisions_count"),
                "acroform_present": rec.get("acroform_present"),
                "pdf_signatures": rec.get("pdf_signatures") or [],
            }
        )

    meta_out = dict(out.get("metadata") or {})
    status_rep = dict(meta_out.get("review_status_report") or {})
    if not status_rep:
        status_rep = build_review_status_report(
            case,
            calc_records=[],
            det_findings=[],
            public_findings=rich_findings,
            handles_seen=set(tel.get("handles_seen") or []),
            det_enabled=bool(meta_out.get("deterministic_enabled", mode != "ai_only")),
            det_status=str(meta_out.get("deterministic_status") or "unknown"),
            ai_enabled=bool(meta_out.get("ai_enabled", False)),
            ai_status=str(meta_out.get("ai_status") or "offline_skipped"),
            ai_error=meta_out.get("ai_error"),
            mode=mode,
            intended_review_kind=str(meta_out.get("intended_review_kind") or out.get("review_kind") or "full"),
            actual_verdict=out.get("verdict"),
            skipped_docs_count=len(skipped_docs),
            total_uploaded_docs=len(upload_recs),
        )
    else:
        status_rep = dict(status_rep)
        status_rep["ingestion"] = {
            "status": "failed" if not case["documents"] else ("partial" if skipped_docs else "complete"),
            "documents_uploaded": len(upload_recs),
            "documents_processed": len(case["documents"]),
            "documents_skipped": len(skipped_docs),
        }
        if skipped_docs and status_rep.get("review_status") == "substantively_reviewed":
            status_rep["review_status"] = "partially_reviewed"
            status_rep["substantive_review_complete"] = False
            reasons_list = list(status_rep.get("disclosure_reasons") or [])
            reasons_list.append(f"{len(skipped_docs)} uploaded file(s) failed or were skipped during ingestion.")
            status_rep["disclosure_reasons"] = reasons_list

    eff_review_status = str(status_rep.get("review_status") or meta_out.get("review_status") or "review_incomplete")
    substantive_done = bool(status_rep.get("substantive_review_complete", False))
    payload: Dict[str, Any] = {
        "review_id": review_id,
        "created_at_utc": created_at,
        "mode": mode,
        "overview": {
            "review_kind": out.get("review_kind"),
            "intended_review_kind": status_rep.get("intended_review_kind") or meta_out.get("intended_review_kind") or out.get("review_kind"),
            "review_status": eff_review_status,
            "substantive_review_complete": substantive_done,
            "verdict": out.get("verdict"),
            "language": out.get("language"),
            "summary": out.get("summary"),
            "answer": out.get("answer"),
            "score": out.get("score"),
            "side": out.get("side"),
            "handoff": out.get("handoff"),
            "documents_uploaded": len(upload_recs),
            "documents_processed": len(case["documents"]),
            "documents_skipped": len(skipped_docs),
            "ingestion_status": (status_rep.get("ingestion") or {}).get("status"),
            "text_extraction_status": (status_rep.get("text_extraction") or {}).get("status"),
            "pages_read_count": total_pages_read,
            "pages_unread_count": total_pages_unread,
            "processing_time_ms": tel.get("latency_ms"),
            "calculations_count": meta_out.get("calculations_count", 0),
            "handles_seen_count": len(tel.get("handles_seen") or []),
            "authority_verification_status": (status_rep.get("authority_verification") or {}).get("status", "not_performed"),
            "document_classification": status_rep.get("document_classification"),
            "disclosure_reasons": status_rep.get("disclosure_reasons") or [],
            "review_status_report": status_rep,
            "section_analysis": meta_out.get("section_analysis") or {},
            "model_id": meta_out.get("model_id") or tel.get("model_id"),
            "model_version": meta_out.get("model_version") or tel.get("model_version"),
            "ai_status": meta_out.get("ai_status") or tel.get("ai_status"),
            "ai_error": meta_out.get("ai_error"),
            "partial_review": bool(meta_out.get("partial_review", False) or skipped_docs or total_pages_unread > 0 or not substantive_done),
            "validate_pass": len(v_errs) == 0,
            "validate_errors": v_errs,
        },
        "findings": rich_findings,
        "coverage_report": {
            "documents": coverage_docs,
            "ocr_failures": all_ocr_failures,
            "documents_skipped": skipped_docs,
            "parsing_warnings": all_warnings,
            "ocr_capability": "none_installed",
        },
        "telemetry": {
            "mode": tel.get("mode", mode),
            "model_id": tel.get("model_id"),
            "model_version": tel.get("model_version"),
            "prompt_version": tel.get("prompt_version"),
            "provider": tel.get("provider"),
            "logical_requests": tel.get("logical_requests", 0),
            "http_requests": tel.get("http_requests", 0),
            "retries": tel.get("retries", 0),
            "timeouts": tel.get("timeouts", 0),
            "input_tokens": tel.get("input_tokens"),
            "output_tokens": tel.get("output_tokens"),
            "total_tokens": tel.get("total_tokens"),
            "estimated_max_cost_usd": tel.get("estimated_max_cost_usd"),
            "actual_cost_usd": tel.get("actual_cost_usd"),
            "actual_cost_status": tel.get("actual_cost_status"),
            "unknown_usage_or_cost": bool(
                tel.get("actual_cost_status") == "unknown"
                or tel.get("actual_cost_usd") is None
                or tel.get("input_tokens") is None
                or tel.get("output_tokens") is None
            ),
            "latency_ms": tel.get("latency_ms", 0.0),
            "calculations_count": meta_out.get("calculations_count", 0),
            "calculations": tel.get("calculations") or [],
            "prechecks": tel.get("prechecks") or "",
            "handles_seen_count": len(tel.get("handles_seen") or []),
            "handles_seen": tel.get("handles_seen") or [],
            "deterministic_findings": tel.get("deterministic_findings") or [],
            "ai_findings": tel.get("ai_findings") or [],
            "merged_findings": tel.get("merged_findings") or [],
            "suppressed": tel.get("suppressed") or [],
            "duplicated": tel.get("duplicated") or [],
            "conflicting": tel.get("conflicting") or [],
            "lost_findings": tel.get("lost_findings") or [],
            "trace": tel.get("trace"),
            "errors": tel.get("errors") or [],
            "budget_summary": budget_guard.summary() if budget_guard is not None else None,
        },
        "raw_output": out,
    }
    state.save_review(payload)
    return HTTPStatus.OK, payload


def _parse_multipart_files(content_type: str, body: bytes) -> List[Tuple[str, bytes]]:
    raw_msg = (
        f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode("latin-1")
        + body
    )
    msg = BytesParser().parsebytes(raw_msg)
    if not msg.is_multipart():
        raise ValueError("Invalid multipart/form-data payload.")
    files: List[Tuple[str, bytes]] = []
    for part in msg.walk():
        if part.get_content_maintype() == "multipart":
            continue
        fname = part.get_filename()
        if fname is not None:
            payload = part.get_payload(decode=True)
            if payload is None:
                payload = b""
            files.append((fname, payload))
    return files


def create_handler(app_state: AppState):
    class LawgicHubHandler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=STATIC_DIR, **kwargs)

        def _send_json(self, obj: Any, status: int = HTTPStatus.OK) -> None:
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _read_body(self) -> bytes:
            try:
                length = int(self.headers.get("Content-Length") or "0")
            except ValueError:
                raise ValueError("Invalid Content-Length header.")
            if length <= 0:
                return b""
            if length > MAX_REQUEST_BODY_BYTES:
                raise ValueError(f"Request body too large ({length:,} bytes > {MAX_REQUEST_BODY_BYTES:,} limit).")
            return self.rfile.read(length)

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path

            if path == "/api/health":
                self._send_json(
                    {
                        "status": "ok",
                        "engine": "LawgicHub Code-First, AI-Second Legal Review Engine",
                        "default_mode": "deterministic_only",
                        "valid_modes": list(VALID_REVIEW_MODES),
                        "live_api_enabled_by_default": False,
                        "api_key_configured": bool(os.environ.get("OPENROUTER_API_KEY", "").strip()),
                        "default_model_id": "openai/gpt-5.6-luna",
                        "default_provider": "amazon-bedrock",
                        "default_reasoning_effort": "low",
                        "ocr_available": False,
                        "ocr_note": "No local OCR engine (Tesseract/Poppler) is configured; scanned PDFs and raster images cannot be OCR'd locally.",
                        "max_upload_bytes": MAX_UPLOAD_BYTES,
                        "supported_formats": [
                            {"ext": ".pdf", "label": "PDF (digital selectable text)", "notes": "Page numbers preserved; scanned image pages marked unread cleanly."},
                            {"ext": ".docx", "label": "Word (.docx)", "notes": "Pure-Python OOXML paragraph and table parser (pages are null per contract)."},
                            {"ext": ".txt", "label": "Plain Text (.txt)", "notes": "UTF-8 / UTF-16 / CP1252 text decoding."},
                            {"ext": ".md", "label": "Markdown (.md)", "notes": "UTF-8 / UTF-16 / CP1252 text decoding."},
                        ],
                    }
                )
                return

            if path.startswith("/api/review/"):
                rid = unquote(path[len("/api/review/") :]).strip("/")
                if not rid or "/" in rid:
                    self._send_json({"error": "Invalid review_id.", "code": "invalid_review_id"}, HTTPStatus.BAD_REQUEST)
                    return
                rev = app_state.get_review(rid)
                if rev is None:
                    self._send_json({"error": f"Review {rid!r} not found.", "code": "review_not_found"}, HTTPStatus.NOT_FOUND)
                    return
                self._send_json(rev)
                return

            # Preserved Benchmark Inspector endpoints
            if path == "/api/runs":
                self._send_json({"runs": _list_runs(), "cases": _list_cases()})
                return
            if path == "/api/overview":
                qs = parse_qs(parsed.query)
                run_name = (qs.get("run") or ["final"])[0]
                self._send_json(_build_run_overview(run_name))
                return
            if path == "/api/case":
                qs = parse_qs(parsed.query)
                cid = (qs.get("id") or ["D01"])[0]
                run_name = (qs.get("run") or ["final"])[0]
                compare_run = (qs.get("compare") or [""])[0]
                ck = _get_case_and_key(cid)
                payload = {
                    "case_id": cid,
                    "case": ck["case"],
                    "key": ck["key"],
                    "prechecks": run_prechecks(ck["case"]),
                    "primary": _get_run_payload(run_name, cid),
                    "compare": _get_run_payload(compare_run, cid) if compare_run else None,
                }
                self._send_json(payload)
                return

            if path == "/inspector":
                self.path = "/inspector.html"
            elif path == "/":
                self.path = "/index.html"
            super().do_GET()

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path

            if path == "/api/review/upload":
                try:
                    body = self._read_body()
                except ValueError as exc:
                    self._send_json({"error": str(exc), "code": "invalid_body"}, HTTPStatus.BAD_REQUEST)
                    return

                ctype = self.headers.get("Content-Type") or ""
                uploads_out: List[Dict[str, Any]] = []

                if "multipart/form-data" in ctype.lower():
                    try:
                        parsed_files = _parse_multipart_files(ctype, body)
                    except ValueError as exc:
                        self._send_json({"error": str(exc), "code": "invalid_multipart"}, HTTPStatus.BAD_REQUEST)
                        return
                    if not parsed_files:
                        self._send_json({"error": "No file fields uploaded in multipart request.", "code": "empty_upload"}, HTTPStatus.BAD_REQUEST)
                        return
                    for fname, fbytes in parsed_files:
                        uploads_out.append(app_state.add_upload(fname, fbytes))
                elif "application/json" in ctype.lower():
                    try:
                        jbody = json.loads(body.decode("utf-8"))
                    except Exception:
                        self._send_json({"error": "Invalid JSON upload payload.", "code": "invalid_json"}, HTTPStatus.BAD_REQUEST)
                        return
                    items = jbody.get("files") if isinstance(jbody.get("files"), list) else [jbody]
                    for item in items:
                        if not isinstance(item, dict) or not item.get("filename"):
                            self._send_json({"error": "JSON upload requires 'filename' and base64/text content.", "code": "invalid_upload_item"}, HTTPStatus.BAD_REQUEST)
                            return
                        if "content_base64" in item:
                            try:
                                raw_b = base64.b64decode(str(item["content_base64"]), validate=True)
                            except Exception:
                                self._send_json({"error": f"Invalid base64 content for {item.get('filename')!r}.", "code": "invalid_base64"}, HTTPStatus.BAD_REQUEST)
                                return
                        elif "text" in item and isinstance(item["text"], str):
                            raw_b = item["text"].encode("utf-8")
                        else:
                            self._send_json({"error": "Upload item missing 'content_base64' or 'text'.", "code": "missing_content"}, HTTPStatus.BAD_REQUEST)
                            return
                        uploads_out.append(app_state.add_upload(str(item["filename"]), raw_b))
                else:
                    self._send_json(
                        {"error": "Unsupported Content-Type; use multipart/form-data or application/json.", "code": "unsupported_content_type"},
                        HTTPStatus.UNSUPPORTED_MEDIA_TYPE,
                    )
                    return

                self._send_json(
                    {
                        "uploads": uploads_out,
                        "upload": uploads_out[0] if len(uploads_out) == 1 else None,
                    }
                )
                return

            if path == "/api/review/run":
                try:
                    body = self._read_body()
                    jbody = json.loads(body.decode("utf-8") or "{}")
                    if not isinstance(jbody, dict):
                        raise ValueError("JSON body must be an object.")
                except Exception as exc:
                    self._send_json({"error": f"Invalid JSON request body: {exc}", "code": "invalid_json"}, HTTPStatus.BAD_REQUEST)
                    return
                status_code, resp_obj = _execute_review_request(app_state, jbody)
                self._send_json(resp_obj, status_code)
                return

            self._send_json({"error": f"Unknown endpoint {path!r}.", "code": "not_found"}, HTTPStatus.NOT_FOUND)

        def do_DELETE(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            if path.startswith("/api/review/upload/"):
                uid = unquote(path[len("/api/review/upload/") :]).strip("/")
                removed = app_state.remove_upload(uid)
                if not removed:
                    self._send_json({"error": f"Upload {uid!r} not found.", "code": "upload_not_found"}, HTTPStatus.NOT_FOUND)
                    return
                self._send_json({"deleted": True, "upload_id": uid})
                return
            self._send_json({"error": f"Unknown DELETE endpoint {path!r}.", "code": "not_found"}, HTTPStatus.NOT_FOUND)

        def log_message(self, format: str, *args) -> None:
            pass

    return LawgicHubHandler


def create_server(host: str = "127.0.0.1", port: int = 8765, *, lookups: Optional[Lookups] = None) -> ThreadingHTTPServer:
    state = AppState(lookups=lookups)
    return ThreadingHTTPServer((host, port), create_handler(state))


def _load_dotenv_if_present() -> None:
    env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    if not os.path.isfile(env_path):
        return
    try:
        with open(env_path, "r", encoding="utf-8") as fh:
            for raw in fh:
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, val = line.split("=", 1)
                key = key.strip()
                val = val.strip().strip('"').strip("'")
                if key:
                    os.environ.setdefault(key, val)
    except OSError:
        pass


def main() -> None:
    _load_dotenv_if_present()
    port = int(os.environ.get("PORT", "8765"))
    server = create_server("127.0.0.1", port)
    print(f"LawgicHub Legal Document Review running at http://127.0.0.1:{port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
