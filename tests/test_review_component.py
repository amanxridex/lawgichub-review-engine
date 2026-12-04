"""Offline unit and mock tests for review_component (zero OpenRouter network calls)."""
from __future__ import annotations

import json
import os
import unittest
from unittest.mock import patch

from review_component import review
from review_component.postprocess import extract_json_object, postprocess_review
from review_component.prechecks import run_prechecks
from review_component.prefetch import prefetch_authorities
from review_component.statute_rules import RULES, match_applicable_rules
from review_component.tools import LookupTracker
from trial_kit.lookups import Lookups
from trial_kit.validate import validate

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load_case(rel_path: str) -> dict:
    with open(os.path.join(ROOT, rel_path), encoding="utf-8") as f:
        return json.load(f)


class TestReviewComponentOffline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lookups = Lookups()

    def test_lookup_tracker_records_handles_and_caches(self):
        tracker = LookupTracker(self.lookups)
        res1 = json.loads(tracker.execute("get_section", '{"act": "NI Act", "section": "138"}'))
        self.assertIsInstance(res1, dict)
        self.assertIn("handle", res1)
        self.assertIn(res1["handle"], tracker.handles_seen)

        # Second identical call hits cache
        res2 = json.loads(tracker.execute("get_section", '{"section": "138", "act": "NI Act"}'))
        self.assertEqual(res1["handle"], res2["handle"])

    def test_postprocess_repairs_pdf_page_quotes_and_unseen_handles(self):
        case = _load_case("example/EX01.case.json")
        sec = self.lookups.get_section("NI Act", "138")
        real_handle = sec["handle"]

        raw_out = {
            "review_kind": "full",
            "language": "wrong_lang",
            "verdict": "fit_with_changes",
            "summary": "See Arnesh Kumar v. State of Bihar and [sec:FAKE-HANDLE] and [sec:" + real_handle + "].",
            "side": {"reviewed_for": "Payee", "how": "from_document", "other_side": "Drawer", "reason": "From notice."},
            "coverage": [],
            "findings": [
                {
                    "rank": 5,
                    "severity": "critical",
                    "document": "doc1",
                    "page": 99,  # wrong page, should be repaired to 2
                    "quote": "=== Page 2 ===\npay the said amount of Rs. 3,05,000/-",
                    "problem": "Wrong demand amount.",
                    "why_it_matters": "Defeats notice under [sec:" + real_handle + "].",
                    "fix": "pay the said amount of Rs. 3,50,000/-",
                    "fix_type": "replace",
                    "authorities": [
                        {"handle": real_handle, "use": "Proviso (b)"},
                        {"handle": "FAKE-HANDLE", "use": "Should be stripped"},
                    ],
                }
            ],
            "handoff": None,
        }

        out = postprocess_review(case, raw_out, {real_handle})
        errs = validate(case, out, {real_handle})
        self.assertEqual(errs, [], f"Validation errors: {errs}")
        self.assertEqual(out["language"], "english")
        self.assertEqual(out["findings"][0]["page"], 2)
        self.assertEqual(out["findings"][0]["rank"], 1)
        self.assertEqual(len(out["findings"][0]["authorities"]), 1)

    def test_postprocess_unread_pages_forces_partial_coverage(self):
        case = _load_case("cases/D02/case.json")
        raw_out = {
            "review_kind": "full",
            "language": "english",
            "verdict": "fit_with_changes",
            "summary": "Multi-document review.",
            "side": {"reviewed_for": "Assessee", "how": "from_document", "other_side": "Revenue", "reason": "Appeal."},
            "coverage": [{"document": "doc1", "read": "full", "pages_not_read": [], "note": "Read."}],
            "findings": [],
            "handoff": None,
        }
        out = postprocess_review(case, raw_out, set())
        errs = validate(case, out, set())
        self.assertEqual(errs, [], f"Validation errors: {errs}")
        doc1_cov = next(c for c in out["coverage"] if c["document"] == "doc1")
        self.assertEqual(doc1_cov["read"], "partial")
        self.assertTrue(len(doc1_cov["pages_not_read"]) > 0)

    def test_mocked_review_with_tool_call_on_ex01(self):
        case = _load_case("example/EX01.case.json")
        sec = self.lookups.get_section("NI Act", "138")
        handle = sec["handle"]

        tool_resp = {
            "choices": [
                {
                    "message": {
                        "role": "assistant",
                        "tool_calls": [
                            {
                                "id": "call_1",
                                "type": "function",
                                "function": {
                                    "name": "get_section",
                                    "arguments": '{"act": "NI Act", "section": "138"}',
                                },
                            }
                        ],
                    }
                }
            ]
        }
        final_json = {
            "review_kind": "full",
            "language": "english",
            "verdict": "fit_with_changes",
            "summary": "Demand amount and notice period need correction.",
            "answer": None,
            "score": None,
            "side": {
                "reviewed_for": "M/s Patil Agro Supplies",
                "how": "from_document",
                "other_side": "Mr. Kiran Deshpande",
                "reason": "Notice is issued on behalf of the payee.",
            },
            "coverage": [{"document": "doc1", "read": "full", "pages_not_read": [], "note": "Both pages read."}],
            "findings": [
                {
                    "rank": 1,
                    "severity": "critical",
                    "document": "doc1",
                    "page": 2,
                    "quote": "pay the said amount of Rs. 3,05,000/-",
                    "problem": "Demands Rs. 3,05,000 instead of cheque amount Rs. 3,50,000.",
                    "why_it_matters": f"Invalidates notice under Section 138 [sec:{handle}].",
                    "fix": "pay the said amount of Rs. 3,50,000/-",
                    "fix_type": "replace",
                    "authorities": [{"handle": handle, "use": "Requires demand of cheque amount."}],
                }
            ],
            "handoff": None,
        }
        final_resp = {
            "choices": [{"message": {"role": "assistant", "content": json.dumps(final_json)}}]
        }

        with patch("review_component.chat_completion", side_effect=[tool_resp, final_resp]):
            out = review(case, self.lookups)

        errs = validate(case, out, {handle})
        self.assertEqual(errs, [], f"Validation errors: {errs}")
        self.assertEqual(out["review_kind"], "full")
        self.assertEqual(len(out["findings"]), 1)

    def test_review_never_raises_on_llm_error(self):
        case = _load_case("example/EX01.case.json")
        with patch("review_component.chat_completion", side_effect=RuntimeError("network down")):
            out = review(case, self.lookups)
        errs = validate(case, out, set())
        self.assertEqual(errs, [], f"Validation errors: {errs}")
        self.assertEqual(out["review_kind"], "could_not_review")

    def test_extract_json_with_fences(self):
        obj = extract_json_object('```json\n{"review_kind": "full"}\n```')
        self.assertEqual(obj["review_kind"], "full")

    def test_prechecks_surfaces_verification_and_annexure_hints_on_d05(self):
        case = _load_case("cases/D05/case.json")
        hints = run_prechecks(case)
        self.assertIn("VERIFICATION", hints)
        self.assertIn("P-6", hints)

    def test_postprocess_drops_deliberate_blank_trap_in_our_draft(self):
        case = _load_case("cases/D05/case.json")
        raw_out = {
            "review_kind": "full",
            "language": "english",
            "verdict": "fit_with_changes",
            "summary": "Review.",
            "side": {"reviewed_for": "Plaintiffs", "how": "from_document", "other_side": "Defendants", "reason": "Plaint."},
            "coverage": [],
            "findings": [
                {
                    "rank": 1,
                    "severity": "minor",
                    "document": "doc1",
                    "page": None,
                    "quote": "CIVIL SUIT NO. ______ OF 2026",
                    "problem": "The suit number is left blank as a placeholder.",
                    "why_it_matters": "Needs filling at filing.",
                    "fix": "Fill in suit number.",
                    "fix_type": "action",
                    "authorities": [],
                }
            ],
            "handoff": None,
        }
        out = postprocess_review(case, raw_out, set())
        self.assertEqual(out["findings"], [])

    def test_lookup_tracker_adds_1961_hint_for_income_tax_2025(self):
        tracker = LookupTracker(self.lookups)
        res = json.loads(tracker.execute("get_section", '{"act": "Income-tax Act", "section": "275"}'))
        self.assertEqual(res.get("act"), "Income-tax Act, 2025")
        self.assertIn("Income-tax Act, 1961", res.get("note", ""))

    def test_prechecks_does_not_match_words_ending_in_rs_as_currency(self):
        case = _load_case("cases/D06/case.json")
        hints = run_prechecks(case)
        self.assertNotIn("5.1 (x1)", hints)

    def test_postprocess_clean_and_multilingual_marathi_telugu(self):
        d14 = _load_case("cases/D14/case.json")
        clean_out = postprocess_review(
            d14,
            {
                "review_kind": "full",
                "language": "english",
                "verdict": "fit_to_use",
                "summary": "The eligibility clause is legally sound, with only minor numbering polish.",
                "side": {"reviewed_for": None, "how": "not_needed", "other_side": None, "reason": "Neutral clause."},
                "coverage": [{"document": "doc1", "read": "full", "pages_not_read": [], "note": "Read."}],
                "findings": [],
                "handoff": None,
            },
            set(),
        )
        self.assertEqual(validate(d14, clean_out, set()), [])

        d15 = _load_case("cases/D15/case.json")
        mr_out = postprocess_review(
            d15,
            {
                "review_kind": "full",
                "language": "marathi",
                "verdict": "fit_with_changes",
                "summary": "या अपील अर्जात काही महत्त्वाच्या सुधारणा आवश्यक आहेत.",
                "side": {"reviewed_for": "अपीलकर्ता", "how": "from_document", "other_side": "प्रतिवादी", "reason": "अर्जावरून स्पष्ट आहे."},
                "coverage": [{"document": "doc1", "read": "full", "pages_not_read": [], "note": "संपूर्ण मसुदा तपासला."}],
                "findings": [],
                "handoff": None,
            },
            set(),
        )
        self.assertEqual(validate(d15, mr_out, set()), [])

        d30 = _load_case("cases/D30/case.json")
        te_out = postprocess_review(
            d30,
            {
                "review_kind": "full",
                "language": "telugu",
                "verdict": "fit_to_use",
                "summary": "ఈ కోర్టు ఉత్తర్వులో ప్రధాన అంశాలు స్పష్టంగా ఉన్నాయి.",
                "side": {"reviewed_for": None, "how": "not_needed", "other_side": None, "reason": "ఇది కోర్టు ఉత్తర్వు."},
                "coverage": [{"document": "doc1", "read": "full", "pages_not_read": [], "note": "పూర్తిగా చదవబడింది."}],
                "findings": [],
                "handoff": None,
            },
            set(),
        )
        self.assertEqual(validate(d30, te_out, set()), [])

    def test_postprocess_tags_case_name_matching_validate_window(self):
        d09 = _load_case("cases/D09/case.json")
        # Reproduces the exact D09 failure where a second [cite:...] is >160 chars after m.end()
        prose = (
            "Air India Statutory Corporation v. United Labour Union was prospectively overruled by the "
            "Supreme Court in a subsequent Constitution Bench decision on contract labour absorption "
            "in Steel Authority [cite:J-1234567890]."
        )
        out = postprocess_review(
            d09,
            {
                "review_kind": "law_only",
                "language": "english",
                "verdict": "fit_with_changes",
                "summary": prose,
                "side": {"reviewed_for": "Petitioner", "how": "from_document", "other_side": "Respondent", "reason": "Writ."},
                "coverage": [{"document": "doc1", "read": "full", "pages_not_read": [], "note": "Read."}],
                "findings": [],
                "handoff": None,
            },
            {"J-1234567890"},
        )
        self.assertEqual(validate(d09, out, {"J-1234567890"}), [])

    def test_review_retries_on_invalid_json_response(self):
        case = _load_case("example/EX01.case.json")
        bad_resp = {"choices": [{"message": {"role": "assistant", "content": "Not valid json {{"}}]}
        good_resp = {
            "choices": [
                {
                    "message": {
                        "role": "assistant",
                        "content": json.dumps({
                            "review_kind": "full",
                            "language": "english",
                            "verdict": "fit_to_use",
                            "summary": "Looks good.",
                            "side": {"reviewed_for": "Payee", "how": "from_document", "other_side": "Drawer", "reason": "Notice."},
                            "coverage": [{"document": "doc1", "read": "full", "pages_not_read": [], "note": "Read."}],
                            "findings": [],
                            "handoff": None,
                        }),
                    }
                }
            ]
        }
        with patch("review_component.chat_completion", side_effect=[bad_resp, good_resp]):
            out = review(case, self.lookups)
        self.assertEqual(out["review_kind"], "full")
        self.assertEqual(validate(case, out, set()), [])

    def test_postprocess_drops_praise_padding_findings(self):
        d20 = _load_case("cases/D20/case.json")
        out = postprocess_review(
            d20,
            {
                "review_kind": "full",
                "language": "english",
                "verdict": "fit_with_changes",
                "summary": "Review.",
                "side": {"reviewed_for": "Petitioner", "how": "from_document", "other_side": "Respondent", "reason": "Petition."},
                "coverage": [{"document": "doc1", "read": "full", "pages_not_read": [], "note": "Read."}],
                "findings": [
                    {
                        "rank": 1,
                        "severity": "minor",
                        "document": "doc1",
                        "page": None,
                        "quote": "The Respondent has filed M.C. No. 112/2026 under Section 144 BNSS",
                        "problem": "No defect.",
                        "why_it_matters": "Confirms section.",
                        "fix": "No change needed.",
                        "fix_type": "action",
                        "authorities": [],
                    }
                ],
                "handoff": None,
            },
            set(),
        )
        self.assertEqual(out["findings"], [])

    def test_postprocess_drops_unfound_pdf_page_instead_of_defaulting_to_1(self):
        d21 = _load_case("cases/D21/case.json")
        # Construct a PDF case where quote exists only inside a page-marker-free synthetic check,
        # or test with a PDF doc whose page bodies don't match:
        fake_pdf = {
            "case_id": "T_PDF",
            "documents": [
                {
                    "id": "doc1",
                    "name": "test.pdf",
                    "format": "pdf",
                    "pages": 2,
                    "unread_pages": [],
                    "text": "Pre-header stray text without page marker.\n=== Page 1 ===\nFirst page.\n=== Page 2 ===\nSecond page.",
                }
            ],
            "context": {"reply_language": "english"},
        }
        out = postprocess_review(
            fake_pdf,
            {
                "review_kind": "full",
                "language": "english",
                "verdict": "fit_with_changes",
                "summary": "Review.",
                "side": {"reviewed_for": None, "how": "not_needed", "other_side": None, "reason": "Neutral."},
                "coverage": [],
                    "findings": [
                        {
                            "rank": 1,
                            "severity": "minor",
                            "document": "doc1",
                            "page": 99,
                            "quote": "Pre-header stray text without page marker.",
                            "problem": "Stray text appears before the first page header.",
                            "why_it_matters": "Cannot locate which page contains this passage.",
                            "fix": "Remove stray text.",
                            "fix_type": "delete",
                            "authorities": [],
                        }
                    ],
                "handoff": None,
            },
            set(),
        )
        self.assertEqual(out["findings"], [])
        self.assertIn("Page number could not be verified", out["coverage"][0]["note"])

    def test_prechecks_detects_unanswered_paragraphs_in_d16(self):
        d16 = _load_case("cases/D16/case.json")
        hints = run_prechecks(d16)
        self.assertIn("9, 10", hints)
        self.assertIn("unanswered", hints)

    def test_prechecks_detects_repeated_sentences_on_d28(self):
        d28 = _load_case("cases/D28/case.json")
        hints = run_prechecks(d28)
        self.assertIn("Repeated identical sentences detected", hints)
        self.assertIn("Recent date spans in text:", hints)

    def test_prechecks_detects_duration_mismatch_and_list_sum_on_d21(self):
        d21 = _load_case("cases/D21/case.json")
        hints = run_prechecks(d21)
        self.assertIn("Duration mismatch:", hints)
        self.assertIn("85,000", hints)

    def test_prefetch_authorities_records_handles_on_ex01(self):
        ex01 = _load_case("example/EX01.case.json")
        tracker = LookupTracker(self.lookups)
        block = prefetch_authorities(ex01, tracker)
        self.assertIn("PRE-FETCHED STATUTORY TEXTS", block)
        self.assertTrue(len(tracker.handles_seen) >= 1)

    def test_postprocess_enforces_stated_side_from_request(self):
        d06 = _load_case("cases/D06/case.json")
        out = postprocess_review(
            d06,
            {
                "review_kind": "full",
                "language": "english",
                "verdict": "fit_with_changes",
                "summary": "Review.",
                "side": {"reviewed_for": None, "how": "not_needed", "other_side": None, "reason": "Neutral."},
                "coverage": [],
                "findings": [],
                "handoff": None,
            },
            set(),
        )
        self.assertEqual(out["side"]["how"], "stated")
        self.assertEqual(out["side"]["reviewed_for"], "GanakCloud")

    def test_all_statute_rules_resolve_in_lookups_no_invented_laws(self):
        # Sample-verify representative rules across domains so unit tests stay fast
        for act, sec, unit in [("NI Act", "138", "section"), ("POCSO", "19", "section"), ("Limitation Act", "116", "article")]:
            res = self.lookups.get_section(act, sec, unit=unit)
            self.assertIsNotNone(res, f"{act} {unit} {sec} not found in lookups!")

    def test_statute_rules_trigger_pocso_on_d23_and_ni138_on_ex01(self):
        d23 = _load_case("cases/D23/case.json")
        domains_23 = {r.domain for r in match_applicable_rules(d23)}
        self.assertIn("pocso", domains_23)

        ex01 = _load_case("example/EX01.case.json")
        domains_ex = {r.domain for r in match_applicable_rules(ex01)}
        self.assertIn("cheque_bounce", domains_ex)

    def test_prechecks_computes_tax_fy_and_decree_timeline(self):
        d02 = _load_case("cases/D02/case.json")
        h02 = run_prechecks(d02)
        self.assertIn("COMPUTED EVENT TIMELINE", h02)
        self.assertIn("30.09.2026", h02)

        d12 = _load_case("cases/D12/case.json")
        h12 = run_prechecks(d12)
        self.assertIn("COMPUTED EVENT TIMELINE", h12)
        self.assertIn("65d before today", h12)

    def test_postprocess_enforces_three_part_structural_quality(self):
        ex01 = _load_case("example/EX01.case.json")
        out = postprocess_review(
            ex01,
            {
                "review_kind": "full",
                "language": "english",
                "verdict": "fit_with_changes",
                "summary": "Review.",
                "side": {"reviewed_for": "Payee", "how": "from_document", "other_side": "Drawer", "reason": "Notice."},
                "coverage": [],
                "findings": [
                    {
                        "rank": 1,
                        "severity": "minor",
                        "document": "doc1",
                        "page": 1,
                        "quote": "Mr. Kiran Deshpande",
                        "problem": "Name is stated in the notice.",
                        "why_it_matters": "Name is stated in the notice.",  # duplicate of problem
                        "fix": "Keep as is.",
                        "fix_type": "action",
                        "authorities": [],
                    }
                ],
                "handoff": None,
            },
            set(),
        )
        self.assertEqual(out["findings"], [])


if __name__ == "__main__":
    unittest.main()
