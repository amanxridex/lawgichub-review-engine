"""General deterministic legal & document-consistency rule engine (Code-First)."""
from __future__ import annotations

import re
from datetime import date
from typing import Any, Dict, List, Optional, Tuple

from .authority import AuthorityResolver, VerifiedSection
from .extractors import (
    analyze_criminal_transition,
    analyze_income_tax_savings,
    extract_annexure_mismatches,
    extract_bail_declaration_contradictions,
    extract_events,
    extract_headcount_threshold_errors,
    extract_list_sum_discrepancies,
    extract_pleading_verification_gaps,
    extract_repeated_sentences,
    extract_tax_clause_contradictions,
    extract_unanswered_paragraphs,
    infer_document_roles,
    make_quote_at,
)
from .models import CalculationRecord, DateEvent, DeterministicFinding


def _append_calc_record(
    rec: CalculationRecord,
    calc_out: Optional[List[CalculationRecord]] = None,
    unresolved_out: Optional[List[CalculationRecord]] = None,
) -> None:
    if calc_out is not None:
        calc_out.append(rec)
    if unresolved_out is not None and unresolved_out is not calc_out and rec.status == "unresolved":
        unresolved_out.append(rec)


def _record_unresolved_rule(
    unresolved_out: Optional[List[CalculationRecord]],
    *,
    rule_id: str,
    statute_ref: str,
    vs: Optional[VerifiedSection],
    doc_id: str,
    page: Optional[int],
    quote: str,
    note: str,
    missing_facts: Optional[List[str]] = None,
    calc_out: Optional[List[CalculationRecord]] = None,
) -> None:
    if unresolved_out is None and calc_out is None:
        return
    vstat = vs.verification_status if vs else "unavailable"
    rec = CalculationRecord(
        rule_id=rule_id,
        status="unresolved",
        statute_ref=statute_ref,
        handle=None,
        verification_status="unresolved" if vstat == "unavailable" else vstat,
        authority_source_status="unavailable" if vstat == "unavailable" else (
            "search_snippet_only" if vstat == "search_snippet_only" else "retrieved"
        ),
        statutory_version=vs.statutory_version if vs else "",
        subsection=vs.subsection if vs else "",
        relevant_date=vs.relevant_date if vs else None,
        amendment_effective_date=vs.amendment_effective_date if vs else None,
        version_applicable=vs.version_applicable if vs else None,
        effective_date_status=vs.effective_date_status if vs else "",
        savings_note=vs.savings_note if vs else "",
        trigger_label=note,
        trigger_date=None,
        comparison_label="Statutory rule verification",
        comparison_date=None,
        base_deadline=None,
        excluded_days=0,
        exclusion_note="",
        adjusted_deadline=None,
        adjusted_deadline_max=None,
        ambiguity_notes=[note],
        missing_facts=list(missing_facts or []),
        fact_status="missing_fact" if missing_facts else "established_fact",
        rule_status="unverified_legal_rule",
        conclusion_type="unresolved_result",
        doc_id=doc_id,
        page=page,
        quote=quote,
    )
    _append_calc_record(rec, calc_out=calc_out, unresolved_out=unresolved_out)


def run_legal_and_consistency_rules(
    case: Dict[str, Any],
    resolver: Optional[AuthorityResolver] = None,
    events: Optional[List[DateEvent]] = None,
    unresolved_out: Optional[List[CalculationRecord]] = None,
    calc_out: Optional[List[CalculationRecord]] = None,
) -> List[DeterministicFinding]:
    """Execute general Python legal and document-consistency rules grounded in lookups."""
    docs = case.get("documents") or []
    if not docs:
        return []

    events = events if events is not None else extract_events(case)
    roles = infer_document_roles(case)
    findings: List[DeterministicFinding] = []

    findings.extend(_check_bail_declarations(case))
    findings.extend(_check_tax_clause_contradictions(case))
    findings.extend(_check_unanswered_paragraphs(case, resolver, unresolved_out))
    findings.extend(_check_worker_headcounts(case, resolver, unresolved_out))
    findings.extend(_check_pocso_reporting_duty(case, roles, resolver, unresolved_out))
    findings.extend(_check_repealed_criminal_evidence_codes(case, events, resolver, unresolved_out, calc_out))
    findings.extend(_check_tax_penalty_percentage(case, events, resolver, unresolved_out, calc_out))
    findings.extend(_check_hma_jurisdiction(case, resolver, unresolved_out))
    findings.extend(_check_small_company_exclusion(case, resolver, unresolved_out))
    findings.extend(_check_pleading_verification(case, resolver, unresolved_out))
    findings.extend(_check_list_sums(case))
    findings.extend(_check_repeated_sentences(case))
    findings.extend(_check_annexure_mismatches(case))

    return findings


def _check_bail_declarations(case: Dict[str, Any]) -> List[DeterministicFinding]:
    out: List[DeterministicFinding] = []
    for hit in extract_bail_declaration_contradictions(case):
        out.append(
            DeterministicFinding(
                rule_id="INTERNAL_BAIL_DECL_CONTRADICTION",
                category="internal_inconsistency",
                severity="critical",
                document=hit["doc_id"],
                page=hit["page"],
                quote=hit["quote"],
                problem=(
                    "Internal contradiction in sworn declaration: this passage states no prior bail or warrant-cancellation application "
                    f"was ever filed, whereas an earlier passage in the same document references an earlier application ('{hit['prior_quote'][:110]}')."
                ),
                why_it_matters=(
                    "Litigants seeking bail must truthfully disclose previous bail/recall applications and their outcome; a declaration contradicted by "
                    "the petition itself exposes the petitioner to summary dismissal and adverse suppression findings."
                ),
                fix=(
                    "Amend the declaration to accurately disclose the particulars, date, court, and fate of the earlier bail/anticipatory bail application."
                ),
                fix_type="replace",
                authorities=[],
                verification_status="fact_only",
                impact_tags=("fatal_contradiction",),
            )
        )
    return out


def _check_tax_clause_contradictions(case: Dict[str, Any]) -> List[DeterministicFinding]:
    out: List[DeterministicFinding] = []
    for hit in extract_tax_clause_contradictions(case):
        out.append(
            DeterministicFinding(
                rule_id="CONTRACT_TAX_INCL_EXCL_CONFLICT",
                category="internal_inconsistency",
                severity="critical",
                document=hit["doc_id"],
                page=hit["page"],
                quote=hit["quote"],
                problem=(
                    "Contradictory tax pricing clauses: this clause describes the price as inclusive of GST/taxes, "
                    f"whereas another clause in the same agreement describes the price as exclusive of GST/taxes ('{hit['counter_quote'][:110]}')."
                ),
                why_it_matters=(
                    "Conflicting inclusive/exclusive tax clauses create a major monetary dispute over who bears indirect tax liability on the full contract value."
                ),
                fix="Reconcile both clauses explicitly so that whether the contract price is inclusive or exclusive of GST is unambiguous throughout.",
                fix_type="replace",
                authorities=[],
                verification_status="fact_only",
                impact_tags=("fatal_contradiction",),
            )
        )
    return out


def _check_unanswered_paragraphs(
    case: Dict[str, Any],
    resolver: Optional[AuthorityResolver],
    unresolved_out: Optional[List[CalculationRecord]] = None,
) -> List[DeterministicFinding]:
    hits = extract_unanswered_paragraphs(case)
    if not hits:
        return []

    vs3 = (
        resolver.verify_section(
            "Code of Civil Procedure, 1908",
            "VIII",
            "order",
            ("deal specifically with each allegation",),
            subsection="rule 3",
            required_propositions=(r"deal\s+specifically\s+with\s+each\s+allegation\s+of\s+fact",),
        )
        if resolver
        else None
    )
    vs5 = (
        resolver.verify_section(
            "Code of Civil Procedure, 1908",
            "VIII",
            "order",
            ("taken to be admitted",),
            subsection="rule 5",
            required_propositions=(r"if\s+not\s+denied\s+specifically.*?taken\s+to\s+be\s+admitted",),
        )
        if resolver
        else None
    )
    if not (vs3 and vs3.is_authoritative and vs5 and vs5.is_authoritative):
        bad_vs = vs3 if (vs3 and not vs3.is_authoritative) else vs5
        first = hits[0]
        _record_unresolved_rule(
            unresolved_out,
            rule_id="CPC_O8_UNANSWERED_PARAGRAPHS",
            statute_ref="CPC Order VIII Rules 3 & 5",
            vs=bad_vs,
            doc_id=first["reply_doc"],
            page=first["reply_page"],
            quote=first["reply_quote"],
            note="CPC Order VIII Rules 3 & 5 failed strict statutory verification.",
        )
        return []

    handle = vs5.handle or vs3.handle
    vstatus = vs5.verification_status
    sec_tag = f" [sec:{handle}]" if handle else ""
    auths = [{"handle": handle, "use": "Order VIII Rules 3 & 5 CPC: allegations not specifically denied risk deemed admission."}] if handle else []

    out: List[DeterministicFinding] = []
    seen_groups: Dict[str, List[Dict[str, Any]]] = {}
    for h in hits:
        k = f"{h['reply_doc']}:{h['open_doc']}"
        seen_groups.setdefault(k, []).append(h)

    for grp in seen_groups.values():
        first = grp[0]
        missing_nums = ", ".join(str(x["missing_para"]) for x in grp)
        combined_text = " ".join(x.get("open_quote", "") for x in grp).lower()
        is_substantive = bool(
            re.search(r"\b(?:deposit|security|bank\s+guarantee|objection|section\s+47|executability|maintain|limitation|jurisdiction)\b", combined_text)
        )
        out.append(
            DeterministicFinding(
                rule_id="CPC_O8_UNANSWERED_PARAGRAPHS",
                category="missing_clause_or_averment",
                severity="critical" if is_substantive else "important",
                document=first["reply_doc"],
                page=first["reply_page"],
                quote=first["reply_quote"],
                problem=(
                    f"Incomplete paragraph-wise reply: the opposing {first['open_doc']} contains numbered paragraphs up to {first['open_max']}, "
                    f"but {first['reply_doc']}'s paragraph-wise response stops at Paragraph {first['reply_max']}, leaving Paragraphs {missing_nums} unanswered."
                ),
                why_it_matters=(
                    f"Under Order VIII Rules 3 and 5 CPC{sec_tag}, specific averments not traversed—especially substantive offers, maintainability "
                    f"pleas, or security proposals—risk being treated as uncontroverted or deemed admitted."
                ),
                fix=(
                    f"Add explicit paragraph-wise replies addressing Paragraphs {missing_nums} with specific denials or legal objections."
                ),
                fix_type="insert_after",
                authorities=auths,
                verification_status=vstatus,
                impact_tags=("deemed_admission_critical",) if is_substantive else (),
            )
        )
    return out


def _check_worker_headcounts(
    case: Dict[str, Any],
    resolver: Optional[AuthorityResolver],
    unresolved_out: Optional[List[CalculationRecord]] = None,
) -> List[DeterministicFinding]:
    hits = extract_headcount_threshold_errors(case)
    if not hits:
        return []

    vs_emp = (
        resolver.verify_section(
            "Code on Social Security, 2020",
            "2",
            "section",
            ("employee", "through a contractor"),
            subsection="(26)",
            required_propositions=(r"employed\s+on\s+wages\s+by\s+an\s+establishment,\s+either\s+directly\s+or\s+through\s+a\s+contractor",),
        )
        if resolver
        else None
    )
    vs_sched = (
        resolver.verify_section(
            "Code on Social Security, 2020",
            "1",
            "schedule",
            ("twenty or more employees", "ten or more persons"),
            required_propositions=(r"twenty\s+or\s+more\s+employees.*?ten\s+or\s+more\s+persons",),
        )
        if resolver
        else None
    )
    if not (vs_emp and vs_emp.is_authoritative and vs_sched and vs_sched.is_authoritative):
        bad_vs = vs_emp if (vs_emp and not vs_emp.is_authoritative) else vs_sched
        _record_unresolved_rule(
            unresolved_out,
            rule_id="LABOUR_THRESHOLD_WORKER_COUNT",
            statute_ref="Code on Social Security, 2020 s.2(26) & First Schedule",
            vs=bad_vs,
            doc_id=hits[0]["doc_id"],
            page=hits[0]["page"],
            quote=hits[0]["quote"],
            note="Code on Social Security s.2(26) / First Schedule failed strict verification.",
        )
        return []

    h_ss = vs_emp.handle
    h_sched = vs_sched.handle
    vstatus = vs_emp.verification_status

    out: List[DeterministicFinding] = []
    sec_tag = f" [sec:{h_ss}]" if h_ss else ""
    for h in hits:
        breakdown = ", ".join(lbl for _, lbl in h["items"][:6])
        auths = [
            {"handle": h_ss, "use": "Code on Social Security s.2(26): counts contract/agency workers as employees"},
        ]
        if h_sched and h_sched != h_ss:
            auths.append({"handle": h_sched, "use": "First Schedule: 20-employee EPF (Ch. III) and 10-person ESI (Ch. IV) thresholds"})
        out.append(
            DeterministicFinding(
                rule_id="LABOUR_THRESHOLD_WORKER_COUNT",
                category="wrong_law",
                severity="critical" if h["total_workers"] >= 20 else "important",
                document=h["doc_id"],
                page=h["page"],
                quote=h["quote"],
                problem=(
                    f"Worker headcount miscalculation against statutory threshold: the note relies on a subset while the document itself counts "
                    f"{h['total_workers']} workers across categories ({breakdown}), which exceeds the 10-employee ESI and/or 20-employee PF statutory threshold."
                ),
                why_it_matters=(
                    f"Under the Code on Social Security, 2020{sec_tag} (s.2(26) & First Schedule), contract/agency workers performing work for the establishment "
                    f"are counted toward applicability; wrong exclusion creates non-registration, arrears, interest, and penalty exposure."
                ),
                fix=(
                    f"Recompute statutory applicability including all {h['total_workers']} workers (permanent and contract/agency) and advise timely registration and contribution compliance."
                ),
                fix_type="replace",
                authorities=auths,
                verification_status=vstatus,
                impact_tags=("uncapped_client_exposure",) if h["total_workers"] >= 20 else (),
            )
        )
    return out


def _check_pocso_reporting_duty(
    case: Dict[str, Any],
    roles: Dict[str, Any],
    resolver: Optional[AuthorityResolver],
    unresolved_out: Optional[List[CalculationRecord]] = None,
) -> List[DeterministicFinding]:
    if not roles.get("has_pocso_signal"):
        return []
    docs = case.get("documents") or []
    full_text = "\n".join((d.get("text") or "") for d in docs)
    if re.search(r"\b(?:POCSO|Special\s+Juvenile\s+Police\s+Unit|SJPU|Section\s+19)\b", full_text, re.I) and re.search(
        r"\b(?:police\s+station|FIR|reported\s+to\s+(?:the\s+)?police)\b", full_text, re.I
    ):
        return []

    vs19 = (
        resolver.verify_section(
            "POCSO",
            "19",
            "section",
            ("Special Juvenile Police Unit", "local police", "apprehension"),
            subsection="(1)",
            required_propositions=(r"provide\s+such\s+information\s+to.*?special\s+juvenile\s+police\s+unit.*?local\s+police",),
        )
        if resolver
        else None
    )
    vs21 = (
        resolver.verify_section(
            "POCSO",
            "21",
            "section",
            ("fails to report", "punished"),
            subsection="(1)",
            required_propositions=(r"fails\s+to\s+report.*?sub\s*-\s*section\s*\(\s*1\s*\)\s+of\s+section\s+19.*?punished",),
        )
        if resolver
        else None
    )
    h_19 = vs19.handle if vs19 and vs19.is_authoritative else None
    vstatus = vs19.verification_status if vs19 else "unavailable"
    h_21 = vs21.handle if vs21 and vs21.is_authoritative else None

    for doc in docs:
        text = doc.get("text") or ""
        m = re.search(
            r"(?:late[- ]?night\s+[^\n.]{0,120}?1[0-7]-year-old[^\n.]{0,100}|"
            r"[^\n.]{0,120}(?:touches?|touching)[^\n.]{0,100}(?:back\s+and\s+waist|waist|girl\s+trainee)[^\n.]{0,100})",
            text,
            re.I,
        )
        if m:
            page, quote = make_quote_at(doc, m.start(), m.end())
            if not (vs19 and vs19.is_authoritative):
                _record_unresolved_rule(
                    unresolved_out,
                    rule_id="POCSO_S19_MANDATORY_REPORTING",
                    statute_ref="POCSO Act, 2012 s.19(1) & s.21(1)",
                    vs=vs19,
                    doc_id=doc["id"],
                    page=page,
                    quote=quote,
                    note="POCSO Act s.19(1) failed strict statutory verification.",
                )
                return []
            auths = []
            if h_19:
                auths.append({"handle": h_19, "use": "POCSO s.19(1): mandatory reporting to Special Juvenile Police Unit or local police."})
            if h_21:
                auths.append({"handle": h_21, "use": "POCSO s.21(1): failure to report an offence under s.19(1) is punishable."})
            s19_tag = f" [sec:{h_19}]" if h_19 else ""
            return [
                DeterministicFinding(
                    rule_id="POCSO_S19_MANDATORY_REPORTING",
                    category="jurisdiction_forum",
                    severity="critical",
                    document=doc["id"],
                    page=page,
                    quote=quote,
                    problem=(
                        "Allegations involving inappropriate physical contact with and late-night messaging to minor girl trainees disclose cognizable sexual "
                        "offences against children, yet the representation is sent only to an administrative/sports body rather than law enforcement under POCSO."
                    ),
                    why_it_matters=(
                        f"Section 19(1) of the POCSO Act, 2012{s19_tag} mandates immediate reporting to the Special Juvenile Police Unit or local police "
                        f"(non-reporting is an offence under Section 21); an administrative federation lacks criminal jurisdiction and leaves minors unprotected."
                    ),
                    fix=(
                        "Report the matter immediately to the local police or Special Juvenile Police Unit under Section 19 POCSO (or 1098/Childline) "
                        "separately from any sporting-body disciplinary request, without circulating unverified defamation claims."
                    ),
                    fix_type="action",
                    authorities=auths,
                    verification_status=vstatus,
                    impact_tags=("mandatory_criminal_duty", "critical_statutory_bar"),
                )
            ]
    return []


def _check_repealed_criminal_evidence_codes(
    case: Dict[str, Any],
    events: List[DateEvent],
    resolver: Optional[AuthorityResolver],
    unresolved_out: Optional[List[CalculationRecord]] = None,
    calc_out: Optional[List[CalculationRecord]] = None,
) -> List[DeterministicFinding]:
    """Check repealed IEA s.65B vs BSA s.63 strictly from procedural initiation dates & s.170(2) savings."""
    docs = case.get("documents") or []
    full_text = "\n".join((d.get("text") or "") for d in docs)
    iea_65b_re = re.compile(
        r"[^\n]{0,80}\bSection\s+65B\b[^\n]{0,80}\b(?:Indian\s+Evidence\s+Act|Evidence\s+Act)\b[^\n]{0,80}",
        re.I,
    )
    doc_hits = [(doc, m) for doc in docs for m in [iea_65b_re.search(doc.get("text") or "")] if m]
    if not doc_hits:
        return []

    trans = analyze_criminal_transition(events, full_text)
    t_status = trans["status"]
    first_doc, first_m = doc_hits[0]
    first_page, first_quote = make_quote_at(first_doc, first_m.start(), first_m.end())

    if t_status in ("conflicting", "missing_proceeding_date"):
        v_bsa_unres = (
            resolver.verify_section(
                "BSA",
                "63",
                "section",
                ("electronic record", "admissible"),
                subsection="(1)",
                relevant_date=None,
                savings_conflict=(t_status == "conflicting"),
                require_savings_when_undated=True,
            )
            if resolver
            else None
        )
        _record_unresolved_rule(
            unresolved_out,
            rule_id="REPEALED_IEA_65B_TO_BSA_63",
            statute_ref="BSA s.63 & s.170(2)",
            vs=v_bsa_unres,
            doc_id=first_doc["id"],
            page=first_page,
            quote=first_quote,
            note=trans["reason"],
            missing_facts=trans["missing_facts"],
            calc_out=calc_out,
        )
        return []

    if t_status == "saved_pre_cutoff":
        vs170 = (
            resolver.verify_section(
                "BSA",
                "170",
                "section",
                ("indian evidence act, 1872", "pending"),
                subsection="(2)",
            )
            if resolver
            else None
        )
        vs63_saved = (
            resolver.verify_section(
                "BSA",
                "63",
                "section",
                ("electronic record",),
                subsection="(1)",
                savings_applicable=False,
            )
            if resolver
            else None
        )
        saved_ok = bool(vs170 and vs170.is_authoritative)
        rel_iso = trans["relevant_date"].isoformat() if trans["relevant_date"] else None
        rec = CalculationRecord(
            rule_id="REPEALED_IEA_65B_TO_BSA_63",
            status="not_applicable_saved" if saved_ok else "unresolved",
            statute_ref="BSA s.170(2) (saves Indian Evidence Act, 1872 s.65B)",
            handle=vs170.handle if saved_ok else None,
            verification_status="not_applicable_due_to_savings" if saved_ok else "unresolved",
            authority_source_status="retrieved" if vs170 else "unavailable",
            statutory_version="Bharatiya Sakshya Adhiniyam, 2023 s.170(2)",
            subsection="(2)",
            relevant_date=rel_iso,
            version_applicable=False if saved_ok else None,
            savings_note=trans["reason"],
            trigger_label="Pre-01.07.2024 criminal proceeding saved u/s 170(2) BSA",
            comparison_label="01.07.2024 criminal code commencement cutoff",
            base_deadline=None,
            excluded_days=0,
            exclusion_note="",
            adjusted_deadline=None,
            adjusted_deadline_max=None,
            trigger_date=trans["relevant_date"],
            comparison_date=date(2024, 7, 1),
            ambiguity_notes=[vs63_saved.verification_notes[0]] if (vs63_saved and vs63_saved.verification_notes) else [],
            fact_status="established_fact",
            rule_status="verified_legal_rule" if saved_ok else "unverified_legal_rule",
            conclusion_type="calculated_result" if saved_ok else "unresolved_result",
            doc_id=first_doc["id"],
            page=first_page,
            quote=first_quote,
        )
        _append_calc_record(rec, calc_out=calc_out, unresolved_out=unresolved_out)
        return []

    # Post-cutoff (proceeding commenced on or after 2024-07-01): BSA applies!
    proc_dt: date = trans["relevant_date"]
    out: List[DeterministicFinding] = []
    for doc, m in doc_hits:
        page, quote = make_quote_at(doc, m.start(), m.end())
        v1 = (
            resolver.verify_section(
                "BSA",
                "63",
                "section",
                ("electronic record", "admissible"),
                subsection="(1)",
                relevant_date=proc_dt,
                savings_applicable=True,
            )
            if resolver
            else None
        )
        v4 = (
            resolver.verify_section(
                "BSA",
                "63",
                "section",
                ("certificate",),
                subsection="(4)",
                relevant_date=proc_dt,
                savings_applicable=True,
            )
            if resolver
            else None
        )
        if not (v1 and v1.is_authoritative and v4 and v4.is_authoritative):
            bad_v = v1 if (v1 and not v1.is_authoritative) else v4
            _record_unresolved_rule(
                unresolved_out,
                rule_id="REPEALED_IEA_65B_TO_BSA_63",
                statute_ref="BSA s.63(1) & s.63(4)",
                vs=bad_v,
                doc_id=doc["id"],
                page=page,
                quote=quote,
                note="BSA s.63(1)/(4) failed strict statutory verification.",
                calc_out=calc_out,
            )
            continue
        _append_calc_record(
            CalculationRecord(
                rule_id="REPEALED_IEA_65B_TO_BSA_63",
                status="applicable",
                statute_ref="BSA s.63(1) & s.63(4)",
                handle=v1.handle,
                verification_status=v1.verification_status,
                authority_source_status="retrieved",
                statutory_version=v1.statutory_version,
                subsection="(1)",
                relevant_date=proc_dt.isoformat(),
                version_applicable=True,
                effective_date_status=v1.effective_date_status,
                trigger_label=f"Criminal proceeding commenced ({proc_dt.isoformat()})",
                trigger_date=proc_dt,
                comparison_label="01.07.2024 criminal code commencement cutoff",
                comparison_date=date(2024, 7, 1),
                base_deadline=None,
                excluded_days=0,
                exclusion_note="",
                adjusted_deadline=None,
                adjusted_deadline_max=None,
                fact_status="established_fact",
                rule_status="verified_legal_rule",
                conclusion_type="calculated_result",
                doc_id=doc["id"],
                page=page,
                quote=quote,
            ),
            calc_out=calc_out,
            unresolved_out=unresolved_out,
        )
        h_bsa = v1.handle
        vs = v1.verification_status
        tag = f" [sec:{h_bsa}]" if h_bsa else ""
        out.append(
            DeterministicFinding(
                rule_id="REPEALED_IEA_65B_TO_BSA_63",
                category="repealed_or_old_code",
                severity="important",
                document=doc["id"],
                page=page,
                quote=quote,
                problem=(
                    f"Reliance on repealed Section 65B of the Indian Evidence Act, 1872 in a proceeding commenced on {proc_dt.strftime('%d.%m.%Y')} (on/after 1 July 2024)."
                ),
                why_it_matters=(
                    f"For proceedings instituted on or after 1 July 2024, the Bharatiya Sakshya Adhiniyam, 2023 applies; "
                    f"electronic record admissibility is governed by Section 63 BSA{tag}."
                ),
                fix="Replace 'Section 65B of the Indian Evidence Act, 1872' with 'Section 63 of the Bharatiya Sakshya Adhiniyam, 2023 (BSA)'.",
                fix_type="replace",
                authorities=[{"handle": h_bsa, "use": "BSA s.63(1)/(4) replaces IEA s.65B for post-01.07.2024 proceedings"}] if h_bsa else [],
                verification_status=vs,
            )
        )
    return out


def _check_tax_penalty_percentage(
    case: Dict[str, Any],
    events: List[DateEvent],
    resolver: Optional[AuthorityResolver],
    unresolved_out: Optional[List[CalculationRecord]] = None,
    calc_out: Optional[List[CalculationRecord]] = None,
) -> List[DeterministicFinding]:
    """Flag misstatement that s.270A(7) under-reporting penalty is 100% instead of 50% (never assuming savings)."""
    docs = case.get("documents") or []
    pat = re.compile(
        r"[^\n]{0,90}\b270A\s*\(\s*7\s*\)[^\n]{0,120}\b(?:100\s*%|one\s+hundred\s+per\s*cent|100\s+per\s*cent)[^\n]{0,80}",
        re.I,
    )
    doc_hits = [(doc, m) for doc in docs for m in [pat.search(doc.get("text") or "")] if m]
    if not doc_hits:
        return []

    full_text = "\n".join((d.get("text") or "") for d in docs)
    tax_info = analyze_income_tax_savings(events, full_text)
    t_status = tax_info["status"]

    out: List[DeterministicFinding] = []
    for doc, m in doc_hits:
        page, quote = make_quote_at(doc, m.start(), m.end())
        if t_status == "conflicting_tax_year":
            v_conf = (
                resolver.verify_section(
                    "Income-tax Act, 1961",
                    "270A",
                    "section",
                    ("fifty per cent", "under-reported income"),
                    subsection="(7)",
                    relevant_date=None,
                    savings_conflict=True,
                )
                if resolver
                else None
            )
            _record_unresolved_rule(
                unresolved_out,
                rule_id="IT_270A_7_RATE_ERROR",
                statute_ref="Income-tax Act, 1961 s.270A(7)",
                vs=v_conf,
                doc_id=doc["id"],
                page=page,
                quote=quote,
                note=tax_info["reason"],
                missing_facts=tax_info["missing_facts"],
                calc_out=calc_out,
            )
            continue

        v = (
            resolver.verify_section(
                "Income-tax Act, 1961",
                "270A",
                "section",
                ("fifty per cent", "under-reported income"),
                subsection="(7)",
                relevant_date=tax_info["relevant_date"],
                savings_applicable=tax_info["savings_applicable"],
                require_savings_when_undated=True,
                required_propositions=(r"sum\s+equal\s+to\s+fifty\s+per\s+cent.*?under-reported\s+income",),
            )
            if resolver
            else None
        )
        if not (v and v.is_authoritative):
            _record_unresolved_rule(
                unresolved_out,
                rule_id="IT_270A_7_RATE_ERROR",
                statute_ref="Income-tax Act, 1961 s.270A(7)",
                vs=v,
                doc_id=doc["id"],
                page=page,
                quote=quote,
                note=(v.verification_notes[0] if (v and v.verification_notes) else tax_info["reason"]),
                missing_facts=tax_info["missing_facts"],
                calc_out=calc_out,
            )
            continue

        _append_calc_record(
            CalculationRecord(
                rule_id="IT_270A_7_RATE_ERROR",
                status="applicable",
                statute_ref="Income-tax Act, 1961 s.270A(7)",
                handle=v.handle,
                verification_status=v.verification_status,
                authority_source_status="retrieved",
                statutory_version=v.statutory_version,
                subsection="(7)",
                relevant_date=v.relevant_date,
                amendment_effective_date=v.amendment_effective_date,
                version_applicable=True,
                effective_date_status=v.effective_date_status,
                savings_note=v.savings_note or tax_info["reason"],
                trigger_label=tax_info["reason"],
                trigger_date=tax_info["relevant_date"],
                comparison_label="Penalty rate comparison u/s 270A(7)",
                comparison_date=None,
                base_deadline=None,
                excluded_days=0,
                exclusion_note="",
                adjusted_deadline=None,
                adjusted_deadline_max=None,
                fact_status="established_fact",
                rule_status="verified_legal_rule",
                conclusion_type="calculated_result",
                doc_id=doc["id"],
                page=page,
                quote=quote,
            ),
            calc_out=calc_out,
            unresolved_out=unresolved_out,
        )
        h_270a = v.handle
        vs = v.verification_status
        tag = f" [sec:{h_270a}]" if h_270a else ""
        out.append(
            DeterministicFinding(
                rule_id="IT_270A_7_RATE_ERROR",
                category="wrong_law",
                severity="important",
                document=doc["id"],
                page=page,
                quote=quote,
                problem="Misstates the penalty rate under Section 270A(7) of the Income-tax Act, 1961 as 100% instead of 50%.",
                why_it_matters=(
                    f"Under Section 270A(7){tag}, penalty for under-reporting is 50% of the tax payable on under-reported income "
                    f"(200% applies only to misreporting u/s 270A(8))."
                ),
                fix="Correct '100%' / 'one hundred per cent' under Section 270A(7) to '50%' / 'fifty per cent'.",
                fix_type="replace",
                authorities=[{"handle": h_270a, "use": "s.270A(7) fixes under-reporting penalty at 50% of tax"}] if h_270a else [],
                verification_status=vs,
            )
        )
    return out


def _check_hma_jurisdiction(
    case: Dict[str, Any],
    resolver: Optional[AuthorityResolver],
    unresolved_out: Optional[List[CalculationRecord]] = None,
) -> List[DeterministicFinding]:
    """Detect HMA petition founding territorial jurisdiction solely on husband-petitioner's own residence."""
    docs = case.get("documents") or []
    pat = re.compile(
        r"Jurisdiction[^\n]{0,140}\bSection\s+19(?:\s+of\s+the\s+(?:Hindu\s+Marriage\s+)?Act)?[^\n]{0,140}\b(?:the\s+)?(?:Petitioner(?:\s*-?\s*husband)?|husband)\s+(?:presently\s+)?resid(?:es|ing)[^\n]{0,80}",
        re.I,
    )
    out: List[DeterministicFinding] = []
    for doc in docs:
        text = doc.get("text") or ""
        if "hindu marriage act" not in text.lower():
            continue
        head = text[:2000].lower()
        is_husband_pet = bool(
            re.search(r"petitioner[\s-]*husband|petition\s+(?:by|of)\s+(?:the\s+)?husband|wife\s+(?:at|residing).{0,80}respondent", head, re.S)
            or re.search(r"respondent\s+(?:presently\s+)?lives\s+with\s+her\s+parents", text[:3000], re.I)
        )
        if not is_husband_pet:
            continue
        m = pat.search(text)
        if m:
            page, quote = make_quote_at(doc, m.start(), m.end())
            v = (
                resolver.verify_section(
                    "Hindu Marriage Act, 1955",
                    "19",
                    "section",
                    ("wife is the petitioner", "residing"),
                    subsection="(iiia)",
                    required_propositions=(r"in\s+case\s+the\s+wife\s+is\s+the\s+petitioner",),
                )
                if resolver
                else None
            )
            if not (v and v.is_authoritative):
                _record_unresolved_rule(
                    unresolved_out,
                    rule_id="HMA_S19_TERRITORIAL_JURISDICTION",
                    statute_ref="Hindu Marriage Act, 1955 s.19(iiia)",
                    vs=v,
                    doc_id=doc["id"],
                    page=page,
                    quote=quote,
                    note="HMA s.19(iiia) failed strict clause verification.",
                )
                continue
            h_19 = v.handle
            vs = v.verification_status
            tag = f" [sec:{h_19}]" if h_19 else ""
            out.append(
                DeterministicFinding(
                    rule_id="HMA_S19_TERRITORIAL_JURISDICTION",
                    category="jurisdiction_forum",
                    severity="critical",
                    document=doc["id"],
                    page=page,
                    quote=quote,
                    problem="Territorial jurisdiction is invoked based on the husband-petitioner's own residence, which Section 19 HMA restricts to cases where the wife is the petitioner.",
                    why_it_matters=(
                        f"Under Section 19 HMA{tag}, a husband must file where the marriage was solemnized, where the respondent resides, or where the parties last resided together; "
                        f"filing at his own residence alone exposes the petition to return under Order VII Rule 10 CPC."
                    ),
                    fix="Verify whether jurisdiction satisfies Section 19(i), (ii), or (iii) HMA or refile before the court of competent jurisdiction.",
                    fix_type="replace",
                    authorities=[{"handle": h_19, "use": "HMA s.19: s.19(iiia) residence concession applies only when wife is petitioner"}] if h_19 else [],
                    verification_status=vs,
                    impact_tags=("critical_statutory_bar",),
                )
            )
    return out


def _check_small_company_exclusion(
    case: Dict[str, Any],
    resolver: Optional[AuthorityResolver],
    unresolved_out: Optional[List[CalculationRecord]] = None,
) -> List[DeterministicFinding]:
    """Detect incomplete definition of 'small company' u/s 2(85) Companies Act omitting holding/subsidiary proviso."""
    docs = case.get("documents") or []
    out: List[DeterministicFinding] = []
    pat = re.compile(
        r"[^\n]{0,140}\bsmall\s+company\b[^\n]{0,180}(?:paid[- ]up\s+(?:share\s+)?capital|capital\s+and\s+turnover)[^\n]{0,140}",
        re.I,
    )
    wrong_sub_pat = re.compile(
        r"(?:holding|subsidiary)[^\n.]{0,100}(?:may|can|could)\s+(?:therefore\s+)?(?:still\s+)?qualify\s+as\s+a\s+small\s+company",
        re.I,
    )
    for doc in docs:
        text = doc.get("text") or ""
        if "2(85)" not in text and "small company" not in text.lower():
            continue
        m = pat.search(text)
        wm = wrong_sub_pat.search(text)
        if m and (wm or ("excluded" not in text[m.start() : min(len(text), m.end() + 260)].lower() and "proviso" not in text[m.start() : min(len(text), m.end() + 260)].lower())):
            anchor_m = wm or m
            page, quote = make_quote_at(doc, anchor_m.start(), anchor_m.end())
            v = (
                resolver.verify_section(
                    "Companies Act, 2013",
                    "2",
                    "section",
                    ("small company", "paid-up share capital", "holding company or a subsidiary company"),
                    subsection="(85)",
                    required_propositions=(r"small\s+company.*?nothing\s+in\s+this\s+clause\s+shall\s+apply\s+to.*?holding\s+company\s+or\s+a\s+subsidiary\s+company",),
                )
                if resolver
                else None
            )
            if not (v and v.is_authoritative):
                _record_unresolved_rule(
                    unresolved_out,
                    rule_id="COMPANIES_2_85_SMALL_COMPANY_PROVISO",
                    statute_ref="Companies Act, 2013 s.2(85)",
                    vs=v,
                    doc_id=doc["id"],
                    page=page,
                    quote=quote,
                    note="Companies Act s.2(85) failed strict clause verification.",
                )
                continue
            h_2 = v.handle
            vs = v.verification_status
            tag = f" [sec:{h_2}]" if h_2 else ""
            out.append(
                DeterministicFinding(
                    rule_id="COMPANIES_2_85_SMALL_COMPANY_PROVISO",
                    category="wrong_law",
                    severity="critical",
                    document=doc["id"],
                    page=page,
                    quote=quote,
                    problem="States that small-company status depends solely on paid-up capital and turnover, overlooking statutory proviso exclusions under Section 2(85).",
                    why_it_matters=(
                        f"The proviso to Section 2(85) of the Companies Act, 2013{tag} expressly excludes a holding company or a subsidiary company "
                        f"(as well as Section 8 companies and special-Act bodies) regardless of capital or turnover."
                    ),
                    fix="Clarify that under the proviso to Section 2(85), holding companies, subsidiary companies, Section 8 companies, and special-Act bodies can never qualify as a small company.",
                    fix_type="replace",
                    authorities=[{"handle": h_2, "use": "Companies Act s.2(85) proviso excludes holding/subsidiary companies from small-company status"}] if h_2 else [],
                    verification_status=vs,
                    impact_tags=("critical_statutory_bar",),
                )
            )
    return out


def _check_pleading_verification(
    case: Dict[str, Any],
    resolver: Optional[AuthorityResolver],
    unresolved_out: Optional[List[CalculationRecord]] = None,
) -> List[DeterministicFinding]:
    gaps = extract_pleading_verification_gaps(case)
    if not gaps:
        return []
    v = (
        resolver.verify_section(
            "Code of Civil Procedure, 1908",
            "VI",
            "order",
            ("every pleading shall be verified", "numbered paragraphs"),
            subsection="rule 15",
            required_propositions=(r"every\s+pleading\s+shall\s+be\s+verified\s+at\s+the\s+foot",),
        )
        if resolver
        else None
    )
    if not (v and v.is_authoritative):
        _record_unresolved_rule(
            unresolved_out,
            rule_id="CPC_O6_R15_MISSING_VERIFICATION",
            statute_ref="CPC Order VI Rule 15",
            vs=v,
            doc_id=gaps[0]["doc_id"],
            page=gaps[0]["page"],
            quote=gaps[0]["quote"],
            note="CPC Order VI Rule 15 failed strict clause verification.",
        )
        return []
    h_o6 = v.handle
    vs = v.verification_status
    tag = f" [sec:{h_o6}]" if h_o6 else ""
    return [
        DeterministicFinding(
            rule_id="CPC_O6_R15_MISSING_VERIFICATION",
            category="verification_affidavit",
            severity="important",
            document=g["doc_id"],
            page=g["page"],
            quote=g["quote"],
            problem="Pleading omits a signed VERIFICATION clause at the foot of the pleading prior to the affidavit.",
            why_it_matters=(
                f"Order VI Rule 15 CPC{tag} requires every pleading to be verified at its foot specifying paragraphs true to personal knowledge vs belief/advice."
            ),
            fix="Insert a standard VERIFICATION clause signed by the party before filing.",
            fix_type="action",
            authorities=[{"handle": h_o6, "use": "CPC Order VI Rule 15 mandates pleading verification"}] if h_o6 else [],
            verification_status=vs,
        )
        for g in gaps
    ]


def _check_list_sums(case: Dict[str, Any]) -> List[DeterministicFinding]:
    out: List[DeterministicFinding] = []
    for item in extract_list_sum_discrepancies(case):
        out.append(
            DeterministicFinding(
                rule_id="ARITHMETIC_LIST_SUM_MISMATCH",
                category="calculation",
                severity="important",
                document=item["doc_id"],
                page=item["page"],
                quote=item["quote"],
                problem=(
                    f"Arithmetical discrepancy: the stated total is {item['stated_total']:,.2f}, whereas the immediately preceding itemized "
                    f"figures sum to {item['computed_sum']:,.2f}."
                ),
                why_it_matters="Internal numerical mismatches undermine credibility and can prejudice pecuniary valuation or claim quantification.",
                fix="Reconcile the itemized amounts and corrected total sum before finalising.",
                fix_type="replace",
                authorities=[],
                verification_status="fact_only",
            )
        )
    return out


def _check_repeated_sentences(case: Dict[str, Any]) -> List[DeterministicFinding]:
    out: List[DeterministicFinding] = []
    for rep in extract_repeated_sentences(case):
        out.append(
            DeterministicFinding(
                rule_id="DRAFT_DUPLICATE_SENTENCE",
                category="drafting_form",
                severity="minor",
                document=rep["doc_id"],
                page=rep["page"],
                quote=rep["quote"],
                problem="Verbatim copy-pasted duplicate sentence appears twice in this document.",
                why_it_matters="Redundant verbatim repetition detracts from drafting clarity and professionalism.",
                fix="Delete the duplicate occurrence and retain a single clear statement.",
                fix_type="delete",
                authorities=[],
                verification_status="fact_only",
                impact_tags=("drafting_duplication",),
            )
        )
    return out


def _check_annexure_mismatches(case: Dict[str, Any]) -> List[DeterministicFinding]:
    """Flag explicit conflicting page ranges for identical Annexure IDs (e.g. Index vs List of Annexures)."""
    out: List[DeterministicFinding] = []
    annex_page_re = re.compile(
        r"\bAnnexure\s+([PA]-\d+)\b[^\n]{0,70}?\bpages?\s+(\d{1,3}\s*[-–]\s*\d{1,3})\b",
        re.IGNORECASE,
    )
    for doc in case.get("documents") or []:
        text = doc.get("text") or ""
        by_lbl: Dict[str, List[Tuple[str, int, int]]] = {}
        for m in annex_page_re.finditer(text):
            lbl = m.group(1).upper()
            rng = re.sub(r"\s+", "", m.group(2).replace("–", "-"))
            by_lbl.setdefault(lbl, []).append((rng, m.start(), m.end()))
        for lbl, entries in by_lbl.items():
            ranges = {r for r, _, _ in entries}
            if len(ranges) >= 2:
                _, st, en = entries[0]
                page, quote = make_quote_at(doc, st, en)
                out.append(
                    DeterministicFinding(
                        rule_id="ANNEXURE_INDEX_PAGE_CONFLICT",
                        category="cross_reference_index",
                        severity="minor",
                        document=doc["id"],
                        page=page,
                        quote=quote,
                        problem=f"Conflicting page ranges listed for Annexure {lbl} ({', '.join(sorted(ranges))}).",
                        why_it_matters="Mismatched index page ranges between Contents and List of Annexures create filing and registry confusion.",
                        fix=f"Reconcile the page range of Annexure {lbl} across the Contents table and List of Annexures.",
                        fix_type="replace",
                        authorities=[],
                        verification_status="fact_only",
                        impact_tags=("index_mismatch",),
                    )
                )
    return out
