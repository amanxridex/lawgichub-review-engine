"""Round 2 / V3 hardening regression suite (fault isolation, general Date/Number tools, authority verification)."""
from __future__ import annotations

import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from review_component import MockAIProvider, review, run_deterministic_pipeline
from review_component.postprocess import postprocess_review
from review_component.tools import LookupTracker, run_date_deadline_tool, run_number_tool
from trial_kit.lookups import Lookups
from trial_kit.validate import validate


def _bail_case() -> dict:
    """Synthetic bail petition without regex deterministic findings in V3."""
    return {
        "case_id": "R2_BAIL_V3",
        "request": {"text": "Review this bail petition carefully.", "via": "typed"},
        "context": {"today": "2026-11-24", "reply_language": "english"},
        "documents": [
            {
                "id": "doc1",
                "name": "bail.docx",
                "format": "docx",
                "pages": 1,
                "unread_pages": [],
                "text": (
                    "BAIL PETITION\n"
                    "12. The Petitioners had earlier moved a petition for bail on 07.07.2025, which was rejected.\n"
                    "30. The complainant claims Rs. 50,000 cash without receipt.\n"
                    "43. The Petitioners declare on oath that neither of them has at any time filed an application for bail before this Court.\n"
                ),
            }
        ],
    }


class TestRound2HardeningV3(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lookups = Lookups()

    # ── Fault isolation: AI failures fail closed cleanly (0 invented Python findings) ──

    def test_01_provider_timeout_fails_closed_without_inventing_findings(self):
        class TimeoutProvider(MockAIProvider):
            def complete(self, *args, **kwargs):
                raise TimeoutError("simulated upstream read timeout")

        case = _bail_case()
        out = review(case, self.lookups, ai_provider=TimeoutProvider([]))
        self.assertEqual(validate(case, out, set()), [])
        self.assertEqual(out["review_kind"], "could_not_review")
        self.assertEqual(out["findings"], [])
        self.assertEqual(out["metadata"]["ai_status"], "failed")
        self.assertEqual(out["metadata"]["deterministic_status"], "retired_no_rule_findings")

    def test_02_provider_exception_fails_closed_cleanly(self):
        class BrokenProvider(MockAIProvider):
            def complete(self, *args, **kwargs):
                raise RuntimeError("502 Bad Gateway")

        case = _bail_case()
        out = review(case, self.lookups, ai_provider=BrokenProvider([]))
        self.assertEqual(validate(case, out, set()), [])
        self.assertEqual(out["review_kind"], "could_not_review")
        self.assertEqual(out["findings"], [])
        self.assertIn("Bad Gateway", out["metadata"]["ai_error"])

    def test_03_invalid_json_from_ai_fails_closed_cleanly(self):
        bad_json = {"choices": [{"message": {"role": "assistant", "content": "{not valid json"}}]}
        provider = MockAIProvider([bad_json, bad_json])
        case = _bail_case()
        out = review(case, self.lookups, ai_provider=provider)
        self.assertEqual(validate(case, out, set()), [])
        self.assertEqual(out["review_kind"], "could_not_review")
        self.assertEqual(out["findings"], [])
        self.assertEqual(out["metadata"]["ai_status"], "failed")

    def test_04_empty_ai_response_fails_closed_cleanly(self):
        provider = MockAIProvider([{"choices": [{"message": {"role": "assistant", "content": ""}}]}])
        case = _bail_case()
        out = review(case, self.lookups, ai_provider=provider)
        self.assertEqual(validate(case, out, set()), [])
        self.assertEqual(out["review_kind"], "could_not_review")
        self.assertEqual(out["findings"], [])
        self.assertEqual(out["metadata"]["ai_status"], "failed")

    def test_05_ai_could_not_review_and_offline_mode_return_zero_findings(self):
        case = _bail_case()
        cnr = {"review_kind": "could_not_review", "summary": "Insufficient AI quota."}
        pipe = run_deterministic_pipeline(case, self.lookups)
        self.assertEqual(pipe["output"]["findings"], [])
        out_direct = postprocess_review(case, cnr, set(), extra_metadata={"ai_status": "could_not_review"})
        self.assertEqual(validate(case, out_direct, set()), [])
        self.assertEqual(out_direct["review_kind"], "could_not_review")
        self.assertEqual(out_direct["findings"], [])
        self.assertEqual(out_direct["metadata"]["ai_status"], "could_not_review")

    def test_06_ai_findings_preserve_ai_provenance_without_regex_injection(self):
        case = _bail_case()
        ai_resp = {
            "review_kind": "full",
            "language": "english",
            "verdict": "fit_with_changes",
            "summary": "Reviewed for Petitioners.",
            "side": {"reviewed_for": "Petitioners", "how": "from_document", "other_side": "State", "reason": "Bail."},
            "coverage": [],
            "findings": [
                {
                    "rank": 1,
                    "severity": "important",
                    "document": "doc1",
                    "page": None,
                    "quote": "complainant claims Rs. 50,000 cash without receipt",
                    "problem": "Unsupported cash payment allegation lacks receipt proof.",
                    "why_it_matters": "Supports defence challenge to cash claim.",
                    "fix": "Challenge lack of bank trail or receipt.",
                    "fix_type": "action",
                    "authorities": [],
                }
            ],
            "handoff": None,
        }
        provider = MockAIProvider([{"choices": [{"message": {"role": "assistant", "content": json.dumps(ai_resp)}}]}])
        out = review(case, self.lookups, ai_provider=provider)
        self.assertEqual(validate(case, out, set()), [])
        self.assertEqual(len(out["findings"]), 1)
        self.assertEqual(out["findings"][0]["provenance"], "ai")

    # ── Rule 2 Tool Checks: General Date Tool & General Number Tool ──

    def test_07_general_date_tool_calendar_and_copy_exclusions(self):
        # 90-day appeal + 5 days certified copy interval relative to later filing date
        res = run_date_deadline_tool(
            {
                "start_date": "2026-01-10",
                "period_days": 90,
                "exclude_start_date": "2026-01-15",
                "exclude_end_date": "2026-01-19",  # 5 days inclusive
                "reference_date": "2026-04-20",
            }
        )
        self.assertEqual(res["base_expiry_date"], "2026-04-10")
        self.assertEqual(res["days_excluded"], 5)
        self.assertEqual(res["end_date"], "2026-04-15")
        self.assertEqual(res["days_late"], 5)
        self.assertTrue(res["is_expired"])

        # Financial-year alignment (Tax Act style when model specifies end_of_financial_year)
        fy = run_date_deadline_tool(
            {
                "start_date": "2025-06-15",
                "period_months": 6,
                "align_period_end": "end_of_financial_year",
                "reference_date": "2026-03-01",
            }
        )
        self.assertEqual(fy["end_date"], "2026-03-31")
        self.assertFalse(fy["is_expired"])
        self.assertEqual(fy["days_left"], 30)

        # Invalid date fails cleanly with error dict
        bad = run_date_deadline_tool({"start_date": "not-a-date", "period_days": 30})
        self.assertIn("error", bad)

    def test_08_general_number_tool_decimal_precision(self):
        s = run_number_tool({"numbers": [25000, 35000, 25000], "operation": "sum"})
        self.assertEqual(s["formatted"], "85000")
        c = run_number_tool({"numbers": [95000, 25000, 35000, 25000], "operation": "compare"})
        self.assertEqual(c["difference"], 10000.0)
        z = run_number_tool({"numbers": [100, 0], "operation": "divide"})
        self.assertIn("error", z)

    def test_09_lookup_tracker_records_only_real_handles_and_rejects_fabricated(self):
        tracker = LookupTracker(self.lookups)
        j_res = json.loads(tracker.execute("search_judgments", '{"query": "section 138 dishonour", "limit": 3}'))
        self.assertIsInstance(j_res, list)
        for item in j_res:
            self.assertIn(item["handle"], tracker.handles_seen)
        # Missing act/section produces error cleanly, never adds handle
        before = set(tracker.handles_seen)
        miss = json.loads(tracker.execute("get_section", '{"act": "Nonexistent Imaginary Act", "section": "999"}'))
        self.assertIn("error", miss)
        self.assertEqual(before, tracker.handles_seen)


if __name__ == "__main__":
    unittest.main()
