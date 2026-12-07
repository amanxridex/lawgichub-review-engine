"""Offline unit and mock tests for review_component (zero OpenRouter network calls)."""
from __future__ import annotations

import json
import os
import unittest
from unittest.mock import patch

from review_component import review
from review_component.postprocess import extract_json_object, postprocess_review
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

    def test_pass2_drops_template_blank_via_model_verifier(self):
        # Under V3 Rule 1 & Rule 2, Python does not guess meaning via blank regexes; Pass-2 drops placeholders.
        case = _load_case("cases/D05/case.json")
        pass1 = {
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
        pass2 = {"actions": [{"idx": 0, "op": "drop", "reason": "Deliberate template blank for lawyer to fill."}]}
        with patch(
            "review_component.chat_completion",
            side_effect=[
                {"choices": [{"message": {"role": "assistant", "content": json.dumps(pass1)}}]},
                {"choices": [{"message": {"role": "assistant", "content": json.dumps(pass2)}}]},
            ],
        ):
            out = review(case, self.lookups)
        self.assertEqual(out["findings"], [])

    def test_lookup_tracker_resolves_income_tax_2025_and_1961(self):
        tracker = LookupTracker(self.lookups)
        res25 = json.loads(tracker.execute("get_section", '{"act": "Income-tax Act", "section": "275"}'))
        self.assertEqual(res25.get("act"), "Income-tax Act, 2025")
        self.assertIn("handle", res25)
        res61 = json.loads(tracker.execute("get_section", '{"act": "Income-tax Act, 1961", "section": "275"}'))
        self.assertIn("handle", res61)

    def test_postprocess_clean_and_multilingual_marathi_telugu(self):
        clean_case = {
            "case_id": "SYN_CLEAN_01",
            "request": {"text": "Review contract clause.", "via": "typed"},
            "context": {"reply_language": "english"},
            "documents": [
                {
                    "id": "doc1",
                    "name": "clause.docx",
                    "format": "docx",
                    "pages": 1,
                    "unread_pages": [],
                    "text": "The eligibility clause complies with applicable tender guidelines.",
                }
            ],
        }
        clean_out = postprocess_review(
            clean_case,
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
        self.assertEqual(validate(clean_case, clean_out, set()), [])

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

        te_case = {
            "case_id": "SYN_TE_01",
            "request": {"text": "ఈ కోర్టు ఉత్తర్వును సమీక్షించండి.", "via": "typed"},
            "context": {"reply_language": "telugu"},
            "documents": [
                {
                    "id": "doc1",
                    "name": "order_te.docx",
                    "format": "docx",
                    "pages": 1,
                    "unread_pages": [],
                    "text": "హైకోర్టు ఉత్తర్వు తేదీ 01.02.2026.",
                }
            ],
        }
        te_out = postprocess_review(
            te_case,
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
        self.assertEqual(validate(te_case, te_out, set()), [])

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

    def test_postprocess_enforces_stated_side_from_request(self):
        syn_side_case = {
            "case_id": "SYN_STATED_SIDE",
            "request": {"text": "Review NDA.", "side": "GanakCloud", "via": "typed"},
            "context": {"reply_language": "english"},
            "documents": [
                {
                    "id": "doc1",
                    "name": "nda.docx",
                    "format": "docx",
                    "pages": 1,
                    "unread_pages": [],
                    "text": "MUTUAL NDA between GanakCloud and Vendor Corp.",
                }
            ],
        }
        out = postprocess_review(
            syn_side_case,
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

    def test_representative_statutes_resolve_via_lookups_tool(self):
        tracker = LookupTracker(self.lookups)
        for act, sec, unit in [("NI Act", "138", "section"), ("POCSO", "19", "section"), ("Limitation Act", "116", "article")]:
            res = json.loads(tracker.execute("get_section", json.dumps({"act": act, "section": sec, "unit": unit})))
            self.assertIn("handle", res, f"{act} {unit} {sec} failed handle resolution!")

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
