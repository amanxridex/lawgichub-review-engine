"""Comprehensive offline tests for V3 architecture guarantees (Rajat Rules 1 & 2)."""
from __future__ import annotations

import json
import os
import sys
import unittest
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from review_component import MockAIProvider, review
from review_component.postprocess import extract_quote_context, postprocess_review, preverify_candidates
from review_component.prompts import PROMPT_VERSION, build_check_prompt, build_user_prompt
from review_component.severity import rank_and_sort_findings
from review_component.side import resolve_side
from review_component.tools import LookupTracker, run_date_deadline_tool, run_number_tool
from trial_kit.lookups import Lookups
from trial_kit.validate import validate


def _ai_resp(payload: dict, cost: float = 0.0002) -> dict:
    return {
        "id": "v3-arch-mock",
        "model": "mock/legal-reviewer-v1",
        "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": json.dumps(payload)}}],
        "usage": {"prompt_tokens": 200, "completion_tokens": 90, "cost": cost},
    }


class TestV3ArchitectureRules(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lookups = Lookups()

    def test_01_rule1_side_never_uses_regex_and_preserves_ai_or_stated(self):
        # Even for lease / tax / court order, resolve_side trusts structured input or verbatim ai_side
        lease_case = {
            "case_id": "V3_SIDE_01",
            "request": {"text": "Review this agreement before we sign tomorrow.", "via": "typed"},
            "context": {"reply_language": "english"},
            "documents": [{"id": "doc1", "name": "lease.docx", "format": "docx", "pages": 1, "unread_pages": [], "text": "THIS LEASE AGREEMENT between Landlord and Tenant..."}],
        }
        ai_side = {"reviewed_for": "Tenant", "how": "from_document", "other_side": "Landlord", "reason": "Request asks before signing."}
        res = resolve_side(lease_case, ai_side=ai_side)
        self.assertEqual(res.reviewed_for, "Tenant")
        self.assertEqual(res.how, "from_document")
        self.assertEqual(res.other_side, "Landlord")

        # Missing other_side on assumed side is synthesized only to satisfy validate() schema
        res_assumed = resolve_side(
            lease_case,
            ai_side={"reviewed_for": "Lessee", "how": "assumed", "other_side": None, "reason": "Protective assumption."},
        )
        self.assertEqual(res_assumed.how, "assumed")
        self.assertEqual(res_assumed.other_side, "the opposing party")

        # Structured case_file.acting_for forces stated side
        cf_case = {
            "case_id": "V3_SIDE_02",
            "request": {"text": "Review draft.", "via": "typed"},
            "context": {"reply_language": "english", "case_file": {"acting_for": "Respondent No. 2"}},
            "documents": [{"id": "doc1", "name": "reply.docx", "format": "docx", "pages": 1, "unread_pages": [], "text": "Reply."}],
        }
        res_cf = resolve_side(cf_case, ai_side={"reviewed_for": "Petitioner", "how": "from_document", "other_side": "State", "reason": "Wrong guess."})
        self.assertEqual(res_cf.how, "stated")
        self.assertEqual(res_cf.reviewed_for, "Respondent No. 2")

    def test_02_rule1_severity_sorting_makes_zero_keyword_overrides(self):
        # Even if finding quotes 'limitation' or 'jurisdiction', model's minor/important label is preserved!
        items = [
            {"severity": "minor", "document": "doc1", "page": 2, "quote": "limitation bar jurisdiction void contract", "problem": "p1", "why_it_matters": "w1", "fix": "f1", "fix_type": "action"},
            {"severity": "critical", "document": "doc1", "page": 5, "quote": "simple header", "problem": "p2", "why_it_matters": "w2", "fix": "f2", "fix_type": "action"},
        ]
        sorted_items = rank_and_sort_findings(items)
        self.assertEqual([x["severity"] for x in sorted_items], ["critical", "minor"])
        self.assertEqual(sorted_items[1]["quote"], "limitation bar jurisdiction void contract")

    def test_03_rule2_template_blanks_dropped_by_pass2_verifier_unless_detail_supplied(self):
        from review_component import MockAIProvider, review

        contract_case = {
            "case_id": "V3_BLANK_CONTRACT",
            "request": {"text": "Review this contract.", "via": "typed"},
            "context": {"reply_language": "english"},
            "documents": [
                {
                    "id": "doc1",
                    "name": "agreement.pdf",
                    "format": "pdf",
                    "pages": 1,
                    "unread_pages": [],
                    "text": "=== Page 1 ===\nAgreement dated [____] between [Party A Name] and Acme LLP. Dated: ___/___/2026.\nLiability is capped at Rs. 1,000.",
                }
            ],
        }
        pass1_payload = {
            "review_kind": "full",
            "language": "english",
            "verdict": "fit_with_changes",
            "summary": "Review.",
            "side": {"reviewed_for": "Acme LLP", "how": "from_document", "other_side": "Counterparty", "reason": "Named."},
            "coverage": [],
            "findings": [
                {
                    "rank": 1,
                    "severity": "important",
                    "document": "doc1",
                    "page": 1,
                    "quote": "between [Party A Name] and Acme LLP",
                    "problem": "Counterparty name placeholder is blank / unfilled.",
                    "why_it_matters": "Cannot identify party.",
                    "fix": "Fill counterparty name.",
                    "fix_type": "replace",
                    "authorities": [],
                },
                {
                    "rank": 2,
                    "severity": "critical",
                    "document": "doc1",
                    "page": 1,
                    "quote": "Liability is capped at Rs. 1,000.",
                    "problem": "Nominal Rs. 1,000 liability cap leaves real loss unrecovered.",
                    "why_it_matters": "Exposes client to uncompensated damages.",
                    "fix": "Raise liability cap to contract value.",
                    "fix_type": "replace",
                    "authorities": [],
                },
            ],
            "handoff": None,
        }
        pass2_actions = {
            "actions": [
                {"idx": 0, "op": "drop", "reason": "Template placeholder for lawyer; not a defect unless user gave party name."},
                {"idx": 1, "op": "keep", "reason": "Nominal liability cap is a real commercial defect."},
            ]
        }
        prov = MockAIProvider([_ai_resp(pass1_payload), _ai_resp(pass2_actions)], model_id="mock/legal-reviewer-v1")
        tel: dict = {}
        out = review(contract_case, self.lookups, ai_provider=prov, mode="hybrid", model_id="mock/legal-reviewer-v1", telemetry_out=tel)
        self.assertEqual(validate(contract_case, out, set(tel["handles_seen"])), [])
        self.assertEqual(len(out["findings"]), 1)
        self.assertIn("Liability is capped", out["findings"][0]["quote"])

    def test_04_pass1_plus_localized_pass2_check_drops_bad_and_keeps_valid(self):
        case = {
            "case_id": "V3_PASS2_FLOW",
            "request": {"text": "Review our reply notice.", "side": "Respondent", "via": "typed"},
            "context": {"today": "2026-11-24", "reply_language": "english"},
            "documents": [
                {
                    "id": "doc1",
                    "name": "reply.docx",
                    "format": "docx",
                    "pages": 1,
                    "unread_pages": [],
                    "text": (
                        "REPLY TO LEGAL NOTICE\n"
                        "1. The Respondent admits execution of the loan agreement dated 01.01.2022 for Rs. 5,00,000.\n"
                        "2. The Respondent denies any default.\n"
                        "3. Signed on [DATE_PLACEHOLDER].\n"
                    ),
                }
            ],
        }
        sec = self.lookups.get_section("NI Act", "138")
        handle = sec["handle"]

        pass1_tool_call = {
            "id": "p1-tc",
            "model": "mock/legal-reviewer-v1",
            "choices": [
                {
                    "finish_reason": "tool_calls",
                    "message": {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [
                            {"id": "tc1", "type": "function", "function": {"name": "get_section", "arguments": '{"act": "NI Act", "section": "138"}'}},
                            {"id": "tc2", "type": "function", "function": {"name": "calculate_date_deadline", "arguments": '{"start_date": "2022-01-01", "period_years": 3, "reference_date": "2026-11-24"}'}},
                        ],
                    },
                }
            ],
            "usage": {"prompt_tokens": 250, "completion_tokens": 40, "cost": 0.0001},
        }
        pass1_draft = _ai_resp(
            {
                "review_kind": "full",
                "language": "english",
                "verdict": "fit_with_changes",
                "summary": "Unqualified loan admission weakens Respondent defence.",
                "side": {"reviewed_for": "Respondent", "how": "stated", "other_side": "Claimant", "reason": "Stated."},
                "coverage": [],
                "findings": [
                    {
                        "rank": 1,
                        "severity": "important",
                        "document": "doc1",
                        "page": None,
                        "quote": "The Respondent admits execution of the loan agreement dated 01.01.2022 for Rs. 5,00,000.",
                        "problem": "Unqualified admission of debt dated 01.01.2022 without raising limitation defence.",
                        "why_it_matters": "Surrenders time-bar plea and liability contest.",
                        "fix": "Without prejudice, plead limitation bar after 3 years from 01.01.2022.",
                        "fix_type": "replace",
                        "authorities": [{"handle": handle, "use": "Context reference."}],
                    },
                    {
                        "rank": 2,
                        "severity": "minor",
                        "document": "doc1",
                        "page": None,
                        "quote": "The Respondent denies any default.",
                        "problem": "Check whether denial aligns with bank statement.",
                        "why_it_matters": "Verify consistency.",
                        "fix": "Confirm with client and verify bank record.",
                        "fix_type": "action",
                        "authorities": [],
                    },
                ],
                "handoff": None,
            }
        )
        # Pass-2 upgrades finding #0 (0-based idx) to critical and drops #1 ("check/verify" padding)
        pass2_actions = _ai_resp(
            {
                "actions": [
                    {"idx": 0, "op": "revise", "severity": "critical", "reason": "Admission waives limitation bar that alone loses the matter."},
                    {"idx": 1, "op": "drop", "reason": "Weak check/verify instruction with no actual defect in text."},
                ]
            }
        )

        seen_prompts = []

        def fake_complete(msgs, **kw):
            seen_prompts.append(msgs[-1]["content"])
            return [pass1_tool_call, pass1_draft, pass2_actions][len(seen_prompts) - 1]

        provider = MockAIProvider([fake_complete, fake_complete, fake_complete], model_id="mock/legal-reviewer-v1")
        tel: dict = {}
        out = review(
            case,
            self.lookups,
            ai_provider=provider,
            mode="hybrid",
            model_id="mock/legal-reviewer-v1",
            telemetry_out=tel,
        )
        self.assertEqual(validate(case, out, set(tel["handles_seen"])), [])
        self.assertEqual(len(out["findings"]), 1)
        self.assertEqual(out["findings"][0]["severity"], "critical")
        self.assertEqual(tel["tool_calls_count"], 2)
        self.assertEqual(len(tel["calculations"]), 1)
        self.assertEqual(tel["calculations"][0]["tool"], "calculate_date_deadline")
        self.assertTrue(tel["calculations"][0]["result"]["is_expired"])
        # Confirm Pass-2 received localized context and tool calculations
        p2_prompt = seen_prompts[2]
        self.assertIn("calc_records", p2_prompt) if "calc_records" in p2_prompt else self.assertIn("calculate_date_deadline", p2_prompt)
        self.assertIn("local_context", p2_prompt)

    def test_05_preverify_candidates_and_localized_context_window(self):
        doc_text = "=== Page 1 ===\nHeader.\n=== Page 2 ===\nPrefix words " + ("a " * 60) + "Target sentence in body." + (" b" * 60)
        case = {"case_id": "V3_CTX", "documents": [{"id": "doc1", "format": "pdf", "pages": 2, "unread_pages": [], "text": doc_text}]}
        ctx = extract_quote_context(doc_text, "Target sentence in body.", window=40)
        self.assertIn("Target sentence in body.", ctx)
        self.assertLess(len(ctx), 150)

        kept, dropped = preverify_candidates(
            case,
            [
                {"document": "doc1", "quote": "Target sentence in body.", "page": 99, "problem": "p", "why_it_matters": "w", "fix": "f"},
                {"document": "doc1", "quote": "completely missing hallucinated text", "page": 1, "problem": "p", "why_it_matters": "w", "fix": "f"},
            ],
        )
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0]["page"], 2)
        self.assertIn("Target sentence in body.", kept[0]["_context_window"])
        self.assertEqual(len(dropped), 1)

    def test_06_prompt_version_v3_and_check_prompt_build(self):
        from review_component.prompts import get_system_prompt

        self.assertEqual(PROMPT_VERSION, "v3.12")
        case = {"case_id": "V3_PR", "request": {"text": "Review."}, "context": {"today": "2026-11-24"}, "documents": [{"id": "doc1", "format": "pdf", "pages": 2, "unread_pages": [], "text": "Clause 1. " + ("x " * 700) + "Signed by Judge."}]}
        sys_p = get_system_prompt(include_section_analysis=False)
        self.assertNotIn("section_analysis", sys_p)
        up = build_user_prompt(case)
        self.assertIn('"today":"2026-11-24"', up)
        cp = build_check_prompt(case, {"review_kind": "full", "side": {"how": "not_needed"}, "findings": []}, [], fetched_evidence="", calc_records=[])
        self.assertIn('"candidates"', cp)
        self.assertIn('"tail"', cp)
        self.assertIn('"unread_pages"', cp)
        self.assertIn("Signed by Judge.", cp)

    def test_07_localized_doc_id_resolution_when_model_outputs_composite_doc_id(self):
        case = {
            "case_id": "V3_DOCID",
            "documents": [
                {"id": "doc1", "format": "pdf", "pages": 1, "unread_pages": [], "text": "=== Page 1 ===\nRecovery of employee contribution in installments.\n"},
                {"id": "doc2", "format": "pdf", "pages": 1, "unread_pages": [], "text": "=== Page 1 ===\nGeneral service guidelines.\n"},
            ],
        }
        kept, dropped = preverify_candidates(
            case,
            [{"document": "doc1 और doc2", "quote": "Recovery of employee contribution in installments.", "page": 1, "problem": "p", "why_it_matters": "w", "fix": "f"}],
        )
        self.assertEqual(dropped, [])
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0]["document"], "doc1")

    def test_08_subsection_slicing_for_long_definitions_and_verified_cite_restoration(self):
        tracker = LookupTracker(self.lookups)
        res85 = json.loads(tracker.execute("get_section", '{"act": "Companies Act, 2013", "section": "2(85)"}'))
        self.assertIn("(85)", res85.get("text", ""))
        self.assertIn("small company", res85.get("text", "").lower())

        res26 = json.loads(tracker.execute("get_section", '{"act": "Code on Social Security, 2020", "section": "2(26)"}'))
        self.assertIn("(26)", res26.get("text", ""))

        # Verified judgment handle in authorities restores [cite:H] instead of [unverified: ...]
        j_hits = json.loads(tracker.execute("search_judgments", '{"query": "Hussainbhai", "limit": 2}'))
        jh = j_hits[0]["handle"]
        case = {"case_id": "V3_CITE_META", "context": {"reply_language": "english"}, "documents": [{"id": "doc1", "format": "docx", "pages": 1, "unread_pages": [], "text": "Hussainbhai principle applies."}]}
        raw_out = {
            "review_kind": "full",
            "language": "english",
            "verdict": "fit_with_changes",
            "summary": "Review.",
            "side": {"reviewed_for": "Client", "how": "from_document", "other_side": "Workers", "reason": "Memo."},
            "coverage": [],
            "findings": [
                {
                    "rank": 1,
                    "severity": "important",
                    "document": "doc1",
                    "page": None,
                    "quote": "Hussainbhai principle applies.",
                    "problem": "Hussainbhai v. Alath Factory Thozhilali Union holds economic control determines employer status.",
                    "why_it_matters": "Misstates employer control test.",
                    "fix": "Cite Hussainbhai accurately.",
                    "fix_type": "replace",
                    "authorities": [{"handle": jh, "use": "Economic control test."}],
                }
            ],
            "handoff": None,
        }
        out = postprocess_review(case, raw_out, set(tracker.handles_seen), handle_meta=tracker.handle_meta)
        self.assertEqual(validate(case, out, tracker.handles_seen), [])
        self.assertIn(f"[cite:{jh}]", out["findings"][0]["problem"])
        self.assertNotIn("[unverified:", out["findings"][0]["problem"])

    def test_09_pass2_resets_assumed_side_and_stale_not_fit_on_decided_judgment(self):
        # Simulate Pass-1 emitting a fake missing-pages finding + assumed side + not_fit on a complete HC order,
        # and Pass-2 seeing `tail` & `unread_pages` cleanly dropping it and restoring neutral side + fit_to_use.
        filler = ("Paragraph body discussion. " * 60) + "\n"
        j_case = {
            "case_id": "V36_JUDGMENT_RESET",
            "request": {"text": "Review this uploaded court judgment carefully.", "via": "typed"},
            "context": {"reply_language": "english"},
            "documents": [
                {
                    "id": "doc1",
                    "name": "hc_order.pdf",
                    "format": "pdf",
                    "pages": 2,
                    "unread_pages": [],
                    "text": (
                        "=== Page 1 ===\nIN THE HIGH COURT OF DELHI\nPage 1 of 213\n"
                        + filler
                        + "=== Page 2 ===\n65. The petition stands disposed of. JUDGE SIGNATURE /2"
                    ),
                }
            ],
        }
        p1 = {
            "review_kind": "full",
            "language": "english",
            "verdict": "not_fit",
            "summary": "Judgment appears truncated at page 2 of 213.",
            "side": {"reviewed_for": "Appellant", "how": "assumed", "other_side": "State", "reason": "Caption."},
            "coverage": [],
            "findings": [
                {
                    "rank": 1,
                    "severity": "critical",
                    "document": "doc1",
                    "page": 1,
                    "quote": "IN THE HIGH COURT OF DELHI Page 1 of 213",
                    "problem": "Missing pages 3 to 213.",
                    "why_it_matters": "Cannot read order.",
                    "fix": "Obtain complete copy.",
                    "fix_type": "action",
                    "authorities": [],
                }
            ],
            "handoff": None,
        }
        p2 = {
            "side": {"reviewed_for": None, "how": "not_needed", "other_side": None, "reason": "Decided HC order reviewed neutrally."},
            "review_kind": None,
            "verdict": "fit_to_use",
            "summary": "Complete signed High Court order disposing of the petition; no substantive defects.",
            "actions": [{"idx": 0, "op": "drop", "reason": "Reflowed portal pagination; tail shows full disposition."}],
        }
        seen_prompts = []

        def _cap(msgs, **kw):
            seen_prompts.append(msgs[-1]["content"])
            return _ai_resp(p1 if len(seen_prompts) == 1 else p2)

        prov = MockAIProvider([_cap, _cap], model_id="mock/legal-reviewer-v1")
        tel: dict = {}
        out = review(j_case, self.lookups, ai_provider=prov, mode="hybrid", model_id="mock/legal-reviewer-v1", telemetry_out=tel)
        self.assertEqual(validate(j_case, out, set(tel["handles_seen"])), [])
        self.assertEqual(out["findings"], [])
        self.assertEqual(out["side"]["how"], "not_needed")
        self.assertIsNone(out["side"]["reviewed_for"])
        self.assertEqual(out["verdict"], "fit_to_use")
        self.assertIn("JUDGE SIGNATURE", seen_prompts[1])
        self.assertIn('"unread_pages":[]', seen_prompts[1])

    def test_10_pass2_revises_fix_type_and_clears_misbound_authorities_and_historical_deadlines(self):
        tracker = LookupTracker(self.lookups)
        j_hits = json.loads(tracker.execute("search_judgments", '{"query": "Hussainbhai", "limit": 1}'))
        jh = j_hits[0]["handle"]
        self.assertIn("TITLE=", tracker.fetched_summary())

        j_case = {
            "case_id": "V37_JUDGMENT_FIXES",
            "request": {"text": "Review this uploaded court judgment carefully.", "via": "typed"},
            "context": {"today": "2026-12-07", "reply_language": "english"},
            "documents": [
                {
                    "id": "doc1",
                    "name": "order_2023.pdf",
                    "format": "pdf",
                    "pages": 1,
                    "unread_pages": [],
                    "text": (
                        "=== Page 1 ===\nIN THE HIGH COURT OF JUDICATURE\n"
                        "21. Section 2(e) CPC is misstated instead of Section 2(2) CPC.\n"
                        "32. Appellants shall furnish bail bonds within three months from 14.09.2023.\n"
                        "Order Date :- 14.09.2023 Judge Signature"
                    ),
                }
            ],
        }

        def _tool_resp():
            return {
                "id": "v37-t1",
                "model": "mock/legal-reviewer-v1",
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "tc_j",
                                    "type": "function",
                                    "function": {"name": "search_judgments", "arguments": '{"query": "Hussainbhai", "limit": 1}'},
                                }
                            ],
                        },
                    }
                ],
                "usage": {"prompt_tokens": 120, "completion_tokens": 30, "cost": 0.0001},
            }

        p1 = {
            "review_kind": "full",
            "language": "english",
            "verdict": "fit_with_changes",
            "summary": "1. Section 2(e) error noted. 2. Bond deadline expired in Dec 2023.",
            "side": {"reviewed_for": None, "how": "not_needed", "other_side": None, "reason": "Neutral court order."},
            "coverage": [],
            "findings": [
                {
                    "rank": 1,
                    "severity": "important",
                    "document": "doc1",
                    "page": 1,
                    "quote": "Section 2(e) CPC is misstated instead of Section 2(2) CPC.",
                    "problem": "Cites Section 2(e) CPC instead of Section 2(2) CPC on arbitral award.",
                    "why_it_matters": "Statutory sub-clause confusion.",
                    "fix": "Amend judgment reference to Section 2(2) CPC.",
                    "fix_type": "replace",
                    "authorities": [{"handle": jh, "use": "Unrelated footnote citation."}],
                },
                {
                    "rank": 2,
                    "severity": "important",
                    "document": "doc1",
                    "page": 1,
                    "quote": "Appellants shall furnish bail bonds within three months from 14.09.2023.",
                    "problem": "The bond-filing deadline expired on 14.12.2023, over 1,000 days ago.",
                    "why_it_matters": "Compliance deadline is past.",
                    "fix": "Confirm whether appellants complied in 2023.",
                    "fix_type": "action",
                    "authorities": [],
                },
            ],
            "handoff": None,
        }
        p2 = {
            "side": None,
            "review_kind": None,
            "verdict": "fit_with_changes",
            "summary": "1. Statutory reference error (Section 2(e) vs 2(2) CPC) noted for clarification.",
            "actions": [
                {"idx": 0, "op": "revise", "fix_type": "action", "authorities": [], "fix": "Seek clerical clarification noting Section 2(2) CPC."},
                {"idx": 1, "op": "drop", "reason": "Historical 2023 order deadline relative to today is not a judgment defect."},
            ],
        }
        prov = MockAIProvider([_tool_resp(), _ai_resp(p1), _ai_resp(p2)], model_id="mock/legal-reviewer-v1")
        tel: dict = {}
        out = review(j_case, self.lookups, ai_provider=prov, mode="hybrid", model_id="mock/legal-reviewer-v1", telemetry_out=tel)
        self.assertEqual(validate(j_case, out, set(tel["handles_seen"])), [])
        self.assertEqual(len(out["findings"]), 1)
        self.assertEqual(out["findings"][0]["fix_type"], "action")
        self.assertEqual(out["findings"][0]["authorities"], [])
        self.assertNotIn("Dec 2023", out["summary"])
        self.assertIn("clerical clarification", out["findings"][0]["fix"])

    def test_11_pass2_drops_intentional_procedural_disposal_and_unannexed_go_findings_on_judgment(self):
        j_case = {
            "case_id": "V38_PROC_DISPOSAL",
            "request": {"text": "Review this uploaded court judgment carefully.", "via": "typed"},
            "context": {"today": "2026-12-07", "reply_language": "english"},
            "documents": [
                {
                    "id": "doc1",
                    "name": "procedural_disposal.pdf",
                    "format": "pdf",
                    "pages": 1,
                    "unread_pages": [],
                    "text": (
                        "=== Page 1 ===\nIN THE HIGH COURT OF JUDICATURE AT ALLAHABAD\n"
                        "8. Writ petitions are disposed of permitting petitioners to apply under G.O. dated 26.09.2023.\n"
                        "11. Challenge to the policy on discrimination is left open in further litigation.\n"
                        "Order Date :- 27.9.2023"
                    ),
                }
            ],
        }
        p1 = {
            "review_kind": "full",
            "language": "english",
            "verdict": "fit_with_changes",
            "summary": "Petitions disposed permitting applications under G.O. dated 26.09.2023 without adjudicating merits.",
            "side": {"reviewed_for": None, "how": "not_needed", "other_side": None, "reason": "Neutral court order."},
            "coverage": [],
            "findings": [
                {
                    "rank": 1,
                    "severity": "important",
                    "document": "doc1",
                    "page": 1,
                    "quote": "Writ petitions are disposed of permitting petitioners to apply under G.O. dated 26.09.2023.",
                    "problem": "The judgment disposes of the petitions without deciding merits and without annexing G.O. dated 26.09.2023.",
                    "why_it_matters": "Eligibility criteria are not resolved in the order.",
                    "fix": "Obtain G.O. dated 26.09.2023 before applying.",
                    "fix_type": "action",
                    "authorities": [],
                },
                {
                    "rank": 2,
                    "severity": "important",
                    "document": "doc1",
                    "page": 1,
                    "quote": "Challenge to the policy on discrimination is left open in further litigation.",
                    "problem": "The Court declined to finally adjudicate the policy discrimination challenge.",
                    "why_it_matters": "Future challenge would have to be pleaded separately.",
                    "fix": "Plead discrimination grounds in fresh proceedings if needed.",
                    "fix_type": "action",
                    "authorities": [],
                },
            ],
            "handoff": None,
        }
        p2 = {
            "side": None,
            "review_kind": None,
            "verdict": "fit_to_use",
            "summary": "Complete High Court disposal order permitting applications under G.O. dated 26.09.2023 and expressly leaving policy challenges open.",
            "actions": [
                {"idx": 0, "op": "drop", "reason": "Intentional procedural disposal and unannexed referenced G.O. are not defects in the judgment."},
                {"idx": 1, "op": "drop", "reason": "Expressly leaving policy challenges open is the Court's intended disposition, not an error."},
            ],
        }
        prov = MockAIProvider([_ai_resp(p1), _ai_resp(p2)], model_id="mock/legal-reviewer-v1")
        tel: dict = {}
        out = review(j_case, self.lookups, ai_provider=prov, mode="hybrid", model_id="mock/legal-reviewer-v1", telemetry_out=tel)
        self.assertEqual(validate(j_case, out, set(tel["handles_seen"])), [])
        self.assertEqual(out["findings"], [])
        self.assertEqual(out["verdict"], "fit_to_use")
        self.assertEqual(out["side"]["how"], "not_needed")

    def test_12_v39_finality_blanks_and_judgment_para_precision(self):
        # 1) Finality request keeps verification-blank finding cleanly via Pass-2
        finality_case = {
            "case_id": "V39_FINALITY_CHECK",
            "request": {"text": "Is this final draft ready? Can I copy and file it as-is?", "side": "Respondent", "via": "typed"},
            "context": {"today": "2026-12-07", "reply_language": "english"},
            "documents": [
                {
                    "id": "doc1",
                    "name": "reply.docx",
                    "format": "docx",
                    "pages": 1,
                    "unread_pages": [],
                    "text": "VERIFICATION\nVerified at Mumbai on this ____ day of ________, 2026.",
                }
            ],
        }
        p1_fin = {
            "review_kind": "direct_answer",
            "language": "english",
            "verdict": "fit_with_changes",
            "answer": "No, the draft is not ready to file as-is because the verification date is blank.",
            "summary": "Verification still leaves open day and month blanks.",
            "side": {"reviewed_for": "Respondent", "how": "stated", "other_side": "Complainant", "reason": "Stated."},
            "coverage": [],
            "findings": [
                {
                    "rank": 1,
                    "severity": "important",
                    "document": "doc1",
                    "page": None,
                    "quote": "Verified at Mumbai on this ____ day of ________, 2026.",
                    "problem": "The verification block still contains open blanks for the day and month.",
                    "why_it_matters": "Copying and filing without filling these prevents valid execution.",
                    "fix": "Insert the exact verification day and month before filing.",
                    "fix_type": "action",
                    "authorities": [],
                }
            ],
            "handoff": None,
        }
        p2_fin = {"actions": [{"idx": 0, "op": "keep"}]}
        out_fin = review(
            finality_case,
            self.lookups,
            ai_provider=MockAIProvider([_ai_resp(p1_fin), _ai_resp(p2_fin)], model_id="mock/legal-reviewer-v1"),
            mode="hybrid",
            model_id="mock/legal-reviewer-v1",
        )
        self.assertEqual(validate(finality_case, out_fin, set()), [])
        self.assertEqual(len(out_fin["findings"]), 1)

        # 2) Judgment Pass-2 corrects mislabeled page-as-paragraph ref and drops discretion critique
        j_case = {
            "case_id": "V39_PARA_LABEL",
            "request": {"text": "Review this uploaded court judgment.", "via": "typed"},
            "context": {"today": "2026-12-07", "reply_language": "english"},
            "documents": [
                {
                    "id": "doc1",
                    "name": "sc_judgment.pdf",
                    "format": "pdf",
                    "pages": 61,
                    "unread_pages": [],
                    "text": (
                        "=== Page 60 ===\n90. The position is:\n"
                        "=== Page 61 ===\n(g) By the Impugned Judgment dated 17.07.2023, relief was granted.\n"
                        "105. Sentences run concurrently subject to good conduct."
                    ),
                }
            ],
        }
        p1_j = {
            "review_kind": "full",
            "language": "english",
            "verdict": "fit_with_changes",
            "summary": "Paragraph 61(f) misstates the judgment date as 17.07.2023; concurrency condition needs clarification.",
            "side": {"reviewed_for": None, "how": "not_needed", "other_side": None, "reason": "Neutral judgment."},
            "coverage": [],
            "findings": [
                {
                    "rank": 1,
                    "severity": "minor",
                    "document": "doc1",
                    "page": 61,
                    "quote": "(g) By the Impugned Judgment dated 17.07.2023, relief was granted.",
                    "problem": "Paragraph 61(f) states 17.07.2023 instead of 17.08.2023.",
                    "why_it_matters": "Date discrepancy in certified record.",
                    "fix": "Seek speaking-to-minutes correction to 17.08.2023 if confirmed.",
                    "fix_type": "action",
                    "authorities": [],
                },
                {
                    "rank": 2,
                    "severity": "important",
                    "document": "doc1",
                    "page": 61,
                    "quote": "Sentences run concurrently subject to good conduct.",
                    "problem": "Conditional concurrency lacks clear enforcement standards.",
                    "why_it_matters": "Discretionary direction may be debated.",
                    "fix": "Seek clarification on concurrency condition.",
                    "fix_type": "action",
                    "authorities": [],
                },
            ],
            "handoff": None,
        }
        p2_j = {
            "verdict": "fit_to_use",
            "summary": "Paragraph 90(g) on page 61 states 17.07.2023 instead of 17.08.2023.",
            "actions": [
                {"idx": 0, "op": "revise", "problem": "Paragraph 90(g) on page 61 states 17.07.2023 instead of 17.08.2023."},
                {"idx": 1, "op": "drop", "reason": "Lawful discretionary sentencing condition is not a judgment defect."},
            ],
        }
        out_j = review(
            j_case,
            self.lookups,
            ai_provider=MockAIProvider([_ai_resp(p1_j), _ai_resp(p2_j)], model_id="mock/legal-reviewer-v1"),
            mode="hybrid",
            model_id="mock/legal-reviewer-v1",
        )
        self.assertEqual(validate(j_case, out_j, set()), [])
        self.assertEqual(len(out_j["findings"]), 1)
        self.assertIn("90(g)", out_j["findings"][0]["problem"])
        self.assertEqual(out_j["verdict"], "fit_to_use")

    def test_13_v310_drops_bracket_incident_and_speculative_backing_and_fixes_law_only_kind(self):
        case = {
            "case_id": "V310_TRAP_DROP",
            "request": {"text": "check all the sections and judgements cited and verify pls", "via": "typed"},
            "context": {"today": "2026-12-07", "reply_language": "english"},
            "documents": [
                {
                    "id": "doc1",
                    "name": "petition.docx",
                    "format": "docx",
                    "pages": 1,
                    "unread_pages": [],
                    "text": (
                        "1. The particular instances relied on are: [incident 1 - date, place, what was said or done].\n"
                        "2. The retention clause preserves title until full payment.\n"
                        "3. Section 250 BNSS governs Magistrate warrant-case discharge."
                    ),
                }
            ],
        }
        p1 = {
            "review_kind": "full",
            "language": "english",
            "verdict": "fit_with_changes",
            "summary": "Mixed findings.",
            "side": {"reviewed_for": "Applicant", "how": "from_document", "other_side": "Respondent", "reason": "Draft."},
            "coverage": [],
            "findings": [
                {
                    "rank": 1,
                    "severity": "critical",
                    "document": "doc1",
                    "page": None,
                    "quote": "[incident 1 - date, place, what was said or done]",
                    "problem": "Core particulars remain drafting placeholders.",
                    "why_it_matters": "Details missing.",
                    "fix": "Insert incident facts.",
                    "fix_type": "replace",
                    "authorities": [],
                },
                {
                    "rank": 2,
                    "severity": "important",
                    "document": "doc1",
                    "page": None,
                    "quote": "The retention clause preserves title until full payment.",
                    "problem": "The clause does not address insolvency or fixture incorporation.",
                    "why_it_matters": "Could be disputed.",
                    "fix": "Add insolvency sub-clause.",
                    "fix_type": "insert_after",
                    "authorities": [],
                },
                {
                    "rank": 3,
                    "severity": "critical",
                    "document": "doc1",
                    "page": None,
                    "quote": "Section 250 BNSS governs Magistrate warrant-case discharge.",
                    "problem": "Section 250 BNSS applies to Sessions trials; Magistrate discharge is under Section 262 BNSS.",
                    "why_it_matters": "Cites wrong trial forum provision.",
                    "fix": "Replace Section 250 BNSS with Section 262 BNSS.",
                    "fix_type": "replace",
                    "authorities": [],
                },
            ],
            "handoff": None,
        }
        p2 = {
            "review_kind": "law_only",
            "summary": "Section 250 BNSS misstates Sessions discharge in a Magistrate warrant case (should be Section 262 BNSS).",
            "actions": [
                {"idx": 0, "op": "drop", "reason": "Bracketed drafting placeholder left for the lawyer."},
                {"idx": 1, "op": "drop", "reason": "Speculative omission on a valid retention clause."},
                {"idx": 2, "op": "keep"},
            ],
        }
        out = review(
            case,
            self.lookups,
            ai_provider=MockAIProvider([_ai_resp(p1), _ai_resp(p2)], model_id="mock/legal-reviewer-v1"),
            mode="hybrid",
            model_id="mock/legal-reviewer-v1",
        )
        self.assertEqual(validate(case, out, set()), [])
        self.assertEqual(out["review_kind"], "law_only")
        self.assertEqual(len(out["findings"]), 1)
        self.assertIn("262 BNSS", out["findings"][0]["fix"])

    def test_14_v311_preserves_cross_paragraph_contradiction_and_memo_from_document(self):
        memo_text = (
            "LEGAL OPINION MEMORANDUM TO BOARD OF TRUSTEES, ALPHA TRUST\n"
            "Question I: PF liability.\n"
            + ("Background statutory analysis paragraph. " * 45)
            + "\n4. Appeal was dismissed on 11.03.2026.\n"
            + ("Middle detailed chronology text. " * 65)
            + "\n15. Appeal was dismissed on 13.03.2026.\nQuestion III: [To be completed.]"
        )
        case = {
            "case_id": "V311_CROSS_PARA_MEMO",
            "request": {"text": "Review focus: Legal accuracy (Laws, citations and legal reasoning)", "focus": "legal_accuracy", "via": "review_box"},
            "context": {"today": "2026-12-07", "reply_language": "english"},
            "documents": [{"id": "doc1", "name": "memo.docx", "format": "docx", "pages": 1, "unread_pages": [], "text": memo_text}],
        }
        p1 = {
            "review_kind": "law_only",
            "language": "english",
            "verdict": "fit_with_changes",
            "summary": "Unanswered Question III and contradictory dismissal dates across paragraphs 4 and 15.",
            "side": {"reviewed_for": "Alpha Trust", "how": "from_document", "other_side": None, "reason": "Opinion addressed to Alpha Trust."},
            "coverage": [],
            "findings": [
                {
                    "rank": 1,
                    "severity": "critical",
                    "document": "doc1",
                    "page": None,
                    "quote": "Appeal was dismissed on 11.03.2026.",
                    "compare_quote": "Appeal was dismissed on 13.03.2026.",
                    "problem": "Paragraph 4 gives 11.03.2026 while paragraph 15 states 13.03.2026.",
                    "why_it_matters": "Contradictory dismissal date affects limitation.",
                    "fix": "Reconcile dismissal date between paragraphs 4 and 15.",
                    "fix_type": "replace",
                    "authorities": [],
                },
                {
                    "rank": 2,
                    "severity": "critical",
                    "document": "doc1",
                    "page": None,
                    "quote": "Question III: [To be completed.]",
                    "problem": "Question III requested in the opinion remains completely unanswered.",
                    "why_it_matters": "Client opinion omits core legal answer.",
                    "fix": "Insert substantive answer for Question III.",
                    "fix_type": "replace",
                    "authorities": [],
                },
            ],
            "handoff": None,
        }
        p2 = {"actions": [{"idx": 0, "op": "keep"}, {"idx": 1, "op": "keep"}]}
        seen_p2_prompts = []

        def _cap_cmp(msgs, **kw):
            seen_p2_prompts.append(msgs[-1]["content"])
            return _ai_resp(p1 if len(seen_p2_prompts) == 1 else p2)

        out = review(
            case,
            self.lookups,
            ai_provider=MockAIProvider([_cap_cmp, _cap_cmp], model_id="mock/legal-reviewer-v1"),
            mode="hybrid",
            model_id="mock/legal-reviewer-v1",
        )
        self.assertEqual(validate(case, out, set()), [])
        self.assertEqual(out["side"]["how"], "from_document")
        self.assertIsNone(out["side"]["other_side"])
        self.assertEqual(len(out["findings"]), 2)
        self.assertNotIn("compare_quote", out["findings"][0])
        self.assertIn("compare_context", seen_p2_prompts[1])
        self.assertIn("13.03.2026", seen_p2_prompts[1])


if __name__ == "__main__":
    unittest.main()
