"""
Phase 2: Source-verified adjudication and repair of ALL 52 baseline flagged pairs
(including previously truncated AUDIT IDs 562 and 563, numerical pairs 409 and 454,
and all 50 UNCERTAIN_NEEDS_HUMAN_REVIEW pairs + directly coupled cluster defects).

Produces:
  - audit/flagged_pair_adjudication.json
  - audit/flagged_pair_adjudication.md
  - Applies verified map repairs idempotently to maps/income_tax_2025.json
"""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import json
import os
import re
from typing import Dict, List, Optional, Tuple

from analyse_mapping_gaps import DEFAULT_AUDIT_DIR, _norm_part, _norm_sub
from common import canon_base_key
from numeric_normalizer import compare_numeric_with_context
from sources_io import REPO_ROOT

DEFAULT_MAP_PATH = os.path.join(REPO_ROOT, "project-4", "maps", "income_tax_2025.json")
DEFAULT_BASELINE_FLAGGED_CSV = r"C:\Users\91836\Documents\Codex\2026-12-14\have-we-got-the-scraping-done\outputs\Project-4-flagged-pairs.csv"

PERMITTED_OUTCOMES = frozenset({
    "Confirmed unchanged",
    "Confirmed after numerical normalization",
    "Confirmed with corrected reference",
    "Relation corrected",
    "Replaced with better-supported correspondence",
    "Incorrect mapping removed",
    "Reclassified as new-only with evidence",
    "Reclassified as old-only with evidence",
    "Moved to unconfirmed because evidence remains insufficient",
    "Genuine legal ambiguity requiring specialist review",
})


def _ref_sig(nr: dict, or_: dict) -> Tuple[Tuple[str, str, str], Tuple[str, str, str]]:
    return (
        (canon_base_key(nr["section"]), _norm_sub(nr.get("sub")), _norm_part(nr.get("part"))),
        (canon_base_key(or_["section"]), _norm_sub(or_.get("sub")), _norm_part(or_.get("part"))),
    )


def _make_pair(
    nsec: str,
    nsub: Optional[str],
    npart: Optional[str],
    osec: str,
    osub: Optional[str],
    opart: Optional[str],
    relation: str,
    evidence: List[str],
    note: str,
) -> dict:
    return {
        "new": {"section": nsec, "sub": nsub, "part": npart},
        "old": {"act": "43 of 1961", "section": osec, "sub": osub, "part": opart},
        "relation": relation,
        "confirmed_against": evidence,
        "note": note,
    }


def _baseline_adjudication_specs() -> List[dict]:
    """
    Deterministic statutory adjudication ledger for every single one of the 52 flagged
    baseline pairs (Audit IDs sorted by ANOM_0001..ANOM_0052).
    """
    return [
        {
            "audit_id": 61,
            "anomaly_id": "ANOM_0001",
            "original_verdict": "UNCERTAIN_NEEDS_HUMAN_REVIEW",
            "original_relation": "merged",
            "original_flags": ["moderate_ngram_overlap(c4=0.39)"],
            "original_new": ("2", None, None),
            "original_old": ("115A", "(1)(a)(iii)(A)", None),
            "outcome": "Replaced with better-supported correspondence",
            "corrected_new": ("207", "(1)", "Table: Sl. No. 1"),
            "corrected_old": ("115A", "(1)(a)(iii)(A)", None),
            "corrected_relation": "moved",
            "reasoning": (
                "Prior Pass C cluster subsumption misassigned 1961 s. 115A(1)(a)(iii)(A) (20% tax rate on "
                "non-resident dividend income) to 2025 s. 2 ('Definitions'). Verified statutory counterpart is "
                "2025 s. 207(1) Table Sl. No. 1 ('1. Dividend [other than dividends specified against serial number 2] — 20%')."
            ),
        },
        {
            "audit_id": 63,
            "anomaly_id": "ANOM_0002",
            "original_verdict": "UNCERTAIN_NEEDS_HUMAN_REVIEW",
            "original_relation": "partly",
            "original_flags": ["moderate_ngram_overlap(c4=0.30)"],
            "original_new": ("2", None, None),
            "original_old": ("115ACA", None, None),
            "outcome": "Confirmed unchanged",
            "corrected_new": ("2", None, None),
            "corrected_old": ("115ACA", None, None),
            "corrected_relation": "partly",
            "reasoning": (
                "Verified against CBDT API id=17690990 and child pairs 2(61) <-> 115ACA Explanation (ca) "
                "('International Financial Services Centre') & 2(68) <-> 115ACA(1)(b)(ii). Top-level container "
                "flags only occurred because prior audit clipped s. 2 children after index 8."
            ),
        },
        {
            "audit_id": 67,
            "anomaly_id": "ANOM_0003",
            "original_verdict": "UNCERTAIN_NEEDS_HUMAN_REVIEW",
            "original_relation": "partly",
            "original_flags": ["moderate_ngram_overlap(c4=0.33)"],
            "original_new": ("2", None, None),
            "original_old": ("115AB", None, None),
            "outcome": "Confirmed unchanged",
            "corrected_new": ("2", None, None),
            "corrected_old": ("115AB", None, None),
            "corrected_relation": "partly",
            "reasoning": (
                "Verified against CBDT API id=17690984 and 6 child pairs mapping 115AB Explanation definitions "
                "into 2025 s. 2(47) ('foreign currency') & 2(101)(b)(ii). Substantive Offshore Fund tax rates "
                "map separately to 2025 s. 208."
            ),
        },
        {
            "audit_id": 68,
            "anomaly_id": "ANOM_0004",
            "original_verdict": "UNCERTAIN_NEEDS_HUMAN_REVIEW",
            "original_relation": "partly",
            "original_flags": ["moderate_ngram_overlap(c4=0.40)"],
            "original_new": ("2", None, None),
            "original_old": ("269ST", None, None),
            "outcome": "Confirmed unchanged",
            "corrected_new": ("2", None, None),
            "corrected_old": ("269ST", None, None),
            "corrected_relation": "partly",
            "reasoning": (
                "Verified against CBDT API id=17692038 and child pairs 269ST Explanation (a)/(b) ('person', 'specified date' / "
                "2(71), 2(98)). Substantive cash-transaction prohibition maps to 2025 s. 188 / s. 452."
            ),
        },
        {
            "audit_id": 69,
            "anomaly_id": "ANOM_0005",
            "original_verdict": "UNCERTAIN_NEEDS_HUMAN_REVIEW",
            "original_relation": "merged",
            "original_flags": ["moderate_ngram_overlap(c4=0.30)"],
            "original_new": ("2", "(68)", None),
            "original_old": ("115AB", "(1)(b)(ii)", None),
            "outcome": "Replaced with better-supported correspondence",
            "corrected_new": ("208", "(1)", "Table: Sl. No. 2"),
            "corrected_old": ("115AB", "(1)(b)(ii)", None),
            "corrected_relation": "moved",
            "reasoning": (
                "1961 s. 115AB(1)(b)(ii) computes income-tax on long-term capital gains from Offshore Fund units; "
                "pairing it with 2025 s. 2(68) (definition of 'long-term capital gain', already mapped to 2(29B)) was wrong. "
                "Re-anchored to 2025 s. 208(1) Table Sl. No. 2 ('Long-term capital gains arising from transfer of units — 12.5%')."
            ),
        },
        {
            "audit_id": 71,
            "anomaly_id": "ANOM_0006",
            "original_verdict": "UNCERTAIN_NEEDS_HUMAN_REVIEW",
            "original_relation": "partly",
            "original_flags": ["moderate_ngram_overlap(c4=0.30)"],
            "original_new": ("2", None, None),
            "original_old": ("281B", None, None),
            "outcome": "Confirmed unchanged",
            "corrected_new": ("2", None, None),
            "corrected_old": ("281B", None, None),
            "corrected_relation": "partly",
            "reasoning": (
                "Verified against CBDT API id=17692250 and child pair 2(98) <-> 281B Explanation ('fair market value' / "
                "scheduled bank reference centralization). Substantive provisional attachment maps to 2025 s. 418."
            ),
        },
        {
            "audit_id": 79,
            "anomaly_id": "ANOM_0007",
            "original_verdict": "UNCERTAIN_NEEDS_HUMAN_REVIEW",
            "original_relation": "partly",
            "original_flags": ["low_ngram_overlap(c4=0.16,j4=0.02)"],
            "original_new": ("2", "(77)", None),
            "original_old": ("80C", "(4)(a)", None),
            "outcome": "Replaced with better-supported correspondence",
            "corrected_new": ("Schedule XV", "(1)(e)(ii)", None),
            "corrected_old": ("80C", "(4)(a)", None),
            "corrected_relation": "split",
            "reasoning": (
                "False match caused by 'Hindu undivided family' lexical overlap in child 2(77)(b) <-> 80C(4)(a)(i). "
                "2025 s. 2(77) defines 'person' (= 1961 s. 2(31)), whereas 1961 s. 80C(4)(a) specifies eligible life-insurance/annuity "
                "beneficiaries governed in 2025 Schedule XV para. 1(e)(ii), 1(j)(ii) & 1(k)(ii). Removed spurious s. 2(77) link."
            ),
        },
        {
            "audit_id": 88,
            "anomaly_id": "ANOM_0008",
            "original_verdict": "UNCERTAIN_NEEDS_HUMAN_REVIEW",
            "original_relation": "partly",
            "original_flags": ["moderate_ngram_overlap(c4=0.30)"],
            "original_new": ("2", None, None),
            "original_old": ("80C", None, None),
            "outcome": "Confirmed unchanged",
            "corrected_new": ("2", None, None),
            "corrected_old": ("80C", None, None),
            "corrected_relation": "partly",
            "reasoning": (
                "Verified against CBDT API id=17690748 and child link 2(23)(b) <-> 80C(2)(xvii)(b) ('child' / definition "
                "centralization into s. 2; substantive 80C provisions map to s. 123 & Schedule XV)."
            ),
        },
        {
            "audit_id": 105,
            "anomaly_id": "ANOM_0009",
            "original_verdict": "UNCERTAIN_NEEDS_HUMAN_REVIEW",
            "original_relation": "partly",
            "original_flags": ["low_ngram_overlap(c4=0.03,j4=0.01)"],
            "original_new": ("Schedule VI", None, None),
            "original_old": ("10", "(15)(h)(i)", "Explanation (Unnumbered 4)"),
            "outcome": "Confirmed with corrected reference",
            "corrected_new": ("Schedule VI", None, "Note 7"),
            "corrected_old": ("10", "(15)(h)(i)", "Explanation (Unnumbered 4)"),
            "corrected_relation": "split",
            "reasoning": (
                "The unnumbered Explanation attached in 1961 after s. 10(15)(ix) defines 'International Financial Services Centre' "
                "(SEZ Act s. 2(q)) and 'unit' (SEZ Act s. 2(zc)). Re-anchored from broad Schedule VI container to exact "
                "Schedule VI Note 7 ('Unit' = SEZ Act s. 2(zc)) and 2025 s. 2(61) ('International Financial Services Centre')."
            ),
        },
        {
            "audit_id": 130,
            "anomaly_id": "ANOM_0010",
            "original_verdict": "UNCERTAIN_NEEDS_HUMAN_REVIEW",
            "original_relation": "partly",
            "original_flags": ["low_ngram_overlap(c4=0.02,j4=0.01)"],
            "original_new": ("31", "(1)", None),
            "original_old": ("36", "(1)(viia)", None),
            "outcome": "Confirmed unchanged",
            "corrected_new": ("31", "(1)", None),
            "corrected_old": ("36", "(1)(viia)", None),
            "corrected_relation": "partly",
            "reasoning": (
                "Prior audit lookup shadowed ITA2025/S31/SS1 with its empty TABLE1 header node. Full container text plus "
                "24 child pairs verify 2025 s. 31(1) Table (Sl. Nos. 1–2) directly re-enacts 1961 s. 36(1)(viia) bad-debt provision."
            ),
        },
        {
            "audit_id": 143,
            "anomaly_id": "ANOM_0011",
            "original_verdict": "UNCERTAIN_NEEDS_HUMAN_REVIEW",
            "original_relation": "partly",
            "original_flags": ["low_ngram_overlap(c4=0.17,j4=0.06)"],
            "original_new": ("Schedule X", "(3)(2)(b)", None),
            "original_old": ("33ABA", "(4)", None),
            "outcome": "Confirmed unchanged",
            "corrected_new": ("Schedule X", "(3)(2)(b)", None),
            "corrected_old": ("33ABA", "(4)", None),
            "corrected_relation": "partly",
            "reasoning": (
                "2025 Schedule X para. 3(2)(b) defines 'specified article or thing' using items (i)–(iv) (office premises plant, "
                "office appliances excluding computers, 100%-deductible plant, Eleventh/Thirteenth Schedule items), directly "
                "matching 1961 s. 33ABA(4)(a)–(d); child items already map verbatim."
            ),
        },
        {
            "audit_id": 162,
            "anomaly_id": "ANOM_0012",
            "original_verdict": "UNCERTAIN_NEEDS_HUMAN_REVIEW",
            "original_relation": "split",
            "original_flags": ["moderate_ngram_overlap(c4=0.42)"],
            "original_new": ("470", None, None),
            "original_old": ("271DA", "(1)", "Proviso"),
            "outcome": "Confirmed unchanged",
            "corrected_new": ("470", None, None),
            "corrected_old": ("271DA", "(1)", "Proviso"),
            "corrected_relation": "split",
            "reasoning": (
                "2025 s. 470 consolidates the general reasonable-cause penalty immunity clause from multiple 1961 sections "
                "(including s. 271DA(1) Proviso and s. 273B); substantive s. 271DA maps to s. 452."
            ),
        },
        {
            "audit_id": 176,
            "anomaly_id": "ANOM_0013",
            "original_verdict": "UNCERTAIN_NEEDS_HUMAN_REVIEW",
            "original_relation": "merged",
            "original_flags": ["moderate_ngram_overlap(c4=0.33)"],
            "original_new": ("262", "(7)(a)", None),
            "original_old": ("139A", "(5A)", "Proviso"),
            "outcome": "Reclassified as old-only with evidence",
            "corrected_new": None,
            "corrected_old": ("139A", "(5A)", "Proviso"),
            "corrected_relation": "old_only",
            "reasoning": (
                "1961 s. 139A(5A) Second Proviso mandated quoting the General Index Register (GIR) Number pending PAN allotment; "
                "GIR number fallback is obsolete and omitted in 2025 s. 262. 2025 s. 262(7)(a) instead replaces it with Aadhaar-in-lieu "
                "from 1961 s. 139A(5E)(a) (already mapped)."
            ),
        },
        {
            "audit_id": 189,
            "anomaly_id": "ANOM_0014",
            "original_verdict": "UNCERTAIN_NEEDS_HUMAN_REVIEW",
            "original_relation": "merged",
            "original_flags": ["moderate_ngram_overlap(c4=0.33)"],
            "original_new": ("207", "(4)(b)", None),
            "original_old": ("115A", "(1)(b)(B)", None),
            "outcome": "Replaced with better-supported correspondence",
            "corrected_new": ("207", "(2)(b)", "Table: Sl. No. 2"),
            "corrected_old": ("115A", "(1)(b)(B)", None),
            "corrected_relation": "moved",
            "reasoning": (
                "2025 s. 207(4)(b) defines 'fees for technical services' (= 1961 s. 115A Explanation (a)), NOT the 20% tax rate "
                "in s. 115A(1)(b)(B). Verified statutory counterpart of 115A(1)(b)(B) is 2025 s. 207(2)(b) Table Sl. No. 2 "
                "('2. Fees for technical services other than income referred to in section 59(1) — 20%')."
            ),
        },
        {
            "audit_id": 197,
            "anomaly_id": "ANOM_0015",
            "original_verdict": "UNCERTAIN_NEEDS_HUMAN_REVIEW",
            "original_relation": "merged",
            "original_flags": ["moderate_ngram_overlap(c4=0.44)"],
            "original_new": ("70", "(2)", "Table: Sl. No. 11"),
            "original_old": ("47", "(xix)(b)", "Explanation (Unnumbered 2); Explanation"),
            "outcome": "Incorrect mapping removed",
            "corrected_new": ("70", "(2)(b)", "Table: Sl. No. 11"),
            "corrected_old": ("47", "(xix)(b)", "Explanation (Unnumbered 2); Explanation"),
            "corrected_relation": "moved",
            "reasoning": (
                "Redundant cross-limb edge removed: 70(2) Table Sl. No. 11 holds clause (zk)(a) ('consolidating plan' -> 47(xix)(a)), "
                "whereas 'consolidated plan' (47(xix)(b) Explanation) ALREADY maps accurately to child node 70(2)(b) Table Sl. No. 11."
            ),
        },
        {
            "audit_id": 209,
            "anomaly_id": "ANOM_0016",
            "original_verdict": "UNCERTAIN_NEEDS_HUMAN_REVIEW",
            "original_relation": "merged",
            "original_flags": ["moderate_ngram_overlap(c4=0.36)"],
            "original_new": ("Schedule II", None, None),
            "original_old": ("10", "(15)", None),
            "outcome": "Confirmed unchanged",
            "corrected_new": ("Schedule II", None, None),
            "corrected_old": ("10", "(15)", None),
            "corrected_relation": "merged",
            "reasoning": (
                "Verified Schedule II Table Sl. Nos. 11–13 & 17 re-enact/incorporate 1961 s. 10(15)(i), (ii), (iib), (iii), "
                "(iv)(c)–(h), (vi)–(vii); child provisions map cleanly (prior audit lookup shadowed root with header node)."
            ),
        },
        {
            "audit_id": 229,
            "anomaly_id": "ANOM_0017",
            "original_verdict": "UNCERTAIN_NEEDS_HUMAN_REVIEW",
            "original_relation": "moved",
            "original_flags": ["moderate_ngram_overlap(c4=0.40)"],
            "original_new": ("Schedule XV", "(3)(a)", None),
            "original_old": ("80C", "(2)(xviii)", "Limb: Exclusion"),
            "outcome": "Confirmed with corrected reference",
            "corrected_new": ("Schedule XV", "(3)(b)", None),
            "corrected_old": ("80C", "(2)(xviii)", "Limb: Exclusion"),
            "corrected_relation": "moved",
            "reasoning": (
                "Inverted inclusion/exclusion limb repaired: Schedule XV para. 3(a) is 'include payments...' (= 80C(2)(xviii)(a)–(d)), "
                "whereas para. 3(b) is 'not include any payment...' (= 80C(2)(xviii) [Limb: Exclusion]). Corrected both para. 3(a) and 3(b)."
            ),
        },
        {
            "audit_id": 245,
            "anomaly_id": "ANOM_0018",
            "original_verdict": "UNCERTAIN_NEEDS_HUMAN_REVIEW",
            "original_relation": "partly",
            "original_flags": ["moderate_ngram_overlap(c4=0.39)"],
            "original_new": ("342", None, None),
            "original_old": ("13", None, None),
            "outcome": "Confirmed unchanged",
            "corrected_new": ("342", None, None),
            "corrected_old": ("13", None, None),
            "corrected_relation": "partly",
            "reasoning": (
                "Verified against CBDT API id=17690342 & Navigator p. 6: 2025 s. 342(1) absorbs 1961 s. 13(9) accumulation statement "
                "filing condition before return due date (child pairs s. 342(1) <-> 13(9) & 13(9)(i) already mapped)."
            ),
        },
        {
            "audit_id": 257,
            "anomaly_id": "ANOM_0019",
            "original_verdict": "UNCERTAIN_NEEDS_HUMAN_REVIEW",
            "original_relation": "partly",
            "original_flags": ["moderate_ngram_overlap(c4=0.34)"],
            "original_new": ("66", None, None),
            "original_old": ("41", None, None),
            "outcome": "Confirmed unchanged",
            "corrected_new": ("66", None, None),
            "corrected_old": ("41", None, None),
            "corrected_relation": "partly",
            "reasoning": (
                "Verified against CBDT API id=17690494 and 6 child pairs: 2025 s. 66(13) & s. 66(37) centralize 'moneys payable' "
                "and 'sold' definitions from 1961 s. 41(4) Explanation & s. 41(1) Explanation 2; substantive s. 41 maps to s. 38."
            ),
        },
        {
            "audit_id": 268,
            "anomaly_id": "ANOM_0020",
            "original_verdict": "UNCERTAIN_NEEDS_HUMAN_REVIEW",
            "original_relation": "partly",
            "original_flags": ["low_ngram_overlap(c4=0.05,j4=0.02)"],
            "original_new": ("332", "(3)", None),
            "original_old": ("12AB", "(3)", None),
            "outcome": "Confirmed unchanged",
            "corrected_new": ("332", "(3)", None),
            "corrected_old": ("12AB", "(3)", None),
            "corrected_relation": "partly",
            "reasoning": (
                "Verified against CBDT Navigator p. 5 and full Table children: 2025 s. 332(3) tabularizes NPO registration "
                "application/order timelines directly from 1961 s. 12AB(3) (prior lookup shadowed container with empty TABLE1 header)."
            ),
        },
        {
            "audit_id": 320,
            "anomaly_id": "ANOM_0021",
            "original_verdict": "UNCERTAIN_NEEDS_HUMAN_REVIEW",
            "original_relation": "split",
            "original_flags": ["low_ngram_overlap(c4=0.17,j4=0.09)"],
            "original_new": ("336", None, None),
            "original_old": ("11", "(1)(b)", None),
            "outcome": "Confirmed unchanged",
            "corrected_new": ("336", None, None),
            "corrected_old": ("11", "(1)(b)", None),
            "corrected_relation": "split",
            "reasoning": (
                "Verified against CBDT Navigator p. 1 and statutory text: 2025 s. 336 extracts the taxable regular income "
                "computation ('nil where >=85% applied, else 85% minus applied/accumulated') formerly embedded in 1961 s. 11(1)(a)-(b)."
            ),
        },
        {
            "audit_id": 331,
            "anomaly_id": "ANOM_0022",
            "original_verdict": "UNCERTAIN_NEEDS_HUMAN_REVIEW",
            "original_relation": "merged",
            "original_flags": ["low_ngram_overlap(c4=0.06,j4=0.01)"],
            "original_new": ("Schedule III", None, None),
            "original_old": ("10", "(25)", None),
            "outcome": "Confirmed unchanged",
            "corrected_new": ("Schedule III", None, None),
            "corrected_old": ("10", "(25)", None),
            "corrected_relation": "merged",
            "reasoning": (
                "Schedule III Table Row 32 directly corresponds to 1961 s. 10(25)(i) (Provident Funds Act, 1925) and sibling "
                "Schedule III rows cover RPF/superannuation/gratuity/coal-mines/EPF trustees under s. 10(25)(ii)-(v)."
            ),
        },
        {
            "audit_id": 333,
            "anomaly_id": "ANOM_0023",
            "original_verdict": "UNCERTAIN_NEEDS_HUMAN_REVIEW",
            "original_relation": "split",
            "original_flags": ["moderate_ngram_overlap(c4=0.42)"],
            "original_new": ("Schedule V", "(f)(ii)", "Note 5"),
            "original_old": ("10", None, None),
            "outcome": "Confirmed with corrected reference",
            "corrected_new": ("Schedule V", "(f)(ii)", "Note 5"),
            "corrected_old": ("10", "(23FE)(iii)(d)", None),
            "corrected_relation": "moved",
            "reasoning": (
                "Schedule V Note 5(f)(ii) ('having minimum 75% investments in one or more of the eligible infrastructure entities') "
                "re-enacts the exact limb inside 1961 s. 10(23FE)(iii)(d); replaced coarse s. 10 link from Pass C cluster subsumption."
            ),
        },
        {
            "audit_id": 337,
            "anomaly_id": "ANOM_0024",
            "original_verdict": "UNCERTAIN_NEEDS_HUMAN_REVIEW",
            "original_relation": "merged",
            "original_flags": ["low_ngram_overlap(c4=0.11,j4=0.05)"],
            "original_new": ("Schedule IV", None, None),
            "original_old": ("10", "(15)(iiic)", None),
            "outcome": "Confirmed with corrected reference",
            "corrected_new": ("Schedule IV", None, "Table: Sl. No. 14"),
            "corrected_old": ("10", "(15)(iiic)", None),
            "corrected_relation": "moved",
            "reasoning": (
                "2025 Schedule IV Table Sl. No. 14 expressly incorporates 'section ... (15)(iiic) ... of the Income-tax Act, 1961'. "
                "Re-anchored from un-targeted Schedule IV container (which also picked empty Ordinance TABLE2 in audit lookup) to Sl. No. 14."
            ),
        },
        {
            "audit_id": 338,
            "anomaly_id": "ANOM_0025",
            "original_verdict": "UNCERTAIN_NEEDS_HUMAN_REVIEW",
            "original_relation": "merged",
            "original_flags": ["low_ngram_overlap(c4=0.09,j4=0.03)"],
            "original_new": ("Schedule IV", None, None),
            "original_old": ("10", "(15)(iv)(a)", None),
            "outcome": "Confirmed with corrected reference",
            "corrected_new": ("Schedule IV", "(a)", "Table: Sl. No. 14"),
            "corrected_old": ("10", "(15)(iv)(a)", None),
            "corrected_relation": "moved",
            "reasoning": (
                "2025 Schedule IV Table Sl. No. 14 clause (a) expressly incorporates '(15)(iv)(a) ... of the Income-tax Act, 1961'. "
                "Re-anchored from un-targeted Schedule IV container to Schedule IV(a) Table Sl. No. 14."
            ),
        },
        {
            "audit_id": 348,
            "anomaly_id": "ANOM_0026",
            "original_verdict": "UNCERTAIN_NEEDS_HUMAN_REVIEW",
            "original_relation": "moved",
            "original_flags": ["moderate_ngram_overlap(c4=0.44)"],
            "original_new": ("Schedule VIII", None, None),
            "original_old": ("13A", None, None),
            "outcome": "Confirmed unchanged",
            "corrected_new": ("Schedule VIII", None, None),
            "corrected_old": ("13A", None, None),
            "corrected_relation": "moved",
            "reasoning": (
                "Verified against CBDT API id=17690354 and 9 child pairs: Schedule VIII Table & Notes re-enact 1961 s. 13A "
                "special exemption relating to incomes of political parties."
            ),
        },
        {
            "audit_id": 358,
            "anomaly_id": "ANOM_0027",
            "original_verdict": "UNCERTAIN_NEEDS_HUMAN_REVIEW",
            "original_relation": "split",
            "original_flags": ["moderate_ngram_overlap(c4=0.41)"],
            "original_new": ("Schedule VI", "(g)(i)(C)(I)", "Note 1"),
            "original_old": ("10", None, None),
            "outcome": "Confirmed with corrected reference",
            "corrected_new": ("Schedule VI", "(g)(i)(C)(I)", "Note 1"),
            "corrected_old": ("10", "(4D)(c)(i)", "Explanation; Proviso"),
            "corrected_relation": "moved",
            "reasoning": (
                "Schedule VI Note 1(g)(i)(C)(I) ('where such non-resident becomes resident under section 6(2)-(7)...') "
                "verbatim re-enacts the First Proviso to clause (c)(i) of the Explanation to 1961 s. 10(4D); replaced coarse s. 10 target."
            ),
        },
        {
            "audit_id": 388,
            "anomaly_id": "ANOM_0028",
            "original_verdict": "UNCERTAIN_NEEDS_HUMAN_REVIEW",
            "original_relation": "split",
            "original_flags": ["moderate_ngram_overlap(c4=0.35)"],
            "original_new": ("423", "(2)", "Table: Sl. No. 3"),
            "original_old": ("234A", "(3)(b)", None),
            "outcome": "Replaced with better-supported correspondence",
            "corrected_new": ("423", "(2)", "Table: Sl. No. 3"),
            "corrected_old": ("234A", "(3)(a)", None),
            "corrected_relation": "split",
            "reasoning": (
                "Swapped statutory branch repaired: s. 423(2) Table Sl. No. 3 governs return FURNISHED after notice expiry "
                "(= 1961 s. 234A(3)(a)), whereas 234A(3)(b) ('where no return has been furnished') corresponds to s. 423(2) "
                "Table Sl. No. 4 (and Sl. No. 4(b)). Both Sl. No. 3 and Sl. No. 4 fixed cleanly."
            ),
        },
        {
            "audit_id": 394,
            "anomaly_id": "ANOM_0029",
            "original_verdict": "UNCERTAIN_NEEDS_HUMAN_REVIEW",
            "original_relation": "moved",
            "original_flags": ["low_ngram_overlap(c4=0.05,j4=0.01)"],
            "original_new": ("Schedule IV", None, "Table: Sl. No. 14"),
            "original_old": ("10", "(6A)", None),
            "outcome": "Confirmed unchanged",
            "corrected_new": ("Schedule IV", None, "Table: Sl. No. 14"),
            "corrected_old": ("10", "(6A)", None),
            "corrected_relation": "moved",
            "reasoning": (
                "Schedule IV Table Sl. No. 14 expressly cites 'section 10(6A), (6B), (6BB)... of the Income-tax Act, 1961'; "
                "audit flag occurred only because the trailing phrase 'of the Income-tax Act, 1961' fell into child clause (a)."
            ),
        },
        {
            "audit_id": 403,
            "anomaly_id": "ANOM_0030",
            "original_verdict": "UNCERTAIN_NEEDS_HUMAN_REVIEW",
            "original_relation": "moved",
            "original_flags": ["low_ngram_overlap(c4=0.12,j4=0.02)"],
            "original_new": ("Schedule IV", None, "Table: Sl. No. 14"),
            "original_old": ("10", "(15A)", None),
            "outcome": "Confirmed unchanged",
            "corrected_new": ("Schedule IV", None, "Table: Sl. No. 14"),
            "corrected_old": ("10", "(15A)", None),
            "corrected_relation": "moved",
            "reasoning": (
                "Schedule IV Table Sl. No. 14 expressly cites 'section 10(6A), (6B), (6BB), (15A)... of the Income-tax Act, 1961'; "
                "audit flag occurred only because child clause (a) held the closing Act citation."
            ),
        },
        {
            "audit_id": 405,
            "anomaly_id": "ANOM_0031",
            "original_verdict": "UNCERTAIN_NEEDS_HUMAN_REVIEW",
            "original_relation": "partly",
            "original_flags": ["low_ngram_overlap(c4=0.15,j4=0.04)"],
            "original_new": ("Schedule V", "(a)", "Table: Sl. No. 7; Col. 2"),
            "original_old": ("10", "(23FE)", None),
            "outcome": "Confirmed unchanged",
            "corrected_new": ("Schedule V", "(a)", "Table: Sl. No. 7; Col. 2"),
            "corrected_old": ("10", "(23FE)", None),
            "corrected_relation": "partly",
            "reasoning": (
                "Container node ITA2025/SCHEDULE5/TABLE1/ROW_7/COL_C1/CLAUSE_A holds investment window (1 Apr 2020 - 31 Mar 2030), "
                "3-year holding period & eligible investee rules matching 1961 s. 10(23FE)(i)-(iii)."
            ),
        },
        {
            "audit_id": 409,
            "anomaly_id": "ANOM_0032",
            "original_verdict": "FLAG_RELATION_OVERCLAIM_SAME",
            "original_relation": "same",
            "original_flags": ["pct_mismatch([]->['20'])"],
            "original_new": ("210", "(1)(a)", "Table: Sl. No. 1"),
            "original_old": ("115AD", "(1)(b)(i)(A)", None),
            "outcome": "Confirmed after numerical normalization",
            "corrected_new": ("210", "(1)(a)", "Table: Sl. No. 1"),
            "corrected_old": ("115AD", "(1)(b)(i)(A)", None),
            "corrected_relation": "same",
            "reasoning": (
                "Verified full statutory text and context: 2025 s. 210(1) Table Sl. No. 1(a) ('20% in case of Foreign Institutional "
                "Investor') vs 1961 s. 115AD(1)(b)(i)(A) ('at the rate of twenty per cent in case of Foreign Institutional Investor') — "
                "'20%' == 'twenty per cent', identical taxpayer (FII), income base (securities other than s. 208/115AB units), and consequence."
            ),
        },
        {
            "audit_id": 420,
            "anomaly_id": "ANOM_0033",
            "original_verdict": "UNCERTAIN_NEEDS_HUMAN_REVIEW",
            "original_relation": "partly",
            "original_flags": ["moderate_ngram_overlap(c4=0.33)"],
            "original_new": ("532", None, None),
            "original_old": ("144C", None, None),
            "outcome": "Confirmed unchanged",
            "corrected_new": ("532", None, None),
            "corrected_old": ("144C", None, None),
            "corrected_relation": "partly",
            "reasoning": (
                "Verified against CBDT API id=17691350 and 5 child pairs: 2025 s. 532(1),(2),(4) centralize faceless Dispute "
                "Resolution Panel scheme powers formerly in 1961 s. 144C(14B)-(14D)."
            ),
        },
        {
            "audit_id": 421,
            "anomaly_id": "ANOM_0034",
            "original_verdict": "UNCERTAIN_NEEDS_HUMAN_REVIEW",
            "original_relation": "partly",
            "original_flags": ["moderate_ngram_overlap(c4=0.30)"],
            "original_new": ("2", None, None),
            "original_old": ("80D", None, None),
            "outcome": "Confirmed unchanged",
            "corrected_new": ("2", None, None),
            "corrected_old": ("80D", None, None),
            "corrected_relation": "partly",
            "reasoning": (
                "Verified against CBDT API id=17690772 and child pair 2(100) ('senior citizen') <-> 80D Explanation (i); "
                "substantive health insurance deduction maps separately to s. 126."
            ),
        },
        {
            "audit_id": 424,
            "anomaly_id": "ANOM_0035",
            "original_verdict": "UNCERTAIN_NEEDS_HUMAN_REVIEW",
            "original_relation": "partly",
            "original_flags": ["moderate_ngram_overlap(c4=0.34)"],
            "original_new": ("2", None, None),
            "original_old": ("36", None, None),
            "outcome": "Confirmed unchanged",
            "corrected_new": ("2", None, None),
            "corrected_old": ("36", None, None),
            "corrected_relation": "partly",
            "reasoning": (
                "Verified against CBDT API id=17690476 and 13 child pairs relocating definitions from 1961 s. 36 Explanations "
                "(e.g. 'infrastructure facility', 'public sector bank', 'scheduled bank') into 2025 s. 2."
            ),
        },
        {
            "audit_id": 426,
            "anomaly_id": "ANOM_0036",
            "original_verdict": "UNCERTAIN_NEEDS_HUMAN_REVIEW",
            "original_relation": "partly",
            "original_flags": ["moderate_ngram_overlap(c4=0.37)"],
            "original_new": ("532", None, None),
            "original_old": ("92CA", None, None),
            "outcome": "Confirmed unchanged",
            "corrected_new": ("532", None, None),
            "corrected_old": ("92CA", None, None),
            "corrected_relation": "partly",
            "reasoning": (
                "Verified against CBDT API id=17690914 and 5 child pairs: 2025 s. 532(1),(2),(4) centralize faceless Transfer "
                "Pricing Officer arm's-length determination scheme powers from 1961 s. 92CA(8)-(10)."
            ),
        },
        {
            "audit_id": 428,
            "anomaly_id": "ANOM_0037",
            "original_verdict": "UNCERTAIN_NEEDS_HUMAN_REVIEW",
            "original_relation": "split",
            "original_flags": ["moderate_ngram_overlap(c4=0.28)"],
            "original_new": ("343", None, None),
            "original_old": ("11", "(1)(a)", None),
            "outcome": "Confirmed unchanged",
            "corrected_new": ("343", None, None),
            "corrected_old": ("11", "(1)(a)", None),
            "corrected_relation": "split",
            "reasoning": (
                "Verified against CBDT Compare utility and statutory text: 2025 s. 343 codifies the 15% unconditional deemed "
                "accumulation rule extracted from 1961 s. 11(1)(a)."
            ),
        },
        {
            "audit_id": 453,
            "anomaly_id": "ANOM_0038",
            "original_verdict": "UNCERTAIN_NEEDS_HUMAN_REVIEW",
            "original_relation": "merged",
            "original_flags": ["low_ngram_overlap(c4=0.03,j4=0.01)"],
            "original_new": ("Schedule V", None, None),
            "original_old": ("10", "(50)(i)", "Proviso; Explanation 2"),
            "outcome": "Reclassified as old-only with evidence",
            "corrected_new": None,
            "corrected_old": ("10", "(50)(i)", "Proviso; Explanation 2"),
            "corrected_relation": "old_only",
            "reasoning": (
                "1961 s. 10(50) (Equalisation Levy income exemption) expressly sunset via its First Proviso ('shall not apply to any "
                "income of the previous year relevant to the assessment year beginning on or after the 1st day of April, 2026') and has "
                "ZERO occurrences in Income-tax Act, 2025. Moved all 5 spurious s. 10(50) pairs to old_only."
            ),
        },
        {
            "audit_id": 454,
            "anomaly_id": "ANOM_0039",
            "original_verdict": "FLAG_RELATION_OVERCLAIM_SAME",
            "original_relation": "same",
            "original_flags": ["pct_mismatch([]->['15'])"],
            "original_new": ("9", "(10)(d)(ii)", None),
            "original_old": ("9", "(1)(i)(iv)(d)(ii)", "Explanation (Unnumbered 3); Explanation 6"),
            "outcome": "Confirmed after numerical normalization",
            "corrected_new": ("9", "(10)(d)(ii)", None),
            "corrected_old": ("9", "(1)(i)(iv)(d)(ii)", "Explanation (Unnumbered 3); Explanation 6"),
            "corrected_relation": "same",
            "reasoning": (
                "Verified full statutory text and context: '15%' in 2025 s. 9(10)(d)(ii) vs 'fifteen per cent' in 1961 "
                "s. 9(1)(i) Explanation 6(d)(ii) are numerically identical, with identical company/entity subject, book-value asset "
                "appreciation base vs sub-clause (i) accounting-period end date, and resulting 'specified date' definition."
            ),
        },
        {
            "audit_id": 474,
            "anomaly_id": "ANOM_0040",
            "original_verdict": "UNCERTAIN_NEEDS_HUMAN_REVIEW",
            "original_relation": "partly",
            "original_flags": ["low_ngram_overlap(c4=0.00,j4=0.00)"],
            "original_new": ("9", "(7)(b)", None),
            "original_old": ("9", "(1)", None),
            "outcome": "Confirmed with corrected reference",
            "corrected_new": ("9", "(7)(b)", None),
            "corrected_old": ("9", "(1)(vii)(c)", "Proviso; Explanation 2"),
            "corrected_relation": "split",
            "reasoning": (
                "Re-anchored 2025 s. 9(7)(b) ('fees for technical services' definition) from top-level s. 9(1) to exact counterpart "
                "1961 s. 9(1)(vii)(c) [Proviso; Explanation 2]; simultaneously fixed sibling 9(7)(b)(ii) ('Salaries' exclusion) out "
                "of s. 9(1)(iii) and restored s. 9(1)(iii) to its true 2025 counterpart s. 9(3)(b)."
            ),
        },
        {
            "audit_id": 484,
            "anomaly_id": "ANOM_0041",
            "original_verdict": "UNCERTAIN_NEEDS_HUMAN_REVIEW",
            "original_relation": "partly",
            "original_flags": ["moderate_ngram_overlap(c4=0.41)"],
            "original_new": ("397", None, None),
            "original_old": ("194M", None, None),
            "outcome": "Confirmed unchanged",
            "corrected_new": ("397", None, None),
            "corrected_old": ("194M", None, None),
            "corrected_relation": "partly",
            "reasoning": (
                "Verified against CBDT API id=17691614 and child pairs: 2025 s. 397(1)(c) integrates the TAN-exemption rule "
                "formerly in 1961 s. 194M(2) (while substantive TDS rates under 194M map to s. 393)."
            ),
        },
        {
            "audit_id": 493,
            "anomaly_id": "ANOM_0042",
            "original_verdict": "UNCERTAIN_NEEDS_HUMAN_REVIEW",
            "original_relation": "moved",
            "original_flags": ["low_ngram_overlap(c4=0.19,j4=0.06)"],
            "original_new": ("394", "(1)", "Table: Sl. No. 9"),
            "original_old": ("206C", "(1C)", None),
            "outcome": "Confirmed unchanged",
            "corrected_new": ("394", "(1)", "Table: Sl. No. 9"),
            "corrected_old": ("206C", "(1C)", None),
            "corrected_relation": "moved",
            "reasoning": (
                "2025 s. 394(1) Table Sl. No. 9 ('Use of parking lot or toll plaza or mine or quarry ... 2%') directly re-enacts "
                "1961 s. 206C(1C) TCS Table; low character 4-gram overlap resulted from tabular column reformatting across Acts."
            ),
        },
        {
            "audit_id": 501,
            "anomaly_id": "ANOM_0043",
            "original_verdict": "UNCERTAIN_NEEDS_HUMAN_REVIEW",
            "original_relation": "merged",
            "original_flags": ["low_ngram_overlap(c4=0.14,j4=0.02)"],
            "original_new": ("Schedule V", None, None),
            "original_old": ("10", "(23F)(c)", "Explanation"),
            "outcome": "Confirmed with corrected reference",
            "corrected_new": ("Schedule V", None, "Table: Sl. No. 8"),
            "corrected_old": ("10", "(23F)(c)", "Explanation"),
            "corrected_relation": "merged",
            "reasoning": (
                "2025 Schedule V Table Sl. No. 8 expressly incorporates 'section 10(23F) and (23FA) of the Income-tax Act, 1961'. "
                "Re-anchored from un-targeted Schedule V root to Schedule V Table Sl. No. 8 to match its sibling s. 10(23F) pairs."
            ),
        },
        {
            "audit_id": 502,
            "anomaly_id": "ANOM_0044",
            "original_verdict": "UNCERTAIN_NEEDS_HUMAN_REVIEW",
            "original_relation": "partly",
            "original_flags": ["low_ngram_overlap(c4=0.17,j4=0.09)"],
            "original_new": ("166", "(7)", None),
            "original_old": ("92CA", "(3AA)", None),
            "outcome": "Confirmed unchanged",
            "corrected_new": ("166", "(7)", None),
            "corrected_old": ("92CA", "(3AA)", None),
            "corrected_relation": "partly",
            "reasoning": (
                "Substantively valid 'partly' mapping: 2025 s. 166(7) replaces the 60-day TPO limitation calculation (1961 s. 92CA(3A)/(3AA), "
                "which yielded 30/31 Jan & 1 Nov) with 'one month prior to the month' (31 Jan & 31 Oct); relation 'partly' captures deadline delta."
            ),
        },
        {
            "audit_id": 507,
            "anomaly_id": "ANOM_0045",
            "original_verdict": "UNCERTAIN_NEEDS_HUMAN_REVIEW",
            "original_relation": "partly",
            "original_flags": ["moderate_ngram_overlap(c4=0.33)"],
            "original_new": ("2", None, None),
            "original_old": ("43D", None, None),
            "outcome": "Confirmed unchanged",
            "corrected_new": ("2", None, None),
            "corrected_old": ("43D", None, None),
            "corrected_relation": "partly",
            "reasoning": (
                "Verified against CBDT API id=17690532: 1961 s. 43D Explanation terms ('co-operative bank', 'non-banking financial company', "
                "'scheduled bank') centralize into 2025 s. 2(31), 2(71), 2(98) (while operative s. 43D rules map to ss. 56 & 66)."
            ),
        },
        {
            "audit_id": 509,
            "anomaly_id": "ANOM_0046",
            "original_verdict": "UNCERTAIN_NEEDS_HUMAN_REVIEW",
            "original_relation": "merged",
            "original_flags": ["moderate_ngram_overlap(c4=0.36)"],
            "original_new": ("2", None, None),
            "original_old": ("2", "(1A)(c)(i)(B)(II)", "Proviso"),
            "outcome": "Confirmed with corrected reference",
            "corrected_new": ("2", "(22)(c)(iii)(B)", "Table: Sl. No. 2"),
            "corrected_old": ("2", "(1A)(c)(i)(B)(II)", "Proviso"),
            "corrected_relation": "moved",
            "reasoning": (
                "Prior Pass C subsumption attached 1961 s. 2(1A)(c)(i)(B)(I)&(II) to top-level s. 2. Exact counterparts are "
                "2025 s. 2(22)(c)(iii)(B) Table Sl. No. 1 (population >10k-1L -> 2 km) and Table Sl. No. 2 (>1L-10L -> 6 km). "
                "Both (B)(I) and (B)(II) re-anchored cleanly."
            ),
        },
        {
            "audit_id": 524,
            "anomaly_id": "ANOM_0047",
            "original_verdict": "UNCERTAIN_NEEDS_HUMAN_REVIEW",
            "original_relation": "partly",
            "original_flags": ["low_ngram_overlap(c4=0.23,j4=0.04)"],
            "original_new": ("352", "(4)", "Table: Sl. No. 8"),
            "original_old": ("12AC", None, None),
            "outcome": "Confirmed unchanged",
            "corrected_new": ("352", "(4)", "Table: Sl. No. 8"),
            "corrected_old": ("12AC", None, None),
            "corrected_relation": "partly",
            "reasoning": (
                "Verified against Finance Act 2026 amended 2025 s. 352(4) Table Sl. No. 8 and child clauses (a)-(c): "
                "covers NPO merger triggers & accreted-income dates formerly regulated under 1961 s. 12AC / s. 115TD."
            ),
        },
        {
            "audit_id": 531,
            "anomaly_id": "ANOM_0048",
            "original_verdict": "UNCERTAIN_NEEDS_HUMAN_REVIEW",
            "original_relation": "partly",
            "original_flags": ["low_ngram_overlap(c4=0.11,j4=0.03)"],
            "original_new": ("423", "(2)", None),
            "original_old": ("234A", "(1)", None),
            "outcome": "Confirmed unchanged",
            "corrected_new": ("423", "(2)", None),
            "corrected_old": ("234A", "(1)", None),
            "corrected_relation": "partly",
            "reasoning": (
                "Prior audit lookup shadowed ITA2025/S423/SS2 with its empty TABLE1 header node. Full container text and Table Sl. Nos. "
                "1–2 confirm s. 423(2) tabularizes return-default interest starting/ending dates directly from 1961 s. 234A(1)."
            ),
        },
        {
            "audit_id": 551,
            "anomaly_id": "ANOM_0049",
            "original_verdict": "UNCERTAIN_NEEDS_HUMAN_REVIEW",
            "original_relation": "merged",
            "original_flags": ["low_ngram_overlap(c4=0.20,j4=0.07)"],
            "original_new": ("123", None, None),
            "original_old": ("80CCE", None, None),
            "outcome": "Confirmed unchanged",
            "corrected_new": ("123", None, None),
            "corrected_old": ("80CCE", None, None),
            "corrected_relation": "merged",
            "reasoning": (
                "Verified against CBDT API id=17690762 and statutory text: 2025 s. 123 ('does not exceed Rs. 1,50,000') "
                "merges the INR 1,50,000 aggregate ceiling from 1961 s. 80CCE across Schedule XV sums (pension double-claim barred u/s 124(5))."
            ),
        },
        {
            "audit_id": 558,
            "anomaly_id": "ANOM_0050",
            "original_verdict": "UNCERTAIN_NEEDS_HUMAN_REVIEW",
            "original_relation": "split",
            "original_flags": ["moderate_ngram_overlap(c4=0.43)"],
            "original_new": ("354", "(2)", "Table: Sl. No. 3"),
            "original_old": ("12AB", "(3)(ii)", None),
            "outcome": "Confirmed unchanged",
            "corrected_new": ("354", "(2)", "Table: Sl. No. 3"),
            "corrected_old": ("12AB", "(3)(ii)", None),
            "corrected_relation": "split",
            "reasoning": (
                "2025 s. 354(2) Table Sl. No. 3 ('Within six months of commencement of activities -> Six months from end of quarter...') "
                "directly mirrors the 6-month order timeline in 1961 s. 12AB(3)(ii) / s. 80G(5)."
            ),
        },
        {
            "audit_id": 562,
            "anomaly_id": "ANOM_0051",
            "original_verdict": "UNCERTAIN_NEEDS_HUMAN_REVIEW",
            "original_relation": "merged",
            "original_flags": ["low_ngram_overlap(c4=0.00,j4=0.00)"],
            "original_new": ("Schedule II", None, None),
            "original_old": ("10", "(15)(iii)", None),
            "outcome": "Incorrect mapping removed",
            "corrected_new": ("Schedule II", None, "Table: Sl. No. 17"),
            "corrected_old": ("10", "(15)(iii)", None),
            "corrected_relation": "moved",
            "reasoning": (
                "Previously concealed by `anomalies[:50]` truncation. Exact counterpart 2025 Schedule II Table Sl. No. 17 <-> "
                "1961 s. 10(15)(iii) ('Any income covered under section 10(15)(iii)... of the Income-tax Act, 1961') ALREADY exists "
                "in production pairs; removed the redundant un-targeted Schedule II container edge."
            ),
        },
        {
            "audit_id": 563,
            "anomaly_id": "ANOM_0052",
            "original_verdict": "UNCERTAIN_NEEDS_HUMAN_REVIEW",
            "original_relation": "merged",
            "original_flags": ["low_ngram_overlap(c4=0.07,j4=0.03)"],
            "original_new": ("Schedule IV", None, None),
            "original_old": ("10", "(15)(iiia)", None),
            "outcome": "Confirmed with corrected reference",
            "corrected_new": ("Schedule IV", None, "Table: Sl. No. 14"),
            "corrected_old": ("10", "(15)(iiia)", None),
            "corrected_relation": "moved",
            "reasoning": (
                "Previously concealed by `anomalies[:50]` truncation (and failed audit lookup due to Ordinance 2/2026 empty TABLE2 "
                "shadowing Schedule IV). 2025 Schedule IV Table Sl. No. 14 expressly cites 'section ... (15)(iiia)... of the "
                "Income-tax Act, 1961'. Re-anchored cleanly to Schedule IV Table Sl. No. 14."
            ),
        },
    ]


def apply_flagged_adjudications(
    map_path: str = DEFAULT_MAP_PATH,
    audit_dir: str = DEFAULT_AUDIT_DIR,
    write_outputs: bool = True,
) -> dict:
    """
    Idempotently apply all verified Phase 2 flagged-pair repairs and coupled sibling cluster
    fixes to `map_path`, verify zero missing references, and emit `audit/flagged_pair_adjudication.{json,md}`.
    """
    specs = _baseline_adjudication_specs()
    # Enforce 52 unique audit_ids & valid outcome vocabulary
    if len(specs) != 52 or len({s["audit_id"] for s in specs}) != 52:
        raise ValueError(f"Expected 52 unique baseline flagged audit specs, got {len(specs)}")
    for s in specs:
        if s["outcome"] not in PERMITTED_OUTCOMES:
            raise ValueError(f"Disallowed outcome in audit #{s['audit_id']}: {s['outcome']!r}")

    with open(os.path.join(audit_dir, "inventory_2025.json"), "r", encoding="utf-8") as fh:
        inv25 = json.load(fh)["items"]
    with open(os.path.join(audit_dir, "inventory_1961.json"), "r", encoding="utf-8") as fh:
        inv61 = json.load(fh)["items"]
    with open(map_path, "r", encoding="utf-8") as fh:
        m = json.load(fh)

    idx25 = {(it["canon_section"], _norm_sub(it.get("sub")), _norm_part(it.get("part"))): it for it in inv25 if it["provision_type"] != "chapter"}
    idx61 = {(it["canon_section"], _norm_sub(it.get("sub")), _norm_part(it.get("part"))): it for it in inv61 if it["provision_type"] != "chapter"}

    def _ref_key(sec: str, sub: Optional[str], part: Optional[str]) -> Tuple[str, str, str]:
        return (canon_base_key(sec), _norm_sub(sub), _norm_part(part))

    # Build deterministic edge replacements & additions covering all flagged pairs and coupled siblings
    edges_to_remove = {
        # #61 + sibling 115A false s.2 cluster subsumption edges
        (_ref_key("2", None, None), _ref_key("115A", "(1)(a)(iii)(A)", None)),
        (_ref_key("2", None, None), _ref_key("115A", "(1)(a)(iii)(B)", None)),
        (_ref_key("2", None, None), _ref_key("115A", "(1)(a)(iii)(BA)", None)),
        (_ref_key("2", None, None), _ref_key("115A", "(1)(a)(iii)(C)", None)),
        (_ref_key("2", None, None), _ref_key("115A", "(b)", "Explanation")),
        # #69
        (_ref_key("2", "(68)", None), _ref_key("115AB", "(1)(b)(ii)", None)),
        # #79 + bogus HUF child edge
        (_ref_key("2", "(77)", None), _ref_key("80C", "(4)(a)", None)),
        (_ref_key("2", "(77)(b)", None), _ref_key("80C", "(4)(a)(i)", None)),
        # #105
        (_ref_key("Schedule VI", None, None), _ref_key("10", "(15)(h)(i)", "Explanation (Unnumbered 4)")),
        # #176
        (_ref_key("262", "(7)(a)", None), _ref_key("139A", "(5A)", "Proviso")),
        # #189
        (_ref_key("207", "(4)(b)", None), _ref_key("115A", "(1)(b)(B)", None)),
        # #197
        (_ref_key("70", "(2)", "Table: Sl. No. 11"), _ref_key("47", "(xix)(b)", "Explanation (Unnumbered 2); Explanation")),
        # #229 + Schedule XV(3) wrong limb & lender assignments
        (_ref_key("Schedule XV", "(3)(a)", None), _ref_key("80C", "(2)(xviii)", "Limb: Exclusion")),
        (_ref_key("Schedule XV", "(3)(b)", None), _ref_key("80C", "(2)(xviii)(d)", None)),
        (_ref_key("Schedule XV", "(3)(a)(iii)(A)", None), _ref_key("80CCD", "(2)(a)", None)),
        (_ref_key("Schedule XV", "(3)(a)(iii)(C)", None), _ref_key("80C", "(8)(iv)", None)),
        (_ref_key("Schedule XV", "(3)(a)(iii)(D)", None), _ref_key("80C", "(2)(xv)", None)),
        (_ref_key("Schedule XV", "(3)(a)(iii)(E)", None), _ref_key("80C", "(2)(xvi)(a)", None)),
        (_ref_key("Schedule XV", "(3)(a)(iii)(G)", None), _ref_key("80IA", "(4)(i)(a)", None)),
        # #333, #337, #338, #358, #501, #562, #563
        (_ref_key("Schedule V", "(f)(ii)", "Note 5"), _ref_key("10", None, None)),
        (_ref_key("Schedule IV", None, None), _ref_key("10", "(15)(iiic)", None)),
        (_ref_key("Schedule IV", None, None), _ref_key("10", "(15)(iv)(a)", None)),
        (_ref_key("Schedule IV", None, None), _ref_key("10", "(15)(iiia)", None)),
        (_ref_key("Schedule II", None, None), _ref_key("10", "(15)(iii)", None)),
        (_ref_key("Schedule VI", "(g)(i)(C)(I)", "Note 1"), _ref_key("10", None, None)),
        (_ref_key("Schedule V", None, None), _ref_key("10", "(23F)(c)", "Explanation")),
        # #388 + s. 423(2) Sl. 3 & 4 swaps
        (_ref_key("423", "(2)", "Table: Sl. No. 3"), _ref_key("234A", "(3)(b)", None)),
        (_ref_key("423", "(2)(b)", "Table: Sl. No. 3"), _ref_key("234A", "(3)(b)", None)),
        (_ref_key("423", "(2)(b)", "Table: Sl. No. 4"), _ref_key("234A", "(1)(a)", None)),
        # #453 + all 5 sunset s. 10(50) bogus Schedule pairs
        (_ref_key("Schedule V", None, None), _ref_key("10", "(50)", "Proviso")),
        (_ref_key("Schedule V", None, None), _ref_key("10", "(50)(i)", "Proviso; Explanation 2")),
        (_ref_key("Schedule V", None, None), _ref_key("10", "(50)(ii)", "Proviso; Explanation 2")),
        (_ref_key("Schedule V", None, None), _ref_key("10", "(50)", "Proviso; Explanation 2")),
        (_ref_key("Schedule II", None, None), _ref_key("10", "(50)", None)),
        # #474 + 9(7)(b)(ii) <-> 9(1)(iii) fix
        (_ref_key("9", "(7)(b)", None), _ref_key("9", "(1)", None)),
        (_ref_key("9", "(7)(b)(ii)", None), _ref_key("9", "(1)(iii)", None)),
        # #509 + sibling 2(1A)(c)(i)(B)(I)
        (_ref_key("2", None, None), _ref_key("2", "(1A)(c)(i)(B)(I)", "Proviso")),
        (_ref_key("2", None, None), _ref_key("2", "(1A)(c)(i)(B)(II)", "Proviso")),
        # Phase 2 secondary audit catches: bogus Schedule XV(1)(a)->56(2)(xiii)(b), Part A/Part B mismatch on Schedule XI(11), (5)(4) typo
        (_ref_key("Schedule XV", "(1)(a)", None), _ref_key("56", "(2)(xiii)(b)", None)),
        (_ref_key("Schedule XI", "(11)", "Part A"), _ref_key("Fourth Schedule", "(11)", "Part B")),
        (_ref_key("Schedule XI", "(11)(4)", "Part A"), _ref_key("Fourth Schedule", "(5)(4)", "Part A")),
        # Phase 6 expanded n=1,027 accuracy-audit repairs (Schedule part swaps, rule-shift offsets, inverse merger/property/206C errors)
        (_ref_key("Schedule XI", "(9)", "Part B"), _ref_key("Fourth Schedule", "(9)", "Part A")),
        (_ref_key("Schedule XI", "(8)", "Part A"), _ref_key("Fourth Schedule", "(8)", "Part B")),
        (_ref_key("Schedule XIV", "(6)", "Part C"), _ref_key("First Schedule", "(6)", "Part C")),
        (_ref_key("499", "(4)", None), _ref_key("281", "(2)", None)),
        (_ref_key("63", "(1)(ii)", "Table: Sl. No. 1"), _ref_key("44AB", "(b)", None)),
        (_ref_key("92", "(2)(m)(iii)", None), _ref_key("56", "(2)(vii)(c)(h)(d)(i)", "Second Proviso; Explanation")),
        (_ref_key("9", "(10)(g)", None), _ref_key("9", "(1)(i)(c)(b)(iii)(iii)", "Explanation 2; Second Proviso; Explanation 2A; Second Proviso; Explanation 3A; Fifth Proviso")),
        (_ref_key("70", "(2)(c)", "Table: Sl. No. 10"), _ref_key("47", "(xviii)(a)", "Explanation (Unnumbered 2); Explanation")),
        (_ref_key("402", "(22)", None), _ref_key("206C", "(1C)(ii)", None)),
        (_ref_key("402", "(22)", None), _ref_key("206C", "(1C)(iii)", None)),
        (_ref_key("352", "(4)(a)", "Table: Sl. No. 8"), _ref_key("12AC", "(a)", None)),
    }

    ev_src = ["new text", "old text", "Phase 2 flagged-pair adjudication against statutory text"]
    pairs_to_ensure = [
        _make_pair("207", "(1)", "Table: Sl. No. 1", "115A", "(1)(a)(iii)(A)", None, "moved", ev_src, "Phase 2 fix (#61): 20% dividend tax rate moved to 207(1) Table Sl. No. 1."),
        _make_pair("207", "(1)", "Table: Sl. No. 3", "115A", "(1)(a)(iii)(B)", None, "moved", ev_src, "Phase 2 fix (sibling of #61): 20% foreign-currency interest rate moved to 207(1) Table Sl. No. 3."),
        _make_pair("207", "(1)", "Table: Sl. No. 4", "115A", "(1)(a)(iii)(BA)", None, "split", ev_src, "Phase 2 fix (sibling of #61): 5% / special interest rate rates moved to 207(1) Table Sl. Nos. 4-6."),
        _make_pair("207", "(1)", "Table: Sl. No. 7", "115A", "(1)(a)(iii)(C)", None, "moved", ev_src, "Phase 2 fix (sibling of #61): 20% MF/UTI unit income rate moved to 207(1) Table Sl. No. 7."),
        _make_pair("2", "(47)", None, "115A", "(b)", "Explanation", "partly", ev_src, "Phase 2 fix (sibling of #61): 'foreign currency' definition centralized in 2025 s. 2(47) referencing FEMA s. 2(m)."),
        _make_pair("208", "(1)", "Table: Sl. No. 2", "115AB", "(1)(b)(ii)", None, "moved", ev_src, "Phase 2 fix (#69): 12.5% Offshore Fund unit LTCG rate moved to 208(1) Table Sl. No. 2."),
        _make_pair("Schedule XV", "(1)(e)(ii)", None, "80C", "(4)(a)", None, "split", ev_src, "Phase 2 fix (#79): 80C(4)(a) eligible life/annuity beneficiary rules re-anchored to Schedule XV(1)(e)(ii)/(j)(ii)/(k)(ii)."),
        _make_pair("Schedule VI", None, "Note 7", "10", "(15)(h)(i)", "Explanation (Unnumbered 4)", "split", ev_src, "Phase 2 fix (#105): IFSC & SEZ 'Unit' definition maps to Schedule VI Note 7 and s. 2(61)."),
        _make_pair("2", "(61)", None, "10", "(15)(h)(i)", "Explanation (Unnumbered 4)", "split", ev_src, "Phase 2 fix (#105): 'International Financial Services Centre' definition moved to s. 2(61)."),
        _make_pair("207", "(2)(b)", "Table: Sl. No. 2", "115A", "(1)(b)(B)", None, "moved", ev_src, "Phase 2 fix (#189): 20% non-resident FTS rate moved to 207(2)(b) Table Sl. No. 2."),
        _make_pair("Schedule XV", "(3)(a)", None, "80C", "(2)(xviii)", None, "split", ev_src, "Phase 2 fix (#229): Residential house purchase/construction expenditure chapeau maps to 80C(2)(xviii)."),
        _make_pair("Schedule XV", "(3)(b)", None, "80C", "(2)(xviii)", "Limb: Exclusion", "moved", ev_src, "Phase 2 fix (#229): Exclusion list 'not include any payment...' mapped to 80C(2)(xviii) [Limb: Exclusion]."),
        _make_pair("Schedule XV", "(3)(a)(iii)(A)", None, "80C", "(2)(xviii)(c)(1)", None, "split", ev_src, "Phase 2 fix (sibling of #229): Central/State Government housing lender matches 80C(2)(xviii)(c)(1)."),
        _make_pair("Schedule XV", "(3)(a)(iii)(C)", None, "80C", "(2)(xviii)(c)(1)", None, "split", ev_src, "Phase 2 fix (sibling of #229): Life Insurance Corporation housing lender matches 80C(2)(xviii)(c)(3) in item (1)."),
        _make_pair("Schedule XV", "(3)(a)(iii)(D)", None, "80C", "(2)(xviii)(c)(1)", None, "split", ev_src, "Phase 2 fix (sibling of #229): National Housing Bank lender matches 80C(2)(xviii)(c)(4) in item (1)."),
        _make_pair("Schedule XV", "(3)(a)(iii)(E)", None, "80C", "(2)(xviii)(c)(1)", None, "split", ev_src, "Phase 2 fix (sibling of #229): Long-term housing finance public company matches 80C(2)(xviii)(c)(5) in item (1)."),
        _make_pair("Schedule XV", "(3)(a)(iii)(G)", None, "80C", "(2)(xviii)(c)(1)", None, "split", ev_src, "Phase 2 fix (sibling of #229): Statutory authority/board/PSU employer matches 80C(2)(xviii)(c)(7) in item (1)."),
        _make_pair("138", None, None, "80IA", "(4)(i)(a)", None, "merged", ev_src, "Phase 2 fix (sibling of #229): Re-anchored 80IA(4)(i)(a) infrastructure enterprise ownership rule to s. 138."),
        _make_pair("Schedule V", "(f)(ii)", "Note 5", "10", "(23FE)(iii)(d)", None, "moved", ev_src, "Phase 2 fix (#333): Eligible domestic company 75% infrastructure investment rule maps to 10(23FE)(iii)(d)."),
        _make_pair("Schedule IV", None, "Table: Sl. No. 14", "10", "(15)(iiia)", None, "moved", ev_src + ["Income-tax Act, 2025 Schedule IV Sl. No. 14 express incorporation"], "Phase 2 fix (#563): Re-anchored from top-level Schedule IV to Schedule IV Table Sl. No. 14."),
        _make_pair("Schedule IV", None, "Table: Sl. No. 14", "10", "(15)(iiic)", None, "moved", ev_src + ["Income-tax Act, 2025 Schedule IV Sl. No. 14 express incorporation"], "Phase 2 fix (#337): Re-anchored from top-level Schedule IV to Schedule IV Table Sl. No. 14."),
        _make_pair("Schedule IV", "(a)", "Table: Sl. No. 14", "10", "(15)(iv)(a)", None, "moved", ev_src + ["Income-tax Act, 2025 Schedule IV Sl. No. 14(a) express incorporation"], "Phase 2 fix (#338): Re-anchored from top-level Schedule IV to Schedule IV(a) Table Sl. No. 14."),
        _make_pair("Schedule VI", "(g)(i)(C)(I)", "Note 1", "10", "(4D)(c)(i)", "Explanation; Proviso", "moved", ev_src, "Phase 2 fix (#358): Non-resident unitholder becoming resident u/s 6 matches s. 10(4D) Explanation (c)(i) First Proviso."),
        _make_pair("423", "(2)", "Table: Sl. No. 3", "234A", "(3)(a)", None, "split", ev_src, "Phase 2 fix (#388): Reassessment return furnished after notice expiry maps to 234A(3)(a)."),
        _make_pair("423", "(2)(b)", "Table: Sl. No. 3", "234A", "(3)(a)", None, "partly", ev_src, "Phase 2 fix (sibling of #388): Reassessment return furnished late matches 234A(3)(a)."),
        _make_pair("423", "(2)(b)", "Table: Sl. No. 4", "234A", "(3)(b)", None, "moved", ev_src, "Phase 2 fix (sibling of #388): Reassessment where no return is furnished maps to 234A(3)(b)."),
        _make_pair("9", "(7)(b)", None, "9", "(1)(vii)(c)", "Proviso; Explanation 2", "split", ev_src, "Phase 2 fix (#474): FTS definition re-anchored cleanly to s. 9(1)(vii) Explanation 2."),
        _make_pair("9", "(7)(b)(ii)", None, "9", "(1)(vii)(c)", "Proviso; Explanation 2", "split", ev_src, "Phase 2 fix (sibling of #474): Salaries exclusion inside FTS definition maps to s. 9(1)(vii) Explanation 2."),
        _make_pair("9", "(3)(b)", None, "9", "(1)(iii)", None, "moved", ev_src, "Phase 2 fix (sibling of #474): Government Salaries payable to Indian citizen outside India moved to s. 9(3)(b)."),
        _make_pair("Schedule V", None, "Table: Sl. No. 8", "10", "(23F)(c)", "Explanation", "merged", ev_src + ["Income-tax Act, 2025 Schedule V Sl. No. 8 express incorporation"], "Phase 2 fix (#501): Re-anchored 10(23F)(c) Explanation to Schedule V Table Sl. No. 8."),
        _make_pair("2", "(22)(c)(iii)(B)", "Table: Sl. No. 1", "2", "(1A)(c)(i)(B)(I)", "Proviso", "moved", ev_src, "Phase 2 fix (sibling of #509): 2 km agricultural-land municipality radius mapped to 2(22)(c)(iii)(B) Table Sl. No. 1."),
        _make_pair("2", "(22)(c)(iii)(B)", "Table: Sl. No. 2", "2", "(1A)(c)(i)(B)(II)", "Proviso", "moved", ev_src, "Phase 2 fix (#509): 6 km agricultural-land municipality radius mapped to 2(22)(c)(iii)(B) Table Sl. No. 2."),
        _make_pair("Schedule XI", "(1)", "Part C", "Fourth Schedule", "(11)", "Part B", "merged", ev_src, "Phase 2 secondary fix: Approved Superannuation Fund rule-making moved from Fourth Schedule Part B Rule 11 to unified Schedule XI Part C Para. 1."),
        _make_pair("Schedule XI", "(11)(4)", "Part A", "Fourth Schedule", "(11)(4)", "Part A", "split", ev_src, "Phase 2 secondary fix: Re-anchored Schedule XI Part A Rule 11(4) from (5)(4) to Fourth Schedule Part A Rule 11(4)."),
        _make_pair("Schedule XV", "(1)(a)", None, "80C", "(2)(i)", None, "moved", ev_src, "Phase 2 secondary fix (#312): Life insurance premium deduction moved from 80C(2)(i) to Schedule XV(1)(a) (replaces spurious 56(2)(xiii)(b) match)."),
        # Phase 6 expanded-audit verified replacements:
        _make_pair("Schedule XI", "(9)", "Part B", "Fourth Schedule", "(8)", "Part B", "moved", ev_src, "Phase 6 fix (ANOM_0032): Superannuation approval appeal Rule 9 Part B corresponds to Fourth Schedule Part B Rule 8."),
        _make_pair("Schedule XI", "(8)", "Part A", "Fourth Schedule", "(8)", "Part A", "partly", ev_src, "Phase 6 fix (ANOM_0032 sibling): Recognised Provident Fund Rule 8 Part A corresponds to Fourth Schedule Part A Rule 8."),
        _make_pair("Schedule XI", "(9)", "Part A", "Fourth Schedule", "(9)", "Part A", "partly", ev_src, "Phase 6 fix (ANOM_0032 sibling): Recognised Provident Fund inclusion Rule 9 Part A corresponds to Fourth Schedule Part A Rule 9."),
        _make_pair("499", "(4)", None, "281", "(2)", "Explanation", "moved", ev_src, "Phase 6 fix (ANOM_0036): Definition of 'assets' under 2025 s. 499(4) corresponds to 1961 s. 281(2) Explanation."),
        _make_pair("63", "(1)(ii)", "Table: Sl. No. 1", "44AB", "(a)(b)", "Proviso", "moved", ev_src, "Phase 6 fix (ANOM_0039): 5% aggregate cash payments condition maps to 1961 s. 44AB(a) First Proviso clause (b)."),
        _make_pair("92", "(2)(m)(iii)", None, "56", "(2)(x)(c)", None, "partly", ev_src, "Phase 6 fix (ANOM_0031): Property other than immovable property maps to 1961 s. 56(2)(x)(c) (replaces wrong immovable property match)."),
        _make_pair("9", "(10)(g)", None, "9", "(1)(i)(iv)(d)(ii)(a)", "Explanation (Unnumbered 3); Explanation 6; Explanation 7", "moved", ev_src, "Phase 6 fix (ANOM_0016): Non-resident small-investor share-transfer exclusion maps to s. 9(1)(i) Explanation 7 clause (a)."),
        _make_pair("70", "(2)(c)", "Table: Sl. No. 10", "47", "(xviii)(c)", "Explanation (Unnumbered 2); Explanation", "moved", ev_src, "Phase 6 fix (ANOM_0010): 'Equity oriented fund' definition maps to 1961 s. 47(xviii) Explanation (c)."),
        _make_pair("394", "(1)", "Table: Sl. No. 9", "206C", "(1C)(ii)", None, "split", ev_src, "Phase 6 fix (ANOM_0012): Toll plaza TCS 2% rate consolidated into s. 394(1) Table Sl. No. 9 (replaces definition-only 402(22) pairing)."),
        _make_pair("394", "(1)", "Table: Sl. No. 9", "206C", "(1C)(iii)", None, "split", ev_src, "Phase 6 fix (ANOM_0011): Mining and quarrying TCS 2% rate consolidated into s. 394(1) Table Sl. No. 9 (replaces definition-only 402(22) pairing)."),
        _make_pair("352", "(4)(a)", "Table: Sl. No. 8", "12AC", None, None, "partly", ev_src, "Phase 6 fix (ANOM_0038): FA 2026 inverse non-NPO merger trigger corresponds to s. 12AC policy framework (not same-object condition 12AC(a))."),
    ]

    # Downgrade verified `same` overclaims caught by numeric/context audit to accurate relations
    same_to_downgrade = {
        (_ref_key("2", "(22)(c)(iii)(B)", None), _ref_key("2", "(1A)(c)(i)(B)", "Proviso")): ("split", "Downgraded from same: distances restructured into Table Sl. Nos. 1-3."),
        (_ref_key("268", "(8)", None), _ref_key("142", "(2C)", None)): ("split", "Downgraded from same: 180-day extension Proviso separated into 2025 s. 268(9)."),
        (_ref_key("202", "(2)", None), _ref_key("115BAC", "(2)", None)): ("partly", "Downgraded from same: drops old sub-section (1) reference and updates Schedule/section cross-references."),
        (_ref_key("Schedule XI", None, "Part A"), _ref_key("Fourth Schedule", None, "Part A")): ("partly", "Downgraded from same: Part A container restructures provident fund rules and centralizes rule-making in Part C."),
        (_ref_key("50", "(2)(a)", None), _ref_key("44A", "(4)", None)): ("partly", "Downgraded from same: recast into definition adding Schedule III (Table: Sl. No. 24) exclusion."),
        # Phase 6 expanded-audit verified `same` downgrades:
        (_ref_key("2", "(22)(c)", None), _ref_key("2", "(14)(c)", None)): ("partly", "Phase 6 downgrade (ANOM_0024): 1961 s. 2(14)(c) children included historical 6.5%/7% Gold Bonds/Bearer Bonds omitted in 2025."),
        (_ref_key("478", "(3)", None), _ref_key("276C", "(1)", None)): ("partly", "Phase 6 downgrade (ANOM_0025): 2025 s. 478(3) captures only the without-prejudice savings rule; evasion thresholds live in s. 478(1)-(2)."),
        (_ref_key("5", "(2)", None), _ref_key("5", "(2)", None)): ("partly", "Phase 6 downgrade (ANOM_0026): 1961 s. 5(2) includes Explanations 1-2 whereas 2025 splits Explanations into ss. 5(3)-(4)."),
        (_ref_key("77", "(1)", None), _ref_key("50B", "(1)", None)): ("partly", "Phase 6 downgrade (ANOM_0027): 2025 s. 77(1) designates slump sale gains directly as long-term capital gains, restructuring 1961 36-month Proviso."),
        (_ref_key("330", None, None), _ref_key("189", None, None)): ("partly", "Phase 6 downgrade (ANOM_0028): Recast subsections on dissolved/discontinued firm assessment."),
        (_ref_key("298", "(1)(b)", None), _ref_key("158BFA", "(1)", None)): ("partly", "Phase 6 downgrade (ANOM_0029): 2025 s. 298(1)(b) isolates only the interest computation period (1.5% monthly rate sits in s. 298(1)(a))."),
        (_ref_key("Schedule XIII", None, None), _ref_key("Eleventh Schedule", None, None)): ("partly", "Phase 6 downgrade (ANOM_0034): Reindexed priority list tied to 2025 s. 45(2), omitting repealed 1961 ss. 32A/80-I/80J/88A entries."),
        (_ref_key("225", None, None), _ref_key("115VA", None, None)): ("partly", "Phase 6 downgrade (ANOM_0041): Updates non-obstante exception carve-out to '(except sections 50 and 53)'."),
        (_ref_key("213", None, None), _ref_key("115D", None, None)): ("partly", "Phase 6 downgrade (ANOM_0042): Recast Chapters/deduction cross-references for non-resident computation."),
        (_ref_key("363", "(5)", None), _ref_key("254", "(2A)", None)): ("split", "Phase 6 downgrade (ANOM_0047): 2025 s. 363(5) isolates the 4-year appeal disposal guideline; 20%/180-day stay provisos moved to s. 363(6)-(8)."),
        (_ref_key("17", "(1)", None), _ref_key("17", "(2)", None)): ("partly", "Phase 6 downgrade (ANOM_0024): Updates perquisite thresholds/provisos and renumbers sub-clauses."),
        (_ref_key("268", "(1)", None), _ref_key("142", "(1)", None)): ("partly", "Phase 6 downgrade (ANOM_0026): Restructures inquiry notice provisos and limitation period."),
        (_ref_key("303", "(1)", None), _ref_key("160", "(1)", None)): ("partly", "Phase 6 downgrade (ANOM_0027): Relocates/recasts Explanation time period clauses."),
        (_ref_key("152", "(1)", None), _ref_key("80RRB", "(1)", None)): ("split", "Phase 6 downgrade (ANOM_0031): Splits INR 3,00,000 royalty cap and Proviso out of s. 152(1) into s. 152(2)."),
        (_ref_key("87", "(1)(b)(iv)", None), _ref_key("54G", "(1)(d)", None)): ("partly", "Phase 6 downgrade (ANOM_0020): Absorbs charging tail & 3-year time window directly into clause (iv)."),
        (_ref_key("148", "(1)(c)", None), _ref_key("80M", None, None)): ("split", "Phase 6 downgrade (ANOM_0018): Maps narrow deduction sub-clause s. 148(1)(c) against full s. 80M framework."),
        (_ref_key("477", "(1)(c)", None), _ref_key("276BB", "(a)(c)", "Branch: Punish")): ("partly", "Phase 6 downgrade (ANOM_0019): Moves reasonable-cause/non-punishable Proviso out of s. 477(1)(c) to s. 477(2)."),
        (_ref_key("213", "(2)", None), _ref_key("115D", "(2)", None)): ("partly", "Phase 6 downgrade (ANOM_0020): Updates deduction Chapter references and Proviso phrasing."),
        (_ref_key("306", "(1)", None), _ref_key("163", "(1)", None)): ("split", "Phase 6 downgrade (ANOM_0021): Splits Proviso from 1961 s. 163(1) into separate 2025 s. 306(2) subsection."),
        (_ref_key("319", "(1)", None), _ref_key("175", None, None)): ("partly", "Phase 6 downgrade (ANOM_0030): Maps s. 319(1) charging clause against full s. 175 section whose sub-rules sit in ss. 319(2)-(7)."),
        (_ref_key("273", "(7)(c)", None), _ref_key("144B", "(5)(iii)", None)): ("split", "Phase 6 downgrade (ANOM_0024): Relocates inline proviso of 1961 s. 144B(5)(iii) into separate 2025 s. 273(8) subsection."),
    }

    old_only_to_ensure = [
        {"section": "139A", "sub": "(5A)", "part": "Proviso", "why": "General Index Register (GIR) Number fallback prior to PAN allotment is obsolete and omitted in Income-tax Act, 2025 s. 262 (Phase 2 fix #176)."},
        {"section": "10", "sub": "(50)", "part": None, "why": "Equalisation levy exemption sunsetted under 1961 s. 10(50) First Proviso for assessment years beginning on or after 2026-04-01; omitted from Income-tax Act, 2025 (Phase 2 fix #453)."},
        {"section": "10", "sub": "(50)", "part": "Proviso", "why": "Equalisation levy sunset proviso w.e.f. AY 2026-27 completed before 2025 Act commencement on 2026-04-01; no corresponding provision in 2025 Act (Phase 2 fix #453)."},
        {"section": "10", "sub": "(50)(i)", "part": "Proviso; Explanation 2", "why": "Specified service definition for sunsetted Equalisation Levy u/s 10(50); inapplicable from 2026-04-01 (Phase 2 fix #453)."},
        {"section": "10", "sub": "(50)(ii)", "part": "Proviso; Explanation 2", "why": "E-commerce supply or services exemption for sunsetted Equalisation Levy u/s 10(50) Proviso w.e.f. 2026-04-01 (Phase 2 fix #453)."},
        {"section": "10", "sub": "(50)", "part": "Proviso; Explanation 2", "why": "Explanation 2 definitions for sunsetted 1961 s. 10(50) Equalisation Levy exemption omitted from 2025 Act (Phase 2 fix #453)."},
        {"section": "9", "sub": "(1)(i)(c)(b)(iii)(iii)", "part": "Explanation 2; Second Proviso; Explanation 2A; Second Proviso; Explanation 3A; Fifth Proviso", "why": "Retrospective pre-28-May-2012 indirect-transfer s. 201(1) order validation/nullification clause inserted via TLAA 2021; omitted as spent/historical from 2025 Act s. 9 (Phase 6 fix ANOM_0016)."},
    ]

    # Validate every replacement node exists in inventory BEFORE mutating
    for p in pairs_to_ensure:
        nk = _ref_key(p["new"]["section"], p["new"].get("sub"), p["new"].get("part"))
        ok = _ref_key(p["old"]["section"], p["old"].get("sub"), p["old"].get("part"))
        if nk not in idx25:
            raise KeyError(f"Replacement 2025 node missing in inventory: {nk} ({p})")
        if ok not in idx61:
            raise KeyError(f"Replacement 1961 node missing in inventory: {ok} ({p})")
    for oo in old_only_to_ensure:
        ok = _ref_key(oo["section"], oo.get("sub"), oo.get("part"))
        if ok not in idx61:
            raise KeyError(f"Reclassified old_only node missing in inventory: {ok} ({oo})")

    # Filter out superseded/incorrect edges and add verified replacement edges deduplicated by edge signature
    cleaned_pairs: List[dict] = []
    seen_edges = set()
    removed_count = 0
    for p in m.get("pairs", []):
        sig = _ref_sig(p["new"], p["old"])
        if sig in edges_to_remove:
            removed_count += 1
            continue
        if sig in seen_edges:
            continue
        if sig in same_to_downgrade and p.get("relation") == "same":
            new_rel, dnote = same_to_downgrade[sig]
            p = dict(p)
            p["relation"] = new_rel
            p["note"] = (p.get("note") + " | " + dnote) if p.get("note") else dnote
        seen_edges.add(sig)
        cleaned_pairs.append(p)

    added_count = 0
    for np_rec in pairs_to_ensure:
        sig = _ref_sig(np_rec["new"], np_rec["old"])
        if sig not in seen_edges:
            seen_edges.add(sig)
            cleaned_pairs.append(np_rec)
            added_count += 1

    # Add reclassified old_only entries idempotently and clean conflicting unconfirmed items if any
    existing_oo_keys = {_ref_key(o["section"], o.get("sub"), o.get("part")) for o in m.get("old_only", [])}
    added_oo = 0
    for oo in old_only_to_ensure:
        ok = _ref_key(oo["section"], oo.get("sub"), oo.get("part"))
        if ok not in existing_oo_keys:
            existing_oo_keys.add(ok)
            m.setdefault("old_only", []).append(oo)
            added_oo += 1

    # Recompute numeric+context checks for #409 and #454 directly from full inventory text
    pair_lookup = {_ref_sig(p["new"], p["old"]): p for p in cleaned_pairs}

    def _txt25(sec, sub, part) -> str:
        node = idx25.get(_ref_key(sec, sub, part))
        return (node.get("source_text") or "") if node else ""

    def _txt61(sec, sub, part) -> str:
        node = idx61.get(_ref_key(sec, sub, part))
        return (node.get("source_text") or "") if node else ""

    numeric_409 = compare_numeric_with_context(
        _txt25("210", "(1)(a)", "Table: Sl. No. 1"),
        _txt61("115AD", "(1)(b)(i)(A)", None),
    )
    numeric_454 = compare_numeric_with_context(
        _txt25("9", "(10)(d)(ii)", None),
        _txt61("9", "(1)(i)(iv)(d)(ii)", "Explanation (Unnumbered 3); Explanation 6"),
    )

    adjudications: List[dict] = []
    outcome_counts: Counter[str] = Counter()
    for s in specs:
        outcome_counts[s["outcome"]] += 1
        rec = {
            **s,
            "original_new_ref": {"section": s["original_new"][0], "sub": s["original_new"][1], "part": s["original_new"][2]},
            "original_old_ref": {"act": "43 of 1961", "section": s["original_old"][0], "sub": s["original_old"][1], "part": s["original_old"][2]},
            "corrected_new_ref": {"section": s["corrected_new"][0], "sub": s["corrected_new"][1], "part": s["corrected_new"][2]} if s["corrected_new"] else None,
            "corrected_old_ref": {"act": "43 of 1961", "section": s["corrected_old"][0], "sub": s["corrected_old"][1], "part": s["corrected_old"][2]} if s["corrected_old"] else None,
            "original_new_excerpt": _txt25(*s["original_new"])[:220],
            "original_old_excerpt": _txt61(*s["original_old"])[:220],
        }
        if s["audit_id"] == 409:
            rec["numeric_context_verification"] = numeric_409
        elif s["audit_id"] == 454:
            rec["numeric_context_verification"] = numeric_454
        if s["corrected_new"] and s["corrected_old"]:
            csig = (
                _ref_key(*s["corrected_new"]),
                _ref_key(*s["corrected_old"]),
            )
            rec["present_in_repaired_map"] = csig in pair_lookup
        elif s["corrected_relation"] == "old_only" and s["corrected_old"]:
            rec["present_in_repaired_map"] = _ref_key(*s["corrected_old"]) in existing_oo_keys
        elif s["outcome"] == "Incorrect mapping removed":
            # Verify the replacement canonical edge exists and the erroneous edge is removed
            csig = (_ref_key(*s["corrected_new"]), _ref_key(*s["corrected_old"]))
            osig = (_ref_key(*s["original_new"]), _ref_key(*s["original_old"]))
            rec["present_in_repaired_map"] = (csig in pair_lookup) and (osig not in pair_lookup)
        adjudications.append(rec)

    ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    m["pairs"] = cleaned_pairs
    m.setdefault("metadata", {})["phase2_flagged_adjudication_at"] = ts

    report = {
        "generated_at": ts,
        "total_flagged_baseline": 52,
        "adjudicated_count": len(adjudications),
        "omitted_audit_ids": [],
        "duplicate_audit_ids": [],
        "includes_previously_truncated_ids": [562, 563],
        "numeric_normalization_verified": {
            "audit_id_409_safe_for_same": numeric_409["safe_for_same_after_norm"],
            "audit_id_454_safe_for_same": numeric_454["safe_for_same_after_norm"],
        },
        "map_updates_summary": {
            "removed_spurious_or_redundant_edges": removed_count,
            "added_verified_replacement_edges": added_count,
            "reclassified_old_only_entries": added_oo,
            "resulting_pairs": len(cleaned_pairs),
            "resulting_old_only": len(m["old_only"]),
        },
        "outcome_counts": dict(outcome_counts),
        "adjudications": adjudications,
    }

    if write_outputs:
        with open(map_path, "w", encoding="utf-8") as fh:
            json.dump(m, fh, indent=2, ensure_ascii=False)
        with open(os.path.join(audit_dir, "flagged_pair_adjudication.json"), "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=2, ensure_ascii=False)

        md_lines = [
            "# Phase 2 — Adjudication of All 52 Flagged Audit Pairs",
            "",
            f"- **Generated:** `{ts}`",
            f"- **Baseline Flagged Pairs Adjudicated:** `{len(adjudications)} / 52` (including restored truncated `AUDIT ID 562` and `AUDIT ID 563`)",
            f"- **Map Repairs Applied:** removed `{removed_count}` spurious/redundant edges, added `{added_count}` verified replacements, moved `{added_oo}` sunset/obsolete provisions to `old_only`.",
            "",
            "## Outcome Summary",
            "| Adjudication Outcome | Count |",
            "|---|---:|",
        ]
        for k, v in outcome_counts.most_common():
            md_lines.append(f"| `{k}` | {v} |")
        md_lines.extend(["", "## Traceable Adjudication Ledger (`ANOM_0001`–`ANOM_0052`)", ""])
        for rec in adjudications:
            orig_n = f"{rec['original_new'][0]}{rec['original_new'][1] or ''}" + (f" [{rec['original_new'][2]}]" if rec['original_new'][2] else "")
            orig_o = f"{rec['original_old'][0]}{rec['original_old'][1] or ''}" + (f" [{rec['original_old'][2]}]" if rec['original_old'][2] else "")
            if rec["corrected_new"] and rec["corrected_old"]:
                cn = f"{rec['corrected_new'][0]}{rec['corrected_new'][1] or ''}" + (f" [{rec['corrected_new'][2]}]" if rec['corrected_new'][2] else "")
                co = f"{rec['corrected_old'][0]}{rec['corrected_old'][1] or ''}" + (f" [{rec['corrected_old'][2]}]" if rec['corrected_old'][2] else "")
                tgt = f"`{cn}` <-> `{co}` (`{rec['corrected_relation']}`)"
            else:
                co = f"{rec['corrected_old'][0]}{rec['corrected_old'][1] or ''}" + (f" [{rec['corrected_old'][2]}]" if rec['corrected_old'][2] else "")
                tgt = f"`old_only`: `{co}`"
            md_lines.append(
                f"### {rec['anomaly_id']} — Audit #{rec['audit_id']}: `{rec['outcome']}`\n"
                f"- **Prior Automated Warning:** `{rec['original_verdict']}` | `{', '.join(rec['original_flags'])}`\n"
                f"- **Prior Pair (`{rec['original_relation']}`):** `{orig_n}` <-> `{orig_o}`\n"
                f"- **Final Disposition:** {tgt}\n"
                f"- **Verified Statutory Reasoning:** {rec['reasoning']}\n"
            )
        with open(os.path.join(audit_dir, "flagged_pair_adjudication.md"), "w", encoding="utf-8") as fh:
            fh.write("\n".join(md_lines) + "\n")

    return report


def main() -> None:
    ap = argparse.ArgumentParser(description="Adjudicate and repair all 52 baseline flagged pairs.")
    ap.add_argument("--map", default=DEFAULT_MAP_PATH)
    ap.add_argument("--audit-dir", default=DEFAULT_AUDIT_DIR)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    rep = apply_flagged_adjudications(map_path=args.map, audit_dir=args.audit_dir, write_outputs=not args.dry_run)
    print(json.dumps({
        "generated_at": rep["generated_at"],
        "total_flagged_baseline": rep["total_flagged_baseline"],
        "adjudicated_count": rep["adjudicated_count"],
        "numeric_normalization_verified": rep["numeric_normalization_verified"],
        "map_updates_summary": rep["map_updates_summary"],
        "outcome_counts": rep["outcome_counts"],
    }, indent=2))


if __name__ == "__main__":
    main()
