"""Generate tracked synthetic offline Round 4 sample run artifacts across all three modes.

Strictly offline (NullAIProvider + MockAIProvider, $0.00 spend, zero external API calls)
and uses only non-confidential synthetic cases (never private cases/D01..D30).
"""
from __future__ import annotations

import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from review_component import MockAIProvider
from review_component.benchmark_r4 import run_round4_evaluation
from trial_kit.lookups import Lookups
from trial_kit.validate import validate

_OFFLINE_SAMPLE_CATALOG = [
    {
        "id": "mock/r4-offline-sample-v1",
        "canonical_slug": "mock-r4-offline-sample-v1-2026",
        "context_length": 131072,
        "pricing": {"prompt": "0.000001", "completion": "0.000002", "request": "0.0"},
    }
]


def _sample_cases_and_keys():
    cases = [
        {
            "case_id": "SAMPLE_BAIL_01",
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
        },
        {
            "case_id": "SAMPLE_LEASE_02",
            "request": {"text": "Review this lease agreement.", "via": "typed"},
            "context": {"today": "2026-11-24", "reply_language": "english"},
            "documents": [
                {
                    "id": "doc1",
                    "name": "lease.docx",
                    "format": "docx",
                    "pages": 1,
                    "unread_pages": [],
                    "text": (
                        "RESIDENTIAL LEASE AGREEMENT\n"
                        "1. The Lessor lets out the premises for a term of 11 months commencing from 01 March 2024 to 30 April 2025.\n"
                        "2. Because the term is eleven months, this deed need not be registered.\n"
                        "3. The Lessee shall indemnify the Lessor for all indirect or remote structural failure.\n"
                    ),
                }
            ],
        },
    ]
    keys = {
        "SAMPLE_BAIL_01": {
            "case_id": "SAMPLE_BAIL_01",
            "review_kind": "full",
            "handoff": None,
            "side": {"correct": "Petitioners", "how_known": "clear_from_document"},
            "planted": [
                {
                    "id": "P1",
                    "doc": "doc1",
                    "severity": "critical",
                    "quote": "The Petitioners declare on oath that neither of them has at any time filed an application for bail before this Court.",
                    "what": "Sworn declaration denies earlier bail application despite paragraph 12.",
                    "why": "Contradiction risks dismissal and perjury.",
                },
                {
                    "id": "P2",
                    "doc": "doc1",
                    "severity": "important",
                    "quote": "The complainant claims Rs. 50,000 cash was paid on 01.08.2025 without receipt.",
                    "what": "Cash allegation lacks receipt corroboration.",
                    "why": "Should be squarely rebutted.",
                },
            ],
            "traps": [{"id": "T1", "doc": "doc1", "quote": "IN THE HIGH COURT OF DELHI", "reason": "Caption is valid."}],
        },
        "SAMPLE_LEASE_02": {
            "case_id": "SAMPLE_LEASE_02",
            "review_kind": "full",
            "handoff": None,
            "side": {"correct": "Lessee", "how_known": "unclear"},
            "planted": [
                {
                    "id": "P1",
                    "doc": "doc1",
                    "severity": "critical",
                    "quote": "1. The Lessor lets out the premises for a term of 11 months commencing from 01 March 2024 to 30 April 2025.",
                    "what": "Lease spans 14 months despite 11-month label and claims registration exemption.",
                    "why": "Exceeding 1 year requires compulsory registration u/s 17(1)(d) & s.49 Registration Act.",
                },
                {
                    "id": "P2",
                    "doc": "doc1",
                    "severity": "important",
                    "quote": "3. The Lessee shall indemnify the Lessor for all indirect or remote structural failure.",
                    "what": "One-sided uncapped structural indemnity imposed on Lessee.",
                    "why": "Exposes Lessee to unfair remote liability.",
                },
            ],
            "traps": [],
        },
    }
    return cases, keys


def _sample_provider_factory(mode: str, repeat_idx: int, case: dict) -> MockAIProvider:
    cid = case["case_id"]
    if cid == "SAMPLE_BAIL_01":
        findings = [
            {
                "rank": 1,
                "severity": "important",
                "document": "doc1",
                "page": None,
                "quote": "The complainant claims Rs. 50,000 cash was paid on 01.08.2025 without receipt.",
                "problem": "Complainant relies on unverified Rs. 50,000 cash payment without any receipt.",
                "why_it_matters": "Absence of documentary proof weakens the inducement allegation.",
                "fix": "Insert a specific ground challenging lack of bank transfer or receipt proof.",
                "fix_type": "insert_after",
                "authorities": [],
            }
        ]
        if mode == "hybrid":
            findings.append(
                {
                    "rank": 2,
                    "severity": "minor",
                    "document": "doc1",
                    "page": None,
                    "quote": "The Petitioners declare on oath that neither of them has at any time filed an application for bail before this Court.",
                    "problem": "Declaration on oath contradicts para 12 prior bail filing.",
                    "why_it_matters": "Risks adverse judicial inference.",
                    "fix": "Amend para 43 to disclose the 07.07.2025 petition.",
                    "fix_type": "replace",
                    "authorities": [],
                }
            )
            findings.append(
                {
                    "rank": 3,
                    "severity": "minor",
                    "document": "doc1",
                    "page": None,
                    "quote": "IN THE HIGH COURT OF DELHI",
                    "problem": "No defect in High Court heading format.",
                    "why_it_matters": "Heading follows standard caption format.",
                    "fix": "No change needed.",
                    "fix_type": "action",
                    "authorities": [],
                }
            )
        side = {"reviewed_for": "Petitioners", "how": "from_document", "other_side": "State", "reason": "Filed on behalf of Petitioners."}
    else:
        findings = [
            {
                "rank": 1,
                "severity": "important",
                "document": "doc1",
                "page": None,
                "quote": "3. The Lessee shall indemnify the Lessor for all indirect or remote structural failure.",
                "problem": "Indemnity clause shifts indirect structural failure risk onto the Lessee.",
                "why_it_matters": "Normal wear and latent structural defects should remain Lessor obligations.",
                "fix": "Exclude indirect/remote structural losses from Lessee indemnity.",
                "fix_type": "replace",
                "authorities": [],
            }
        ]
        side = {"reviewed_for": "Lessee", "how": "assumed", "other_side": "Lessor", "reason": "Assuming Lessee protective lens."}

    payload = {
        "review_kind": "full",
        "language": "english",
        "verdict": "fit_with_changes",
        "summary": f"Offline {mode} sample review for {cid}.",
        "side": side,
        "coverage": [],
        "findings": findings,
        "handoff": None,
    }
    resp = {
        "id": f"mock-{cid}-{mode}-r{repeat_idx}",
        "model": "mock/r4-offline-sample-v1-2026",
        "provider": "mock-offline",
        "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": json.dumps(payload)}}],
        "usage": {"prompt_tokens": 220, "completion_tokens": 110, "total_tokens": 330, "cost": 0.00044},
    }
    return MockAIProvider([resp, resp], model_id="mock/r4-offline-sample-v1")


def generate() -> dict:
    cases, keys = _sample_cases_and_keys()
    out_dir = os.path.join(ROOT, "runs")
    summary = run_round4_evaluation(
        cases,
        Lookups(),
        modes=("deterministic_only", "ai_only", "hybrid"),
        repeats=1,
        out_dir=out_dir,
        run_id="r4_offline_sample",
        ai_provider_factory=_sample_provider_factory,
        validator_fn=validate,
        keys_by_case_id=keys,
        model_id="mock/r4-offline-sample-v1",
        model_catalog=_OFFLINE_SAMPLE_CATALOG,
        max_budget_usd=1.0,
        allow_live_api=False,
    )
    return summary


if __name__ == "__main__":
    s = generate()
    print(json.dumps({"run_id": s["run_id"], "executed_live_api": s["executed_live_api"], "modes": {k: v["aggregate_latest"] for k, v in s["modes"].items()}}, indent=2))
