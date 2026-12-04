"""Trustworthy 9-dimension review-status model for LawgicHub.

Strictly separates parsing/extraction completeness from substantive legal-review
completeness so that zero findings or unexecuted rules never produce a false
`fit_to_use` verdict or an unqualified `full` review status.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from .extractors import _doc_is_judgment_or_order, infer_document_roles

REVIEW_STATUS_VALUES = (
    "substantively_reviewed",
    "partially_reviewed",
    "parsed_only",
    "unsupported_document_type",
    "review_incomplete",
)

# Canonical deterministic rules / evaluators known to the engine.
_LIMITATION_EVALUATOR_CATALOG: Tuple[Tuple[str, str, str], ...] = (
    ("IT_TAX_LIMITATION", "is_income_tax", "Income-tax penalty / appeal limitation rules (s.275, s.249)"),
    ("CIVIL_APPEAL_LIMITATION", "is_pending_civil_appeal_limitation", "Civil appeal limitation (Limitation Act Art. 116 + s.12)"),
    ("CRIMINAL_DISCHARGE_LIMITATION", "is_criminal", "BNSS s.262(1) / CrPC criminal transition limitation"),
    ("NI_138_LIMITATION", "is_ni_138", "NI Act s.138/142 demand notice deadline"),
    ("ARBITRATION_S34_LIMITATION", "is_arbitration", "Arbitration Act s.34(3) challenge deadline"),
    ("LEASE_DURATION_CHECK", "is_lease", "Transfer of Property Act s.107 / Registration Act s.17 lease term check"),
    ("WRIT_LACHES_CHECK", "is_active_writ_or_227", "Constitution Art. 226 / 227 laches check"),
)

_METADATA_ONLY_STUBS: Tuple[Tuple[str, str], ...] = (
    ("CPA_69", "metadata_only stub — Consumer Protection Act s.69 check not implemented"),
    ("CGST_107", "metadata_only stub — CGST Act s.107 check not implemented"),
    ("CPC_O8_R1", "metadata_only stub — CPC Order VIII Rule 1 time-limit check not implemented"),
)

_GENERAL_DOMAIN_RULES: Tuple[Tuple[str, str, str], ...] = (
    ("INTERNAL_BAIL_DECL_CONTRADICTION", "is_criminal", "Bail prior-filing contradiction check"),
    ("CONTRACT_TAX_INCL_EXCL_CONFLICT", "is_contract", "Contract tax inclusive/exclusive clause conflict check"),
    ("CPC_O8_R3_5_UNANSWERED", "is_pleading_reply", "CPC Order VIII Rules 3–5 unanswered paragraph check"),
    ("SS_CODE_THRESHOLD", "is_labour_ss", "Code on Social Security worker threshold check"),
    ("POCSO_S19_DUTY", "has_pocso_signal", "POCSO Act s.19 mandatory reporting check"),
    ("BNS_BNSS_BSA_TRANSITION", "is_criminal", "BNS / BNSS / BSA vs IPC / CrPC / IEA transition check"),
    ("IT_270A_PENALTY", "is_income_tax", "Income-tax Act s.270A penalty percentage check"),
    ("HMA_S19_JURISDICTION", "has_family_signal", "Hindu Marriage Act s.19 territorial jurisdiction check"),
    ("COMPANIES_2_85_SMALL_CO", "has_company_signal", "Companies Act s.2(85) small company threshold check"),
    ("CPC_O6_R15_VERIFICATION", "is_pleading_reply", "CPC Order VI Rule 15 pleading verification check"),
)

_STRUCTURAL_CONSISTENCY_SCANS = (
    "ARITHMETIC_LIST_SUM_MISMATCH",
    "DRAFT_DUPLICATE_SENTENCE",
    "ANNEXURE_INDEX_PAGE_CONFLICT",
)


def _strip_page_markers(text: str) -> str:
    return re.sub(r"(?m)^=== Page \d+(?: ===|: NOT READ .*===)\s*", "", text or "").strip()


def _detect_single_doc_type(doc: Dict[str, Any], roles: Dict[str, Any], req_text: str) -> Tuple[str, str, bool, Optional[str]]:
    """Classify an individual document carefully without conflating court judgments with pleadings."""
    raw_text = doc.get("text") or ""
    clean = _strip_page_markers(raw_text)
    head = clean[:2500].lower()
    full_low = clean.lower()
    name_low = (doc.get("name") or "").lower()

    is_judg, is_sc = _doc_is_judgment_or_order(doc)
    is_sc_civil_appeal_hdr = bool(
        re.search(r"\bcivil\s+appeal\s+no\.?\s*\d+", head)
        or re.search(r"\bs\.?l\.?p\.?\s*\(\s*c\s*\)\s*no\.?", head)
        or is_sc
    )

    if is_judg:
        # Preserve deterministic civil-appeal review when user explicitly seeks appeal advice/copy exclusion
        # on a trial/subordinate court judgment (NOT a decided SC appellate judgment).
        if not is_sc and (
            roles.get("is_pending_civil_appeal_limitation")
            and (
                re.search(r"\b(?:copy\s+application|advise\s+on\s+(?:first\s+)?appeal|first\s+appeal)\b", full_low + " " + req_text.lower())
            )
        ):
            return "pleading", "pending_civil_appeal_bundle", True, None
        if is_sc_civil_appeal_hdr:
            return (
                "court_judgment",
                "supreme_court_civil_appeal_judgment",
                False,
                "Already-decided Supreme Court Civil Appeal judgment: substantive merits, precedent verification, and statutory vires fall outside the deterministic pleading/limitation rule suite.",
            )
        if (re.search(r"\b(?:order\s+sheet|order\s+pronounced|interim\s+order)\b", head) or "order" in name_low) and not re.search(r"\bj\s*u\s*d\s*g\s*m\s*e\s*n\s*t\b", head):
            return (
                "court_order",
                "judicial_order",
                False,
                "Judicial order document: substantive appellate or merits verification requires AI/manual legal review beyond deterministic rules.",
            )
        return (
            "court_judgment",
            "court_judgment",
            False,
            "Judicial judgment document: substantive legal evaluation falls outside the deterministic pleading/limitation rule suite.",
        )

    if roles.get("is_income_tax") and re.search(r"\b(?:appeal|246a|249|270a|275|form\s*(?:no\.?)?\s*35|cit\(a\))\b", full_low):
        return "tax_or_tribunal_appeal", "income_tax_proceeding", True, None
    if roles.get("is_arbitration"):
        return "arbitration_filing", "arbitration_s34_challenge", True, None
    if roles.get("is_ni_138"):
        return "ni138_notice_or_complaint", "ni_138_instrument", True, None
    if roles.get("is_pleading_reply") or re.search(r"\b(?:written\s+statement|plaint|counter|rejoinder|objections)\b", head):
        return "pleading", "civil_or_tribunal_pleading", True, None
    if roles.get("is_criminal") and re.search(r"\b(?:bail|discharge|application|petition|crl\.?m\.?p)\b", head):
        return "application_or_petition", "criminal_application_or_petition", True, None
    if roles.get("is_active_writ_or_227") or (roles.get("is_writ_or_227") and not roles.get("is_final_judgment_or_order")):
        return "application_or_petition", "writ_or_227_petition", True, None
    if roles.get("is_lease"):
        return "agreement_or_contract", "lease_or_tenancy_agreement", True, None
    if roles.get("is_contract"):
        return "agreement_or_contract", "commercial_contract_or_mou", True, None
    if re.search(r"\b(?:legal\s+notice|statutory\s+notice|demand\s+notice|show\s+cause\s+notice)\b", head) or "notice" in name_low:
        return "legal_notice", "legal_or_demand_notice", True, None
    if roles.get("is_labour_ss") or roles.get("has_pocso_signal"):
        return "representation_or_letter", "statutory_compliance_matter", True, None
    if re.search(r"\b(?:rti|representation|application)\b", head + " " + name_low):
        return (
            "representation_or_letter",
            "administrative_or_rti_document",
            False,
            "General administrative representation or RTI document with no matched specialized deterministic statute checks.",
        )
    return (
        "unknown_document",
        "unclassified_legal_text",
        False,
        "Document type does not match a specialized deterministic legal rule domain.",
    )


def classify_case_documents(
    case: Dict[str, Any],
    roles: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Classify the uploaded case bundle cleanly and distinguish court judgments from active filings."""
    resolved_roles = roles if roles is not None else infer_document_roles(case)
    docs = case.get("documents") or []
    req_text = ((case.get("request") or {}).get("text") or "").strip()

    per_doc: List[Dict[str, Any]] = []
    any_supported = False
    for d in docs:
        ptype, sub_type, supported, reason = _detect_single_doc_type(d, resolved_roles, req_text)
        if supported:
            any_supported = True
        per_doc.append(
            {
                "document": d.get("id"),
                "filename": d.get("name"),
                "format": d.get("format"),
                "primary_type": ptype,
                "sub_type": sub_type,
                "supported_for_deterministic_review": supported,
                "unsupported_reason": reason,
            }
        )

    if not per_doc:
        return {
            "primary_type": "unknown_document",
            "sub_type": "no_documents",
            "supported_for_deterministic_review": False,
            "unsupported_reason": "No readable document available for classification.",
            "classification_basis": "0 readable documents attached.",
            "domain_flags": dict(resolved_roles),
            "per_document": [],
        }

    # For multi-doc appellate bundles (e.g. plaint + lower-court judgment + appeal memo),
    # if at least one active filing/pleading/contract is present, the bundle IS supported.
    if any_supported and any(item["supported_for_deterministic_review"] for item in per_doc):
        chosen = next(item for item in per_doc if item["supported_for_deterministic_review"])
        primary_type = chosen["primary_type"]
        sub_type = chosen["sub_type"]
        supported_flag = True
        unsupported_reason = None
    else:
        chosen = per_doc[0]
        primary_type = chosen["primary_type"]
        sub_type = chosen["sub_type"]
        supported_flag = bool(chosen["supported_for_deterministic_review"])
        unsupported_reason = chosen["unsupported_reason"]

    active_flags = sorted(k for k, v in resolved_roles.items() if v)
    basis = f"Classified as {primary_type} ({sub_type}); active domain flags: {active_flags or ['none']}."
    return {
        "primary_type": primary_type,
        "sub_type": sub_type,
        "supported_for_deterministic_review": supported_flag,
        "unsupported_reason": unsupported_reason,
        "classification_basis": basis,
        "domain_flags": dict(resolved_roles),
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
        if c.get("handle"):
            cited.add(str(c["handle"]))
        if c.get("status") == "unresolved" or c.get("rule_status") == "unverified_legal_rule":
            unresolved_cnt += 1
    return cited, unresolved_cnt


def _normalize_calcs(calc_records: Sequence[Any]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for c in calc_records or []:
        if isinstance(c, dict):
            out.append(c)
        elif hasattr(c, "to_dict"):
            out.append(c.to_dict())
    return out


def build_review_status_report(
    case: Dict[str, Any],
    *,
    roles: Optional[Dict[str, Any]] = None,
    calc_records: Sequence[Any] = (),
    det_findings: Sequence[Dict[str, Any]] = (),
    public_findings: Sequence[Dict[str, Any]] = (),
    handles_seen: Optional[Set[str]] = None,
    det_enabled: bool = True,
    det_status: str = "succeeded",
    ai_enabled: bool = False,
    ai_status: str = "offline_skipped",
    ai_error: Optional[str] = None,
    mode: str = "deterministic_only",
    intended_review_kind: str = "full",
    actual_verdict: Optional[str] = None,
    skipped_docs_count: int = 0,
    total_uploaded_docs: Optional[int] = None,
) -> Dict[str, Any]:
    """Assemble the 9-dimension machine-readable status breakdown and overall review status."""
    docs = case.get("documents") or []
    resolved_roles = roles if roles is not None else infer_document_roles(case)
    classification = classify_case_documents(case, roles=resolved_roles)
    calcs = _normalize_calcs(calc_records)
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

    # 2. Text extraction completeness
    pages_total = 0
    pages_unread = 0
    readable_docs = 0
    ocr_failures_cnt = 0
    for d in docs:
        unread = list(d.get("unread_pages") or [])
        pages_unread += len(unread)
        ocr_failures_cnt += sum(
            1 for u in unread if "ocr" in str(u.get("why") or "").lower() or "scanned" in str(u.get("why") or "").lower()
        )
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

    # 4, 5, 6. Applicable, executed, and skipped checks
    checks_applicable: List[Dict[str, str]] = []
    checks_skipped: List[Dict[str, str]] = []
    supported_for_det = bool(classification["supported_for_deterministic_review"])

    for eval_id, role_key, desc in _LIMITATION_EVALUATOR_CATALOG:
        # Limitation evaluators apply only when role matches AND not a finalized appellate judgment.
        applies = bool(resolved_roles.get(role_key))
        if eval_id == "CIVIL_APPEAL_LIMITATION" and not resolved_roles.get("is_pending_civil_appeal_limitation"):
            applies = False
        if not det_enabled:
            checks_skipped.append({"rule_id": eval_id, "reason": f"Deterministic engine disabled in mode={mode}."})
        elif applies:
            checks_applicable.append({"rule_id": eval_id, "category": "limitation", "description": desc})
        else:
            why = (
                "Role is_final_judgment_or_order=True (already-decided judgment has no pending filing limit)"
                if resolved_roles.get("is_final_judgment_or_order") and role_key in ("is_pending_civil_appeal_limitation", "is_active_writ_or_227")
                else f"Precondition role {role_key}=False"
            )
            checks_skipped.append({"rule_id": eval_id, "reason": why})

    for stub_id, stub_reason in _METADATA_ONLY_STUBS:
        checks_skipped.append({"rule_id": stub_id, "reason": stub_reason})

    if det_enabled:
        all_text_low = "\n".join(_strip_page_markers(d.get("text") or "") for d in docs).lower()
        effective_flags = dict(resolved_roles)
        effective_flags["has_family_signal"] = bool(
            re.search(r"\b(?:hindu\s+marriage\s+act|divorce\s+petition|section\s+19\s+hma)\b", all_text_low)
        )
        effective_flags["has_company_signal"] = bool(
            re.search(r"\b(?:small\s+company|companies\s+act[^\n]{0,40}2\s*\(\s*85\s*\))\b", all_text_low)
        )
        for dom_id, role_key, desc in _GENERAL_DOMAIN_RULES:
            if effective_flags.get(role_key):
                checks_applicable.append({"rule_id": dom_id, "category": "statutory_domain", "description": desc})
            else:
                checks_skipped.append({"rule_id": dom_id, "reason": f"Domain trigger {role_key} not matched in document"})

    executed_calc_ids = sorted({str(c.get("rule_id")) for c in calcs if c.get("rule_id")})
    resolved_calcs = [c for c in calcs if c.get("status") != "unresolved"]
    unresolved_calcs = [c for c in calcs if c.get("status") == "unresolved"]
    det_finding_rule_ids = sorted({str(f.get("_rule_id") or f.get("problem", "")[:40]) for f in det_findings if isinstance(f, dict)})
    substantive_det_exec_count = len(resolved_calcs) + len(det_findings)

    checks_executed = {
        "limitation_calculators_run": executed_calc_ids,
        "calculations_count": len(calcs),
        "resolved_calculations_count": len(resolved_calcs),
        "unresolved_calculations_count": len(unresolved_calcs),
        "deterministic_findings_count": len(det_findings),
        "deterministic_rules_triggered": det_finding_rule_ids,
        "structural_scans_run": list(_STRUCTURAL_CONSISTENCY_SCANS) if det_enabled and readable_docs > 0 else [],
        "substantive_legal_checks_executed_count": substantive_det_exec_count,
    }

    ai_succeeded = ai_status == "succeeded"
    if not ai_succeeded:
        ai_skip_reason = (
            "ai_status=offline_skipped (deterministic_only mode; OpenRouter / external AI disabled by default)"
            if ai_status == "offline_skipped"
            else (ai_error or f"AI layer did not complete (ai_status={ai_status})")
        )
        checks_skipped.append(
            {"rule_id": "AI_SUBSTANTIVE_MERITS_AND_PRECEDENT_REVIEW", "reason": ai_skip_reason}
        )
    else:
        ai_skip_reason = None

    # 7. Statutory authority retrieval and verification
    cited_handles, unresolved_auth_cnt = _collect_cited_handles(public_findings, calcs)
    if unresolved_auth_cnt > 0 and len(cited_handles) == 0:
        auth_status = "unresolved"
        auth_detail = f"{unresolved_auth_cnt} statutory rule/version check(s) failed or remained unresolved; 0 authorities verified."
    elif len(cited_handles) > 0 and unresolved_auth_cnt > 0:
        auth_status = "partially_verified"
        auth_detail = f"{len(cited_handles)} handle(s) cited, while {unresolved_auth_cnt} rule verification(s) remained unresolved."
    elif len(cited_handles) > 0:
        auth_status = "verified_and_cited"
        auth_detail = f"{len(cited_handles)} verified handle(s) cited directly in findings or calculations."
    elif len(handles_seen_set) > 0:
        auth_status = "prefetched_unused"
        auth_detail = (
            f"{len(handles_seen_set)} statutory handle(s) prefetched via keyword match "
            f"({', '.join(sorted(handles_seen_set)[:5])}), but 0 authorities were verified against findings or calculations."
        )
    else:
        auth_status = "not_performed"
        auth_detail = "No statutory authority lookup or precedent verification was performed."

    # 9. Overall substantive review completeness & honest review_status
    disclosure_reasons: List[str] = []
    if text_status == "empty_or_unreadable" or ingestion_status == "failed":
        review_status = "review_incomplete"
        substantive_complete = False
        disclosure_reasons.append("No readable text could be extracted; legal review could not run.")
    elif not ai_succeeded:
        if len(public_findings) > 0 or len(resolved_calcs) > 0:
            review_status = "partially_reviewed"
            substantive_complete = False
            disclosure_reasons.append(
                f"Only offline deterministic checks ran ({len(public_findings)} finding(s), {len(resolved_calcs)} resolved calculation(s)); "
                f"full substantive AI/precedent review was not performed ({ai_status})."
            )
        elif len(unresolved_calcs) > 0 or ai_status in ("failed", "budget_exhausted", "could_not_review"):
            review_status = "review_incomplete"
            substantive_complete = False
            disclosure_reasons.append(ai_skip_reason or "Review stopped before completing substantive checks.")
        elif not supported_for_det:
            review_status = "unsupported_document_type"
            substantive_complete = False
            disclosure_reasons.append(
                classification.get("unsupported_reason")
                or "Document type is outside the offline deterministic rule suite and AI review did not run."
            )
        else:
            review_status = "parsed_only"
            substantive_complete = False
            disclosure_reasons.append(
                "Document was parsed cleanly, but 0 deterministic rules produced a finding or calculation and AI review was skipped."
            )
    else:
        # AI succeeded
        if text_status != "complete" or ingestion_status != "complete" or (det_enabled and det_status == "failed"):
            review_status = "partially_reviewed"
            substantive_complete = False
            if text_status != "complete":
                disclosure_reasons.append("Partial PDF/document coverage: unread pages were excluded from review.")
            if det_enabled and det_status == "failed":
                disclosure_reasons.append("Deterministic engine failed; only AI findings are reflected.")
        elif len(unresolved_calcs) > 0 and len(public_findings) == 0:
            review_status = "review_incomplete"
            substantive_complete = False
            disclosure_reasons.append("Key statutory/limitation preconditions remained unresolved.")
        else:
            review_status = "substantively_reviewed"
            substantive_complete = True

    if ai_status == "offline_skipped":
        msg = "AI review skipped (ai_status=offline_skipped in deterministic_only mode; $0.00 spend)."
        if msg not in disclosure_reasons:
            disclosure_reasons.append(msg)
    if det_enabled and len(calcs) == 0 and len(det_findings) == 0:
        disclosure_reasons.append("0 applicable deterministic limitation/statutory calculations executed (calculations_count=0).")
    if auth_status in ("not_performed", "prefetched_unused", "unresolved"):
        disclosure_reasons.append(f"Statutory/authority verification status: {auth_status} ({auth_detail})")

    return {
        "review_status": review_status,
        "substantive_review_complete": substantive_complete,
        "intended_review_kind": intended_review_kind,
        "verdict_claimed": actual_verdict,
        "verdict_trustworthy": bool(
            substantive_complete
            or (len(public_findings) > 0 and actual_verdict in ("fit_with_changes", "not_fit"))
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
        "checks_applicable": checks_applicable,
        "checks_executed": checks_executed,
        "checks_skipped": checks_skipped,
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
