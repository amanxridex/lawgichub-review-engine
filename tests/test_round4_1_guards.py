"""Round 4.1 strict model & budget guard regression tests ($0 spend, 0 live external API calls)."""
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
    BudgetGuard,
    MockAIProvider,
    ModelConfigError,
    NullAIProvider,
    OpenRouterProvider,
    review,
)
from review_component.benchmark_r4 import (
    build_preflight_plan,
    main as benchmark_r4_main,
    run_round4_evaluation,
)
from review_component.budget import ModelPricing
from review_component.llm import (
    chat_completion,
    validate_model_id,
    validate_response_model,
    verify_model_availability,
)
from trial_kit.lookups import Lookups
from trial_kit.validate import validate

_MOCK_CATALOG = [
    {
        "id": "mock/legal-reviewer-v1",
        "canonical_slug": "mock-legal-reviewer-v1-2026",
        "context_length": 131072,
        "pricing": {"prompt": "0.000001", "completion": "0.000002", "request": "0.0"},
    },
    {
        "id": "mock/unpriced-model",
        "canonical_slug": "mock-unpriced-2026",
        "context_length": 32768,
        "pricing": {},
    },
]

_VALID_PRICING = ModelPricing.from_openrouter_pricing(_MOCK_CATALOG[0]["pricing"], source="test_catalog")


def _bail_case() -> dict:
    return {
        "case_id": "R41_SYN_BAIL",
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


def _valid_ai_payload(summary: str = "AI review complete.") -> dict:
    return {
        "review_kind": "full",
        "language": "english",
        "verdict": "fit_with_changes",
        "summary": summary,
        "side": {"reviewed_for": "Petitioners", "how": "from_document", "other_side": "State", "reason": "Bail petition."},
        "coverage": [{"document": "doc1", "read": "full", "pages_not_read": [], "note": "Read."}],
        "findings": [
            {
                "rank": 1,
                "severity": "important",
                "document": "doc1",
                "page": None,
                "quote": "The complainant claims Rs. 50,000 cash was paid on 01.08.2025 without receipt.",
                "problem": "Unverified Rs. 50,000 cash claim lacks documentary receipt.",
                "why_it_matters": "Weakens prosecution inducement assertion.",
                "fix": "Challenge lack of documentary cash trail explicitly.",
                "fix_type": "insert_after",
                "authorities": [],
            }
        ],
        "handoff": None,
    }


def _http_ai_resp(payload: dict, *, model: str = "mock/legal-reviewer-v1", usage: dict | None = None) -> dict:
    out: dict = {
        "id": "gen-r41-1",
        "model": model,
        "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": json.dumps(payload)}}],
    }
    if usage is not None:
        out["usage"] = usage
    return out


class TestRound41StrictGuards(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lookups = Lookups()

    def test_01_chat_completion_rejects_missing_invalid_and_unverified_models(self):
        guard = BudgetGuard(max_budget_usd=1.0, pricing=_VALID_PRICING)
        with patch("review_component.llm._post_json", side_effect=AssertionError("_post_json must not run!")) as mock_post:
            with patch.dict(os.environ, {"OPENROUTER_MODEL": "openai/gpt-5.6-luna", "OPENROUTER_API_KEY": "sk-or-test-key"}):
                for bad_m in (None, "", "   ", "auto", "openrouter/auto", "default", "gpt-5.6-luna"):
                    with self.assertRaises(ModelConfigError):
                        chat_completion(
                            [{"role": "user", "content": "hi"}],
                            model=bad_m,
                            require_explicit_model=False,
                            model_catalog=_MOCK_CATALOG,
                            budget_guard=guard,
                        )
                # Explicit ID must STILL be verified against catalog; never assume openai/gpt-5.6-luna works.
                with self.assertRaises(ModelConfigError):
                    chat_completion(
                        [{"role": "user", "content": "hi"}],
                        model="openai/gpt-5.6-luna",
                        model_catalog=None,
                        allow_live_catalog=False,
                        budget_guard=guard,
                    )
                with self.assertRaises(ModelConfigError):
                    chat_completion(
                        [{"role": "user", "content": "hi"}],
                        model="openai/gpt-5.6-luna",
                        model_catalog=_MOCK_CATALOG,
                        budget_guard=guard,
                    )
        self.assertEqual(mock_post.call_count, 0)

    def test_02_openrouter_provider_rejects_default_unverified_or_unguarded_calls(self):
        with self.assertRaises(ModelConfigError):
            OpenRouterProvider()  # No implicit default model allowed.
        with self.assertRaises(ModelConfigError):
            OpenRouterProvider(model="openrouter/auto", require_explicit_model=False)

        called = []

        def stub_fn(*args, **kwargs):
            called.append(True)
            return _http_ai_resp(_valid_ai_payload())

        # Verified model absent -> blocks BEFORE calling completion function.
        unverified_prov = OpenRouterProvider(
            completion_fn=stub_fn,
            model="mock/legal-reviewer-v1",
            budget_guard=BudgetGuard(max_budget_usd=1.0, pricing=_VALID_PRICING),
        )
        with self.assertRaises(ModelConfigError):
            unverified_prov.complete([{"role": "user", "content": "hi"}])

        # BudgetGuard absent -> blocks BEFORE calling completion function.
        unguarded_prov = OpenRouterProvider(
            completion_fn=stub_fn,
            model="mock/legal-reviewer-v1",
            model_catalog=_MOCK_CATALOG,
            budget_guard=None,
        )
        with self.assertRaises(BudgetExceededError):
            unguarded_prov.complete([{"role": "user", "content": "hi"}])

        # Zero/invalid cap -> blocks BEFORE calling completion function.
        zero_guard_prov = OpenRouterProvider(
            completion_fn=stub_fn,
            model="mock/legal-reviewer-v1",
            model_catalog=_MOCK_CATALOG,
            budget_guard=BudgetGuard(max_budget_usd=0.0, pricing=_VALID_PRICING),
        )
        with self.assertRaises(BudgetExceededError):
            zero_guard_prov.complete([{"role": "user", "content": "hi"}])
        self.assertEqual(called, [])

        # Explicitly verified + budgeted provider succeeds cleanly and updates guard.
        good_guard = BudgetGuard(max_budget_usd=1.0, pricing=_VALID_PRICING)
        good_prov = OpenRouterProvider(
            completion_fn=stub_fn,
            model="mock/legal-reviewer-v1",
            model_catalog=_MOCK_CATALOG,
            budget_guard=good_guard,
        )
        resp = good_prov.complete([{"role": "user", "content": "hi"}])
        self.assertEqual(len(called), 1)
        self.assertEqual(good_guard.requests_attempted, 1)
        self.assertTrue(resp.get("_managed_by_budget_guard"))

    def test_03_review_live_paths_require_verified_model_and_budget_guard_by_default(self):
        case = _bail_case()
        with patch("review_component.llm._post_json", side_effect=AssertionError("No network calls allowed!")) as mock_post:
            # 1. ai_only without model_id or budget_guard -> refuses cleanly BEFORE any call.
            tel_ai: dict = {}
            out_ai = review(case, self.lookups, mode="ai_only", telemetry_out=tel_ai)
            self.assertEqual(out_ai["review_kind"], "could_not_review")
            self.assertEqual(out_ai.get("findings", []), [])
            self.assertEqual(out_ai["metadata"]["ai_status"], "model_config_error")
            self.assertEqual(tel_ai["logical_requests"], 0)
            self.assertEqual(tel_ai["http_requests"], 0)

            # 2. hybrid default (even with require_explicit_model=False!) refuses implicit DEFAULT_MODEL and preserves deterministic.
            tel_hyb: dict = {}
            out_hyb = review(case, self.lookups, require_explicit_model=False, telemetry_out=tel_hyb)
            self.assertEqual(validate(case, out_hyb, set(tel_hyb["handles_seen"])), [])
            self.assertEqual(out_hyb["metadata"]["ai_status"], "model_config_error")
            self.assertTrue(out_hyb["metadata"]["partial_review"])
            self.assertEqual(len(out_hyb["findings"]), 1)
            self.assertEqual(out_hyb["findings"][0]["provenance"], "deterministic")
            self.assertTrue(tel_hyb["deterministic_preserved_on_ai_failure"])
            self.assertEqual(tel_hyb["logical_requests"], 0)

            # 3. Verified model without BudgetGuard on live hybrid -> blocks with budget_exhausted & preserves deterministic.
            tel_nobud: dict = {}
            out_nobud = review(
                case,
                self.lookups,
                mode="hybrid",
                model_id="mock/legal-reviewer-v1",
                model_catalog=_MOCK_CATALOG,
                budget_guard=None,
                telemetry_out=tel_nobud,
            )
            self.assertEqual(out_nobud["metadata"]["ai_status"], "budget_exhausted")
            self.assertEqual(len(out_nobud["findings"]), 1)
            self.assertEqual(out_nobud["findings"][0]["provenance"], "deterministic")
            self.assertEqual(tel_nobud["logical_requests"], 0)
        self.assertEqual(mock_post.call_count, 0)

    def test_04_deterministic_only_runs_without_model_or_budget(self):
        case = _bail_case()
        tel: dict = {}
        out = review(case, self.lookups, mode="deterministic_only", telemetry_out=tel)
        self.assertEqual(validate(case, out, set(tel["handles_seen"])), [])
        self.assertEqual(out["metadata"]["mode"], "deterministic_only")
        self.assertFalse(out["metadata"]["ai_enabled"])
        self.assertEqual(tel["logical_requests"], 0)
        self.assertEqual(len(out["findings"]), 1)
        self.assertEqual(out["findings"][0]["provenance"], "deterministic")

    def test_05_response_model_substitution_rejected_everywhere(self):
        # 1. Direct validator permits exact, alias, or build suffix; rejects different models.
        self.assertEqual(
            validate_response_model("mock/legal-reviewer-v1", {"model": "mock/legal-reviewer-v1-build9"}),
            "mock/legal-reviewer-v1-build9",
        )
        self.assertEqual(
            validate_response_model(
                "mock/legal-reviewer-v1",
                {"model": "mock-legal-reviewer-v1-2026"},
                allowed_aliases=("mock-legal-reviewer-v1-2026",),
            ),
            "mock-legal-reviewer-v1-2026",
        )
        for substituted in ("openrouter/auto", "anthropic/claude-sonnet-4", "openai/gpt-4o-mini"):
            with self.assertRaises(ModelConfigError):
                validate_response_model("mock/legal-reviewer-v1", {"model": substituted})

        # 2. Live chat_completion rejects swapped response model.
        guard = BudgetGuard(max_budget_usd=1.0, pricing=_VALID_PRICING)
        with patch.dict(os.environ, {"OPENROUTER_API_KEY": "sk-or-test-key"}):
            with patch(
                "review_component.llm._post_json",
                return_value=_http_ai_resp(_valid_ai_payload(), model="anthropic/claude-sonnet-4", usage={"prompt_tokens": 10, "completion_tokens": 10, "cost": 0.0001}),
            ):
                with self.assertRaises(ModelConfigError):
                    chat_completion(
                        [{"role": "user", "content": "hi"}],
                        model="mock/legal-reviewer-v1",
                        model_catalog=_MOCK_CATALOG,
                        budget_guard=guard,
                    )

        # 3. review() rejects substituted model response cleanly in ai_only & hybrid.
        case = _bail_case()
        swap_provider = MockAIProvider(
            [_http_ai_resp(_valid_ai_payload(), model="openai/gpt-4o-mini", usage={"cost": 0.001})],
            model_id="mock/legal-reviewer-v1",
        )
        tel: dict = {}
        out = review(
            case,
            self.lookups,
            ai_provider=swap_provider,
            mode="ai_only",
            model_id="mock/legal-reviewer-v1",
            telemetry_out=tel,
        )
        self.assertEqual(out["review_kind"], "could_not_review")
        self.assertEqual(out.get("findings", []), [])
        self.assertEqual(out["metadata"]["ai_status"], "model_config_error")

    def test_06_model_id_mismatch_between_review_and_provider_rejected(self):
        case = _bail_case()
        provider = MockAIProvider([_http_ai_resp(_valid_ai_payload())], model_id="mock/legal-reviewer-v1")
        tel: dict = {}
        out = review(
            case,
            self.lookups,
            ai_provider=provider,
            mode="hybrid",
            model_id="anthropic/claude-sonnet-4",
            telemetry_out=tel,
        )
        self.assertEqual(provider.calls, [])
        self.assertEqual(out["metadata"]["ai_status"], "model_config_error")
        self.assertEqual(len(out["findings"]), 1)
        self.assertEqual(out["findings"][0]["provenance"], "deterministic")

    def test_07_http_retry_loop_checks_budget_per_retry_and_pins_model(self):
        # Set budget tight enough for 1 initial attempt (est ~ $0.0164) + 1 retry (< $0.045 total), blocking 2nd retry!
        guard = BudgetGuard(max_budget_usd=0.04, pricing=_VALID_PRICING)
        seen_models = []

        def flaky_post(url, headers, payload, timeout):
            seen_models.append(payload["model"])
            raise TimeoutError("transient timeout")

        with patch.dict(os.environ, {"OPENROUTER_API_KEY": "sk-or-test-key"}):
            with patch("review_component.llm._post_json", side_effect=flaky_post):
                with patch("review_component.llm.time.sleep", return_value=None):
                    with self.assertRaises(BudgetExceededError):
                        chat_completion(
                            [{"role": "user", "content": "hi"}],
                            model="mock/legal-reviewer-v1",
                            model_catalog=_MOCK_CATALOG,
                            budget_guard=guard,
                            max_retries=2,
                        )
        # Attempt 1 + Retry 1 ran (~$0.0328 committed); Retry 2 blocked BEFORE calling _post_json!
        self.assertEqual(len(seen_models), 2)
        self.assertEqual(seen_models, ["mock/legal-reviewer-v1", "mock/legal-reviewer-v1"])
        self.assertEqual(guard.requests_attempted, 2)
        self.assertLessEqual(guard.committed_budget_usd, 0.04 + 1e-9)

    def test_08_missing_or_invalid_pricing_and_bad_budget_blocked_everywhere(self):
        unpriced = ModelPricing.from_openrouter_pricing(_MOCK_CATALOG[1]["pricing"], source="catalog")
        self.assertFalse(unpriced.is_valid)
        bad_guards = [
            BudgetGuard(max_budget_usd=5.0, pricing=unpriced),
            BudgetGuard(max_budget_usd=None, pricing=_VALID_PRICING),
            BudgetGuard(max_budget_usd=0.0, pricing=_VALID_PRICING),
            BudgetGuard(max_budget_usd=-1.0, pricing=_VALID_PRICING),
            BudgetGuard(max_budget_usd=float("nan"), pricing=_VALID_PRICING),
        ]
        for g in bad_guards:
            with self.assertRaises(BudgetExceededError):
                chat_completion(
                    [{"role": "user", "content": "hi"}],
                    model="mock/legal-reviewer-v1",
                    model_catalog=_MOCK_CATALOG,
                    budget_guard=g,
                )
        case = _bail_case()
        with self.assertRaises(BudgetExceededError):
            build_preflight_plan(
                [case],
                modes=("ai_only",),
                model_id="mock/unpriced-model",
                model_catalog=_MOCK_CATALOG,
                max_budget_usd=10.0,
            )

    def test_09_missing_usage_stays_unknown_never_zero_even_through_openrouter_review(self):
        case = _bail_case()
        guard = BudgetGuard(max_budget_usd=1.0, pricing=_VALID_PRICING)
        tel: dict = {}

        # Response omits `usage` completely -> must record actual_cost_usd=None / status='unknown', NEVER 0.0!
        def no_usage_post(url, headers, payload, timeout):
            return _http_ai_resp(_valid_ai_payload(), model="mock/legal-reviewer-v1", usage=None)

        with patch.dict(os.environ, {"OPENROUTER_API_KEY": "sk-or-test-key"}):
            with patch("review_component.llm._post_json", side_effect=no_usage_post):
                prov = OpenRouterProvider(
                    completion_fn=chat_completion,
                    model="mock/legal-reviewer-v1",
                    model_catalog=_MOCK_CATALOG,
                    budget_guard=guard,
                )
                out = review(
                    case,
                    self.lookups,
                    ai_provider=prov,
                    mode="ai_only",
                    model_id="mock/legal-reviewer-v1",
                    verified_model=verify_model_availability("mock/legal-reviewer-v1", _MOCK_CATALOG),
                    budget_guard=guard,
                    telemetry_out=tel,
                )
        self.assertEqual(out["review_kind"], "full")
        self.assertIsNone(tel["actual_cost_usd"])
        self.assertEqual(tel["actual_cost_status"], "unknown")
        self.assertIsNone(guard.summary()["actual_cost_usd"])
        self.assertEqual(guard.summary()["actual_cost_status"], "unknown_partial")
        self.assertGreater(guard.committed_budget_usd, 0.0)
        self.assertGreater(tel["estimated_max_cost_usd"], 0.0)

    def test_10_multi_round_tool_calls_blocked_before_overspend(self):
        case = _bail_case()
        # Allow 1st tool-round request (~$0.017 worst case) with actual usage=$0.015, blocking Round 1 before overspend!
        guard = BudgetGuard(max_budget_usd=0.025, pricing=_VALID_PRICING)
        tool_resp = {
            "id": "gen-tool-1",
            "model": "mock/legal-reviewer-v1",
            "choices": [
                {
                    "finish_reason": "tool_calls",
                    "message": {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [
                            {
                                "id": "tc_1",
                                "type": "function",
                                "function": {"name": "lookup_law", "arguments": json.dumps({"query": "bail prior application"})},
                            }
                        ],
                    },
                }
            ],
            "usage": {"prompt_tokens": 500, "completion_tokens": 50, "cost": 0.015},
        }
        provider = MockAIProvider([tool_resp, _http_ai_resp(_valid_ai_payload())], model_id="mock/legal-reviewer-v1")
        tel: dict = {}
        out = review(
            case,
            self.lookups,
            ai_provider=provider,
            mode="hybrid",
            model_id="mock/legal-reviewer-v1",
            budget_guard=guard,
            telemetry_out=tel,
        )
        self.assertEqual(len(provider.calls), 1)  # Round 1 NEVER sent after tool call!
        self.assertEqual(guard.requests_attempted, 1)
        self.assertLessEqual(guard.committed_budget_usd, 0.025 + 1e-9)
        self.assertEqual(out["metadata"]["ai_status"], "budget_exhausted")
        self.assertEqual(out["findings"][0]["provenance"], "deterministic")

    def test_11_json_repair_blocked_before_overspend(self):
        case = _bail_case()
        guard = BudgetGuard(max_budget_usd=0.025, pricing=_VALID_PRICING)
        bad_json_resp = {
            "id": "gen-bad-1",
            "model": "mock/legal-reviewer-v1",
            "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": "INVALID NON-JSON {{{ "}}],
            "usage": {"prompt_tokens": 400, "completion_tokens": 20, "cost": 0.015},
        }
        provider = MockAIProvider([bad_json_resp, _http_ai_resp(_valid_ai_payload())], model_id="mock/legal-reviewer-v1")
        tel: dict = {}
        out = review(
            case,
            self.lookups,
            ai_provider=provider,
            mode="hybrid",
            model_id="mock/legal-reviewer-v1",
            budget_guard=guard,
            telemetry_out=tel,
        )
        self.assertEqual(len(provider.calls), 1)  # json_repair request NEVER executed!
        self.assertEqual(out["metadata"]["ai_status"], "budget_exhausted")
        self.assertEqual(len(out["findings"]), 1)
        self.assertEqual(out["findings"][0]["provenance"], "deterministic")

    def test_12_pass2_critic_blocked_before_overspend_preserves_pass1(self):
        case = _bail_case()
        guard = BudgetGuard(max_budget_usd=0.025, pricing=_VALID_PRICING)
        p1_resp = _http_ai_resp(
            _valid_ai_payload("Pass 1 preserved cleanly."),
            model="mock/legal-reviewer-v1",
            usage={"prompt_tokens": 400, "completion_tokens": 120, "cost": 0.015},
        )
        p2_resp = _http_ai_resp(_valid_ai_payload("Pass 2 should NOT run"), model="mock/legal-reviewer-v1")
        provider = MockAIProvider([p1_resp, p2_resp], model_id="mock/legal-reviewer-v1")
        tel: dict = {}
        out = review(
            case,
            self.lookups,
            ai_provider=provider,
            mode="ai_only",
            model_id="mock/legal-reviewer-v1",
            budget_guard=guard,
            telemetry_out=tel,
        )
        self.assertEqual(len(provider.calls), 1)  # Pass 2 critic NEVER called!
        self.assertEqual(guard.requests_attempted, 1)
        self.assertEqual(out["review_kind"], "full")
        self.assertTrue(any("pass2_critic_budget" in e for e in tel["errors"]))

    def test_13_mock_and_null_providers_cannot_satisfy_live_verification(self):
        case = _bail_case()
        with tempfile.TemporaryDirectory() as tmpdir:
            # 1. MockAIProvider rejected when allow_live_api=True!
            with patch.dict(os.environ, {"OPENROUTER_API_KEY": "sk-or-test-key"}):
                with self.assertRaises(RuntimeError):
                    run_round4_evaluation(
                        [case],
                        self.lookups,
                        modes=("ai_only",),
                        out_dir=tmpdir,
                        ai_provider_factory=lambda *_: MockAIProvider([_http_ai_resp(_valid_ai_payload())], model_id="mock/legal-reviewer-v1"),
                        model_id="mock/legal-reviewer-v1",
                        model_catalog=_MOCK_CATALOG,
                        max_budget_usd=5.0,
                        allow_live_api=True,
                    )

                # 2. NullAIProvider rejected for ai_only even offline!
                with self.assertRaises(RuntimeError):
                    run_round4_evaluation(
                        [case],
                        self.lookups,
                        modes=("ai_only",),
                        out_dir=tmpdir,
                        ai_provider_factory=lambda *_: NullAIProvider(),
                        model_id="mock/legal-reviewer-v1",
                        model_catalog=_MOCK_CATALOG,
                        max_budget_usd=5.0,
                        allow_live_api=False,
                    )

                # 3. Real OpenRouterProvider live path (with _post_json mocked) sets executed_live_api=True and enforces verified model & budget.
                def fake_live_post(url, headers, payload, timeout):
                    self.assertEqual(payload["model"], "mock/legal-reviewer-v1")
                    return _http_ai_resp(
                        _valid_ai_payload(),
                        model="mock/legal-reviewer-v1",
                        usage={"prompt_tokens": 120, "completion_tokens": 80, "cost": 0.00028},
                    )

                with patch("review_component.llm._post_json", side_effect=fake_live_post):
                    summary = run_round4_evaluation(
                        [case],
                        self.lookups,
                        modes=("ai_only",),
                        repeats=1,
                        out_dir=tmpdir,
                        run_id="r41_mocked_live_openrouter",
                        validator_fn=validate,
                        model_id="mock/legal-reviewer-v1",
                        model_catalog=_MOCK_CATALOG,
                        max_budget_usd=5.0,
                        allow_live_api=True,
                    )
                self.assertTrue(summary["executed_live_api"])
                self.assertEqual(summary["modes"]["ai_only"]["aggregate_latest"]["crashes_or_errors"], 0)
                self.assertGreater(summary["budget_summary"]["actual_cost_usd"], 0.0)

    def test_14_cli_refuses_live_without_model_budget_or_key_and_runs_deterministic(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            cases_dir = os.path.join(tmpdir, "cases")
            d01 = os.path.join(cases_dir, "D01")
            out_dir = os.path.join(tmpdir, "runs")
            os.makedirs(d01, exist_ok=True)
            with open(os.path.join(d01, "case.json"), "w", encoding="utf-8") as fh:
                json.dump(_bail_case(), fh)

            with patch.dict(os.environ, {"OPENROUTER_API_KEY": ""}, clear=False):
                # Missing --model on --live-approved -> refused cleanly (exit code 2)
                rc_nomodel = benchmark_r4_main([
                    "--cases-dir", cases_dir, "--out", out_dir,
                    "--mode", "ai_only", "--live-approved", "--max-budget-usd", "5.0",
                ])
                self.assertEqual(rc_nomodel, 2)

                # Non-positive --max-budget-usd -> refused cleanly (exit code 2)
                rc_nobudget = benchmark_r4_main([
                    "--cases-dir", cases_dir, "--out", out_dir,
                    "--mode", "hybrid", "--live-approved",
                    "--model", "mock/legal-reviewer-v1", "--max-budget-usd", "0",
                ])
                self.assertEqual(rc_nobudget, 2)

                # Missing OPENROUTER_API_KEY on --live-approved -> refused cleanly (exit code 2)
                rc_nokey = benchmark_r4_main([
                    "--cases-dir", cases_dir, "--out", out_dir,
                    "--mode", "ai_only", "--live-approved",
                    "--model", "mock/legal-reviewer-v1", "--max-budget-usd", "5.0",
                ])
                self.assertEqual(rc_nokey, 2)

                # deterministic_only runs cleanly offline with no model, budget, or key!
                rc_det = benchmark_r4_main([
                    "--cases-dir", cases_dir, "--out", out_dir,
                    "--run-id", "det_cli_ok", "--mode", "deterministic_only",
                ])
                self.assertEqual(rc_det, 0)
                self.assertTrue(os.path.exists(os.path.join(out_dir, "det_cli_ok", "run_summary.json")))


if __name__ == "__main__":
    unittest.main()
