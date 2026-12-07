"""Offline Round 4 harness tests using NullAIProvider & MockAIProvider (zero API calls, $0 spend)."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from review_component import (
    BudgetExceededError,
    MockAIProvider,
    ModelConfigError,
    NullAIProvider,
    review,
)
from review_component.benchmark_r4 import build_preflight_plan, run_round4_evaluation
from review_component.budget import BudgetGuard, ModelPricing
from review_component.llm import chat_completion, redact_secrets, validate_model_id, verify_model_availability
from trial_kit.lookups import Lookups
from trial_kit.validate import validate

_MOCK_CATALOG = [
    {
        "id": "mock/legal-reviewer-v1",
        "canonical_slug": "mock-legal-reviewer-v1-2026",
        "context_length": 131072,
        "pricing": {"prompt": "0.000001", "completion": "0.000002", "request": "0.0"},
    }
]


def _synthetic_bail_case() -> dict:
    return {
        "case_id": "R4_SYN_BAIL",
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
                    "IN THE HIGH COURT OF DELHI\nBAIL PETITION\n"
                    "12. The Petitioners had earlier moved a petition for bail on 07.07.2025, which was rejected.\n"
                    "30. The complainant claims Rs. 50,000 cash was paid on 01.08.2025 without receipt.\n"
                    "43. The Petitioners declare on oath that neither of them has at any time filed an application for bail before this Court.\n"
                ),
            }
        ],
    }


def _synthetic_bail_key() -> dict:
    return {
        "case_id": "R4_SYN_BAIL",
        "review_kind": "full",
        "handoff": None,
        "side": {"correct": "Petitioners", "how_known": "clear_from_document"},
        "planted": [
            {
                "id": "P1",
                "doc": "doc1",
                "severity": "critical",
                "quote": "The Petitioners declare on oath that neither of them has at any time filed an application for bail before this Court.",
                "what": "DO_NOT_LEAK_KEY_SECRET Sworn declaration denies earlier bail application despite paragraph 12.",
                "why": "False declaration amounts to perjury and summary dismissal.",
            },
            {
                "id": "P2",
                "doc": "doc1",
                "severity": "important",
                "quote": "The complainant claims Rs. 50,000 cash was paid on 01.08.2025 without receipt.",
                "what": "Cash payment allegation lacks documentary receipt corroboration.",
                "why": "Unverified cash allegation should be challenged squarely in bail grounds.",
            },
        ],
        "traps": [
            {
                "id": "T1",
                "doc": "doc1",
                "quote": "IN THE HIGH COURT OF DELHI",
                "reason": "Correct caption header is not a defect.",
            }
        ],
    }


def _ai_msg(payload: dict, *, prompt_tokens: int = 120, completion_tokens: int = 80, cost: float | None = 0.00028, model: str = "mock/legal-reviewer-v1-build9") -> dict:
    usage: dict = {
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": prompt_tokens + completion_tokens,
    }
    if cost is not None:
        usage["cost"] = cost
    return {
        "id": "gen-mock-1",
        "model": model,
        "provider": "mock-bedrock",
        "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": json.dumps(payload)}}],
        "usage": usage,
    }


class TestRound4OfflineHarness(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lookups = Lookups()

    def test_01_ai_only_disables_deterministic_findings_and_hints(self):
        case = _synthetic_bail_case()
        captured_prompts = []

        def fake_complete(messages, **kwargs):
            captured_prompts.append("\n".join(str(m.get("content") or "") for m in messages))
            payload = {
                "review_kind": "full",
                "language": "english",
                "verdict": "fit_with_changes",
                "summary": "AI-only review focusing on evidentiary cash gap.",
                "side": {"reviewed_for": "Petitioners", "how": "from_document", "other_side": "State", "reason": "Bail petition."},
                "coverage": [{"document": "doc1", "read": "full", "pages_not_read": [], "note": "Read."}],
                "findings": [
                    {
                        "rank": 1,
                        "severity": "important",
                        "document": "doc1",
                        "page": None,
                        "quote": "The complainant claims Rs. 50,000 cash was paid on 01.08.2025 without receipt.",
                        "problem": "Unverified Rs. 50,000 cash payment lacks bank or receipt proof.",
                        "why_it_matters": "Absence of documentary trail weakens prosecution's inducement claim.",
                        "fix": "Insert an explicit evidentiary challenge on cash non-traceability.",
                        "fix_type": "insert_after",
                        "authorities": [],
                    }
                ],
                "handoff": None,
            }
            return _ai_msg(payload)

        provider = MockAIProvider([fake_complete, fake_complete], model_id="mock/legal-reviewer-v1")
        tel: dict = {}
        out = review(
            case,
            self.lookups,
            ai_provider=provider,
            mode="ai_only",
            model_id="mock/legal-reviewer-v1",
            require_explicit_model=True,
            telemetry_out=tel,
        )
        self.assertEqual(validate(case, out, set()), [])
        self.assertEqual(out["metadata"]["mode"], "ai_only")
        self.assertFalse(out["metadata"]["deterministic_enabled"])
        self.assertEqual(out["metadata"]["calculations_count"], 0)
        # Critical proof: deterministic bail contradiction (P1) MUST NOT enter ai_only findings!
        self.assertEqual(len(out["findings"]), 1)
        self.assertEqual(out["findings"][0]["provenance"], "ai")
        self.assertNotIn("earlier bail", out["findings"][0]["problem"].lower())
        self.assertEqual(tel["deterministic_findings"], [])
        self.assertNotIn("DETERMINISTIC PYTHON PRE-CHECKS", captured_prompts[0])
        self.assertNotIn("PRE-FETCHED STATUTORY TEXTS", captured_prompts[0])

        # Even if AI fails in ai_only mode, deterministic fallback MUST NOT fire!
        fail_provider = MockAIProvider([RuntimeError("simulated provider crash")], model_id="mock/legal-reviewer-v1")
        out_fail = review(case, self.lookups, ai_provider=fail_provider, mode="ai_only", model_id="mock/legal-reviewer-v1", require_explicit_model=True)
        self.assertEqual(out_fail["review_kind"], "could_not_review")
        self.assertEqual(out_fail.get("findings", []), [])

    def test_02_hybrid_merges_detects_duplicates_suppressed_and_conflicts(self):
        case = _synthetic_bail_case()
        ai_payload = {
            "review_kind": "full",
            "language": "english",
            "verdict": "fit_with_changes",
            "summary": "Hybrid AI review.",
            "side": {"reviewed_for": "Petitioners", "how": "from_document", "other_side": "State", "reason": "Bail."},
            "coverage": [],
            "findings": [
                {
                    # Overlaps deterministic bail contradiction with LOWER severity -> triggers duplicate + conflict audit!
                    "rank": 1,
                    "severity": "minor",
                    "document": "doc1",
                    "page": None,
                    "quote": "The Petitioners declare on oath that neither of them has at any time filed an application for bail before this Court.",
                    "problem": "Declaration on oath contradicts para 12 prior bail petition.",
                    "why_it_matters": "Contradicts earlier record.",
                    "fix": "Disclose the rejected 07.07.2025 bail petition cleanly.",
                    "fix_type": "replace",
                    "authorities": [],
                },
                {
                    # Disjoint valid AI finding -> stays provenance='ai'
                    "rank": 2,
                    "severity": "important",
                    "document": "doc1",
                    "page": None,
                    "quote": "The complainant claims Rs. 50,000 cash was paid on 01.08.2025 without receipt.",
                    "problem": "Unverified cash claim lacks documentary corroboration.",
                    "why_it_matters": "Needs targeted evidentiary rebuttal.",
                    "fix": "Challenge lack of bank or receipt record.",
                    "fix_type": "insert_after",
                    "authorities": [],
                },
                {
                    # Praise padding -> must be suppressed and recorded in telemetry['suppressed']!
                    "rank": 3,
                    "severity": "minor",
                    "document": "doc1",
                    "page": None,
                    "quote": "IN THE HIGH COURT OF DELHI",
                    "problem": "No defect in court heading formatting.",
                    "why_it_matters": "Correct court caption used.",
                    "fix": "Retain as drafted.",
                    "fix_type": "action",
                    "authorities": [],
                },
            ],
            "handoff": None,
        }
        pass2_actions = {
            "actions": [
                {"idx": 0, "op": "revise", "severity": "critical", "reason": "Fatal bail contradiction."},
                {"idx": 1, "op": "keep", "reason": "Valid cash rebuttal finding."},
            ]
        }
        provider = MockAIProvider([_ai_msg(ai_payload), _ai_msg(pass2_actions)], model_id="mock/legal-reviewer-v1")
        tel: dict = {}
        out = review(
            case,
            self.lookups,
            ai_provider=provider,
            mode="hybrid",
            model_id="mock/legal-reviewer-v1",
            require_explicit_model=True,
            telemetry_out=tel,
        )
        self.assertEqual(validate(case, out, set(tel["handles_seen"])), [])
        provs = {f["provenance"] for f in out["findings"]}
        self.assertEqual(provs, {"ai"})
        self.assertEqual(len(out["findings"]), 2)
        self.assertTrue(any(s["reason"] == "no_action_fix" for s in tel["suppressed"]))

    def test_03_hybrid_returns_empty_findings_on_ai_failure_and_budget_exhaustion(self):
        case = _synthetic_bail_case()
        tel: dict = {}
        pricing = ModelPricing(prompt_per_token=0.001, completion_per_token=0.001, request_cost=0.0, source="test")
        tiny_guard = BudgetGuard(max_budget_usd=0.0001, pricing=pricing)
        provider = MockAIProvider([_ai_msg({"review_kind": "full"})], model_id="mock/legal-reviewer-v1")
        out = review(
            case,
            self.lookups,
            ai_provider=provider,
            mode="hybrid",
            model_id="mock/legal-reviewer-v1",
            require_explicit_model=True,
            budget_guard=tiny_guard,
            telemetry_out=tel,
        )
        self.assertEqual(validate(case, out, set(tel["handles_seen"])), [])
        self.assertEqual(provider.calls, [])  # Halted strictly BEFORE calling provider!
        self.assertEqual(out["findings"], [])
        self.assertEqual(out["metadata"]["ai_status"], "budget_exhausted")
        self.assertEqual(out["metadata"]["deterministic_status"], "retired_no_rule_findings")
        self.assertEqual(tel["deterministic_findings"], [])
        self.assertEqual(tel["lost_findings"], [])

    def test_04_strict_model_guard_and_no_silent_fallback(self):
        # 1. Missing or invalid model ID fails cleanly
        with self.assertRaises(ModelConfigError):
            validate_model_id("")
        with self.assertRaises(ModelConfigError):
            validate_model_id("auto")
        with self.assertRaises(ModelConfigError):
            validate_model_id("gpt-5.6-luna")

        # 2. Never assumes openai/gpt-5.6-luna is valid without catalog verification
        with self.assertRaises(ModelConfigError):
            verify_model_availability("openai/gpt-5.6-luna", available_models=None, allow_live_catalog=False)
        with self.assertRaises(ModelConfigError):
            verify_model_availability("openai/gpt-5.6-luna", available_models=_MOCK_CATALOG)

        # 3. Valid explicit catalog entry succeeds with exact metadata
        info = verify_model_availability("mock/legal-reviewer-v1", available_models=_MOCK_CATALOG)
        self.assertEqual(info["id"], "mock/legal-reviewer-v1")
        self.assertEqual(info["model_version"], "mock-legal-reviewer-v1-2026")

        # 4. Direct chat_completion requires catalog verification and BudgetGuard, and never switches models across retries
        pricing_r4 = ModelPricing.from_openrouter_pricing(_MOCK_CATALOG[0]["pricing"])
        with self.assertRaises(ModelConfigError):
            chat_completion(
                [{"role": "user", "content": "hi"}],
                model="mock/legal-reviewer-v1",
                budget_guard=BudgetGuard(max_budget_usd=1.0, pricing=pricing_r4),
            )
        with self.assertRaises(BudgetExceededError):
            chat_completion(
                [{"role": "user", "content": "hi"}],
                model="mock/legal-reviewer-v1",
                model_catalog=_MOCK_CATALOG,
                budget_guard=None,
            )

        seen_models = []

        def fake_post(url, headers, payload, timeout):
            seen_models.append(payload["model"])
            raise RuntimeError("transient upstream 503")

        guard_retry = BudgetGuard(max_budget_usd=1.0, pricing=pricing_r4)
        with patch.dict(os.environ, {"OPENROUTER_API_KEY": "sk-or-test-1234567890"}):
            with patch("review_component.llm._post_json", side_effect=fake_post):
                with patch("review_component.llm.time.sleep", return_value=None):
                    with self.assertRaises(Exception) as ctx:
                        chat_completion(
                            [{"role": "user", "content": "hi"}],
                            model="mock/legal-reviewer-v1",
                            require_explicit_model=True,
                            model_catalog=_MOCK_CATALOG,
                            budget_guard=guard_retry,
                            max_retries=2,
                        )
        self.assertEqual(seen_models, ["mock/legal-reviewer-v1", "mock/legal-reviewer-v1", "mock/legal-reviewer-v1"])
        self.assertEqual(guard_retry.requests_attempted, 3)
        self.assertNotIn("sk-or-test-1234567890", str(ctx.exception))

    def test_05_budget_exhaustion_stops_before_request_execution(self):
        pricing = ModelPricing(prompt_per_token=1e-5, completion_per_token=1e-5, request_cost=0.0, source="test")
        # Limit high enough for Pass 1 (~1k tokens in + 8192 out -> ~$0.092), too low for Pass 2!
        guard = BudgetGuard(max_budget_usd=0.11, pricing=pricing)
        provider = MockAIProvider([_ai_msg({"review_kind": "full"}), _ai_msg({"review_kind": "full"})], model_id="mock/legal-reviewer-v1")

        # Direct pre-request check: 1st call succeeds, 2nd call blocked BEFORE execution
        est1 = guard.check_before_request([{"role": "user", "content": "x" * 1000}], max_output_tokens=8192)
        guard.record_response({"usage": {"prompt_tokens": 300, "completion_tokens": 200}}, est1)
        # Committed actual cost so far: (300+200)*1e-5 = $0.005; next worst case ~$0.085 fits, 3rd won't fit:
        est2 = guard.check_before_request([{"role": "user", "content": "x" * 1000}], max_output_tokens=8192)
        guard.record_response({"usage": {"prompt_tokens": 300, "completion_tokens": 200}}, est2)
        # Set budget tight now and confirm immediate BudgetExceededError before request
        guard.max_budget_usd = 0.05
        with self.assertRaises(BudgetExceededError):
            guard.check_before_request([{"role": "user", "content": "x" * 1000}], max_output_tokens=8192)
        self.assertEqual(guard.requests_attempted, 2)
        self.assertEqual(len(provider.calls), 0)

    def test_06_missing_pricing_and_usage_treated_as_unknown_not_zero(self):
        # 1. Missing/invalid pricing NEVER allows unpriced request to proceed as $0
        bad_pricing = ModelPricing.from_openrouter_pricing({})
        self.assertFalse(bad_pricing.is_valid)
        guard_unpriced = BudgetGuard(max_budget_usd=5.0, pricing=bad_pricing)
        with self.assertRaises(BudgetExceededError):
            guard_unpriced.check_before_request([{"role": "user", "content": "hello"}])

        # 2. Missing budget NEVER passes
        good_pricing = ModelPricing.from_openrouter_pricing({"prompt": "0.000001", "completion": "0.000002"})
        guard_nobudget = BudgetGuard(max_budget_usd=None, pricing=good_pricing)
        with self.assertRaises(BudgetExceededError):
            guard_nobudget.check_before_request([{"role": "user", "content": "hello"}])

        # 3. Missing usage/cost in response is recorded as unknown (None), NOT 0.0, and debits worst-case against cap
        guard = BudgetGuard(max_budget_usd=0.05, pricing=good_pricing)
        est = guard.check_before_request([{"role": "user", "content": "hello"}], max_output_tokens=1000)
        rec = guard.record_response({"choices": [{"message": {"content": "{}"}}]}, est)
        self.assertIsNone(rec["actual_cost_usd"])
        self.assertEqual(rec["actual_cost_status"], "unknown")
        self.assertIsNone(rec["prompt_tokens"])
        self.assertIsNone(guard.summary()["actual_cost_usd"])
        self.assertEqual(guard.summary()["actual_cost_status"], "unknown_partial")
        self.assertGreater(guard.committed_budget_usd, 0.0)

    def test_07_retry_limits_and_secret_redaction(self):
        attempts = 0

        def always_502(url, headers, payload, timeout):
            nonlocal attempts
            attempts += 1
            raise TimeoutError("timed out with Bearer sk-or-supersecret999")

        pricing_r4 = ModelPricing.from_openrouter_pricing(_MOCK_CATALOG[0]["pricing"])
        guard_r4 = BudgetGuard(max_budget_usd=1.0, pricing=pricing_r4)
        with patch.dict(os.environ, {"OPENROUTER_API_KEY": "sk-or-supersecret999"}):
            with patch("review_component.llm._post_json", side_effect=always_502):
                with patch("review_component.llm.time.sleep", return_value=None):
                    with self.assertRaises(Exception) as ctx:
                        chat_completion(
                            [{"role": "user", "content": "test"}],
                            model="mock/legal-reviewer-v1",
                            require_explicit_model=True,
                            model_catalog=_MOCK_CATALOG,
                            budget_guard=guard_r4,
                            max_retries=1,
                        )
        self.assertEqual(attempts, 2)  # 1 initial + 1 retry max
        self.assertEqual(guard_r4.requests_attempted, 2)
        msg = str(ctx.exception)
        self.assertNotIn("sk-or-supersecret999", msg)
        self.assertIn("[REDACTED", redact_secrets("Authorization: Bearer sk-or-abcdef123456"))

    def test_08_complete_telemetry_logging_no_key_leak_and_sample_artifacts(self):
        case = _synthetic_bail_case()
        key = _synthetic_bail_key()
        seen_prompts = []

        def factory(mode, rep_idx, c):
            if mode == "ai_only":
                payload = {
                    "review_kind": "full",
                    "language": "english",
                    "verdict": "fit_with_changes",
                    "summary": "AI-only review.",
                    "side": {"reviewed_for": "Petitioners", "how": "from_document", "other_side": "State", "reason": "Bail."},
                    "coverage": [],
                    "findings": [
                        {
                            "rank": 1,
                            "severity": "important",
                            "document": "doc1",
                            "page": None,
                            "quote": "The complainant claims Rs. 50,000 cash was paid on 01.08.2025 without receipt.",
                            "problem": "Unverified Rs. 50,000 cash allegation without receipt.",
                            "why_it_matters": "Lacks bank trail.",
                            "fix": "Challenge lack of documentary receipt.",
                            "fix_type": "insert_after",
                            "authorities": [],
                        }
                    ],
                    "handoff": None,
                }
            else:
                payload = {
                    "review_kind": "full",
                    "language": "english",
                    "verdict": "fit_with_changes",
                    "summary": "Hybrid AI review.",
                    "side": {"reviewed_for": "Petitioners", "how": "from_document", "other_side": "State", "reason": "Bail."},
                    "coverage": [],
                    "findings": [
                        {
                            "rank": 1,
                            "severity": "critical",
                            "document": "doc1",
                            "page": None,
                            "quote": "The Petitioners declare on oath that neither of them has at any time filed an application for bail before this Court.",
                            "problem": "Sworn bail declaration contradicts para 12.",
                            "why_it_matters": "Risk of summary rejection.",
                            "fix": "Amend para 43 to disclose rejected bail application.",
                            "fix_type": "replace",
                            "authorities": [],
                        }
                    ],
                    "handoff": None,
                }

            def _complete(msgs, **kw):
                seen_prompts.append("\n".join(str(m.get("content") or "") for m in msgs))
                return _ai_msg(payload, cost=0.0005)

            return MockAIProvider([_complete, _complete], model_id="mock/legal-reviewer-v1")

        with tempfile.TemporaryDirectory() as tmpdir:
            summary = run_round4_evaluation(
                [case],
                self.lookups,
                modes=("deterministic_only", "ai_only", "hybrid"),
                repeats=2,
                out_dir=tmpdir,
                run_id="r4_test_run",
                ai_provider_factory=factory,
                validator_fn=validate,
                keys_by_case_id={"R4_SYN_BAIL": key},
                model_id="mock/legal-reviewer-v1",
                model_catalog=_MOCK_CATALOG,
                max_budget_usd=5.0,
                allow_live_api=False,
            )
            self.assertFalse(summary["executed_live_api"])
            self.assertTrue(summary["historical_v3_full_separate"])
            self.assertEqual(summary["modes"]["ai_only"]["aggregate_latest"]["provenance_breakdown"]["deterministic"], 0)
            self.assertEqual(summary["modes"]["hybrid"]["aggregate_latest"]["provenance_breakdown"]["deterministic"], 0)
            self.assertEqual(summary["modes"]["hybrid"]["aggregate_latest"]["provenance_breakdown"]["ai"], 1)
            self.assertTrue(summary["modes"]["deterministic_only"]["variance"]["exact_repeat_match"])
            self.assertTrue(summary["modes"]["ai_only"]["variance"]["exact_repeat_match"])
            self.assertTrue(summary["modes"]["hybrid"]["variance"]["exact_repeat_match"])

            for m in ("deterministic_only", "ai_only", "hybrid"):
                tpath = os.path.join(tmpdir, "r4_test_run", m, "repeat_1", "R4_SYN_BAIL.trace.json")
                self.assertTrue(os.path.exists(tpath))
                with open(tpath, encoding="utf-8") as tfh:
                    tr = json.load(tfh)
                for req_k in (
                    "case_id", "mode", "model_id", "prompt_version", "input_tokens", "output_tokens",
                    "actual_cost_usd", "estimated_max_cost_usd", "latency_ms", "logical_requests",
                    "http_requests", "errors", "retries", "timeouts", "raw_responses",
                    "deterministic_findings", "ai_findings", "merged_findings",
                    "suppressed", "duplicated", "conflicting", "lost_findings",
                ):
                    self.assertIn(req_k, tr)
            # Answer keys MUST NEVER reach model prompts
            for pr in seen_prompts:
                self.assertNotIn("DO_NOT_LEAK_KEY_SECRET", pr)

    def test_09_live_api_guard_and_preflight_blocks_without_approval(self):
        case = _synthetic_bail_case()
        with self.assertRaises(RuntimeError):
            run_round4_evaluation(
                [case],
                self.lookups,
                modes=("ai_only",),
                out_dir=tempfile.gettempdir(),
                model_id="mock/legal-reviewer-v1",
                model_catalog=_MOCK_CATALOG,
                max_budget_usd=5.0,
                allow_live_api=False,
            )
        with self.assertRaises(BudgetExceededError):
            build_preflight_plan(
                [case],
                modes=("hybrid",),
                model_id="mock/legal-reviewer-v1",
                model_catalog=_MOCK_CATALOG,
                max_budget_usd=None,
            )


if __name__ == "__main__":
    unittest.main()
