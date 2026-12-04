"""Round 3.1 regression tests for BSA/BNSS transition dates and Income-tax savings applicability."""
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


def _make_case(case_id: str, doc_name: str, text: str, doc_id: str = "d1") -> dict:
    return {
        "case_id": case_id,
        "request": {"text": "Review this legal document and identify statutory defects.", "via": "typed"},
        "context": {"reply_language": "english"},
        "documents": [
            {
                "id": doc_id,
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


class TestRound31TransitionsAndSavings(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lookups = Lookups()

    def _run_case(self, case_id: str, doc_name: str, text: str):
        case = _make_case(case_id, doc_name, text)
        pipe = run_deterministic_pipeline(case, self.lookups)
        out = review(case, self.lookups, ai_provider=NullAIProvider())
        handles = set(pipe["handles_seen"])
        pipe_errors = validate(case, pipe["output"], handles)
        out_errors = validate(case, out, handles)
        self.assertEqual(pipe_errors, [], f"{case_id} pipeline schema validation failed: {pipe_errors}")
        self.assertEqual(out_errors, [], f"{case_id} review schema validation failed: {out_errors}")
        return out, pipe

    # ── 1. BSA / BNSS Transition-Date Tests (8 required scenarios) ──

    def test_01_bsa_proceeding_commenced_before_cutoff(self):
        text = (
            "15.05.2024 – Written complaint filed; FIR No. 110/2024 registered at PS Rohini.\n"
            "20.06.2024 – Investigation commenced and electronic records seized.\n"
            "Date: 10.09.2024\n"
            "The prosecution relies on a certificate under Section 65B of the Indian Evidence Act, 1872 "
            "for proving CCTV footage in the pending trial."
        )
        out, pipe = self._run_case("R31_BSA_01", "reply.docx", text)
        calc = _find_calc(pipe["calculations"], "REPEALED_IEA_65B_TO_BSA_63")
        self.assertIsNotNone(calc)
        self.assertEqual(calc["status"], "not_applicable_saved")
        self.assertEqual(calc["verification_status"], "not_applicable_due_to_savings")
        self.assertEqual(calc["conclusion_type"], "calculated_result")
        self.assertIn("170", (calc.get("savings_note") or ""))
        self.assertFalse(any("65B" in f["problem"] for f in out["findings"]))

    def test_02_bsa_proceeding_commenced_on_cutoff(self):
        text = (
            "01.07.2024 – Written complaint filed; FIR No. 201/2024 registered on 01.07.2024.\n"
            "Date: 18.08.2024\n"
            "The reply relies on a certificate under Section 65B of the Indian Evidence Act, 1872 "
            "to admit WhatsApp chat screenshots."
        )
        out, pipe = self._run_case("R31_BSA_02", "application.docx", text)
        calc = _find_calc(pipe["calculations"], "REPEALED_IEA_65B_TO_BSA_63")
        self.assertIsNotNone(calc)
        self.assertEqual(calc["status"], "applicable")
        self.assertEqual(calc["verification_status"], "verified")
        self.assertEqual(calc["conclusion_type"], "calculated_result")
        self.assertTrue(
            any("65B" in f["problem"] and "63" in (f["why_it_matters"] + " " + f["fix"]) for f in out["findings"]),
            f"Expected BSA s.63 / IEA s.65B finding, got: {out['findings']}",
        )

    def test_03_bsa_proceeding_commenced_between_july_and_december_2024(self):
        # Directly verifies that the previous buggy 2025-01-01 cutoff was replaced by 2024-07-01.
        text = (
            "15.10.2024 – FIR No. 312/2024 registered and criminal proceedings instituted on 15.10.2024.\n"
            "Date: 12.11.2024\n"
            "Counsel filed an affidavit claiming admissibility under Section 65B of the Indian Evidence Act, 1872."
        )
        out, pipe = self._run_case("R31_BSA_03", "application.docx", text)
        calc = _find_calc(pipe["calculations"], "REPEALED_IEA_65B_TO_BSA_63")
        self.assertIsNotNone(calc)
        self.assertEqual(calc["status"], "applicable")
        self.assertEqual(calc["verification_status"], "verified")
        self.assertTrue(
            any("65B" in f["problem"] and "63" in (f["why_it_matters"] + " " + f["fix"]) for f in out["findings"]),
            f"Expected BSA s.63 finding for Jul-Dec 2024 proceeding, got: {out['findings']}",
        )

    def test_04_bsa_proceeding_commenced_in_2025(self):
        text = (
            "20.03.2025 – FIR No. 45/2025 registered; chargesheet filed on 12.06.2025.\n"
            "Date: 05.08.2025\n"
            "The application seeks production of electronic evidence under Section 65B of the Indian Evidence Act, 1872."
        )
        out, pipe = self._run_case("R31_BSA_04", "application.docx", text)
        calc = _find_calc(pipe["calculations"], "REPEALED_IEA_65B_TO_BSA_63")
        self.assertIsNotNone(calc)
        self.assertEqual(calc["status"], "applicable")
        self.assertEqual(calc["verification_status"], "verified")
        self.assertTrue(
            any("65B" in f["problem"] and "63" in (f["why_it_matters"] + " " + f["fix"]) for f in out["findings"]),
            f"Expected BSA s.63 finding for 2025 proceeding, got: {out['findings']}",
        )

    def test_05_bsa_pre_cutoff_service_termination_not_saved(self):
        # Subcase A: Pre-cutoff service termination with NO criminal proceeding date -> must fail closed as unresolved.
        text_no_proc = (
            "Service of the employee was terminated on 10.02.2024 following domestic inquiry.\n"
            "Date: 15.04.2025\n"
            "In its written reply, the respondent cites Section 65B of the Indian Evidence Act, 1872."
        )
        out_a, pipe_a = self._run_case("R31_BSA_05A", "reply.docx", text_no_proc)
        calc_a = _find_calc(pipe_a["calculations"], "REPEALED_IEA_65B_TO_BSA_63")
        self.assertIsNotNone(calc_a)
        self.assertEqual(calc_a["status"], "unresolved")
        self.assertNotEqual(calc_a["status"], "not_applicable_saved")
        self.assertEqual(calc_a["conclusion_type"], "unresolved_result")
        self.assertEqual(calc_a["rule_status"], "unverified_legal_rule")
        self.assertFalse(any("65B" in f["problem"] for f in out_a["findings"]))

        # Subcase B: Pre-cutoff service termination PLUS post-cutoff FIR -> BSA s.63 MUST apply (termination does not save criminal proceeding).
        text_post_fir = (
            "10.02.2024 – Service of employee terminated.\n"
            "12.08.2024 – Written complaint filed and FIR No. 180/2024 registered.\n"
            "Date: 15.04.2025\n"
            "The accused relies on Section 65B of the Indian Evidence Act, 1872."
        )
        out_b, pipe_b = self._run_case("R31_BSA_05B", "reply.docx", text_post_fir)
        calc_b = _find_calc(pipe_b["calculations"], "REPEALED_IEA_65B_TO_BSA_63")
        self.assertIsNotNone(calc_b)
        self.assertEqual(calc_b["status"], "applicable")
        self.assertTrue(any("65B" in f["problem"] and "63" in (f["why_it_matters"] + " " + f["fix"]) for f in out_b["findings"]))

    def test_06_bsa_pre_cutoff_fir_with_later_document_date(self):
        text = (
            "18.04.2024 – FIR No. 72/2024 registered at PS Saket and proceedings instituted before Magistrate.\n"
            "Date: 15.11.2025\n"
            "Draft Application submitted for placing on record electronic certificate under "
            "Section 65B of the Indian Evidence Act, 1872 in the saved pre-cutoff trial."
        )
        out, pipe = self._run_case("R31_BSA_06", "application.docx", text)
        calc = _find_calc(pipe["calculations"], "REPEALED_IEA_65B_TO_BSA_63")
        self.assertIsNotNone(calc)
        self.assertEqual(calc["status"], "not_applicable_saved")
        self.assertEqual(calc["verification_status"], "not_applicable_due_to_savings")
        self.assertEqual(calc["conclusion_type"], "calculated_result")
        self.assertFalse(any("65B" in f["problem"] for f in out["findings"]))

    def test_07_bsa_conflicting_incident_and_proceeding_dates(self):
        # Case shows both pre-cutoff (10.05.2024) and post-cutoff (22.08.2024) incident/FIR/proceeding signals.
        text = (
            "On 10.05.2024 the alleged incident occurred and a written complaint was lodged on 10.05.2024.\n"
            "Later, FIR No. 401/2024 was registered on 22.08.2024 and cognizance taken on 15.10.2024.\n"
            "The reply relies on Section 65B of the Indian Evidence Act, 1872."
        )
        out, pipe = self._run_case("R31_BSA_07", "reply.docx", text)
        calc = _find_calc(pipe["calculations"], "REPEALED_IEA_65B_TO_BSA_63")
        self.assertIsNotNone(calc)
        self.assertEqual(calc["status"], "unresolved")
        self.assertEqual(calc["conclusion_type"], "unresolved_result")
        self.assertEqual(calc["rule_status"], "unverified_legal_rule")
        self.assertIn("conflicting_incident_or_proceeding_dates", calc["missing_facts"])
        self.assertFalse(any("65B" in f["problem"] for f in out["findings"]))

    def test_08_bsa_missing_proceeding_date(self):
        # Only a generic document date exists; no FIR, complaint, or proceeding commencement date.
        text = (
            "Date: 14.02.2026\n"
            "Memorandum of Arguments:\n"
            "The opposite party seeks to prove call detail records via an electronic certificate "
            "under Section 65B of the Indian Evidence Act, 1872."
        )
        out, pipe = self._run_case("R31_BSA_08", "arguments.docx", text)
        calc = _find_calc(pipe["calculations"], "REPEALED_IEA_65B_TO_BSA_63")
        self.assertIsNotNone(calc)
        self.assertEqual(calc["status"], "unresolved")
        self.assertEqual(calc["conclusion_type"], "unresolved_result")
        self.assertEqual(calc["rule_status"], "unverified_legal_rule")
        self.assertIn("proceeding_commencement_or_fir_date", calc["missing_facts"])
        self.assertFalse(any("65B" in f["problem"] for f in out["findings"]))

    # ── 2. Income-tax Act Savings Applicability Tests (5 required scenarios) ──

    def test_09_tax_post_2026_matter_no_qualifying_saved_tax_year(self):
        # Notice dated post-2026-04-01 with NO A.Y./Tax Year -> must NOT unconditionally apply 1961 Act savings.
        text = (
            "Penalty Show Cause Notice dated 20.06.2026\n"
            "Under Section 270A(7) of the Income-tax Act, 1961, penalty for under-reported income "
            "shall be a sum equal to 100% of the tax payable on under-reported income."
        )
        out, pipe = self._run_case("R31_TAX_09", "notice.docx", text)
        calc = _find_calc(pipe["calculations"], "IT_270A_7_RATE_ERROR")
        self.assertIsNotNone(calc)
        self.assertEqual(calc["status"], "unresolved")
        self.assertEqual(calc["conclusion_type"], "unresolved_result")
        self.assertEqual(calc["rule_status"], "unverified_legal_rule")
        self.assertFalse(calc.get("version_applicable"))
        self.assertFalse(any("270A(7)" in f["problem"] for f in out["findings"]))

    def test_10_tax_post_2026_matter_with_qualifying_pre_2026_tax_year(self):
        # Notice dated 20.06.2026 explicitly for A.Y. 2025-26 -> saved under Income-tax Act, 2025 s.536(2).
        text = (
            "Penalty Show Cause Notice dated 20.06.2026 for Assessment Year 2025-26.\n"
            "For A.Y. 2025-26, penalty under Section 270A(7) of the Income-tax Act, 1961 "
            "is levied at 100% of tax payable on under-reported income."
        )
        out, pipe = self._run_case("R31_TAX_10", "notice.docx", text)
        calc = _find_calc(pipe["calculations"], "IT_270A_7_RATE_ERROR")
        self.assertIsNotNone(calc)
        self.assertEqual(calc["status"], "applicable")
        self.assertEqual(calc["verification_status"], "verified")
        self.assertTrue(calc["version_applicable"])
        self.assertTrue(
            ("536" in (calc.get("savings_note") or ""))
            or ("pre-01.04.2026" in (calc.get("savings_note") or "").lower()),
            f"Unexpected savings_note: {calc.get('savings_note')}",
        )
        self.assertTrue(
            any("270A(7)" in f["problem"] and "50%" in f["problem"] for f in out["findings"]),
            f"Expected Section 270A(7) rate error finding, got: {out['findings']}",
        )

    def test_11_tax_conflicting_tax_year_evidence(self):
        # Text mentions BOTH saved A.Y. 2025-26 and ineligible Tax Year 2026-27 / A.Y. 2027-28.
        text = (
            "Show Cause Notice dated 15.07.2026.\n"
            "Whereas earlier paragraphs refer to A.Y. 2025-26, the computation schedule states Tax Year 2026-27 (A.Y. 2027-28).\n"
            "Penalty under Section 270A(7) of the Income-tax Act, 1961 is proposed at 100% of tax on under-reported income.\n"
            "Assessment order passed on 10.04.2026 under Section 147; order received on 12.04.2026.\n"
            "No appeal was filed against the assessment order.\n"
            "Penalty order u/s 270A passed on 15.02.2027."
        )
        out, pipe = self._run_case("R31_TAX_11", "notice.docx", text)
        calc_rate = _find_calc(pipe["calculations"], "IT_270A_7_RATE_ERROR")
        self.assertIsNotNone(calc_rate)
        self.assertEqual(calc_rate["status"], "unresolved")
        self.assertEqual(calc_rate["conclusion_type"], "unresolved_result")
        self.assertEqual(calc_rate["rule_status"], "unverified_legal_rule")
        self.assertIn("conflicting_tax_year_evidence", calc_rate["missing_facts"])
        self.assertFalse(any("270A(7)" in f["problem"] for f in out["findings"]))

        # End-to-end limitation check must also fail closed on conflicting post-2026 tax-year evidence!
        calc_275 = _find_calc(pipe["calculations"], "IT_275_1_A")
        self.assertIsNotNone(calc_275)
        self.assertEqual(calc_275["status"], "unresolved")
        self.assertEqual(calc_275["conclusion_type"], "unresolved_result")
        self.assertFalse(any("275(1)(a)" in f["problem"] for f in out["findings"]))

    def test_12_tax_missing_tax_year_evidence(self):
        # Undated / no tax-year notice -> missing effective/tax-year applicability must fail closed.
        text = (
            "Draft Penalty Notice:\n"
            "Under Section 270A(7) of the Income-tax Act, 1961, penalty for under-reported income "
            "is calculated at 100% of the tax payable."
        )
        out, pipe = self._run_case("R31_TAX_12", "notice.docx", text)
        calc = _find_calc(pipe["calculations"], "IT_270A_7_RATE_ERROR")
        self.assertIsNotNone(calc)
        self.assertEqual(calc["status"], "unresolved")
        self.assertEqual(calc["conclusion_type"], "unresolved_result")
        self.assertEqual(calc["rule_status"], "unverified_legal_rule")
        self.assertFalse(calc.get("version_applicable"))
        self.assertFalse(any("270A(7)" in f["problem"] for f in out["findings"]))

    def test_13_tax_verified_savings_clause_but_ineligible_tax_year(self):
        # SQLite contains verified Income-tax Act, 2025 s.536(2), while document concerns Tax Year 2026-27 (A.Y. 2027-28).
        text = (
            "Notice dated 25.08.2026 for Tax Year 2026-27 (A.Y. 2027-28).\n"
            "Penalty under Section 270A(7) of the Income-tax Act, 1961 is proposed at 100% "
            "on under-reported income.\n"
            "Assessment order passed on 10.04.2026 under Section 147; order received on 12.04.2026.\n"
            "No appeal was filed against the assessment order.\n"
            "Penalty order u/s 270A passed on 15.02.2027."
        )
        out, pipe = self._run_case("R31_TAX_13", "notice.docx", text)
        calc_rate = _find_calc(pipe["calculations"], "IT_270A_7_RATE_ERROR")
        self.assertIsNotNone(calc_rate)
        self.assertEqual(calc_rate["status"], "unresolved")
        self.assertEqual(calc_rate["verification_status"], "repealed_not_saved")
        self.assertEqual(calc_rate["conclusion_type"], "unresolved_result")
        self.assertEqual(calc_rate["rule_status"], "unverified_legal_rule")
        self.assertFalse(calc_rate.get("version_applicable"))
        self.assertFalse(any("270A(7)" in f["problem"] for f in out["findings"]))

        # Limitation check for ineligible post-2026 tax year must also mark 1961 Act not authoritative/unresolved.
        calc_275 = _find_calc(pipe["calculations"], "IT_275_1_A")
        self.assertIsNotNone(calc_275)
        self.assertEqual(calc_275["status"], "unresolved")
        self.assertEqual(calc_275["verification_status"], "repealed_not_saved")
        self.assertEqual(calc_275["conclusion_type"], "unresolved_result")
        self.assertFalse(any("275(1)(a)" in f["problem"] for f in out["findings"]))


if __name__ == "__main__":
    unittest.main()
