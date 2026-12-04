"""Round 3.2 regression tests for BNSS s.262 transition gating and Income-tax savings conflict propagation."""
from __future__ import annotations

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from review_component import NullAIProvider, review, run_deterministic_pipeline
from trial_kit.lookups import Lookups
from trial_kit.validate import validate


def _make_case(case_id: str, doc_name: str, text: str, req_text: str, today: str = "2026-11-24") -> dict:
    return {
        "case_id": case_id,
        "request": {"text": req_text, "via": "typed"},
        "context": {"today": today, "reply_language": "english"},
        "documents": [
            {
                "id": "d1",
                "name": doc_name,
                "format": "docx",
                "pages": 1,
                "unread_pages": [],
                "text": text,
            }
        ],
    }


def _find_calc(calculations: list, rule_id: str) -> dict | None:
    for calc in calculations:
        if calc.get("rule_id") == rule_id:
            return calc
    return None


class TestRound32CrossPathHardening(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lookups = Lookups()

    def _run_case(self, case_id: str, doc_name: str, text: str, req_text: str):
        case = _make_case(case_id, doc_name, text, req_text)
        pipe = run_deterministic_pipeline(case, self.lookups)
        out = review(case, self.lookups, ai_provider=NullAIProvider())
        handles = set(pipe["handles_seen"])
        self.assertEqual(validate(case, pipe["output"], handles), [])
        self.assertEqual(validate(case, out, handles), [])
        return out, pipe

    # ── 1. BNSS s.262 Transition Gating (6 required tests) ──

    def test_01_bnss_pre_cutoff_incident_post_copies_no_fir_date(self):
        text = (
            "APPLICATION FOR DISCHARGE UNDER SECTION 262 BNSS\n"
            "The alleged incident took place on 12.05.2024.\n"
            "29.08.2026 - Copies were supplied to the Applicant under Section 230 BNSS.\n"
            "Date: 16.11.2026\n"
            "The discharge application is filed within the period of sixty days u/s 262 BNSS."
        )
        out, pipe = self._run_case("R32_BNSS_01", "discharge.docx", text, "Review discharge application.")
        calc = _find_calc(pipe["calculations"], "BNSS_262_1")
        self.assertIsNotNone(calc)
        self.assertEqual(calc["status"], "unresolved")
        self.assertEqual(calc["conclusion_type"], "unresolved_result")
        self.assertEqual(calc["rule_status"], "unverified_legal_rule")
        self.assertEqual(calc["verification_status"], "missing_effective_date")
        self.assertIsNone(calc["version_applicable"])
        self.assertIsNone(calc["relevant_date"])
        self.assertIsNone(calc["is_time_barred"])
        self.assertIn("proceeding_commencement_or_fir_date", calc["missing_facts"])
        self.assertEqual(out["findings"], [])

    def test_02_bnss_pre_cutoff_fir_post_cutoff_copies_saved(self):
        text = (
            "APPLICATION FOR DISCHARGE\n"
            "10.03.2024 - FIR No. 41/2024 registered at PS Model Town under CrPC.\n"
            "29.08.2026 - Copies supplied to the Applicant under Section 230 BNSS.\n"
            "Date: 16.11.2026\n"
            "The discharge application is filed within the period of sixty days u/s 262 BNSS."
        )
        out, pipe = self._run_case("R32_BNSS_02", "discharge.docx", text, "Review discharge application.")
        calc = _find_calc(pipe["calculations"], "BNSS_262_1")
        self.assertIsNotNone(calc)
        self.assertEqual(calc["status"], "unresolved")
        self.assertEqual(calc["verification_status"], "not_applicable_due_to_savings")
        self.assertIs(calc["version_applicable"], False)
        self.assertEqual(calc["relevant_date"], "2024-03-10")
        self.assertEqual(calc["conclusion_type"], "unresolved_result")
        self.assertEqual(calc["rule_status"], "unverified_legal_rule")
        self.assertIsNone(calc["is_time_barred"])
        self.assertIn("531(2)", calc["savings_note"])
        self.assertEqual(out["findings"], [])

    def test_03_bnss_post_cutoff_fir_and_post_cutoff_copies_applicable(self):
        text = (
            "APPLICATION FOR DISCHARGE UNDER SECTION 262 BNSS\n"
            "18.05.2026 - FIR No. 214/2026 registered at PS Janakpuri.\n"
            "29.08.2026 - Copies supplied to the Applicant under Section 230 BNSS.\n"
            "Date: 16.11.2026\n"
            "The application is filed within the period of sixty days u/s 262 BNSS."
        )
        out, pipe = self._run_case("R32_BNSS_03", "discharge.docx", text, "Review discharge application.")
        calc = _find_calc(pipe["calculations"], "BNSS_262_1")
        self.assertIsNotNone(calc)
        self.assertEqual(calc["status"], "expired")
        self.assertEqual(calc["verification_status"], "verified")
        self.assertIs(calc["version_applicable"], True)
        self.assertEqual(calc["relevant_date"], "2026-05-18")
        self.assertEqual(calc["trigger_date"], "2026-08-29")
        self.assertEqual(calc["comparison_date"], "2026-11-16")
        self.assertEqual(calc["conclusion_type"], "calculated_result")
        self.assertTrue(calc["is_time_barred"])
        self.assertTrue(
            any(f["severity"] == "critical" and "262(1)" in f["problem"] for f in out["findings"]),
            f"Expected critical BNSS s.262(1) finding, got: {out['findings']}",
        )

    def test_04_bnss_conflicting_fir_and_proceeding_dates(self):
        scenarios = [
            (
                "R32_BNSS_04A",
                "DISCHARGE APPLICATION UNDER SECTION 262 BNSS\n"
                "10.05.2024 - FIR No. 19/2024 registered.\n"
                "22.08.2024 - Criminal proceedings commenced before Magistrate.\n"
                "29.08.2026 - Copies supplied under Section 230 BNSS.\n"
                "Date: 16.11.2026\n",
            ),
            (
                "R32_BNSS_04B",
                "DISCHARGE APPLICATION UNDER SECTION 262 BNSS\n"
                "The alleged incident took place on 10.09.2026.\n"
                "29.08.2026 - Copies supplied under Section 230 BNSS.\n"
                "Date: 16.11.2026\n",
            ),
        ]
        for cid, body in scenarios:
            out, pipe = self._run_case(cid, "discharge.docx", body, "Review discharge application.")
            calc = _find_calc(pipe["calculations"], "BNSS_262_1")
            self.assertIsNotNone(calc)
            self.assertEqual(calc["status"], "unresolved")
            self.assertEqual(calc["verification_status"], "conflicting_versions")
            self.assertIsNone(calc["version_applicable"])
            self.assertIsNone(calc["relevant_date"])
            self.assertEqual(calc["rule_status"], "unverified_legal_rule")
            self.assertEqual(calc["conclusion_type"], "unresolved_result")
            self.assertIsNone(calc["is_time_barred"])
            self.assertIn("conflicting_incident_or_proceeding_dates", calc["missing_facts"])
            self.assertFalse(any("262" in f["problem"] for f in out["findings"]))

    def test_05_bnss_no_usable_proceeding_date_copies_or_doc_date_only(self):
        # Copies supplied date (29.08.2026), service termination (10.02.2024), and signature date (16.11.2026)
        # must NEVER substitute for a missing FIR / criminal proceeding commencement date.
        text = (
            "APPLICATION FOR DISCHARGE UNDER SECTION 262 BNSS\n"
            "Service of petitioner was terminated on 10.02.2024.\n"
            "29.08.2026 - Copies supplied to the Applicant under Section 230 BNSS.\n"
            "Date: 16.11.2026\n"
            "The application is filed within sixty days u/s 262 BNSS."
        )
        out, pipe = self._run_case("R32_BNSS_05", "discharge.docx", text, "Review discharge application.")
        calc = _find_calc(pipe["calculations"], "BNSS_262_1")
        self.assertIsNotNone(calc)
        self.assertEqual(calc["status"], "unresolved")
        self.assertEqual(calc["verification_status"], "missing_effective_date")
        self.assertIsNone(calc["version_applicable"])
        self.assertIsNone(calc["relevant_date"])
        self.assertEqual(calc["rule_status"], "unverified_legal_rule")
        self.assertEqual(calc["conclusion_type"], "unresolved_result")
        self.assertIsNone(calc["is_time_barred"])
        self.assertIn("proceeding_commencement_or_fir_date", calc["missing_facts"])
        self.assertEqual(out["findings"], [])

    def test_06_bnss_never_emits_definitive_finding_on_missing_or_conflicting(self):
        bodies = [
            (
                "R32_BNSS_06_A",
                "DISCHARGE APPLICATION u/s 262 BNSS.\n29.08.2026 - Copies supplied u/s 230 BNSS.\nDate: 16.11.2026\n",
            ),
            (
                "R32_BNSS_06_B",
                "DISCHARGE APPLICATION u/s 262 BNSS.\n29.08.2026 - Copies supplied u/s 230 BNSS.\n",
            ),
            (
                "R32_BNSS_06_C",
                "DISCHARGE APPLICATION u/s 262 BNSS.\nAlleged incident took place on 01.08.2025.\n29.08.2026 - Copies supplied u/s 230 BNSS.\nDate: 16.11.2026\n",
            ),
            (
                "R32_BNSS_06_D",
                "DISCHARGE APPLICATION u/s 262 BNSS.\nThe trial was pending since 2023 under CrPC.\n"
                "FIR No. 90/2025 registered on 15.01.2025.\n29.08.2026 - Copies supplied u/s 230 BNSS.\nDate: 16.11.2026\n",
            ),
        ]
        for cid, body in bodies:
            out, pipe = self._run_case(cid, "discharge.docx", body, "Review discharge application.")
            calc = _find_calc(pipe["calculations"], "BNSS_262_1")
            self.assertIsNotNone(calc, f"{cid} missing BNSS_262_1 calculation")
            self.assertEqual(calc["status"], "unresolved", cid)
            self.assertEqual(calc["conclusion_type"], "unresolved_result", cid)
            self.assertEqual(calc["rule_status"], "unverified_legal_rule", cid)
            self.assertIsNone(calc["is_time_barred"], cid)
            self.assertIsNone(calc["relevant_date"], cid)
            self.assertFalse(any("262" in f["problem"] for f in out["findings"]), f"{cid} leaked 262 finding: {out['findings']}")

    # ── 2. Income-tax Savings Conflict Propagation (5 required tests) ──

    def test_07_tax_conflicting_tax_years_with_s253_appeal(self):
        text = (
            "Appeal against penalty order u/s 270A.\n"
            "Notice refers both to A.Y. 2025-26 and Tax Year 2026-27 (A.Y. 2027-28).\n"
            "Assessment order u/s 147 dated 18.03.2026.\n"
            "Further appeal was preferred u/s 253 before ITAT against the assessment order.\n"
            "Penalty order u/s 270A dated 08.10.2026.\n"
        )
        out, pipe = self._run_case("R32_TAX_07", "appeal.docx", text, "Review CIT(A) penalty appeal.")
        calc = _find_calc(pipe["calculations"], "IT_275_1_C")
        self.assertIsNotNone(calc)
        self.assertEqual(calc["status"], "unresolved")
        self.assertEqual(calc["verification_status"], "conflicting_versions")
        self.assertIsNone(calc["version_applicable"])
        self.assertIsNone(calc["relevant_date"])
        self.assertEqual(calc["rule_status"], "unverified_legal_rule")
        self.assertEqual(calc["conclusion_type"], "unresolved_result")
        self.assertIn("itat_order_receipt_date_u_s_275_1_d_precludes_275_1_c", calc["missing_facts"])
        self.assertIn("conflicting_tax_year_evidence", calc["missing_facts"])
        self.assertFalse(any("275" in f["problem"] for f in out["findings"]))

    def test_08_tax_conflicting_tax_years_with_s246a_appeal_missing_receipt(self):
        text = (
            "Appeal against penalty order u/s 270A.\n"
            "Earlier paragraph cites A.Y. 2025-26 while computation schedule specifies Tax Year 2026-27.\n"
            "Assessment order u/s 147 dated 18.03.2026.\n"
            "Appeal was filed u/s 246A against the assessment order.\n"
            "Penalty order u/s 270A dated 08.10.2026.\n"
        )
        out, pipe = self._run_case("R32_TAX_08", "appeal.docx", text, "Review CIT(A) penalty appeal.")
        calc = _find_calc(pipe["calculations"], "IT_275_1_C")
        self.assertIsNotNone(calc)
        self.assertEqual(calc["status"], "unresolved")
        self.assertEqual(calc["verification_status"], "conflicting_versions")
        self.assertIsNone(calc["version_applicable"])
        self.assertIsNone(calc["relevant_date"])
        self.assertEqual(calc["rule_status"], "unverified_legal_rule")
        self.assertEqual(calc["conclusion_type"], "unresolved_result")
        self.assertIn("appellate_order_receipt_date_u_s_275_1_c", calc["missing_facts"])
        self.assertIn("conflicting_tax_year_evidence", calc["missing_facts"])
        self.assertFalse(any("275" in f["problem"] for f in out["findings"]))

    def test_09_tax_conflicting_tax_years_with_pre_2026_assessment_order(self):
        # Old pre-01.04.2026 assessment order MUST NOT silently override explicit contradictory Tax Year 2026-27 evidence!
        variants = [
            (
                "R32_TAX_09_275A",
                "Appeal against penalty order u/s 270A for Tax Year 2026-27 (A.Y. 2027-28).\n"
                "Reassessment order u/s 147 dated 18.03.2026. No appeal was filed against the assessment order.\n"
                "Penalty order u/s 270A dated 08.10.2026.\n",
                "IT_275_1_A",
            ),
            (
                "R32_TAX_09_275C",
                "Appeal against penalty order u/s 270A for A.Y. 2025-26 and Tax Year 2026-27.\n"
                "Assessment order u/s 147 dated 18.03.2026.\n"
                "Appeal was filed u/s 246A against the assessment order; CIT(A) order of appeal was received on 15.05.2025.\n"
                "Penalty order u/s 270A dated 08.10.2026.\n",
                "IT_275_1_C",
            ),
            (
                "R32_TAX_09_249",
                "Appeal against penalty order u/s 270A for A.Y. 2025-26 and Tax Year 2026-27.\n"
                "Notice of demand u/s 156 was served on 10.02.2026.\n"
                "Appeal was filed on 25.04.2026.\n",
                "IT_249_2_B",
            ),
        ]
        for cid, text, rid in variants:
            out, pipe = self._run_case(cid, "appeal.docx", text, "Review CIT(A) penalty appeal.")
            calc = _find_calc(pipe["calculations"], rid)
            self.assertIsNotNone(calc, cid)
            self.assertEqual(calc["status"], "unresolved", cid)
            self.assertEqual(calc["verification_status"], "conflicting_versions", cid)
            self.assertIsNone(calc["version_applicable"], cid)
            self.assertIsNone(calc["relevant_date"], cid)
            self.assertEqual(calc["rule_status"], "unverified_legal_rule", cid)
            self.assertEqual(calc["conclusion_type"], "unresolved_result", cid)
            self.assertIsNone(calc["is_time_barred"], cid)
            self.assertIn("conflicting_tax_year_evidence", calc["missing_facts"], cid)
            self.assertEqual(out["findings"], [], cid)

    def test_10_tax_never_emits_definitive_275_finding_on_conflict_branches(self):
        # Covers remaining conflict branches (both appeal & no-appeal, unknown appeal status, missing assessment date)
        # plus ineligible Tax Year 2026-27 on s.253 and missing-receipt s.246A.
        conflict_cases = [
            (
                "R32_TAX_10_BOTH",
                "Appeal against penalty order u/s 270A for A.Y. 2025-26 and Tax Year 2026-27.\n"
                "Assessment order u/s 147 dated 18.03.2026.\n"
                "No appeal was filed against the assessment order. However, appeal was filed u/s 246A against the assessment order.\n"
                "Penalty order u/s 270A dated 08.10.2026.\n",
                "IT_275_1_A",
            ),
            (
                "R32_TAX_10_UNK",
                "Appeal against penalty order u/s 270A for A.Y. 2025-26 and Tax Year 2026-27.\n"
                "Reassessment order u/s 147 dated 18.03.2026.\n"
                "Penalty order u/s 270A dated 08.10.2026.\n",
                "IT_275_1_A",
            ),
            (
                "R32_TAX_10_NO_TRIG",
                "Appeal against penalty order u/s 270A for A.Y. 2025-26 and Tax Year 2026-27.\n"
                "No appeal was filed against the assessment order.\n"
                "Penalty order u/s 270A dated 08.10.2026.\n",
                "IT_275_1_A",
            ),
        ]
        for cid, body, rid in conflict_cases:
            out, pipe = self._run_case(cid, "appeal.docx", body, "Review CIT(A) penalty appeal.")
            calc = _find_calc(pipe["calculations"], rid)
            self.assertIsNotNone(calc, cid)
            self.assertEqual(calc["status"], "unresolved", cid)
            self.assertEqual(calc["verification_status"], "conflicting_versions", cid)
            self.assertIsNone(calc["version_applicable"], cid)
            self.assertEqual(calc["conclusion_type"], "unresolved_result", cid)
            self.assertIn("conflicting_tax_year_evidence", calc["missing_facts"], cid)
            self.assertFalse(any("275" in f["problem"] for f in out["findings"]), cid)

        # Ineligible Tax Year 2026-27 on s.253 / s.246A missing receipt -> repealed_not_saved, NEVER verified!
        ineligible_cases = [
            (
                "R32_TAX_10_INELIG_253",
                "Appeal against penalty order u/s 270A for Tax Year 2026-27 (A.Y. 2027-28).\n"
                "Assessment order u/s 147 dated 10.04.2026.\n"
                "Further appeal was preferred u/s 253 before ITAT.\n"
                "Penalty order u/s 270A dated 15.02.2027.\n",
            ),
            (
                "R32_TAX_10_INELIG_246A",
                "Appeal against penalty order u/s 270A for Tax Year 2026-27 (A.Y. 2027-28).\n"
                "Assessment order u/s 147 dated 10.04.2026.\n"
                "Appeal was filed u/s 246A against the assessment order.\n"
                "Penalty order u/s 270A dated 15.02.2027.\n",
            ),
        ]
        for cid, body in ineligible_cases:
            out, pipe = self._run_case(cid, "appeal.docx", body, "Review CIT(A) penalty appeal.")
            calc = _find_calc(pipe["calculations"], "IT_275_1_C")
            self.assertIsNotNone(calc, cid)
            self.assertEqual(calc["status"], "unresolved", cid)
            self.assertEqual(calc["verification_status"], "repealed_not_saved", cid)
            self.assertIs(calc["version_applicable"], False, cid)
            self.assertEqual(calc["conclusion_type"], "unresolved_result", cid)
            self.assertFalse(any("275" in f["problem"] for f in out["findings"]), cid)

    def test_11_tax_qualifying_pre_2026_cases_preserved(self):
        # 1. Pre-2026 unappealed assessment with A.Y. 2025-26 -> expired & emits critical s.275(1)(a) finding.
        expired_text = (
            "Appeal against penalty order u/s 270A for Assessment Year 2025-26.\n"
            "Reassessment order u/s 147 was passed on 18.03.2026. No appeal was filed against the assessment order.\n"
            "Penalty order u/s 270A dated 08.10.2026.\n"
        )
        out_exp, pipe_exp = self._run_case("R32_TAX_11A", "appeal.docx", expired_text, "Review CIT(A) penalty appeal.")
        calc_a = _find_calc(pipe_exp["calculations"], "IT_275_1_A")
        self.assertIsNotNone(calc_a)
        self.assertEqual(calc_a["status"], "expired")
        self.assertEqual(calc_a["verification_status"], "verified")
        self.assertIs(calc_a["version_applicable"], True)
        self.assertTrue(calc_a["is_time_barred"])
        self.assertTrue(any(f["severity"] == "critical" and "275(1)(a)" in f["problem"] for f in out_exp["findings"]))

        # 2. Post-01.04.2026 notice explicitly saved via A.Y. 2025-26 (s.536(2) IT Act 2025) + appeal u/s 246A -> within_limit.
        saved_text = (
            "Appeal against penalty order u/s 270A for Assessment Year 2025-26.\n"
            "Assessment order u/s 147 dated 10.04.2026.\n"
            "Appeal was filed u/s 246A against the assessment order; CIT(A) order of appeal was received on 15.05.2026.\n"
            "Penalty order u/s 270A dated 08.10.2026.\n"
        )
        out_ok, pipe_ok = self._run_case("R32_TAX_11B", "appeal.docx", saved_text, "Review CIT(A) penalty appeal.")
        calc_c = _find_calc(pipe_ok["calculations"], "IT_275_1_C")
        self.assertIsNotNone(calc_c)
        self.assertEqual(calc_c["status"], "within_limit")
        self.assertEqual(calc_c["verification_status"], "verified")
        self.assertIs(calc_c["version_applicable"], True)
        self.assertIn("536", calc_c["savings_note"])
        self.assertFalse(calc_c["is_time_barred"])
        self.assertEqual(out_ok["findings"], [])


if __name__ == "__main__":
    unittest.main()
