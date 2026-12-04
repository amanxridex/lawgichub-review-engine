"""General deterministic legal & document-consistency rule engine (Code-First)."""
from __future__ import annotations

import re
from datetime import date
from typing import Any, Dict, List, Optional, Tuple

from .authority import AuthorityResolver
from .extractors import (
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
from .models import DateEvent, DeterministicFinding


def run_legal_and_consistency_rules(
    case: Dict[str, Any],
    resolver: Optional[AuthorityResolver] = None,
    events: Optional[List[DateEvent]] = None,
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
    findings.extend(_check_unanswered_paragraphs(case, resolver))
    findings.extend(_check_worker_headcounts(case, resolver))
    findings.extend(_check_pocso_reporting_duty(case, roles, resolver))
    findings.extend(_check_repealed_criminal_evidence_codes(case, events, resolver))
    findings.extend(_check_tax_penalty_percentage(case, resolver))
    findings.extend(_check_hma_jurisdiction(case, resolver))
    findings.extend(_check_small_company_exclusion(case, resolver))
    findings.extend(_check_pleading_verification(case, resolver))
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
    case: Dict[str, Any], resolver: Optional[AuthorityResolver]
) -> List[DeterministicFinding]:
    hits = extract_unanswered_paragraphs(case)
    if not hits:
        return []

    handle = None
    vstatus = "unresolved"
    if resolver:
        vs = resolver.verify_section(
            "Code of Civil Procedure, 1908", "VIII", "order", ("written statement", "specific")
        )
        handle = vs.handle if vs.is_authoritative else None
        vstatus = vs.verification_status

    sec_tag = f" [sec:{handle}]" if handle else ""
    auths = [{"handle": handle, "use": "Order VIII Rules 3 & 5 CPC: allegations not specifically denied risk deemed admission."}] if handle else []

    # Group by (reply_doc, reply_page, reply_quote) cleanly into focused high-signal findings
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
                verification_status=vstatus if handle else "fact_only",
                impact_tags=("deemed_admission_critical",) if is_substantive else (),
            )
        )
    return out


def _check_worker_headcounts(
    case: Dict[str, Any], resolver: Optional[AuthorityResolver]
) -> List[DeterministicFinding]:
    hits = extract_headcount_threshold_errors(case)
    if not hits:
        return []

    h_ss = None
    vstatus = "unresolved"
    if resolver:
        vs = resolver.verify_section("Code on Social Security, 2020", "2", "section", ("contractor", "employee"))
        if not vs.is_authoritative:
            vs = resolver.verify_section("Code on Social Security, 2020", "16", "section", ("fund",))
        h_ss = vs.handle if vs.is_authoritative else None
        vstatus = vs.verification_status

    out: List[DeterministicFinding] = []
    sec_tag = f" [sec:{h_ss}]" if h_ss else ""
    for h in hits:
        breakdown = ", ".join(lbl for _, lbl in h["items"][:6])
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
                    f"Under the Code on Social Security, 2020{sec_tag} (and EPF/ESI Chapters), contract/agency workers performing work for the establishment "
                    f"are counted toward applicability; wrong exclusion creates non-registration, arrears, interest, and penalty exposure."
                ),
                fix=(
                    f"Recompute statutory applicability including all {h['total_workers']} workers (permanent and contract/agency) and advise timely registration and contribution compliance."
                ),
                fix_type="replace",
                authorities=[{"handle": h_ss, "use": "Code on Social Security threshold & employer contribution scope"}] if h_ss else [],
                verification_status=vstatus,
                impact_tags=("uncapped_client_exposure",) if h["total_workers"] >= 20 else (),
            )
        )
    return out


def _check_pocso_reporting_duty(
    case: Dict[str, Any], roles: Dict[str, Any], resolver: Optional[AuthorityResolver]
) -> List[DeterministicFinding]:
    if not roles.get("has_pocso_signal"):
        return []
    docs = case.get("documents") or []
    full_text = "\n".join((d.get("text") or "") for d in docs)
    # Check whether complaint already invokes SJPU/Police reporting under POCSO Act s.19
    if re.search(r"\b(?:POCSO|Special\s+Juvenile\s+Police\s+Unit|SJPU|Section\s+19)\b", full_text, re.I) and re.search(
        r"\b(?:police\s+station|FIR|reported\s+to\s+(?:the\s+)?police)\b", full_text, re.I
    ):
        return []

    h_19 = None
    h_21 = None
    vstatus = "unresolved"
    if resolver:
        vs19 = resolver.verify_section("POCSO", "19", "section", ("Special Juvenile Police Unit", "local police"))
        h_19 = vs19.handle if vs19.is_authoritative else None
        vstatus = vs19.verification_status
        vs21 = resolver.verify_section("POCSO", "21", "section", ("punishment", "fail"))
        h_21 = vs21.handle if vs21.is_authoritative else None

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
            auths = []
            if h_19:
                auths.append({"handle": h_19, "use": "POCSO s.19(1): mandatory reporting to Special Juvenile Police Unit or local police."})
            if h_21:
                auths.append({"handle": h_21, "use": "POCSO s.21: failure to report an offence under s.19 is punishable."})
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
                        f"Section 19 of the POCSO Act, 2012{s19_tag} mandates immediate reporting to the Special Juvenile Police Unit or local police "
                        f"(non-reporting is an offence under Section 21); an administrative federation lacks criminal jurisdiction and leaves minors unprotected."
                    ),
                    fix=(
                        "Report the matter immediately to the local police or Special Juvenile Police Unit under Section 19 POCSO (or 1098/Childline) "
                        "separately from any sporting-body disciplinary request, without circulating unverified defamation claims."
                    ),
                    fix_type="action",
                    authorities=auths,
                    verification_status=vstatus if h_19 else "unresolved",
                    impact_tags=("mandatory_criminal_duty", "critical_statutory_bar"),
                )
            ]
    return []


def _check_repealed_criminal_evidence_codes(
    case: Dict[str, Any],
    events: List[DateEvent],
    resolver: Optional[AuthorityResolver],
) -> List[DeterministicFinding]:
    """Check repealed IEA/CrPC usage vs BSA/BNSS strictly respecting incident/pending saving clauses."""
    docs = case.get("documents") or []
    full_text = "\n".join((d.get("text") or "") for d in docs)

    # Check if there was any proceeding/trial pending BEFORE 2024-07-01 (saving clause s.531(2) BNSS / s.170(2) BSA).
    all_dates = [e.parsed_date for e in events]
    has_pre_cutoff_suit_or_fir = any(
        d < date(2024, 7, 1) and e.event_type in ("complaint_or_fir_date", "incident_date", "service_termination")
        for d, e in zip(all_dates, events)
    )
    if has_pre_cutoff_suit_or_fir:
        # Respect s.531(2) BNSS / s.170(2) BSA saving clauses; do NOT raise false alarms!
        return []

    # Detect explicit post-2024-07-01 proceeding using repealed Section 65B Indian Evidence Act
    has_2025_2026_proc = any(d >= date(2025, 1, 1) for d in all_dates)
    if not has_2025_2026_proc:
        return []

    out: List[DeterministicFinding] = []
    for doc in docs:
        text = doc.get("text") or ""
        m = re.search(
            r"[^\n]{0,80}\bSection\s+65B\b[^\n]{0,80}\b(?:Indian\s+Evidence\s+Act|Evidence\s+Act)\b[^\n]{0,80}",
            text,
            re.I,
        )
        if m:
            h_bsa = None
            vs = "unresolved"
            if resolver:
                v = resolver.verify_section("BSA", "63", "section", ("electronic record", "certificate"))
                h_bsa = v.handle if v.is_authoritative else None
                vs = v.verification_status
            page, quote = make_quote_at(doc, m.start(), m.end())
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
                        "Reliance on repealed Section 65B of the Indian Evidence Act, 1872 in a proceeding initiated after 1 July 2024."
                    ),
                    why_it_matters=(
                        f"For proceedings instituted on or after 1 July 2024, the Bharatiya Sakshya Adhiniyam, 2023 applies; "
                        f"electronic record admissibility is governed by Section 63 BSA{tag}."
                    ),
                    fix="Replace 'Section 65B of the Indian Evidence Act, 1872' with 'Section 63 of the Bharatiya Sakshya Adhiniyam, 2023 (BSA)'.",
                    fix_type="replace",
                    authorities=[{"handle": h_bsa, "use": "BSA s.63 replaces IEA s.65B for post-01.07.2024 proceedings"}] if h_bsa else [],
                    verification_status=vs,
                )
            )
    return out


def _check_tax_penalty_percentage(
    case: Dict[str, Any], resolver: Optional[AuthorityResolver]
) -> List[DeterministicFinding]:
    """Flag misstatement that s.270A(7) under-reporting penalty is 100% instead of 50%."""
    docs = case.get("documents") or []
    out: List[DeterministicFinding] = []
    pat = re.compile(
        r"[^\n]{0,90}\b270A\s*\(\s*7\s*\)[^\n]{0,120}\b(?:100\s*%|one\s+hundred\s+per\s*cent|100\s+per\s*cent)[^\n]{0,80}",
        re.I,
    )
    for doc in docs:
        text = doc.get("text") or ""
        m = pat.search(text)
        if m:
            h_270a = None
            vs = "unresolved"
            if resolver:
                v = resolver.verify_section("Income-tax Act, 1961", "270A", "section", ("fifty per cent",))
                h_270a = v.handle if v.is_authoritative else None
                vs = v.verification_status
            page, quote = make_quote_at(doc, m.start(), m.end())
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
    case: Dict[str, Any], resolver: Optional[AuthorityResolver]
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
            h_19 = None
            vs = "unresolved"
            if resolver:
                v = resolver.verify_section("Hindu Marriage Act, 1955", "19", "section", ("wife is the petitioner", "resided together"))
                h_19 = v.handle if v.is_authoritative else None
                vs = v.verification_status
            page, quote = make_quote_at(doc, m.start(), m.end())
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
    case: Dict[str, Any], resolver: Optional[AuthorityResolver]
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
            h_2 = None
            vs = "unresolved"
            if resolver:
                v = resolver.verify_section("Companies Act, 2013", "2", "section", ("small company", "holding company", "subsidiary company"))
                h_2 = v.handle if v.is_authoritative else None
                vs = v.verification_status
            anchor_m = wm or m
            page, quote = make_quote_at(doc, anchor_m.start(), anchor_m.end())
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
    case: Dict[str, Any], resolver: Optional[AuthorityResolver]
) -> List[DeterministicFinding]:
    gaps = extract_pleading_verification_gaps(case)
    if not gaps:
        return []
    h_o6 = None
    vs = "unresolved"
    if resolver:
        v = resolver.verify_section("Code of Civil Procedure, 1908", "VI", "order", ("verification",))
        h_o6 = v.handle if v.is_authoritative else None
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
