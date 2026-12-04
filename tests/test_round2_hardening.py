"""Round 2 hardening regression suite (fault isolation, limitation math, preconditions, registry, authority)."""
from __future__ import annotations

import json
import os
import sys
import unittest
from datetime import date
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from review_component import MockAIProvider, review, run_deterministic_pipeline
from review_component.authority import AuthorityResolver
from review_component.limitation import (
    LIMITATION_RULES,
    RULE_CAPABILITY_REGISTRY,
    evaluate_deadline,
    get_rule_capabilities,
    get_rule_definition,
)
from review_component.models import CalculationRecord
from review_component.postprocess import postprocess_review
from review_component.tools import LookupTracker
from trial_kit.lookups import Lookups
from trial_kit.validate import validate


def _bail_case_with_det_finding() -> dict:
    """Synthetic bail petition triggering deterministic INTERNAL_BAIL_DECL_CONTRADICTION cleanly."""
    return {
        "case_id": "R2_BAIL_DET",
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


class TestRound2Hardening(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lookups = Lookups()

    # ── Section 2: Deterministic findings surviving AI failures (All 9 scenarios) ──

    def test_01_provider_timeout_preserves_deterministic_findings(self):
        class TimeoutProvider(MockAIProvider):
            def complete(self, *args, **kwargs):
                raise TimeoutError("simulated upstream read timeout")

        case = _bail_case_with_det_finding()
        out = review(case, self.lookups, ai_provider=TimeoutProvider([]))
        self.assertEqual(validate(case, out, set()), [])
        self.assertNotEqual(out["review_kind"], "could_not_review")
        self.assertEqual(len(out["findings"]), 1)
        self.assertEqual(out["findings"][0]["provenance"], "deterministic")
        self.assertTrue(out["metadata"]["partial_review"])
        self.assertEqual(out["metadata"]["ai_status"], "failed")
        self.assertEqual(out["metadata"]["deterministic_status"], "succeeded")

    def test_02_provider_exception_preserves_deterministic_findings(self):
        class BrokenProvider(MockAIProvider):
            def complete(self, *args, **kwargs):
                raise RuntimeError("502 Bad Gateway")

        case = _bail_case_with_det_finding()
        out = review(case, self.lookups, ai_provider=BrokenProvider([]))
        self.assertEqual(validate(case, out, set()), [])
        self.assertEqual(out["review_kind"], "full")
        self.assertEqual(len(out["findings"]), 1)
        self.assertEqual(out["findings"][0]["provenance"], "deterministic")
        self.assertIn("Bad Gateway", out["metadata"]["ai_error"])

    def test_03_invalid_json_from_ai_preserves_deterministic_findings(self):
        bad_json = {"choices": [{"message": {"role": "assistant", "content": "{not valid json"}}]}
        provider = MockAIProvider([bad_json, bad_json])
        case = _bail_case_with_det_finding()
        out = review(case, self.lookups, ai_provider=provider)
        self.assertEqual(validate(case, out, set()), [])
        self.assertEqual(out["review_kind"], "full")
        self.assertEqual(len(out["findings"]), 1)
        self.assertEqual(out["findings"][0]["provenance"], "deterministic")
        self.assertEqual(out["metadata"]["ai_status"], "failed")

    def test_04_empty_ai_response_preserves_deterministic_findings(self):
        provider = MockAIProvider([{"choices": [{"message": {"role": "assistant", "content": ""}}]}])
        case = _bail_case_with_det_finding()
        out = review(case, self.lookups, ai_provider=provider)
        self.assertEqual(validate(case, out, set()), [])
        self.assertEqual(out["review_kind"], "full")
        self.assertEqual(len(out["findings"]), 1)
        self.assertEqual(out["findings"][0]["provenance"], "deterministic")
        self.assertEqual(out["metadata"]["ai_status"], "failed")

    def test_05_ai_could_not_review_preserves_deterministic_findings(self):
        case = _bail_case_with_det_finding()
        cnr = {"review_kind": "could_not_review", "summary": "Insufficient AI quota."}
        # Direct postprocess_review test
        pipe = run_deterministic_pipeline(case, self.lookups)
        out_direct = postprocess_review(case, cnr, set(), deterministic_findings=pipe["det_finding_dicts"])
        self.assertEqual(validate(case, out_direct, set()), [])
        self.assertEqual(out_direct["review_kind"], "full")
        self.assertEqual(len(out_direct["findings"]), 1)
        self.assertEqual(out_direct["findings"][0]["provenance"], "deterministic")
        self.assertTrue(out_direct["metadata"]["partial_review"])
        self.assertEqual(out_direct["metadata"]["ai_status"], "could_not_review")

        # Full review() loop test
        provider = MockAIProvider([{"choices": [{"message": {"role": "assistant", "content": json.dumps(cnr)}}]}])
        out_full = review(case, self.lookups, ai_provider=provider)
        self.assertEqual(out_full["review_kind"], "full")
        self.assertEqual(len(out_full["findings"]), 1)
        self.assertTrue(out_full["metadata"]["partial_review"])

    def test_06_deterministic_plus_disjoint_ai_findings_preserve_distinct_provenance(self):
        case = _bail_case_with_det_finding()
        ai_resp = {
            "review_kind": "full",
            "language": "english",
            "verdict": "fit_with_changes",
            "summary": "Merged review.",
            "side": {"reviewed_for": "Petitioners", "how": "from_document", "other_side": "State", "reason": "Bail."},
            "coverage": [],
            "findings": [
                {
                    "rank": 1,
                    "severity": "important",
                    "document": "doc1",
                    "page": None,
                    "quote": "complainant claims Rs. 50,000 cash without receipt",
                    "problem": "Challenge unsupported cash payment allegation lacking bank trail or receipt.",
                    "why_it_matters": "Absence of documentary proof supports bona fide defence at bail stage.",
                    "fix": "Highlight lack of bank receipt or corroborative record in grounds.",
                    "fix_type": "action",
                    "authorities": [],
                }
            ],
            "handoff": None,
        }
        provider = MockAIProvider([{"choices": [{"message": {"role": "assistant", "content": json.dumps(ai_resp)}}]}])
        out = review(case, self.lookups, ai_provider=provider)
        self.assertEqual(validate(case, out, set()), [])
        self.assertEqual(len(out["findings"]), 2)
        provs = {f["severity"]: f["provenance"] for f in out["findings"]}
        self.assertEqual(provs["critical"], "deterministic")
        self.assertEqual(provs["important"], "ai")

    def test_07_duplicate_deterministic_and_ai_finding_merges_provenance_to_both(self):
        case = _bail_case_with_det_finding()
        ai_dup = {
            "review_kind": "full",
            "language": "english",
            "verdict": "fit_with_changes",
            "summary": "Review.",
            "side": {"reviewed_for": "Petitioners", "how": "from_document", "other_side": "State", "reason": "Bail."},
            "coverage": [],
            "findings": [
                {
                    "rank": 1,
                    "severity": "critical",
                    "document": "doc1",
                    "page": None,
                    "quote": "neither of them has at any time filed an application for bail",
                    "problem": "Declaration falsely denies any prior bail petition whereas paragraph 12 mentions one.",
                    "why_it_matters": "Misleading sworn declaration risks dismissal of bail petition.",
                    "fix": "Disclose the 07.07.2025 bail petition truthfully.",
                    "fix_type": "replace",
                    "authorities": [],
                }
            ],
            "handoff": None,
        }
        provider = MockAIProvider([{"choices": [{"message": {"role": "assistant", "content": json.dumps(ai_dup)}}]}])
        out = review(case, self.lookups, ai_provider=provider)
        self.assertEqual(validate(case, out, set()), [])
        self.assertEqual(len(out["findings"]), 1)
        self.assertEqual(out["findings"][0]["provenance"], "both")

    def test_08_deterministic_failure_allows_ai_success(self):
        case = _bail_case_with_det_finding()
        ai_ok = {
            "review_kind": "full",
            "language": "english",
            "verdict": "fit_with_changes",
            "summary": "AI review succeeded despite deterministic failure.",
            "side": {"reviewed_for": "Petitioners", "how": "from_document", "other_side": "State", "reason": "Bail."},
            "coverage": [],
            "findings": [
                {
                    "rank": 1,
                    "severity": "important",
                    "document": "doc1",
                    "page": None,
                    "quote": "complainant claims Rs. 50,000 cash without receipt",
                    "problem": "Absence of documentary proof for alleged cash payment needs highlighting.",
                    "why_it_matters": "Undocumented cash claims weaken prosecution narrative.",
                    "fix": "Emphasize absence of bank transfer proof.",
                    "fix_type": "action",
                    "authorities": [],
                }
            ],
            "handoff": None,
        }
        provider = MockAIProvider([{"choices": [{"message": {"role": "assistant", "content": json.dumps(ai_ok)}}]}])
        with patch("review_component.run_deterministic_pipeline", side_effect=RuntimeError("det crash")):
            out = review(case, self.lookups, ai_provider=provider)
        self.assertEqual(validate(case, out, set()), [])
        self.assertEqual(out["review_kind"], "full")
        self.assertEqual(len(out["findings"]), 1)
        self.assertEqual(out["findings"][0]["provenance"], "ai")
        self.assertTrue(out["metadata"]["partial_review"])
        self.assertEqual(out["metadata"]["deterministic_status"], "failed")
        self.assertEqual(out["metadata"]["ai_status"], "succeeded")

    def test_09_both_pipelines_failing_returns_truthful_failure(self):
        class BrokenProvider(MockAIProvider):
            def complete(self, *args, **kwargs):
                raise RuntimeError("ai unreachable")

        case = _bail_case_with_det_finding()
        with patch("review_component.run_deterministic_pipeline", side_effect=RuntimeError("det boom")):
            out = review(case, self.lookups, ai_provider=BrokenProvider([]))
        self.assertEqual(validate(case, out, set()), [])
        self.assertEqual(out["review_kind"], "could_not_review")
        self.assertEqual(out["metadata"]["deterministic_status"], "failed")
        self.assertEqual(out["metadata"]["ai_status"], "failed")
        self.assertIn("det boom", out["metadata"]["deterministic_error"])
        self.assertIn("ai unreachable", out["metadata"]["ai_error"])

    # ── Section 3: Limitation Engine extension control flow & uncertainty ──

    def test_10_extension_branch_reachable_and_status_progression_distinct(self):
        rule = get_rule_definition("ARB_34_3")  # 3 calendar months + 30 days outer cap
        trig = date(2026, 1, 15)
        # Base 3-month deadline = 2026-04-15; outer 30-day extension ends 2026-05-15

        within = evaluate_deadline(rule, trig, date(2026, 4, 15))
        self.assertEqual(within.status, "within_limit")
        self.assertFalse(within.is_time_barred)
        self.assertEqual(within.base_deadline, date(2026, 4, 15))
        self.assertEqual(within.extended_deadline, date(2026, 5, 15))

        # Inside 30-day extension window -> MUST hit potentially_extendable (NOT expired, NOT auto-granted!)
        in_ext = evaluate_deadline(rule, trig, date(2026, 4, 30))
        self.assertEqual(in_ext.status, "potentially_extendable")
        self.assertIsNone(in_ext.is_time_barred)
        self.assertIn("NOT automatically granted", " ".join(in_ext.ambiguity_notes))

        # Exact outer extension boundary (2026-05-15) -> potentially_extendable
        on_outer = evaluate_deadline(rule, trig, date(2026, 5, 15))
        self.assertEqual(on_outer.status, "potentially_extendable")

        # One day past outer 30-day cap (2026-05-16) -> hard expired!
        past_outer = evaluate_deadline(rule, trig, date(2026, 5, 16))
        self.assertEqual(past_outer.status, "expired")
        self.assertTrue(past_outer.is_time_barred)

        # Discretionary condonation (s.249(3)) -> condonable_expired (NOT within_limit!)
        tax_rule = get_rule_definition("IT_249_2_B")
        cond = evaluate_deadline(tax_rule, date(2026, 10, 8), date(2026, 11, 14))
        self.assertEqual(cond.status, "condonable_expired")
        self.assertTrue(cond.is_time_barred)

    def test_11_arbitration_end_to_end_extension_vs_hard_expiry(self):
        base_doc = (
            "APPLICATION UNDER SECTION 34 OF THE ARBITRATION AND CONCILIATION ACT, 1996\n"
            "The signed arbitral award was received on 15.01.2026.\n"
        )
        # Case A: filed inside 30-day extension window (30.04.2026) -> important warning, NOT critical bar
        c_ext = {
            "case_id": "R2_ARB_EXT",
            "request": {"text": "Review Section 34 petition.", "via": "typed"},
            "context": {"reply_language": "english"},
            "documents": [{"id": "d1", "name": "s34.docx", "format": "docx", "pages": 1, "unread_pages": [], "text": base_doc + "Application under section 34 filed on 30.04.2026.\n"}],
        }
        r_ext = run_deterministic_pipeline(c_ext, self.lookups)
        self.assertEqual(r_ext["calculations"][0]["status"], "potentially_extendable")
        self.assertEqual(r_ext["output"]["findings"][0]["severity"], "important")

        # Case B: filed past outer 30-day cap (20.05.2026) -> critical time bar!
        c_exp = {
            "case_id": "R2_ARB_EXP",
            "request": {"text": "Review Section 34 petition.", "via": "typed"},
            "context": {"reply_language": "english"},
            "documents": [{"id": "d1", "name": "s34.docx", "format": "docx", "pages": 1, "unread_pages": [], "text": base_doc + "Application under section 34 filed on 20.05.2026.\n"}],
        }
        r_exp = run_deterministic_pipeline(c_exp, self.lookups)
        self.assertEqual(r_exp["calculations"][0]["status"], "expired")
        self.assertEqual(r_exp["output"]["findings"][0]["severity"], "critical")

    def test_12_no_silent_today_substitution_when_filing_date_missing(self):
        # Missing BNSS discharge application date -> MUST NOT use context.today!
        case = {
            "case_id": "R2_NO_TODAY_SUB",
            "request": {"text": "Verify statutory compliance.", "via": "typed"},
            "context": {"today": "2026-12-01", "reply_language": "english"},
            "documents": [
                {
                    "id": "d1",
                    "name": "disc.docx",
                    "format": "docx",
                    "pages": 1,
                    "unread_pages": [],
                    "text": (
                        "DISCHARGE APPLICATION UNDER SECTION 262 BNSS\n"
                        "Copies supplied to the Applicant under Section 230 BNSS on 29.08.2026.\n"
                    ),
                }
            ],
        }
        res = run_deterministic_pipeline(case, self.lookups)
        self.assertEqual(res["calculations"][0]["status"], "unresolved")
        self.assertIn("discharge_application_date", res["calculations"][0]["missing_facts"])
        self.assertEqual(res["output"]["findings"], [])

    # ── Section 4: Income-tax Act s.275 Precondition Matrix ──

    def _run_it_case(self, body: str) -> dict:
        case = {
            "case_id": "R2_IT_PRECOND",
            "request": {"text": "Review CIT(A) penalty appeal.", "via": "typed"},
            "context": {"today": "2026-11-24", "reply_language": "english"},
            "documents": [{"id": "d1", "name": "appeal.docx", "format": "docx", "pages": 1, "unread_pages": [], "text": body}],
        }
        return run_deterministic_pipeline(case, self.lookups)

    def test_13_it_275_preconditions_matrix(self):
        # 1. Unknown appeal status -> unresolved, ZERO critical findings!
        r_unk = self._run_it_case(
            "Appeal against penalty order u/s 270A.\n"
            "Reassessment order u/s 147 dated 18.03.2026.\n"
            "Penalty order u/s 270A dated 08.10.2026.\n"
        )
        self.assertEqual(r_unk["calculations"][0]["status"], "unresolved")
        self.assertIn("assessment_appeal_status", r_unk["calculations"][0]["missing_facts"][0])
        self.assertEqual(r_unk["output"]["findings"], [])

        # 2. Conflicting appeal status -> unresolved, ZERO critical findings!
        r_conf = self._run_it_case(
            "Appeal against penalty order u/s 270A.\n"
            "No appeal was filed against the assessment order dated 18.03.2026.\n"
            "However, appeal was filed u/s 246A against the assessment order.\n"
            "Penalty order u/s 270A dated 08.10.2026.\n"
        )
        self.assertEqual(r_conf["calculations"][0]["status"], "unresolved")
        self.assertIn("conflicting_assessment_appeal_status", r_conf["calculations"][0]["missing_facts"][0])
        self.assertEqual(r_conf["output"]["findings"], [])

        # 3. Appeal filed (clauses switch to s.275(1)(c)), appellate receipt date missing -> unresolved!
        r_app_no_dt = self._run_it_case(
            "Appeal against penalty order u/s 270A.\n"
            "Assessment order u/s 147 dated 18.03.2026.\n"
            "Appeal was filed u/s 246A against the assessment order.\n"
            "Penalty order u/s 270A dated 08.10.2026.\n"
        )
        self.assertEqual(r_app_no_dt["calculations"][0]["rule_id"], "IT_275_1_C")
        self.assertEqual(r_app_no_dt["calculations"][0]["status"], "unresolved")
        self.assertIn("appellate_order_receipt_date_u_s_275_1_c", r_app_no_dt["calculations"][0]["missing_facts"])

        # 4. Appeal filed AND appellate order received on 15.05.2026 -> s.275(1)(c) boundary = 31.12.2026 -> within_limit!
        r_app_ok = self._run_it_case(
            "Appeal against penalty order u/s 270A.\n"
            "Assessment order u/s 147 dated 18.03.2026.\n"
            "Appeal was filed u/s 246A against the assessment order; CIT(A) order of appeal was received by the Commissioner on 15.05.2026.\n"
            "Penalty order u/s 270A dated 08.10.2026.\n"
        )
        self.assertEqual(r_app_ok["calculations"][0]["rule_id"], "IT_275_1_C")
        self.assertEqual(r_app_ok["calculations"][0]["status"], "within_limit")
        self.assertEqual(r_app_ok["output"]["findings"], [])

        # 5. No appeal filed AND penalty order passed ON boundary day (30.09.2026) -> within_limit!
        r_bound = self._run_it_case(
            "Appeal against penalty order u/s 270A.\n"
            "Assessment order u/s 147 dated 18.03.2026. No appeal was filed against the order under section 147.\n"
            "Penalty order u/s 270A dated 30.09.2026.\n"
        )
        self.assertEqual(r_bound["calculations"][0]["status"], "within_limit")
        self.assertEqual(r_bound["calculations"][0]["margin_days"], 0)
        self.assertEqual(r_bound["output"]["findings"], [])

        # 6. No appeal filed, missing assessment trigger date -> unresolved!
        r_no_trig = self._run_it_case(
            "Appeal against penalty order u/s 270A.\n"
            "No appeal was filed against the assessment order.\n"
            "Penalty order u/s 270A dated 08.10.2026.\n"
        )
        self.assertEqual(r_no_trig["calculations"][0]["status"], "unresolved")
        self.assertIn("assessment_completion_date", r_no_trig["calculations"][0]["missing_facts"])

    # ── Section 5: Rule Capability Registry Integrity ──

    def test_14_rule_capability_registry_matches_all_rules_honestly(self):
        caps = get_rule_capabilities()
        rule_ids = {r.rule_id for r in LIMITATION_RULES}
        self.assertEqual(set(caps.keys()), rule_ids)
        allowed = {
            "implemented_and_tested",
            "implemented_but_not_fully_tested",
            "metadata_only",
            "unsupported",
            "unresolved_due_to_missing_authority",
        }
        for rid, st in caps.items():
            self.assertIn(st, allowed, f"Invalid capability status for {rid}")
        # Metadata-only rules must not emit unimplemented operational findings cleanly
        for meta_id in ("CPA_69", "CGST_107", "CPC_O8_R1"):
            self.assertEqual(caps[meta_id], "metadata_only")

    # ── Section 6 & 7: Authority Verification Strictness & Uncertainty Controls ──

    def test_15_authority_verification_rejects_partial_wrong_superseded_and_snippets(self):
        class FakeLookups:
            def __init__(self, payload, search_hits=None):
                self._payload = payload
                self._search = search_hits or []

            def get_section(self, act, section, unit="section"):
                return self._payload

            def search_statutes(self, q, act=None, limit=10):
                return self._search

            def get_judgment(self, h):
                return None

            def search_judgments(self, q, **kw):
                return []

        # 1. Exact multi-keyword match -> verified
        r_exact = AuthorityResolver(LookupTracker(self.lookups)).verify_section(
            "Income-tax Act, 1961", "275", "section", expected_keywords=("275", "six months", "quarter")
        )
        self.assertEqual(r_exact.verification_status, "verified")
        self.assertTrue(r_exact.is_authoritative)
        self.assertTrue(bool(r_exact.retrieved_at))
        self.assertTrue(bool(r_exact.source_id))

        # 2 & 8. Multiple expected elements with one absent -> partial_match (NEVER verified!)
        r_part = AuthorityResolver(
            LookupTracker(
                FakeLookups(
                    {
                        "handle": "S-1",
                        "act": "Test Act, 2020",
                        "unit": "section",
                        "section": "10",
                        "title": "Limitation",
                        "text": "Section 10 provides thirty days period.",
                    }
                )
            )
        ).verify_section("Test Act, 2020", "10", expected_keywords=("thirty days", "mandatory quarter end"))
        self.assertEqual(r_part.verification_status, "partial_match")
        self.assertFalse(r_part.is_authoritative)
        self.assertEqual(r_part.missing_keywords, ("mandatory quarter end",))

        # 3. Conflicting statutory wording -> conflicting_text
        r_conf = AuthorityResolver(
            LookupTracker(
                FakeLookups(
                    {
                        "handle": "S-2",
                        "act": "Test Act, 2020",
                        "unit": "section",
                        "section": "10",
                        "title": "Repeal",
                        "text": "Section 10 stands omitted by Finance Act.",
                    }
                )
            )
        ).verify_section(
            "Test Act, 2020",
            "10",
            expected_keywords=("Section 10",),
            forbidden_contradictions=("omitted by Finance Act",),
        )
        self.assertEqual(r_conf.verification_status, "conflicting_text")
        self.assertFalse(r_conf.is_authoritative)

        # 4. Wrong section number returned -> wrong_section
        r_wrong = AuthorityResolver(
            LookupTracker(
                FakeLookups(
                    {
                        "handle": "S-3",
                        "act": "Income-tax Act, 1961",
                        "unit": "section",
                        "section": "999",
                        "title": "Other",
                        "text": "Unrelated section 999.",
                    }
                )
            )
        ).verify_section("Income-tax Act, 1961", "275", expected_keywords=("999",))
        self.assertEqual(r_wrong.verification_status, "wrong_section")
        self.assertFalse(r_wrong.is_authoritative)

        # 5. Superseded / wrong version year -> superseded_version
        r_sup = AuthorityResolver(
            LookupTracker(
                FakeLookups(
                    {
                        "handle": "S-4",
                        "act": "Income-tax Act, 2025",
                        "unit": "section",
                        "section": "275",
                        "title": "Penalty",
                        "text": "New 2025 Act text.",
                    }
                )
            )
        ).verify_section("Income-tax Act, 1961", "275", effective_year_hint=2025)
        self.assertEqual(r_sup.verification_status, "superseded_version")
        self.assertFalse(r_sup.is_authoritative)

        # 6. No source available -> unavailable
        r_unavail = AuthorityResolver(LookupTracker(FakeLookups(None))).verify_section("Unknown Act", "1")
        self.assertEqual(r_unavail.verification_status, "unavailable")
        self.assertFalse(r_unavail.is_authoritative)

        # 7. Search snippet only -> search_snippet_only (NEVER verified!)
        r_snip = AuthorityResolver(
            LookupTracker(
                FakeLookups(
                    None,
                    search_hits=[{"handle": "S-5", "act": "Test Act", "section": "10", "snippet": "...thirty days..."}],
                )
            )
        ).verify_section("Test Act", "10", allow_search_fallback=True)
        self.assertEqual(r_snip.verification_status, "search_snippet_only")
        self.assertFalse(r_snip.is_authoritative)

    def test_16_uncertainty_control_prevents_critical_finding_from_unverified_rule(self):
        # Even though comparison date is 100 days past trigger, partial_match rule MUST produce unresolved_result!
        rule = get_rule_definition("BNSS_262_1")
        rec = evaluate_deadline(
            rule,
            date(2026, 1, 1),
            date(2026, 6, 1),
            verification_status="partial_match",
        )
        self.assertEqual(rec.status, "unresolved")
        self.assertIsNone(rec.is_time_barred)
        self.assertEqual(rec.rule_status, "unverified_legal_rule")
        self.assertEqual(rec.conclusion_type, "unresolved_result")


if __name__ == "__main__":
    unittest.main()
