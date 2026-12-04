"""Deterministic Statutory Limitation Engine with strict preconditions and capability registry."""
from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Tuple

from .authority import VERIFIED_AUTHORITY_STATUSES, AuthorityResolver, VerifiedSection
from .extractors import (
    add_months,
    add_years,
    analyze_criminal_transition,
    analyze_income_tax_savings,
    end_of_quarter,
    extract_events,
    extract_tenancy_date_ranges,
    financial_year_end,
    infer_document_roles,
    make_quote_at,
    parse_date_token,
)
from .models import CalculationRecord, DateEvent, DeterministicFinding, LimitationRule

# Explicit, inspectable statutory limitation rule definitions.
LIMITATION_RULES: Tuple[LimitationRule, ...] = (
    LimitationRule(
        rule_id="IT_275_1_A",
        act="Income-tax Act, 1961",
        section="275",
        subsection="(1)(a)",
        unit="section",
        jurisdiction="India",
        applicable_proceeding="Income-tax penalty order where assessment/reassessment order is NOT appealed under s.246/246A/253",
        triggering_event="Completion of assessment/reassessment proceedings in which penalty action was initiated",
        period_value=6,
        period_unit="months_from_quarter_end",
        exclusions=("rehearing_129", "court_stay_vacation_period"),
        extensions="Substituted by Act No. 7 of 2025 w.e.f. 01.04.2025: 6 months from end of quarter in which proceedings completed (pre-01.04.2025 text absent in extract DB).",
        condonation_rule="None (statutory jurisdictional bar rendering time-barred penalty order void)",
        effective_dates="Act No. 7 of 2025 Note 22 w.e.f. 2025-04-01; pre-2026-04-01 tax years saved u/s 536(2) Income-tax Act, 2025",
        source_reference="Income-tax Act, 1961 s.275(1)(a)",
        expected_keywords=("six months", "end of the quarter", "completed", "not the subject matter of an appeal"),
        required_propositions=(
            r"no\s+order\s+imposing\s+a\s+penalty.*?after\s+the\s+expiry\s+of\s+six\s+months\s+from\s+the\s+end\s+of\s+the\s+quarter.*?not\s+the\s+subject\s+matter\s+of\s+an\s+appeal",
        ),
        extension_days=0,
        supports_condonation=False,
    ),
    LimitationRule(
        rule_id="IT_275_1_C",
        act="Income-tax Act, 1961",
        section="275",
        subsection="(1)(c)",
        unit="section",
        jurisdiction="India",
        applicable_proceeding="Income-tax penalty order where assessment IS subject matter of appeal u/s 246/246A and no further appeal u/s 253",
        triggering_event="Receipt of appellate order u/s 246/246A by jurisdictional Principal Commissioner or Commissioner",
        period_value=6,
        period_unit="months_from_quarter_end",
        exclusions=("rehearing_129", "court_stay_vacation_period"),
        extensions="6 months from end of quarter in which appellate order is received (w.e.f. 01.04.2025).",
        condonation_rule="None (statutory jurisdictional bar)",
        effective_dates="Act No. 7 of 2025 Note 22 w.e.f. 2025-04-01; s.536(2) saving",
        source_reference="Income-tax Act, 1961 s.275(1)(c)",
        expected_keywords=("six months", "end of the quarter", "order of appeal", "246", "received", "no further appeal", "253"),
        required_propositions=(
            r"no\s+order\s+imposing\s+a\s+penalty.*?six\s+months\s+from\s+the\s+end\s+of\s+the\s+quarter.*?order\s+of\s+appeal.*?received.*?no\s+further\s+appeal",
        ),
        extension_days=0,
        supports_condonation=False,
    ),
    LimitationRule(
        rule_id="IT_249_2_B",
        act="Income-tax Act, 1961",
        section="249",
        subsection="(2)(b)",
        unit="section",
        jurisdiction="India",
        applicable_proceeding="Appeal to CIT(A)/JCIT(A) against assessment or penalty order",
        triggering_event="Date of service of notice of demand relating to assessment or penalty",
        period_value=30,
        period_unit="days",
        exclusions=("s146_reopening_period", "s270AA_immunity_period"),
        extensions="None automatically",
        condonation_rule="Section 249(3): discretionary condonation if sufficient cause is shown",
        effective_dates="Active; pre-2026-04-01 tax years saved u/s 536(2) Income-tax Act, 2025",
        source_reference="Income-tax Act, 1961 s.249(2)(b), s.249(3)",
        expected_keywords=("within thirty days", "service of the notice of demand"),
        required_propositions=(
            r"appeal\s+shall\s+be\s+presented\s+within\s+thirty\s+days.*?date\s+of\s+service\s+of\s+the\s+notice\s+of\s+demand",
        ),
        extension_days=0,
        supports_condonation=True,
    ),
    LimitationRule(
        rule_id="LIM_ART_116_B",
        act="Limitation Act, 1963",
        section="116",
        subsection="(b)",
        unit="article",
        jurisdiction="India",
        applicable_proceeding="First appeal under CPC from decree/order to any court other than a High Court",
        triggering_event="Date of the decree or order",
        period_value=30,
        period_unit="days",
        exclusions=("day_of_judgment_s12_1_2", "requisite_time_certified_copy_s12_2_3"),
        extensions="None automatically; s.12 exclusions apply strictly",
        condonation_rule="Section 5, Limitation Act, 1963 (sufficient cause application + affidavit u/O XLI R.3A CPC)",
        effective_dates="Limitation Act, 1963",
        source_reference="Limitation Act, 1963 Article 116(b); s.12; s.5",
        expected_keywords=("to any other court", "thirty days", "date of the decree or order"),
        required_propositions=(
            r"to\s+any\s+other\s+court\s+from\s+any\s+decree\s+or\s+order.*?thirty\s+days.*?date\s+of\s+the\s+decree\s+or\s+order",
        ),
        extension_days=0,
        supports_condonation=True,
    ),
    LimitationRule(
        rule_id="LIM_ART_116_A",
        act="Limitation Act, 1963",
        section="116",
        subsection="(a)",
        unit="article",
        jurisdiction="India",
        applicable_proceeding="Appeal under CPC from decree/order to a High Court",
        triggering_event="Date of the decree or order",
        period_value=90,
        period_unit="days",
        exclusions=("day_of_judgment_s12_1_2", "requisite_time_certified_copy_s12_2_3"),
        extensions="None automatically",
        condonation_rule="Section 5, Limitation Act, 1963 (sufficient cause)",
        effective_dates="Limitation Act, 1963",
        source_reference="Limitation Act, 1963 Article 116(a); s.12; s.5",
        expected_keywords=("to a high court", "ninety days", "date of the decree or order"),
        required_propositions=(
            r"to\s+a\s+high\s+court\s+from\s+any\s+decree\s+or\s+order.*?ninety\s+days.*?date\s+of\s+the\s+decree\s+or\s+order",
        ),
        extension_days=0,
        supports_condonation=True,
    ),
    LimitationRule(
        rule_id="BNSS_262_1",
        act="BNSS",
        section="262",
        subsection="(1)",
        unit="section",
        jurisdiction="India",
        applicable_proceeding="Application for discharge in warrant case instituted on police report before Magistrate",
        triggering_event="Date of supply of copies of documents under Section 230 BNSS",
        period_value=60,
        period_unit="days",
        exclusions=(),
        extensions="None specified in sub-section (1)",
        condonation_rule="No express statutory condonation clause inside s.262(1)",
        effective_dates="Bharatiya Nagarik Suraksha Sanhita, 2023 (notified w.e.f. 2024-07-01; pending CrPC cases saved u/s 531(2))",
        source_reference="BNSS s.262(1)",
        expected_keywords=("discharge", "within a period of sixty days", "supply of copies", "section 230"),
        required_propositions=(
            r"prefer\s+an\s+application\s+for\s+discharge\s+within\s+a\s+period\s+of\s+sixty\s+days\s+from\s+the\s+date\s+of\s+supply\s+of\s+copies.*?section\s+230",
        ),
        extension_days=0,
        supports_condonation=False,
    ),
    LimitationRule(
        rule_id="NI_138_142",
        act="NI Act",
        section="138",
        subsection="proviso (b)",
        unit="section",
        jurisdiction="India",
        applicable_proceeding="Dishonour of cheque demand notice (30d from receipt of bank return memo information u/s 138 proviso (b))",
        triggering_event="Receipt of information by payee from the bank regarding return of cheque as unpaid",
        period_value=30,
        period_unit="days",
        exclusions=(),
        extensions="No statutory extension for 30-day demand notice (complaint condonation u/s 142(1)(b) proviso applies separately)",
        condonation_rule="No condonation on 30-day demand notice under s.138 proviso (b)",
        effective_dates="Negotiable Instruments Act, 1881 (s.138 proviso (b) substituted 30d; footnote date omitted in sample DB)",
        source_reference="NI Act s.138 proviso (b)",
        expected_keywords=("within thirty days", "receipt of information", "bank", "return of the cheque"),
        required_propositions=(
            r"makes\s+a\s+demand.*?within\s+thirty\s+days.*?receipt\s+of\s+information.*?bank.*?return\s+of\s+the\s+cheque",
        ),
        extension_days=0,
        supports_condonation=False,
    ),
    LimitationRule(
        rule_id="ARB_34_3",
        act="Arbitration and Conciliation Act, 1996",
        section="34",
        subsection="(3)",
        unit="section",
        jurisdiction="India",
        applicable_proceeding="Application for setting aside arbitral award",
        triggering_event="Date on which party making application received the arbitral award (or s.33 request disposal)",
        period_value=3,
        period_unit="months",
        exclusions=(),
        extensions="Further period of 30 days (not thereafter) u/s 34(3) proviso on sufficient cause",
        condonation_rule="Discretionary extension up to strict 30-day outer proviso; Section 5 Limitation Act excluded",
        effective_dates="Arbitration and Conciliation Act, 1996 (original s.34(3))",
        source_reference="Arbitration and Conciliation Act, 1996 s.34(3)",
        expected_keywords=("three months", "received the arbitral award", "further period of thirty days", "not thereafter"),
        required_propositions=(
            r"may\s+not\s+be\s+made\s+after\s+three\s+months.*?received\s+the\s+arbitral\s+award.*?further\s+period\s+of\s+thirty\s+days,\s*but\s+not\s+thereafter",
        ),
        extension_days=30,
        supports_condonation=False,
    ),
    LimitationRule(
        rule_id="CPA_69",
        act="Consumer Protection Act, 2019",
        section="69",
        subsection="(1)",
        unit="section",
        jurisdiction="India",
        applicable_proceeding="Consumer complaint before District/State/National Commission",
        triggering_event="Date on which the cause of action has arisen",
        period_value=2,
        period_unit="years",
        exclusions=(),
        extensions="None",
        condonation_rule="Section 69(2): sufficient cause recorded in writing",
        effective_dates="Consumer Protection Act, 2019",
        source_reference="Consumer Protection Act, 2019 s.69",
        expected_keywords=("within two years", "cause of action"),
        required_propositions=(r"not\s+admit\s+a\s+complaint\s+unless\s+it\s+is\s+filed\s+within\s+two\s+years",),
        extension_days=0,
        supports_condonation=True,
    ),
    LimitationRule(
        rule_id="CGST_107",
        act="Central Goods and Services Tax Act, 2017",
        section="107",
        subsection="(1)",
        unit="section",
        jurisdiction="India",
        applicable_proceeding="Appeal to Appellate Authority under CGST",
        triggering_event="Date on which the decision or order is communicated",
        period_value=3,
        period_unit="months",
        exclusions=(),
        extensions="Further period of 1 calendar month u/s 107(4) (note: calendar month, not fixed 30 days)",
        condonation_rule="Section 107(4): sufficient cause within further 1 month cap",
        effective_dates="CGST Act, 2017",
        source_reference="CGST Act, 2017 s.107(1), s.107(4)",
        expected_keywords=("within three months", "decision or order is communicated"),
        required_propositions=(r"may\s+appeal.*?within\s+three\s+months\s+from\s+the\s+date\s+on\s+which\s+the\s+said\s+decision\s+or\s+order\s+is\s+communicated",),
        extension_days=30,
        supports_condonation=False,
    ),
    LimitationRule(
        rule_id="CPC_O8_R1",
        act="Code of Civil Procedure, 1908",
        section="VIII",
        subsection="rule 1",
        unit="order",
        jurisdiction="India",
        applicable_proceeding="Written statement after service of summons",
        triggering_event="Date of service of summons",
        period_value=30,
        period_unit="days",
        exclusions=(),
        extensions="Up to 90 days (ordinary civil suit, Act 22 of 2002 w.e.f. 01.07.2002); 120 days mandatory cap (Commercial Courts Act, w.e.f. 23.10.2015)",
        condonation_rule="Reasons recorded in writing within statutory ceiling",
        effective_dates="CPC 1908 (w.e.f. 2002-07-01 / 2015-10-23 Commercial Courts)",
        source_reference="CPC Order VIII Rule 1",
        expected_keywords=("thirty days", "written statement", "ninety days"),
        required_propositions=(r"within\s+thirty\s+days\s+from\s+the\s+date\s+of\s+service\s+of\s+summons.*?written\s+statement",),
        extension_days=60,
        supports_condonation=False,
    ),
)

# Explicit capability registry mirroring real implemented vs metadata-only checks 1:1.
# Valid statuses: implemented_and_tested | implemented_but_not_fully_tested
# | metadata_only | unsupported | unresolved_due_to_missing_authority
RULE_CAPABILITY_REGISTRY: Dict[str, str] = {
    "IT_275_1_A": "implemented_and_tested",
    "IT_275_1_C": "implemented_and_tested",
    "IT_249_2_B": "implemented_and_tested",
    "LIM_ART_116_B": "implemented_and_tested",
    "LIM_ART_116_A": "implemented_and_tested",
    "BNSS_262_1": "implemented_and_tested",
    "NI_138_142": "implemented_and_tested",
    "ARB_34_3": "implemented_and_tested",
    "CPA_69": "metadata_only",
    "CGST_107": "metadata_only",
    "CPC_O8_R1": "metadata_only",
}

_RULE_BY_ID: Dict[str, LimitationRule] = {r.rule_id: r for r in LIMITATION_RULES}


def get_rule_definition(rule_id: str) -> LimitationRule:
    """Return rule metadata by canonical ID."""
    return _RULE_BY_ID[rule_id]


def get_rule_capabilities() -> Dict[str, str]:
    """Return explicit audit mapping from rule_id -> implementation capability status."""
    return dict(RULE_CAPABILITY_REGISTRY)


def compute_deadline(
    rule: LimitationRule,
    trigger_date: date,
    excluded_days: int = 0,
    keep_month_end: bool = True,
) -> Tuple[date, date]:
    """Compute `(base_deadline, adjusted_deadline)` from a structured LimitationRule.

    Notice this separates mandatory statutory exclusions (`excluded_days`) from any
    discretionary/outer extension period (`rule.extension_days`).
    """
    if rule.period_unit == "days":
        base = trigger_date + timedelta(days=rule.period_value)
    elif rule.period_unit == "months":
        base = add_months(trigger_date, rule.period_value, keep_month_end=False)
    elif rule.period_unit == "years":
        base = add_years(trigger_date, rule.period_value)
    elif rule.period_unit == "months_from_quarter_end":
        if trigger_date >= date(2025, 4, 1):
            base = add_months(end_of_quarter(trigger_date), rule.period_value, keep_month_end=keep_month_end)
        else:
            fy_dt = financial_year_end(trigger_date)
            next_m_first = add_months(date(trigger_date.year, trigger_date.month, 1), 1)
            end_of_m = next_m_first - timedelta(days=1)
            six_m_dt = add_months(end_of_m, rule.period_value, keep_month_end=True)
            base = max(fy_dt, six_m_dt)
    elif rule.period_unit == "months_from_fy_end":
        base = add_months(financial_year_end(trigger_date), rule.period_value, keep_month_end=True)
    else:
        raise ValueError(f"Unsupported period_unit: {rule.period_unit}")

    adjusted = base + timedelta(days=max(0, excluded_days))
    return base, adjusted


def evaluate_deadline(
    rule: LimitationRule,
    trigger_date: Optional[date],
    comparison_date: Optional[date],
    *,
    excluded_days: int = 0,
    excluded_days_max: Optional[int] = None,
    extension_days: Optional[int] = None,
    verification_status: str = "verified",
    statutory_version: str = "",
    handle: Optional[str] = None,
    trigger_label: str = "Trigger event",
    comparison_label: str = "Comparison date",
    exclusion_note: str = "",
    ambiguity_notes: Optional[List[str]] = None,
    missing_facts: Optional[List[str]] = None,
    fact_status: str = "established_fact",
    doc_id: str = "doc1",
    page: Optional[int] = None,
    quote: str = "",
    pleaded_in_draft: Optional[bool] = None,
    verified_section: Optional[VerifiedSection] = None,
    relevant_date: Optional[date] = None,
) -> CalculationRecord:
    """Evaluate legal timeliness deterministically with ordered boundary checks and strict uncertainty gates."""
    ambig = list(ambiguity_notes or [])
    missing = list(missing_facts or [])
    ext_days = extension_days if extension_days is not None else rule.extension_days
    if verified_section is not None:
        verification_status = verified_section.verification_status
        handle = verified_section.handle if verified_section.is_authoritative else None
        statutory_version = verified_section.statutory_version or statutory_version
    is_auth_verified = verification_status in VERIFIED_AUTHORITY_STATUSES
    if verified_section is not None and not verified_section.is_authoritative:
        is_auth_verified = False
    rule_status = "verified_legal_rule" if is_auth_verified else "unverified_legal_rule"

    sub_lbl = verified_section.subsection if verified_section is not None else rule.subsection
    if verified_section is not None:
        rel_iso = (
            verified_section.relevant_date
            if verified_section.relevant_date is not None
            else (relevant_date.isoformat() if relevant_date is not None else None)
        )
    else:
        rel_iso = relevant_date.isoformat() if relevant_date else (trigger_date.isoformat() if trigger_date else None)
    amend_eff_iso = verified_section.amendment_effective_date if verified_section is not None else None
    ver_app = verified_section.version_applicable if verified_section is not None else (True if is_auth_verified else None)
    eff_dt_stat = verified_section.effective_date_status if verified_section is not None else ""
    sav_note = verified_section.savings_note if verified_section is not None else ""

    # Compute raw deadline geometry whenever trigger_date is known (audited separately from legal authority status).
    base_dl: Optional[date] = None
    adj_min: Optional[date] = None
    adj_max: Optional[date] = None
    ext_dl: Optional[date] = None
    elapsed: Optional[int] = None
    margin_max: Optional[int] = None

    if trigger_date is not None:
        base_dl, adj_min = compute_deadline(rule, trigger_date, excluded_days=excluded_days)
        if excluded_days_max is not None and excluded_days_max > excluded_days:
            _, adj_max = compute_deadline(rule, trigger_date, excluded_days=excluded_days_max)
        else:
            adj_max = adj_min
        if ext_days > 0 and adj_max is not None:
            ext_dl = adj_max + timedelta(days=ext_days)

    if trigger_date is not None and comparison_date is not None and adj_max is not None:
        elapsed = (comparison_date - trigger_date).days
        margin_max = (adj_max - comparison_date).days

    # 1. Preconditions / missing facts / unverified legal authority MUST yield unresolved.
    if missing or trigger_date is None or comparison_date is None or not is_auth_verified:
        if trigger_date is None and "trigger_date" not in missing:
            missing.append("trigger_date")
        if comparison_date is None and "comparison_date" not in missing:
            missing.append("comparison_date")
        eff_fact_status = "missing_fact" if missing else fact_status
        eff_vstatus = "unresolved" if verification_status == "unavailable" else verification_status
        auth_src_status = "unavailable" if verification_status == "unavailable" else (
            "search_snippet_only" if verification_status == "search_snippet_only" else "retrieved"
        )
        return CalculationRecord(
            rule_id=rule.rule_id,
            status="unresolved",
            statute_ref=rule.source_reference,
            handle=handle,
            verification_status=eff_vstatus,
            authority_source_status=auth_src_status,
            statutory_version=statutory_version or rule.effective_dates,
            subsection=sub_lbl,
            relevant_date=rel_iso,
            amendment_effective_date=amend_eff_iso,
            version_applicable=ver_app,
            effective_date_status=eff_dt_stat,
            savings_note=sav_note,
            trigger_label=trigger_label,
            trigger_date=trigger_date,
            comparison_label=comparison_label,
            comparison_date=comparison_date,
            base_deadline=base_dl,
            excluded_days=excluded_days,
            exclusion_note=exclusion_note,
            adjusted_deadline=adj_min,
            adjusted_deadline_max=adj_max if adj_max != adj_min else None,
            extension_days=ext_days,
            extended_deadline=ext_dl,
            elapsed_days=elapsed,
            is_time_barred=None,
            margin_days=margin_max,
            ambiguity_notes=ambig,
            missing_facts=missing,
            condonation_note=rule.condonation_rule,
            fact_status=eff_fact_status,
            rule_status=rule_status,
            conclusion_type="unresolved_result",
            doc_id=doc_id,
            page=page,
            quote=quote,
            pleaded_in_draft=pleaded_in_draft,
        )

    # 2. Comparison when authority AND facts are established — NON-OVERLAPPING ORDERED CHECKS:
    assert adj_min is not None and adj_max is not None

    if comparison_date <= adj_min:
        status = "within_limit"
        is_barred: Optional[bool] = False
        conclusion_type = "calculated_result"
    elif adj_min < comparison_date <= adj_max:
        status = "ambiguous"
        is_barred = None
        conclusion_type = "unresolved_result"
        ambig.append(
            f"Comparison date {comparison_date.isoformat()} falls between strict deadline "
            f"{adj_min.isoformat()} and generous deadline {adj_max.isoformat()}; verify exact certified-copy days."
        )
    elif ext_days > 0 and ext_dl is not None and adj_max < comparison_date <= ext_dl:
        # Reachable extension window: initial period has expired, outer cap not crossed, NOT auto-granted!
        status = "potentially_extendable"
        is_barred = None
        conclusion_type = "calculated_result"
        ambig.append(
            f"Original/adjusted deadline {adj_max.isoformat()} has elapsed by {(comparison_date - adj_max).days}d; "
            f"falls within outer discretionary extension window ending {ext_dl.isoformat()} (requires sufficient cause, NOT automatically granted)."
        )
    elif ext_days == 0 and rule.supports_condonation:
        # Beyond original/adjusted period, discretionary condonation application needed (not automatically condoned!).
        status = "condonable_expired"
        is_barred = True
        conclusion_type = "calculated_result"
    else:
        # Hard expiry beyond outer cap or under non-condonable statutory bar.
        status = "expired"
        is_barred = True
        conclusion_type = "calculated_result"

    return CalculationRecord(
        rule_id=rule.rule_id,
        status=status,
        statute_ref=rule.source_reference,
        handle=handle,
        verification_status=verification_status,
        authority_source_status="retrieved",
        statutory_version=statutory_version or rule.effective_dates,
        subsection=sub_lbl,
        relevant_date=rel_iso,
        amendment_effective_date=amend_eff_iso,
        version_applicable=ver_app,
        effective_date_status=eff_dt_stat,
        savings_note=sav_note,
        trigger_label=trigger_label,
        trigger_date=trigger_date,
        comparison_label=comparison_label,
        comparison_date=comparison_date,
        base_deadline=base_dl,
        excluded_days=excluded_days,
        exclusion_note=exclusion_note,
        adjusted_deadline=adj_min,
        adjusted_deadline_max=adj_max if adj_max != adj_min else None,
        extension_days=ext_days,
        extended_deadline=ext_dl,
        elapsed_days=elapsed,
        is_time_barred=is_barred,
        margin_days=margin_max,
        ambiguity_notes=ambig,
        missing_facts=missing,
        condonation_note=rule.condonation_rule,
        fact_status=fact_status,
        rule_status=rule_status,
        conclusion_type=conclusion_type,
        doc_id=doc_id,
        page=page,
        quote=quote,
        pleaded_in_draft=pleaded_in_draft,
    )


class LimitationEngine:
    """Code-first deterministic evaluator converting case events into CalculationRecords & Findings."""

    def __init__(self, resolver: Optional[AuthorityResolver] = None) -> None:
        self.resolver = resolver

    def _verify_rule(
        self,
        rule: LimitationRule,
        *,
        effective_year_hint: Optional[int] = None,
        relevant_date: Optional[date] = None,
        savings_applicable: Optional[bool] = None,
        require_effective_date: bool = False,
        require_savings_when_undated: bool = False,
        savings_conflict: bool = False,
    ) -> VerifiedSection:
        if self.resolver is None:
            return VerifiedSection(
                handle=None,
                act=rule.act,
                section=rule.section,
                unit=rule.unit,
                title="",
                text="",
                verification_status="unavailable",
                subsection=rule.subsection,
                relevant_date=relevant_date.isoformat() if relevant_date else None,
                is_authoritative=False,
            )
        return self.resolver.verify_section(
            rule.act,
            rule.section,
            unit=rule.unit,
            expected_keywords=rule.expected_keywords,
            subsection=rule.subsection or None,
            effective_year_hint=effective_year_hint,
            relevant_date=relevant_date,
            require_effective_date=require_effective_date,
            required_propositions=rule.required_propositions,
            savings_applicable=savings_applicable,
            require_savings_when_undated=require_savings_when_undated,
            savings_conflict=savings_conflict,
        )

    def _verify_income_tax_rule(
        self,
        rule: LimitationRule,
        *,
        tax_info: Dict[str, Any],
        event_date: Optional[date],
    ) -> VerifiedSection:
        """Verify Income-tax Act, 1961 rule while never letting an old date override conflicting tax years."""
        t_status = tax_info["status"]
        if t_status == "conflicting_tax_year":
            return self._verify_rule(
                rule,
                effective_year_hint=2025,
                relevant_date=None,
                savings_applicable=None,
                savings_conflict=True,
            )
        eff_date = event_date
        if t_status == "ineligible_tax_year" and eff_date is None:
            eff_date = tax_info.get("relevant_date")
        return self._verify_rule(
            rule,
            effective_year_hint=2025,
            relevant_date=eff_date,
            savings_applicable=tax_info["savings_applicable"],
            require_savings_when_undated=True,
        )

    @staticmethod
    def _merge_missing(*fact_lists: Sequence[str]) -> List[str]:
        out: List[str] = []
        seen: set = set()
        for lst in fact_lists:
            for item in lst:
                if item and item not in seen:
                    seen.add(item)
                    out.append(item)
        return out

    def analyze_case(
        self,
        case: Dict[str, Any],
        events: Optional[List[DateEvent]] = None,
    ) -> Tuple[List[CalculationRecord], List[DeterministicFinding]]:
        """Dispatch implemented limitation evaluators only; metadata_only rules are never run as checks."""
        docs = case.get("documents") or []
        if not docs:
            return [], []

        events = events if events is not None else extract_events(case)
        roles = infer_document_roles(case)
        today_raw = (case.get("context") or {}).get("today")
        today_dt = parse_date_token(str(today_raw)) if today_raw else None
        full_text = "\n".join((d.get("text") or "") for d in docs)

        records: List[CalculationRecord] = []
        findings: List[DeterministicFinding] = []

        if roles["is_income_tax"]:
            r_list, f_list = self._eval_income_tax(case, docs, events, full_text)
            records.extend(r_list)
            findings.extend(f_list)

        if roles.get("is_pending_civil_appeal_limitation", roles["is_civil_appeal"]):
            r_list, f_list = self._eval_civil_appeal(case, docs, events, today_dt, full_text)
            records.extend(r_list)
            findings.extend(f_list)

        if roles["is_criminal"]:
            r_list, f_list = self._eval_criminal_discharge(case, docs, events, full_text)
            records.extend(r_list)
            findings.extend(f_list)

        if roles["is_ni_138"]:
            r_list, f_list = self._eval_ni_138(case, docs, events)
            records.extend(r_list)
            findings.extend(f_list)

        if roles["is_arbitration"]:
            r_list, f_list = self._eval_arbitration_s34(case, docs, events)
            records.extend(r_list)
            findings.extend(f_list)

        if roles["is_lease"]:
            r_list, f_list = self._eval_lease_duration(case)
            records.extend(r_list)
            findings.extend(f_list)

        if roles.get("is_active_writ_or_227", roles["is_writ_or_227"]):
            r_list, f_list = self._eval_writ_laches(case, docs, events, full_text)
            records.extend(r_list)
            findings.extend(f_list)

        return records, findings

    def _eval_income_tax(
        self,
        case: Dict[str, Any],
        docs: List[Dict[str, Any]],
        events: List[DateEvent],
        full_text: str,
    ) -> Tuple[List[CalculationRecord], List[DeterministicFinding]]:
        records: List[CalculationRecord] = []
        findings: List[DeterministicFinding] = []

        # 1. Section 275 penalty time-bar — STRICT PRECONDITION SELECTION:
        # Must explicitly determine whether assessment order was appealed or NOT before applying 275(1)(a) vs (1)(c).
        assess_evs = [e for e in events if e.event_type == "assessment_order"]
        pen_evs = [e for e in events if e.event_type == "penalty_order"]
        app_rec_evs = [e for e in events if e.event_type == "appellate_order_received"]

        no_appeal_re = re.compile(
            r"\bno\s+appeal\s+(?:was|has\s+been)\s+(?:filed|preferred)\s+against\s+(?:the\s+)?(?:said\s+)?(?:assessment|reassessment|order\s+(?:u/s|under\s+section)\s*(?:147|143|144))",
            re.I,
        )
        no_assess_appeal = bool(no_appeal_re.search(full_text))
        # Strip explicit "no appeal ..." sentences before checking positive assessment-appeal assertions!
        pos_scan_text = no_appeal_re.sub(" ", full_text)
        has_assess_appeal = bool(
            re.search(
                r"\b(?:appeal\s+(?:was|has\s+been)\s+(?:filed|preferred|disposed)\s+(?:u/s\s*(?:246|246A|253)\s+)?against\s+(?:the\s+)?(?:said\s+)?(?:assessment|reassessment|147|143\(3\)|144)\s*order|"
                r"order\s+of\s+appeal\s+(?:u/s|under\s+section)\s*(?:246|246A)\s+against\s+(?:the\s+)?assessment)",
                pos_scan_text,
                re.I,
            )
        )

        has_s253_appeal = bool(
            re.search(r"\b(?:appeal[^\n]{0,60}(?:u/s|under\s+section)\s*253|itat\s+appeal)\b", pos_scan_text, re.I)
        )
        has_stay_or_129 = bool(
            re.search(r"\b(?:stay\s+(?:on\s+proceeding|was\s+granted)[^\n]{0,40}penalty|reheard\s+under\s+(?:proviso\s+to\s+)?section\s*129)\b", full_text, re.I)
        )
        tax_info = analyze_income_tax_savings(events, full_text)
        t_status = tax_info["status"]
        tax_year_saved = tax_info["savings_applicable"]
        tax_conflict_missing = tax_info["missing_facts"] if t_status == "conflicting_tax_year" else []

        if pen_evs and (assess_evs or no_assess_appeal or has_assess_appeal):
            p_ev = pen_evs[0]
            if no_assess_appeal and has_assess_appeal:
                rule = get_rule_definition("IT_275_1_A")
                trig_dt = assess_evs[0].parsed_date if assess_evs else None
                vs = self._verify_income_tax_rule(rule, tax_info=tax_info, event_date=trig_dt or p_ev.parsed_date)
                records.append(
                    evaluate_deadline(
                        rule,
                        trig_dt,
                        p_ev.parsed_date,
                        verified_section=vs,
                        missing_facts=self._merge_missing(
                            ["conflicting_assessment_appeal_status: document contains both appeal-filed and no-appeal assertions"],
                            tax_conflict_missing,
                            tax_info["missing_facts"] if t_status == "missing_tax_year" and not vs.is_authoritative else [],
                        ),
                        fact_status="missing_fact",
                        doc_id=p_ev.doc_id,
                        page=p_ev.page,
                        quote=p_ev.quote,
                    )
                )
            elif has_s253_appeal:
                rule_c = get_rule_definition("IT_275_1_C")
                rel_dt_253 = assess_evs[0].parsed_date if assess_evs else p_ev.parsed_date
                vs_c = self._verify_income_tax_rule(rule_c, tax_info=tax_info, event_date=rel_dt_253)
                records.append(
                    evaluate_deadline(
                        rule_c,
                        None,
                        p_ev.parsed_date,
                        verified_section=vs_c,
                        trigger_label="Further appeal u/s 253 ITAT (governed by s.275(1)(d))",
                        comparison_label=f"Penalty order passed ({p_ev.raw_text})",
                        missing_facts=self._merge_missing(
                            ["itat_order_receipt_date_u_s_275_1_d_precludes_275_1_c"],
                            tax_conflict_missing,
                            tax_info["missing_facts"] if t_status == "missing_tax_year" and not vs_c.is_authoritative else [],
                        ),
                        fact_status="missing_fact",
                        doc_id=p_ev.doc_id,
                        page=p_ev.page,
                        quote=p_ev.quote,
                    )
                )
            elif has_assess_appeal:
                rule_c = get_rule_definition("IT_275_1_C")
                if app_rec_evs:
                    ar_ev = app_rec_evs[0]
                    vs_c = self._verify_income_tax_rule(rule_c, tax_info=tax_info, event_date=ar_ev.parsed_date)
                    c_missing = self._merge_missing(
                        tax_conflict_missing,
                        tax_info["missing_facts"] if t_status == "missing_tax_year" and not vs_c.is_authoritative else [],
                    )
                    rec = evaluate_deadline(
                        rule_c,
                        ar_ev.parsed_date,
                        p_ev.parsed_date,
                        verified_section=vs_c,
                        trigger_label=f"Appellate order receipt u/s 246/246A ({ar_ev.raw_text})",
                        comparison_label=f"Penalty order passed ({p_ev.raw_text})",
                        missing_facts=c_missing or None,
                        fact_status="missing_fact" if c_missing else "established_fact",
                        doc_id=p_ev.doc_id,
                        page=p_ev.page,
                        quote=p_ev.quote,
                    )
                    records.append(rec)
                else:
                    rel_dt_246 = assess_evs[0].parsed_date if assess_evs else p_ev.parsed_date
                    vs_c = self._verify_income_tax_rule(rule_c, tax_info=tax_info, event_date=rel_dt_246)
                    records.append(
                        evaluate_deadline(
                            rule_c,
                            None,
                            p_ev.parsed_date,
                            verified_section=vs_c,
                            trigger_label="Appellate order receipt u/s 246/246A",
                            comparison_label=f"Penalty order passed ({p_ev.raw_text})",
                            missing_facts=self._merge_missing(
                                ["appellate_order_receipt_date_u_s_275_1_c"],
                                tax_conflict_missing,
                                tax_info["missing_facts"] if t_status == "missing_tax_year" and not vs_c.is_authoritative else [],
                            ),
                            fact_status="missing_fact",
                            doc_id=p_ev.doc_id,
                            page=p_ev.page,
                            quote=p_ev.quote,
                        )
                    )
            elif not no_assess_appeal:
                rule = get_rule_definition("IT_275_1_A")
                trig_dt = assess_evs[0].parsed_date if assess_evs else None
                vs = self._verify_income_tax_rule(rule, tax_info=tax_info, event_date=trig_dt or p_ev.parsed_date)
                records.append(
                    evaluate_deadline(
                        rule,
                        trig_dt,
                        p_ev.parsed_date,
                        verified_section=vs,
                        trigger_label=f"Assessment order ({assess_evs[0].raw_text})" if assess_evs else "Missing assessment order",
                        comparison_label=f"Penalty order ({p_ev.raw_text})",
                        missing_facts=self._merge_missing(
                            ["assessment_appeal_status: establish whether assessment order was appealed u/s 246/246A/253 before selecting clause 275(1)(a) vs (1)(c)"],
                            tax_conflict_missing,
                            tax_info["missing_facts"] if t_status == "missing_tax_year" and not vs.is_authoritative else [],
                        ),
                        fact_status="missing_fact",
                        doc_id=p_ev.doc_id,
                        page=p_ev.page,
                        quote=p_ev.quote,
                    )
                )
            else:
                if not assess_evs:
                    rule = get_rule_definition("IT_275_1_A")
                    vs = self._verify_income_tax_rule(rule, tax_info=tax_info, event_date=p_ev.parsed_date)
                    records.append(
                        evaluate_deadline(
                            rule,
                            None,
                            p_ev.parsed_date,
                            verified_section=vs,
                            missing_facts=self._merge_missing(
                                ["assessment_completion_date"],
                                tax_conflict_missing,
                                tax_info["missing_facts"] if t_status == "missing_tax_year" and not vs.is_authoritative else [],
                            ),
                            fact_status="missing_fact",
                            doc_id=p_ev.doc_id,
                            page=p_ev.page,
                            quote=p_ev.quote,
                        )
                    )
                else:
                    a_ev = assess_evs[0]
                    rule = get_rule_definition("IT_275_1_A")
                    vs = self._verify_income_tax_rule(rule, tax_info=tax_info, event_date=a_ev.parsed_date)
                    handle = vs.handle if vs.is_authoritative else None
                    vstatus = vs.verification_status
                    sver = vs.statutory_version
                    v_536 = (
                        self.resolver.verify_section(
                            "Income-tax Act, 2025",
                            "536",
                            "section",
                            ("repealed income-tax act", "continue to apply"),
                            subsection="(2)",
                        )
                        if self.resolver and vs.is_authoritative
                        else None
                    )
                    handle_536 = v_536.handle if v_536 and v_536.is_authoritative else None
                    pleaded_275 = bool(re.search(r"\b275\b|\btime[- ]?barred\b|\bbeyond\s+limitation\b", full_text, re.I))
                    extra_missing = self._merge_missing(
                        tax_conflict_missing,
                        tax_info["missing_facts"] if t_status == "missing_tax_year" and not vs.is_authoritative else [],
                        ["s275_5_stay_or_129_exclusion_days_unquantified"] if has_stay_or_129 else [],
                    )
                    rec = evaluate_deadline(
                        rule,
                        a_ev.parsed_date,
                        p_ev.parsed_date,
                        verified_section=vs,
                        trigger_label=f"Assessment/reassessment order u/s 147/143(3) ({a_ev.raw_text})",
                        comparison_label=f"Penalty order passed ({p_ev.raw_text})",
                        missing_facts=extra_missing or None,
                        fact_status="missing_fact" if extra_missing else "established_fact",
                        doc_id=p_ev.doc_id,
                        page=p_ev.page,
                        quote=p_ev.quote,
                        pleaded_in_draft=pleaded_275,
                    )
                    records.append(rec)

                    if rec.is_time_barred and not pleaded_275 and vs.is_authoritative:
                        target_doc, target_page, target_quote, fix_type = self._find_grounds_anchor(docs, p_ev)
                        auths = []
                        if handle:
                            auths.append({"handle": handle, "use": "s.275(1)(a): penalty order must be passed within six months from end of quarter of assessment completion."})
                        if handle_536:
                            auths.append({"handle": handle_536, "use": "Income-tax Act, 2025 s.536(2): saves 1961 Act penalty proceedings for earlier tax years."})
                        sec_tag = f" [sec:{handle}]" if handle else ""
                        findings.append(
                            DeterministicFinding(
                                rule_id="IT_275_1_A_UNPLEADED_BAR",
                                category="limitation",
                                severity="critical",
                                document=target_doc,
                                page=target_page,
                                quote=target_quote,
                                problem=(
                                    f"Omission of threshold limitation ground: the unappealed assessment order dated {a_ev.parsed_date.strftime('%d.%m.%Y')} "
                                    f"(quarter ending {end_of_quarter(a_ev.parsed_date).strftime('%d.%m.%Y')}) had a statutory penalty deadline of "
                                    f"{rec.adjusted_deadline.strftime('%d.%m.%Y')} under Section 275(1)(a) of the Income-tax Act, 1961 ({sver}), whereas the "
                                    f"penalty order is dated {p_ev.parsed_date.strftime('%d.%m.%Y')} ({abs(rec.margin_days or 0)} days past expiry)."
                                ),
                                why_it_matters=(
                                    f"A penalty order passed beyond the limitation prescribed under Section 275(1)(a){sec_tag} is without jurisdiction "
                                    f"and void in law, warranting quashing at the threshold without entering into merits."
                                ),
                                fix=(
                                    f"Insert a preliminary Ground 1 stating that the penalty order dated {p_ev.parsed_date.strftime('%d.%m.%Y')} is "
                                    f"barred by limitation under Section 275(1)(a) of the Income-tax Act, 1961 (expiry: "
                                    f"{rec.adjusted_deadline.strftime('%d.%m.%Y')}, six months from end of the quarter "
                                    f"{end_of_quarter(a_ev.parsed_date).strftime('%d.%m.%Y')}) and deserves to be quashed."
                                ),
                                fix_type=fix_type,
                                authorities=auths,
                                verification_status=vstatus,
                                impact_tags=("time_bar", "void_order", "critical_statutory_bar"),
                            )
                        )

        # 2. Section 249(2)(b) CIT(A) appeal presentation 30-day check
        # Do NOT silently substitute context.today for a missing appeal filing date!
        srv_evs = [e for e in events if e.event_type == "demand_notice_served"]
        app_evs = [e for e in events if e.event_type == "appeal_filed"]
        if srv_evs:
            s_ev = srv_evs[0]
            rule = get_rule_definition("IT_249_2_B")
            vs_249 = self._verify_income_tax_rule(rule, tax_info=tax_info, event_date=s_ev.parsed_date)
            vs_249_3 = (
                self.resolver.verify_section(
                    "Income-tax Act, 1961",
                    "249",
                    "section",
                    ("sufficient cause",),
                    subsection="(3)",
                    effective_year_hint=2025,
                    relevant_date=None if t_status == "conflicting_tax_year" else s_ev.parsed_date,
                    savings_applicable=tax_year_saved,
                    require_savings_when_undated=True,
                    savings_conflict=(t_status == "conflicting_tax_year"),
                )
                if self.resolver
                else None
            )
            handle = vs_249.handle if vs_249.is_authoritative else None
            vstatus = vs_249.verification_status
            has_condon = bool(re.search(r"249\s*\(\s*3\s*\)|condon(?:e|ation)|sufficient\s+cause", full_text, re.I))
            has_270aa_or_146 = bool(re.search(r"\b(?:270AA|application[^\n]{0,30}146)\b", full_text, re.I))
            if not app_evs:
                records.append(
                    evaluate_deadline(
                        rule,
                        s_ev.parsed_date,
                        None,
                        verified_section=vs_249,
                        trigger_label=f"Service of notice of demand/penalty order ({s_ev.raw_text})",
                        comparison_label="Appeal filing date",
                        missing_facts=self._merge_missing(
                            ["appeal_filing_date"],
                            tax_conflict_missing,
                            tax_info["missing_facts"] if t_status == "missing_tax_year" and not vs_249.is_authoritative else [],
                        ),
                        fact_status="missing_fact",
                        doc_id=s_ev.doc_id,
                        page=s_ev.page,
                        quote=s_ev.quote,
                        pleaded_in_draft=has_condon,
                    )
                )
            else:
                cmp_ev = app_evs[0]
                cmp_dt = cmp_ev.parsed_date
                if cmp_dt >= s_ev.parsed_date:
                    s249_missing = self._merge_missing(
                        tax_conflict_missing,
                        tax_info["missing_facts"] if t_status == "missing_tax_year" and not vs_249.is_authoritative else [],
                        ["s249_2_b_proviso_exclusion_days_unquantified"] if has_270aa_or_146 else [],
                    )
                    rec = evaluate_deadline(
                        rule,
                        s_ev.parsed_date,
                        cmp_dt,
                        verified_section=vs_249,
                        trigger_label=f"Service of notice of demand/penalty order ({s_ev.raw_text})",
                        comparison_label=f"Appeal filed ({cmp_ev.raw_text})",
                        missing_facts=s249_missing or None,
                        fact_status="missing_fact" if s249_missing else "established_fact",
                        doc_id=cmp_ev.doc_id,
                        page=cmp_ev.page,
                        quote=cmp_ev.quote,
                        pleaded_in_draft=has_condon,
                    )
                    records.append(rec)
                    if rec.is_time_barred and vs_249.is_authoritative:
                        t_doc, t_page, t_quote, f_type = self._find_compliance_claim_anchor(
                            docs,
                            r"(?:within\s+the\s+period\s+of\s+limitation|section\s+249\s*\(\s*2\s*\)|Appeal\s+is\s+(?:filed\s+)?within\s+time)",
                            cmp_ev,
                        )
                        sec_tag = f" [sec:{handle}]" if handle else ""
                        findings.append(
                            DeterministicFinding(
                                rule_id="IT_249_2_B_DELAY",
                                category="limitation",
                                severity="important",
                                document=t_doc,
                                page=t_page,
                                quote=t_quote,
                                problem=(
                                    f"Appeal filed {rec.elapsed_days} days after service of the notice of demand "
                                    f"({s_ev.parsed_date.strftime('%d.%m.%Y')} to {cmp_dt.strftime('%d.%m.%Y')}), exceeding the "
                                    f"30-day period under Section 249(2)(b) by {abs(rec.margin_days or 0)} days"
                                    + (" without an accompanying Section 249(3) condonation application (not automatically condoned)." if not has_condon else ".")
                                ),
                                why_it_matters=(
                                    f"Under Section 249(2)(b){sec_tag}, an appeal must be presented within 30 days of service; "
                                    + ("condonation under Section 249(3) is discretionary and never automatic, risking summary rejection unless sufficient cause is shown."
                                       if vs_249_3 and vs_249_3.is_authoritative
                                       else "delay beyond 30 days risks summary rejection unless discretionary condonation applies.")
                                ),
                                fix=(
                                    "Correct the limitation statement and attach a separate delay-condonation application and supporting affidavit "
                                    "under Section 249(3) setting out sufficient cause for the days beyond the 30-day limit."
                                ),
                                fix_type=f_type,
                                authorities=[{"handle": handle, "use": "s.249(2)(b) 30-day appeal window & s.249(3) discretionary condonation"}] if handle else [],
                                verification_status=vstatus,
                                impact_tags=("condonable_delay",),
                            )
                        )
        return records, findings

    def _eval_civil_appeal(
        self,
        case: Dict[str, Any],
        docs: List[Dict[str, Any]],
        events: List[DateEvent],
        today_dt: Optional[date],
        full_text: str,
    ) -> Tuple[List[CalculationRecord], List[DeterministicFinding]]:
        records: List[CalculationRecord] = []
        findings: List[DeterministicFinding] = []

        low_all = full_text.lower()
        req_low = ((case.get("request") or {}).get("text") or "").lower()
        if re.search(r"\b(?:decree\s+holder|judgment\s+debtor|execution\s+petition|order\s+xxi|order\s+21)\b", low_all):
            return records, findings
        if re.search(r"\b(?:r\.f\.a\.?\s+no\.|first\s+appeal\s+no\.|note\s+(?:for|to)\s+counsel)\b", low_all) and not re.search(
            r"\b(?:find\s+out\s+the\s+loopholes|prefer(?:ring)?\s+(?:an?\s+)?appeal)\b", req_low + " " + low_all
        ):
            return records, findings
        if not (
            re.search(r"\b(?:first\s+appeal|section\s+96|order\s+xli|copy\s+application|certified\s+copy)\b", low_all)
            or re.search(r"\b(?:appeal|loopholes)\b", req_low)
        ):
            return records, findings

        decree_evs = [e for e in events if e.event_type == "decree_or_judgment"]
        copy_app_evs = [e for e in events if e.event_type == "copy_applied"]
        copy_rdy_evs = [e for e in events if e.event_type == "copy_ready"]
        copy_del_evs = [e for e in events if e.event_type == "copy_delivered"]
        app_filed_evs = [e for e in events if e.event_type == "appeal_filed"]
        if not decree_evs:
            return records, findings

        d_ev = decree_evs[-1]
        sub_court = bool(
            re.search(
                r"\b(?:junior\s+civil\s+judge|senior\s+civil\s+judge|civil\s+judge\s*\((?:junior|senior)\s+division\)|munsiff|sub-?judge)\b",
                full_text,
                re.I,
            )
        )
        hc_appeal = bool(
            re.search(r"\b(?:appeal\s+to\s+(?:the\s+)?high\s+court|first\s+appeal\s+before\s+(?:the\s+)?high\s+court|r\.f\.a\.|a\.s\.\s*no\.?\s*before\s+high\s+court)\b", full_text, re.I)
        )
        rule_id = "LIM_ART_116_A" if hc_appeal and not sub_court else "LIM_ART_116_B"
        rule = get_rule_definition(rule_id)
        vs_art = self._verify_rule(rule, relevant_date=d_ev.parsed_date)
        h_art = vs_art.handle if vs_art.is_authoritative else None
        vstatus = vs_art.verification_status
        v_s12 = (
            self.resolver.verify_section(
                "Limitation Act, 1963",
                "12",
                "section",
                ("requisite", "copy"),
                subsection="(2)",
                relevant_date=d_ev.parsed_date,
                required_propositions=(r"day\s+on\s+which\s+the\s+judgment\s+complained\s+of\s+was\s+pronounced.*?time\s+requisite\s+for\s+obtaining\s+a\s+copy",),
            )
            if self.resolver
            else None
        )
        h_s12 = v_s12.handle if v_s12 and v_s12.is_authoritative else None
        v_s5 = (
            self.resolver.verify_section(
                "Limitation Act, 1963",
                "5",
                "section",
                ("sufficient cause",),
                relevant_date=d_ev.parsed_date,
            )
            if self.resolver
            else None
        )
        h_s5 = v_s5.handle if v_s5 and v_s5.is_authoritative else None

        excl_min = 0
        excl_max = 0
        excl_note = "No certified-copy requisition dates extracted."
        ambig: List[str] = []

        app_after = [e for e in copy_app_evs if e.parsed_date >= d_ev.parsed_date]
        rdy_after = [e for e in copy_rdy_evs if e.parsed_date >= d_ev.parsed_date]
        del_after = [e for e in copy_del_evs if e.parsed_date >= d_ev.parsed_date]

        if app_after and (rdy_after or del_after):
            ca_dt = app_after[0].parsed_date
            end_rdy = rdy_after[0].parsed_date if rdy_after else del_after[0].parsed_date
            end_del = del_after[0].parsed_date if del_after else end_rdy
            if end_rdy >= ca_dt:
                excl_min = (end_rdy - ca_dt).days + 1
                excl_max = max(excl_min, (end_del - ca_dt).days + 1)
                excl_note = (
                    f"s.12 exclusion: applied {ca_dt.strftime('%d.%m.%Y')}, ready {end_rdy.strftime('%d.%m.%Y')} "
                    f"({excl_min}d)"
                    + (f", delivered {end_del.strftime('%d.%m.%Y')} ({excl_max}d)" if excl_max != excl_min else "")
                )

        # Use explicit appeal filing date if present; otherwise evaluate impending filing ONLY if explicit context.today exists.
        if app_filed_evs:
            cmp_dt: Optional[date] = app_filed_evs[-1].parsed_date
            cmp_lbl = f"Appeal filed ({app_filed_evs[-1].raw_text})"
            fact_st = "established_fact"
        elif today_dt is not None:
            cmp_dt = today_dt
            cmp_lbl = f"Prospective appeal check against context.today ({today_dt.isoformat()})"
            fact_st = "inferred_fact"
        else:
            cmp_dt = None
            cmp_lbl = "Comparison date missing (neither appeal date nor context.today provided)"
            fact_st = "missing_fact"

        if cmp_dt is not None and cmp_dt < d_ev.parsed_date:
            return records, findings

        rec = evaluate_deadline(
            rule,
            d_ev.parsed_date,
            cmp_dt,
            excluded_days=excl_min,
            excluded_days_max=excl_max,
            verified_section=vs_art,
            trigger_label=f"Decree/judgment pronounced ({d_ev.raw_text})",
            comparison_label=cmp_lbl,
            exclusion_note=excl_note,
            ambiguity_notes=ambig,
            missing_facts=[] if cmp_dt is not None else ["appeal_filing_date_or_context_today"],
            fact_status=fact_st,
            doc_id=d_ev.doc_id,
            page=d_ev.page,
            quote=d_ev.quote,
            pleaded_in_draft=bool(re.search(r"section\s+5|condon(?:e|ation)|article\s+116", full_text, re.I)),
        )
        records.append(rec)

        if (
            rec.status in ("expired", "condonable_expired")
            and not rec.pleaded_in_draft
            and vs_art.is_authoritative
        ):
            auths = []
            if h_art:
                auths.append({"handle": h_art, "use": f"Article 116({'a' if rule_id == 'LIM_ART_116_A' else 'b'}): {rule.period_value}-day limitation period for first appeal."})
            if h_s12:
                auths.append({"handle": h_s12, "use": "s.12: excludes day of pronouncement and time requisite for obtaining certified copy."})
            if h_s5:
                auths.append({"handle": h_s5, "use": "s.5: condonation application required for delay beyond prescribed period (discretionary)."})
            dl_str = rec.adjusted_deadline.strftime("%d.%m.%Y")
            if rec.adjusted_deadline_max:
                dl_str = f"{dl_str} to {rec.adjusted_deadline_max.strftime('%d.%m.%Y')}"
            art_tag = f" [sec:{h_art}]" if h_art else ""
            s12_tag = f" [sec:{h_s12}]" if h_s12 else ""
            s5_tag = f" [sec:{h_s5}]" if h_s5 else ""
            findings.append(
                DeterministicFinding(
                    rule_id=f"{rule_id}_LIMITATION",
                    category="limitation",
                    severity="critical",
                    document=d_ev.doc_id,
                    page=d_ev.page,
                    quote=d_ev.quote,
                    problem=(
                        f"First appeal is out of time: the decree is dated {d_ev.parsed_date.strftime('%d.%m.%Y')} and under "
                        f"Article 116({'a' if rule_id == 'LIM_ART_116_A' else 'b'}) of the Limitation Act, 1963{art_tag} the original limitation is "
                        f"{rule.period_value} days ({rec.base_deadline.strftime('%d.%m.%Y')}). Even after Section 12{s12_tag} exclusion ({excl_note}), "
                        f"the adjusted deadline expired on {dl_str}; as of {cmp_dt.strftime('%d.%m.%Y')}, the appeal is barred by {abs(rec.margin_days or 0)} days."
                    ),
                    why_it_matters=(
                        f"An appeal presented after expiry of limitation without a formal application for condonation of delay under "
                        f"Section 5 of the Limitation Act{s5_tag} (and Order XLI Rule 3A CPC) is liable to be returned or dismissed in limine; condonation is not automatic."
                    ),
                    fix=(
                        f"File the first appeal under Section 96 CPC immediately accompanied by a Section 5 Limitation Act condonation "
                        f"application and affidavit explaining day-by-day delay after certified copy delivery, claiming Section 12(2)-(3) exclusion."
                    ),
                    fix_type="action",
                    authorities=auths,
                    verification_status=vstatus,
                    fact_status=fact_st,
                    impact_tags=("time_bar", "critical_statutory_bar"),
                )
            )
        return records, findings

    def _eval_criminal_discharge(
        self,
        case: Dict[str, Any],
        docs: List[Dict[str, Any]],
        events: List[DateEvent],
        full_text: str,
    ) -> Tuple[List[CalculationRecord], List[DeterministicFinding]]:
        records: List[CalculationRecord] = []
        findings: List[DeterministicFinding] = []

        sup_evs = [e for e in events if e.event_type == "copies_supplied_230"]
        app_evs = [e for e in events if e.event_type == "application_date"]
        if not sup_evs:
            return records, findings

        s_ev = sup_evs[0]
        rule = get_rule_definition("BNSS_262_1")
        trans = analyze_criminal_transition(events, full_text)
        t_status = trans["status"]

        # Transition-gated BNSS applicability: NEVER use copies_supplied_230 (s_ev.parsed_date) as relevant_date!
        if t_status == "saved_pre_cutoff":
            vs_bnss = self._verify_rule(
                rule,
                relevant_date=trans["relevant_date"],
                savings_applicable=False,
            )
            trans_missing: List[str] = []
        elif t_status == "post_cutoff":
            vs_bnss = self._verify_rule(
                rule,
                relevant_date=trans["relevant_date"],
                savings_applicable=True,
            )
            trans_missing = []
        elif t_status == "conflicting":
            vs_bnss = self._verify_rule(
                rule,
                relevant_date=None,
                savings_applicable=None,
                savings_conflict=True,
            )
            trans_missing = list(trans["missing_facts"])
        else:  # missing_proceeding_date
            vs_bnss = self._verify_rule(
                rule,
                relevant_date=None,
                savings_applicable=None,
                require_savings_when_undated=True,
            )
            trans_missing = list(trans["missing_facts"])

        handle = vs_bnss.handle if vs_bnss.is_authoritative else None
        vstatus = vs_bnss.verification_status

        # NEVER silently substitute context.today for a missing application date!
        if not app_evs:
            records.append(
                evaluate_deadline(
                    rule,
                    s_ev.parsed_date,
                    None,
                    verified_section=vs_bnss,
                    trigger_label=f"Supply of copies u/s 230 BNSS ({s_ev.raw_text})",
                    comparison_label="Discharge application date missing",
                    missing_facts=self._merge_missing(trans_missing, ["discharge_application_date"]),
                    fact_status="missing_fact",
                    doc_id=s_ev.doc_id,
                    page=s_ev.page,
                    quote=s_ev.quote,
                )
            )
            return records, findings

        cmp_ev = app_evs[-1]
        cmp_dt = cmp_ev.parsed_date
        if cmp_dt < s_ev.parsed_date:
            return records, findings

        rec = evaluate_deadline(
            rule,
            s_ev.parsed_date,
            cmp_dt,
            verified_section=vs_bnss,
            trigger_label=f"Supply of copies u/s 230 BNSS ({s_ev.raw_text})",
            comparison_label=f"Application date ({cmp_ev.raw_text})",
            missing_facts=trans_missing or None,
            fact_status="missing_fact" if trans_missing else "established_fact",
            doc_id=s_ev.doc_id,
            page=s_ev.page,
            quote=s_ev.quote,
        )
        records.append(rec)

        if t_status == "post_cutoff" and rec.is_time_barred and vs_bnss.is_authoritative:
            sec_tag = f" [sec:{handle}]" if handle else ""
            t_doc, t_page, t_quote, f_type = self._find_compliance_claim_anchor(
                docs,
                r"(?:within\s+(?:the\s+)?(?:period\s+of\s+)?sixty\s+days[^\n]{0,60}262|filed\s+within\s+the\s+period\s+of\s+sixty\s+days)",
                s_ev,
            )
            findings.append(
                DeterministicFinding(
                    rule_id="BNSS_262_1_DISCHARGE_TIME_BAR",
                    category="limitation",
                    severity="critical",
                    document=t_doc,
                    page=t_page,
                    quote=t_quote,
                    problem=(
                        f"Discharge application is filed after {rec.elapsed_days} days from supply of copies u/s 230 BNSS "
                        f"({s_ev.parsed_date.strftime('%d.%m.%Y')} to {cmp_dt.strftime('%d.%m.%Y')}), exceeding the 60-day limit in "
                        f"Section 262(1) BNSS{sec_tag} by {abs(rec.margin_days or 0)} days (deadline was {rec.adjusted_deadline.strftime('%d.%m.%Y')})."
                    ),
                    why_it_matters=(
                        "Section 262(1) BNSS fixes a 60-day window from copy supply; falsely stating compliance exposes the application to threshold dismissal."
                    ),
                    fix=(
                        "Replace any assertion claiming filing within 60 days and specifically explain the delay or address cognizance/powers before the Magistrate."
                    ),
                    fix_type=f_type,
                    authorities=[{"handle": handle, "use": "BNSS s.262(1) 60-day discharge window"}] if handle else [],
                    verification_status=vstatus,
                    impact_tags=("time_bar", "critical_statutory_bar"),
                )
            )
        return records, findings

    def _eval_ni_138(
        self,
        case: Dict[str, Any],
        docs: List[Dict[str, Any]],
        events: List[DateEvent],
    ) -> Tuple[List[CalculationRecord], List[DeterministicFinding]]:
        records: List[CalculationRecord] = []
        findings: List[DeterministicFinding] = []
        dis_evs = [e for e in events if e.event_type == "cheque_dishonour"]
        not_evs = [e for e in events if e.event_type == "demand_notice_dispatch"]
        if not (dis_evs and not_evs):
            return records, findings

        d_ev = dis_evs[0]
        n_ev = not_evs[0]
        if n_ev.parsed_date < d_ev.parsed_date:
            return records, findings

        rule = get_rule_definition("NI_138_142")
        vs_ni = self._verify_rule(rule, relevant_date=d_ev.parsed_date)
        handle = vs_ni.handle if vs_ni.is_authoritative else None
        vstatus = vs_ni.verification_status
        has_memo_receipt = bool(re.search(r"return\s+memo|receipt\s+of\s+information|intimation\s+from\s+(?:the\s+)?bank", d_ev.details, re.I))
        rec = evaluate_deadline(
            rule,
            d_ev.parsed_date,
            n_ev.parsed_date,
            verified_section=vs_ni,
            trigger_label=f"Cheque dishonour / return memo ({d_ev.raw_text})",
            comparison_label=f"Demand notice dispatch ({n_ev.raw_text})",
            fact_status="established_fact" if has_memo_receipt else "inferred_fact",
            ambiguity_notes=(
                []
                if has_memo_receipt
                else ["Limitation under s.138 proviso (b) runs from payee's receipt of bank return memo information; confirm bank return memo receipt date."]
            ),
            doc_id=n_ev.doc_id,
            page=n_ev.page,
            quote=n_ev.quote,
        )
        records.append(rec)

        if rec.is_time_barred and vs_ni.is_authoritative:
            sec_tag = f" [sec:{handle}]" if handle else ""
            findings.append(
                DeterministicFinding(
                    rule_id="NI_138_PROVISO_B_NOTICE_BAR",
                    category="limitation",
                    severity="critical",
                    document=n_ev.doc_id,
                    page=n_ev.page,
                    quote=n_ev.quote,
                    problem=(
                        f"Demand notice dispatched {rec.elapsed_days} days after cheque dishonour ({d_ev.parsed_date.strftime('%d.%m.%Y')} to "
                        f"{n_ev.parsed_date.strftime('%d.%m.%Y')}), exceeding the non-condonable 30-day statutory period under proviso (b) to Section 138 NI Act{sec_tag}."
                    ),
                    why_it_matters="Service of demand notice within 30 days of return memo receipt is a mandatory condition precedent; failure bars NI Act s.138 maintainability.",
                    fix="Verify the exact date of bank return memo receipt (not merely cheque date) and address limitation/alternate civil recovery remedies if >30 days.",
                    fix_type="action",
                    authorities=[{"handle": handle, "use": "NI Act s.138 proviso (b): 30 days from return memo receipt"}] if handle else [],
                    verification_status=vstatus,
                    impact_tags=("time_bar", "critical_statutory_bar"),
                )
            )
        return records, findings

    def _eval_arbitration_s34(
        self,
        case: Dict[str, Any],
        docs: List[Dict[str, Any]],
        events: List[DateEvent],
    ) -> Tuple[List[CalculationRecord], List[DeterministicFinding]]:
        """Evaluate s.34(3) Arbitration Act: 3 calendar months + discretionary 30-day extension cap."""
        records: List[CalculationRecord] = []
        findings: List[DeterministicFinding] = []
        aw_evs = [e for e in events if e.event_type == "award_received"]
        fil_evs = [e for e in events if e.event_type == "set_aside_filed"]
        if not aw_evs:
            return records, findings

        aw_ev = aw_evs[0]
        rule = get_rule_definition("ARB_34_3")
        vs_arb = self._verify_rule(rule, relevant_date=aw_ev.parsed_date)
        handle = vs_arb.handle if vs_arb.is_authoritative else None
        vstatus = vs_arb.verification_status
        full_text = "\n".join((d.get("text") or "") for d in docs)
        has_s33 = bool(re.search(r"\bsection\s+33\b", full_text, re.I))
        if not fil_evs:
            records.append(
                evaluate_deadline(
                    rule,
                    aw_ev.parsed_date,
                    None,
                    verified_section=vs_arb,
                    trigger_label=f"Arbitral award received ({aw_ev.raw_text})",
                    comparison_label="Set-aside petition filing date missing",
                    missing_facts=["set_aside_application_filing_date"],
                    fact_status="missing_fact",
                    doc_id=aw_ev.doc_id,
                    page=aw_ev.page,
                    quote=aw_ev.quote,
                )
            )
            return records, findings

        f_ev = fil_evs[0]
        if f_ev.parsed_date < aw_ev.parsed_date:
            return records, findings

        rec = evaluate_deadline(
            rule,
            aw_ev.parsed_date,
            f_ev.parsed_date,
            verified_section=vs_arb,
            trigger_label=f"Arbitral award received ({aw_ev.raw_text})",
            comparison_label=f"Section 34 application filed ({f_ev.raw_text})",
            missing_facts=["section_33_request_disposal_date"] if has_s33 else None,
            fact_status="missing_fact" if has_s33 else "established_fact",
            doc_id=f_ev.doc_id,
            page=f_ev.page,
            quote=f_ev.quote,
        )
        records.append(rec)

        sec_tag = f" [sec:{handle}]" if handle else ""
        if rec.status == "potentially_extendable" and vs_arb.is_authoritative:
            findings.append(
                DeterministicFinding(
                    rule_id="ARB_34_3_PROVISO_EXTENSION_NEEDED",
                    category="limitation",
                    severity="important",
                    document=f_ev.doc_id,
                    page=f_ev.page,
                    quote=f_ev.quote,
                    problem=(
                        f"Section 34 application filed {rec.elapsed_days} days after award receipt, past the base 3-month limit "
                        f"({rec.adjusted_deadline.strftime('%d.%m.%Y')}) but inside the discretionary 30-day outer proviso ending "
                        f"{rec.extended_deadline.strftime('%d.%m.%Y')}."
                    ),
                    why_it_matters=(
                        f"Under the proviso to Section 34(3){sec_tag}, extension beyond 3 months is NOT automatic and requires strict "
                        f"proof of sufficient cause; filing inside this window without a condonation application risks rejection."
                    ),
                    fix="Ensure a detailed condonation application demonstrating sufficient cause accompanies the Section 34 petition.",
                    fix_type="action",
                    authorities=[{"handle": handle, "use": "s.34(3) proviso: 3 months + up to 30 days on sufficient cause"}] if handle else [],
                    verification_status=vstatus,
                    impact_tags=("condonable_delay",),
                )
            )
        elif rec.status == "expired" and vs_arb.is_authoritative:
            findings.append(
                DeterministicFinding(
                    rule_id="ARB_34_3_OUTER_CAP_EXPIRED",
                    category="limitation",
                    severity="critical",
                    document=f_ev.doc_id,
                    page=f_ev.page,
                    quote=f_ev.quote,
                    problem=(
                        f"Section 34 petition is barred beyond the mandatory 3 months + 30 days outer limit "
                        f"({rec.extended_deadline.strftime('%d.%m.%Y')}); petition dated {f_ev.parsed_date.strftime('%d.%m.%Y')}."
                    ),
                    why_it_matters=(
                        f"Under Section 34(3){sec_tag} ('but not thereafter'), courts have zero jurisdiction under Section 5 Limitation Act to condone delay past 3 months + 30 days."
                    ),
                    fix="Verify whether an earlier receipt date or court vacation exclusion applies; otherwise petition is non-maintainable as time-barred.",
                    fix_type="action",
                    authorities=[{"handle": handle, "use": "s.34(3): strict outer bar ('but not thereafter') past 3 months + 30 days"}] if handle else [],
                    verification_status=vstatus,
                    impact_tags=("time_bar", "critical_statutory_bar"),
                )
            )
        return records, findings

    def _eval_lease_duration(self, case: Dict[str, Any]) -> Tuple[List[CalculationRecord], List[DeterministicFinding]]:
        records: List[CalculationRecord] = []
        findings: List[DeterministicFinding] = []
        ranges = extract_tenancy_date_ranges(case)
        if not ranges:
            return records, findings

        v_reg = (
            self.resolver.verify_section(
                "Registration Act, 1908",
                "17",
                "section",
                ("leases of immovable property", "exceeding one year"),
                subsection="(1)(d)",
                required_propositions=(r"leases\s+of\s+immovable\s+property.*?exceeding\s+one\s+year",),
            )
            if self.resolver
            else None
        )
        h_reg = v_reg.handle if v_reg and v_reg.is_authoritative else None
        vs_reg = v_reg.verification_status if v_reg else "unavailable"
        v_49 = self.resolver.verify_section("Registration Act, 1908", "49", "section", ("received as evidence",)) if self.resolver else None
        h_49 = v_49.handle if v_49 and v_49.is_authoritative else None
        v_107 = self.resolver.verify_section("Transfer of Property Act, 1882", "107", "section", ("exceeding one year", "registered instrument")) if self.resolver else None
        h_107 = v_107.handle if v_107 and v_107.is_authoritative else None

        if not (v_reg and v_reg.is_authoritative):
            for r in ranges:
                if r["exceeds_one_year"]:
                    records.append(
                        CalculationRecord(
                            rule_id="REGISTRATION_17_1_D",
                            status="unresolved",
                            statute_ref="Registration Act, 1908 s.17(1)(d)",
                            handle=None,
                            verification_status=vs_reg,
                            authority_source_status="unavailable" if vs_reg == "unavailable" else "retrieved",
                            statutory_version=v_reg.statutory_version if v_reg else "",
                            subsection="(1)(d)",
                            trigger_label=f"Lease term {r['start_date'].isoformat()} to {r['end_date'].isoformat()}",
                            trigger_date=r["start_date"],
                            comparison_label="Exceeds 1 year registration check",
                            comparison_date=r["end_date"],
                            base_deadline=None,
                            excluded_days=0,
                            exclusion_note="",
                            adjusted_deadline=None,
                            adjusted_deadline_max=None,
                            ambiguity_notes=["Statutory authority Registration Act s.17(1)(d) failed strict verification."],
                            fact_status="established_fact",
                            rule_status="unverified_legal_rule",
                            conclusion_type="unresolved_result",
                            doc_id=r["doc_id"],
                            page=r["page"],
                            quote=r["quote"],
                        )
                    )
            return records, findings

        for r in ranges:
            if not r["exceeds_one_year"]:
                continue
            auths = []
            if h_reg:
                auths.append({"handle": h_reg, "use": "Registration Act s.17(1)(d): leases exceeding one year require compulsory registration."})
            if h_49:
                auths.append({"handle": h_49, "use": "Registration Act s.49: unregistered compulsorily registrable lease cannot affect immovable property or be received as evidence."})
            if h_107:
                auths.append({"handle": h_107, "use": "Transfer of Property Act s.107: lease >1 year can only be made by a registered instrument."})
            t_tag = f" [sec:{h_reg}]" if h_reg else ""
            s49_tag = f" [sec:{h_49}]" if h_49 else ""
            findings.append(
                DeterministicFinding(
                    rule_id="LEASE_EXCEEDS_ONE_YEAR_UNREGISTERED",
                    category="stamp_registration",
                    severity="critical",
                    document=r["doc_id"],
                    page=r["page"],
                    quote=r["quote"],
                    problem=(
                        f"Lease term labels the tenancy as {r['stated_months']} months, but its stated dates run from "
                        f"{r['start_date'].strftime('%d.%m.%Y')} to {r['end_date'].strftime('%d.%m.%Y')} ({r['months_spanned']} months / "
                        f"{r['actual_days']} days, exceeding 1 year), while claiming registration is not required."
                    ),
                    why_it_matters=(
                        f"Under Section 17(1)(d) of the Registration Act, 1908{t_tag} and Section 107 TPA, a lease for a term exceeding one year "
                        f"must be registered; if left unregistered, Section 49{s49_tag} bars it from affecting the property or being received in evidence."
                    ),
                    fix=(
                        "Align the end date so the term does not exceed 11 months (or 1 year), or execute and register the lease deed "
                        "on appropriate stamp duty."
                    ),
                    fix_type="replace",
                    authorities=auths,
                    verification_status=vs_reg,
                    impact_tags=("registration_bar", "void_enforceability", "critical_statutory_bar"),
                )
            )
        return records, findings

    def _eval_writ_laches(
        self,
        case: Dict[str, Any],
        docs: List[Dict[str, Any]],
        events: List[DateEvent],
        full_text: str,
    ) -> Tuple[List[CalculationRecord], List[DeterministicFinding]]:
        records: List[CalculationRecord] = []
        findings: List[DeterministicFinding] = []
        dec_evs = [e for e in events if e.event_type == "decree_or_judgment"]
        copy_evs = [e for e in events if e.event_type == "copy_applied"]
        if dec_evs and copy_evs:
            d0 = dec_evs[0]
            c0 = copy_evs[0]
            gap = (c0.parsed_date - d0.parsed_date).days
            has_delay_expl = bool(
                re.search(
                    r"(?:reason\s+for\s+delay|delay[^\n.]{0,50}caused\s+by|sufficient\s+cause\s+for\s+(?:the\s+)?delay|condonation\s+of\s+delay)",
                    full_text,
                    re.I,
                )
            )
            if gap >= 365 and not has_delay_expl:
                findings.append(
                    DeterministicFinding(
                        rule_id="WRIT_EXTREME_LACHES",
                        category="limitation",
                        severity="critical",
                        document=c0.doc_id,
                        page=c0.page,
                        quote=c0.quote,
                        problem=(
                            f"Extraordinary unexplained delay/laches: the impugned order is dated {d0.parsed_date.strftime('%d.%m.%Y')}, "
                            f"yet certified copy was applied for only on {c0.parsed_date.strftime('%d.%m.%Y')} ({gap} days / ~{gap/365:.1f} years later) "
                            f"without an explanation for the intervening period."
                        ),
                        why_it_matters=(
                            "While Article 227 has no rigid statutory limitation period, discretionary relief is routinely refused on delay and laches "
                            "when a litigant sleeps over rights for years without explanation."
                        ),
                        fix=(
                            "Insert a candid paragraph explaining the delay from the impugned order date through certified copy application with documentary support, "
                            "or flag laches risk upfront."
                        ),
                        fix_type="action",
                        authorities=[],
                        verification_status="fact_only",
                        impact_tags=("laches_risk", "dismissal_risk"),
                    )
                )
        return records, findings

    @staticmethod
    def _find_compliance_claim_anchor(
        docs: List[Dict[str, Any]], pattern: str, fallback_ev: DateEvent
    ) -> Tuple[str, Optional[int], str, str]:
        for doc in docs:
            text = doc.get("text") or ""
            m = re.search(pattern, text, re.I)
            if m:
                page, quote = make_quote_at(doc, m.start(), m.end())
                return doc["id"], page, quote, "replace"
        return fallback_ev.doc_id, fallback_ev.page, fallback_ev.quote, "action"

    @staticmethod
    def _find_grounds_anchor(
        docs: List[Dict[str, Any]], fallback_ev: DateEvent
    ) -> Tuple[str, Optional[int], str, str]:
        for doc in docs:
            text = doc.get("text") or ""
            m = re.search(r"The\s+Appellant\s+seeks\s+liberty\s+to\s+add[^\n]{0,120}", text, re.I)
            if not m:
                m = re.search(r"(?:^|\n)\s*3\s*\|\s*Grounds\b[^\n]*|(?:^|\n)\s*Grounds\s+of\s+Appeal\b[^\n]*", text, re.I)
            if m:
                page, quote = make_quote_at(doc, m.start(), m.end())
                return doc["id"], page, quote, "action"
        return fallback_ev.doc_id, fallback_ev.page, fallback_ev.quote, "action"
