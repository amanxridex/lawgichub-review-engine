"""Offline unit tests for the Code-First Deterministic Limitation Engine (Category A)."""
from __future__ import annotations

import os
import sys
import unittest
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from review_component.authority import AuthorityResolver
from review_component.extractors import (
    add_months,
    add_years,
    end_of_quarter,
    financial_year_end,
    parse_date_token,
)
from review_component.limitation import (
    LIMITATION_RULES,
    LimitationEngine,
    compute_deadline,
    evaluate_deadline,
    get_rule_definition,
)
from review_component.tools import LookupTracker
from trial_kit.lookups import Lookups
from trial_kit.validate import validate
from review_component import run_deterministic_pipeline


class TestLimitationEngineOffline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lookups = Lookups()

    def test_calendar_math_leap_year_and_month_lengths(self):
        # Leap day + 1 year -> Feb 28 in non-leap year; Feb 29 preserved in 4-year jump
        self.assertEqual(add_years(date(2024, 2, 29), 1), date(2025, 2, 28))
        self.assertEqual(add_years(date(2024, 2, 29), 4), date(2028, 2, 29))
        # Month clamping & quarter-end preservation
        self.assertEqual(add_months(date(2026, 1, 31), 1), date(2026, 2, 28))
        self.assertEqual(add_months(date(2024, 1, 31), 1), date(2024, 2, 29))
        self.assertEqual(add_months(date(2026, 3, 31), 6, keep_month_end=True), date(2026, 9, 30))
        self.assertEqual(add_months(date(2026, 6, 30), 6, keep_month_end=True), date(2026, 12, 31))
        self.assertEqual(end_of_quarter(date(2026, 3, 18)), date(2026, 3, 31))
        self.assertEqual(end_of_quarter(date(2026, 5, 10)), date(2026, 6, 30))
        self.assertEqual(financial_year_end(date(2026, 3, 18)), date(2026, 3, 31))
        self.assertEqual(financial_year_end(date(2026, 4, 1)), date(2027, 3, 31))

    def test_boundary_conditions_exact_day_vs_one_day_after(self):
        rule = get_rule_definition("BNSS_262_1")  # 60 days from s.230 copy supply
        trig = date(2026, 8, 29)
        base, adj = compute_deadline(rule, trig)
        self.assertEqual(base, date(2026, 10, 28))
        self.assertEqual(adj, date(2026, 10, 28))

        on_boundary = evaluate_deadline(rule, trig, date(2026, 10, 28))
        self.assertFalse(on_boundary.is_time_barred)
        self.assertEqual(on_boundary.status, "within_limit")
        self.assertEqual(on_boundary.margin_days, 0)

        one_day_late = evaluate_deadline(rule, trig, date(2026, 10, 29))
        self.assertTrue(one_day_late.is_time_barred)
        self.assertEqual(one_day_late.status, "expired")
        self.assertEqual(one_day_late.margin_days, -1)

    def test_income_tax_275_pre_and_post_april_2025_rules(self):
        rule = get_rule_definition("IT_275_1_A")
        # Post-01.04.2025 rule (Act 7 of 2025): 6 months from end of quarter
        _, dl_q1 = compute_deadline(rule, date(2026, 3, 18))
        self.assertEqual(dl_q1, date(2026, 9, 30))
        _, dl_q2 = compute_deadline(rule, date(2025, 5, 10))
        self.assertEqual(dl_q2, date(2025, 12, 31))

        # Pre-01.04.2025 rule: FY end or 6m from end of month, whichever later
        _, dl_pre = compute_deadline(rule, date(2024, 5, 10))
        self.assertEqual(dl_pre, date(2025, 3, 31))

    def test_synthetic_income_tax_penalty_time_bar_and_s249_delay(self):
        case = {
            "case_id": "SYN_IT_01",
            "request": {"text": "Review this CIT(A) penalty appeal paper book.", "via": "typed"},
            "context": {"today": "2026-11-24", "reply_language": "english"},
            "documents": [
                {
                    "id": "doc1",
                    "name": "appeal.docx",
                    "format": "docx",
                    "pages": 4,
                    "unread_pages": [],
                    "text": (
                        "Appeal under section 246A of the Income-tax Act, 1961 against penalty order under section 270A.\n"
                        "1.2 Reassessment order under section 147 was passed on 18.03.2026. No appeal was filed against the order under section 147.\n"
                        "1.4 The Faceless Penalty Unit passed the penalty order under section 270A dated 08.10.2026, and the notice of demand u/s 156 was served on 08.10.2026.\n"
                        "1.5 Appeal was filed on 14.11.2026.\n"
                        "3. The appeal is filed within the period of limitation prescribed under section 249(2).\n"
                        "4. The Appellant seeks liberty to add to or amend any ground.\n"
                    ),
                }
            ],
        }
        res = run_deterministic_pipeline(case, self.lookups)
        out = res["output"]
        self.assertEqual(validate(case, out, set(res["handles_seen"])), [])
        rules = {c["rule_id"]: c for c in res["calculations"]}
        self.assertIn("IT_275_1_A", rules)
        self.assertTrue(rules["IT_275_1_A"]["is_time_barred"])
        self.assertEqual(rules["IT_275_1_A"]["margin_days"], -8)
        self.assertIn("IT_249_2_B", rules)
        self.assertTrue(rules["IT_249_2_B"]["is_time_barred"])
        self.assertEqual(rules["IT_249_2_B"]["elapsed_days"], 37)

        # s.275(1)(a) void order must be critical & ranked first; s.249(2)(b) condonable delay must be important
        sevs = [(f["rank"], f["severity"], f["problem"]) for f in out["findings"]]
        self.assertEqual(sevs[0][1], "critical")
        self.assertIn("275(1)(a)", sevs[0][2])
        self.assertEqual(sevs[1][1], "important")
        self.assertIn("249(2)(b)", sevs[1][2])

    def test_synthetic_civil_appeal_art_116b_vs_116a_with_s12_exclusion(self):
        # Subordinate court decree -> Article 116(b) 30d + s.12 copy exclusion (18..21d)
        sub_case = {
            "case_id": "SYN_APP_30D",
            "request": {"text": "Check loopholes in judgment and advise on first appeal.", "via": "typed"},
            "context": {"today": "2026-11-26", "reply_language": "english"},
            "documents": [
                {
                    "id": "doc1",
                    "name": "judgment.pdf",
                    "format": "pdf",
                    "pages": 2,
                    "unread_pages": [],
                    "text": (
                        "=== Page 1 ===\nIN THE COURT OF PRINCIPAL JUNIOR CIVIL JUDGE\n"
                        "Judgment pronounced in open Court on 22nd September, 2026.\n"
                        "=== Page 2 ===\n"
                        "Copy Application presented on: 26/09/2026\n"
                        "Copy made ready on: 13/10/2026\n"
                        "Date of Delivery: 16/10/2026\n"
                    ),
                }
            ],
        }
        res_sub = run_deterministic_pipeline(sub_case, self.lookups)
        out_sub = res_sub["output"]
        self.assertEqual(validate(sub_case, out_sub, set(res_sub["handles_seen"])), [])
        calc = res_sub["calculations"][0]
        self.assertEqual(calc["rule_id"], "LIM_ART_116_B")
        self.assertEqual(calc["excluded_days"], 18)  # 26.09 to 13.10 inclusive
        self.assertEqual(calc["adjusted_deadline"], "2026-11-09")
        self.assertEqual(calc["adjusted_deadline_max"], "2026-11-12")
        self.assertTrue(calc["is_time_barred"])
        self.assertEqual(out_sub["findings"][0]["severity"], "critical")
        self.assertEqual(out_sub["findings"][0]["page"], 1)

        # High Court appeal from decree dated 50 days ago -> Art 116(a) 90d -> NOT barred!
        hc_case = {
            "case_id": "SYN_APP_90D",
            "request": {"text": "Check appeal limitation before the High Court.", "via": "typed"},
            "context": {"today": "2026-11-10", "reply_language": "english"},
            "documents": [
                {
                    "id": "doc1",
                    "name": "note.docx",
                    "format": "docx",
                    "pages": 1,
                    "unread_pages": [],
                    "text": (
                        "First Appeal before the High Court u/s 96 CPC.\n"
                        "The judgment dated 22nd September, 2026 was delivered in open Court.\n"
                    ),
                }
            ],
        }
        res_hc = run_deterministic_pipeline(hc_case, self.lookups)
        self.assertEqual(res_hc["calculations"][0]["rule_id"], "LIM_ART_116_A")
        self.assertFalse(res_hc["calculations"][0]["is_time_barred"])
        self.assertEqual(res_hc["output"]["findings"], [])

    def test_ambiguous_copy_gap_does_not_declare_false_expiry(self):
        rule = get_rule_definition("LIM_ART_116_B")
        # Trigger 22.09 -> base 22.10; ready 13.10 (+18d => 09.11); delivered 16.10 (+21d => 12.11)
        # Comparison on 10.11 falls between strict & generous deadlines -> status "ambiguous"
        rec = evaluate_deadline(
            rule,
            date(2026, 9, 22),
            date(2026, 11, 10),
            excluded_days=18,
            excluded_days_max=21,
        )
        self.assertEqual(rec.status, "ambiguous")
        self.assertIsNone(rec.is_time_barred)
        self.assertTrue(len(rec.ambiguity_notes) == 1)

    def test_unresolved_lookup_never_asserts_unverified_time_bar(self):
        class EmptyLookups:
            def get_section(self, *args, **kwargs):
                return None

            def search_judgments(self, *args, **kwargs):
                return []

            def get_judgment(self, *args, **kwargs):
                return None

            def search_statutes(self, *args, **kwargs):
                return []

        case = {
            "case_id": "SYN_UNRES",
            "request": {"text": "Review discharge application.", "via": "typed"},
            "context": {"today": "2026-11-23", "reply_language": "english"},
            "documents": [
                {
                    "id": "doc1",
                    "name": "discharge.docx",
                    "format": "docx",
                    "pages": 1,
                    "unread_pages": [],
                    "text": (
                        "Application under Section 262 BNSS.\n"
                        "29.08.2026 - Copies supplied to the Applicant under Section 230 BNSS.\n"
                        "Date: 16.11.2026\n"
                    ),
                }
            ],
        }
        res = run_deterministic_pipeline(case, EmptyLookups())
        self.assertEqual(res["calculations"][0]["verification_status"], "unresolved")
        self.assertEqual(res["calculations"][0]["status"], "unresolved")
        self.assertIsNone(res["calculations"][0]["is_time_barred"])
        self.assertEqual(res["output"]["findings"], [])

    def test_lease_leap_year_vs_exceeding_one_year(self):
        # Leap year exact 1 year (1 Mar 2023 to 29 Feb 2024 = 366d == 1 year inclusive) -> NOT exceeding 1 year
        ok_lease = {
            "case_id": "SYN_LEASE_OK",
            "request": {"text": "Review lease.", "via": "typed"},
            "context": {"reply_language": "english"},
            "documents": [
                {
                    "id": "doc1",
                    "name": "lease.docx",
                    "format": "docx",
                    "pages": 1,
                    "unread_pages": [],
                    "text": "The lease runs for 11 months commencing from 01 March 2023 to 28 February 2024.",
                }
            ],
        }
        res_ok = run_deterministic_pipeline(ok_lease, self.lookups)
        self.assertEqual(res_ok["output"]["findings"], [])

        # Exceeds 1 year (14 months labeled 11 months) -> CRITICAL Registration Act s.17(1)(d) & s.49
        bad_lease = {
            "case_id": "SYN_LEASE_BAD",
            "request": {"text": "Review lease.", "via": "typed"},
            "context": {"reply_language": "english"},
            "documents": [
                {
                    "id": "doc1",
                    "name": "lease.docx",
                    "format": "docx",
                    "pages": 1,
                    "unread_pages": [],
                    "text": "The tenancy shall run for 11 (Eleven) months, starting on 01 August 2026 and ending on 30 September 2027. It need not be registered.",
                }
            ],
        }
        res_bad = run_deterministic_pipeline(bad_lease, self.lookups)
        self.assertEqual(validate(bad_lease, res_bad["output"], set(res_bad["handles_seen"])), [])
        self.assertEqual(res_bad["output"]["findings"][0]["severity"], "critical")
        self.assertTrue(len(res_bad["handles_seen"]) >= 1)

    def test_all_registered_limitation_rules_verify_in_extract_sqlite(self):
        resolver = AuthorityResolver(LookupTracker(self.lookups))
        for rule in LIMITATION_RULES:
            vs = resolver.verify_section(rule.act, rule.section, unit=rule.unit, expected_keywords=rule.expected_keywords)
            self.assertIsNotNone(vs.handle, f"Missing DB handle for {rule.rule_id} ({rule.act} {rule.section})")
            self.assertIn(vs.verification_status, ("verified", "partial_match"))


if __name__ == "__main__":
    unittest.main()
