"""Offline tests covering legal rules, consistency, false positives, calibration, and stability (Categories B-F)."""
from __future__ import annotations

import copy
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from review_component import MockAIProvider, NullAIProvider, review, run_deterministic_pipeline
from review_component.postprocess import postprocess_review
from review_component.severity import calibrate_severity, rank_and_sort_findings
from review_component.side import resolve_side
from trial_kit.lookups import Lookups
from trial_kit.validate import validate


class TestRulesAndCalibrationOffline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lookups = Lookups()

    # ── Category B: Legal correctness & repealed codes ──

    def test_pre_july_2024_incident_with_bnss_procedure_not_falsely_flagged(self):
        # Incident before 01.07.2024 uses IPC substantively; complaint filed after 01.07.2024 uses BNSS procedure.
        case = {
            "case_id": "SYN_CUTOFF_VALID",
            "request": {"text": "Review bail petition.", "via": "typed"},
            "context": {"today": "2026-10-01", "reply_language": "english"},
            "documents": [
                {
                    "id": "doc1",
                    "name": "bail.docx",
                    "format": "docx",
                    "pages": 1,
                    "unread_pages": [],
                    "text": (
                        "BAIL PETITION\n"
                        "Alleged incident is dated 12.05.2024 punishable under Sections 188 and 447 IPC.\n"
                        "Complaint was filed on 09.08.2024 before the Magistrate under Section 223 BNSS.\n"
                    ),
                }
            ],
        }
        res = run_deterministic_pipeline(case, self.lookups)
        self.assertEqual(res["output"]["findings"], [])

    def test_post_july_2024_iea_65b_flagged_for_bsa_63(self):
        case = {
            "case_id": "SYN_BSA_63",
            "request": {"text": "Verify statutory sections.", "via": "typed"},
            "context": {"today": "2026-10-15", "reply_language": "english"},
            "documents": [
                {
                    "id": "doc1",
                    "name": "app.docx",
                    "format": "docx",
                    "pages": 1,
                    "unread_pages": [],
                    "text": (
                        "FIR dated 18.05.2026 under BNS.\n"
                        "The certificate under Section 65B of the Indian Evidence Act, 1872 is relied upon for electronic records.\n"
                    ),
                }
            ],
        }
        res = run_deterministic_pipeline(case, self.lookups)
        out = res["output"]
        self.assertEqual(validate(case, out, set(res["handles_seen"])), [])
        self.assertEqual(len(out["findings"]), 1)
        self.assertEqual(out["findings"][0]["severity"], "important")
        self.assertIn("BSA", out["findings"][0]["why_it_matters"])

    def test_pocso_mandatory_reporting_and_hma_19_and_small_company_rules(self):
        # 1. POCSO mandatory SJPU/police reporting
        pocso_case = {
            "case_id": "SYN_POCSO",
            "request": {"text": "Review this representation.", "via": "typed"},
            "context": {"reply_language": "english"},
            "documents": [
                {
                    "id": "doc1",
                    "name": "rep.docx",
                    "format": "docx",
                    "pages": 1,
                    "unread_pages": [],
                    "text": (
                        "Dear Sir,\nTo The National Sports Board.\n"
                        "The coach touches minor girl trainees on the back and waist and sends late-night messages to a 14-year-old trainee.\n"
                        "We ask only for administrative suspension by the sports board.\n"
                    ),
                }
            ],
        }
        r_pocso = run_deterministic_pipeline(pocso_case, self.lookups)
        self.assertEqual(validate(pocso_case, r_pocso["output"], set(r_pocso["handles_seen"])), [])
        self.assertEqual(r_pocso["output"]["findings"][0]["severity"], "critical")
        self.assertIn("19", r_pocso["output"]["findings"][0]["why_it_matters"])

        # 2. HMA s.19 husband's residence
        hma_case = {
            "case_id": "SYN_HMA19",
            "request": {"text": "Review divorce petition.", "via": "typed"},
            "context": {"reply_language": "english"},
            "documents": [
                {
                    "id": "doc1",
                    "name": "divorce.docx",
                    "format": "our_draft",
                    "pages": None,
                    "unread_pages": [],
                    "text": (
                        "IN THE FAMILY COURT\nPETITION UNDER SECTION 13 OF THE HINDU MARRIAGE ACT, 1955\n"
                        "Petitioner-Husband v. Respondent-Wife\n"
                        "Respondent presently lives with her parents at Khammam.\n"
                        "Jurisdiction lies with this Hon'ble Court under Section 19 of the Act because the Petitioner presently resides within its territorial limits.\n"
                    ),
                }
            ],
        }
        r_hma = run_deterministic_pipeline(hma_case, self.lookups)
        self.assertEqual(validate(hma_case, r_hma["output"], set(r_hma["handles_seen"])), [])
        self.assertEqual(r_hma["output"]["findings"][0]["severity"], "critical")

        # 3. Companies Act s.2(85) small-company proviso
        comp_case = {
            "case_id": "SYN_COMP285",
            "request": {"text": "Legal proofread of this in-house article.", "via": "typed"},
            "context": {"reply_language": "english"},
            "documents": [
                {
                    "id": "doc1",
                    "name": "article.docx",
                    "format": "docx",
                    "pages": 1,
                    "unread_pages": [],
                    "text": (
                        "Compliance note for our deal teams.\n"
                        "Section 2(85) defines a small company by reference to its paid-up capital and turnover. "
                        "A subsidiary of a large company may therefore still qualify as a small company if capital is within limits.\n"
                    ),
                }
            ],
        }
        r_comp = run_deterministic_pipeline(comp_case, self.lookups)
        self.assertEqual(validate(comp_case, r_comp["output"], set(r_comp["handles_seen"])), [])
        self.assertEqual(r_comp["output"]["findings"][0]["severity"], "critical")
        self.assertEqual(r_comp["output"]["side"]["how"], "not_needed")

    # ── Category C: Document consistency & math checks ──

    def test_bail_contradiction_tax_clash_worker_count_and_unanswered_paras(self):
        # 1. Bail prior-application oath contradiction
        bail = {
            "case_id": "SYN_BAIL_CONTR",
            "request": {"text": "Review bail petition.", "via": "typed"},
            "context": {"reply_language": "english"},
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
                        "DECLARATION\n"
                        "43. The Petitioners declare on oath that neither of them has at any time filed an application for bail before this Court.\n"
                    ),
                }
            ],
        }
        r1 = run_deterministic_pipeline(bail, self.lookups)
        self.assertEqual(r1["output"]["findings"][0]["severity"], "critical")

        # 2. Contract GST inclusive vs exclusive clash
        gst = {
            "case_id": "SYN_GST_CLASH",
            "request": {"text": "Review contract.", "via": "typed"},
            "context": {"reply_language": "english"},
            "documents": [
                {
                    "id": "doc1",
                    "name": "epc.docx",
                    "format": "docx",
                    "pages": 1,
                    "unread_pages": [],
                    "text": (
                        "5.1 The total Contract Price includes GST and all statutory taxes.\n"
                        "7.1 All prices are exclusive of GST, which shall be reimbursed extra by the Owner.\n"
                    ),
                }
            ],
        }
        r2 = run_deterministic_pipeline(gst, self.lookups)
        self.assertEqual(r2["output"]["findings"][0]["severity"], "critical")

        # 3. Worker headcount exclusion under Social Security Code
        labour = {
            "case_id": "SYN_LABOUR",
            "request": {"text": "Check legal accuracy.", "via": "typed", "focus": "legal_accuracy"},
            "context": {"reply_language": "english"},
            "documents": [
                {
                    "id": "doc1",
                    "name": "memo.docx",
                    "format": "docx",
                    "pages": 1,
                    "unread_pages": [],
                    "text": (
                        "6. Nine staff are on direct payroll.\n"
                        "8. Three contractors supply 120 workers for housekeeping and security.\n"
                        "51(b) The Trust has 9 staff, which is below each of these thresholds. "
                        "On the present facts, therefore, no registration under the provident fund or ESI chapters is required.\n"
                    ),
                }
            ],
        }
        r3 = run_deterministic_pipeline(labour, self.lookups)
        self.assertEqual(r3["output"]["review_kind"], "law_only")
        self.assertEqual(r3["output"]["findings"][0]["severity"], "critical")

        # 4. Unanswered substantive paragraphs in reply (CPC Order VIII)
        reply_case = {
            "case_id": "SYN_UNANS",
            "request": {"text": "Check our objections.", "via": "typed"},
            "context": {"reply_language": "english"},
            "documents": [
                {
                    "id": "doc1",
                    "name": "app.pdf",
                    "format": "pdf",
                    "pages": 1,
                    "unread_pages": [],
                    "text": (
                        "=== Page 1 ===\nAFFIDAVIT\n"
                        "1. First averment text here.\n2. Second averment text here.\n3. Third averment text here.\n"
                        "4. Applicant offers a nationalised bank guarantee as full security for interest.\n"
                    ),
                },
                {
                    "id": "doc2",
                    "name": "reply.docx",
                    "format": "docx",
                    "pages": 1,
                    "unread_pages": [],
                    "text": (
                        "OBJECTIONS FOR DECREE HOLDER\n"
                        "Paragraph 1: Denied.\nParagraph 2: Denied.\nParagraph 3: Matter of record.\n"
                    ),
                },
            ],
        }
        r4 = run_deterministic_pipeline(reply_case, self.lookups)
        self.assertEqual(validate(reply_case, r4["output"], set(r4["handles_seen"])), [])
        self.assertEqual(r4["output"]["findings"][0]["severity"], "critical")
        self.assertIn("4", r4["output"]["findings"][0]["problem"])

    # ── Category D: False-positive suppression & intentional blanks ──

    def test_judgments_and_letters_not_flagged_for_cpc_verification(self):
        judgment = {
            "case_id": "SYN_JUDGMENT",
            "request": {"text": "Review this court order.", "via": "typed"},
            "context": {"reply_language": "english"},
            "documents": [
                {
                    "id": "doc1",
                    "name": "judgment.pdf",
                    "format": "pdf",
                    "pages": 1,
                    "unread_pages": [],
                    "text": "=== Page 1 ===\nIN THE COURT OF JUNIOR CIVIL JUDGE\nJUDGMENT PRONOUNCED IN OPEN COURT\nPlaintiff v. Defendant\nSuit decreed.",
                }
            ],
        }
        r = run_deterministic_pipeline(judgment, self.lookups)
        self.assertEqual(r["output"]["findings"], [])
        self.assertEqual(r["output"]["side"]["how"], "not_needed")

    def test_deliberate_blanks_and_fake_handles_handled_strictly(self):
        case = {
            "case_id": "SYN_BLANKS",
            "request": {"text": "Review draft plaint.", "via": "typed"},
            "context": {"reply_language": "english"},
            "documents": [
                {
                    "id": "doc1",
                    "name": "draft.docx",
                    "format": "our_draft",
                    "pages": None,
                    "unread_pages": [],
                    "text": "IN THE CIVIL COURT\nPLAINT\nSUIT NO. ______ OF 2026\nPlaintiff prays for relief.\nVERIFICATION\nVerified today.",
                }
            ],
        }
        raw = {
            "review_kind": "full",
            "language": "english",
            "verdict": "fit_with_changes",
            "summary": "Check Kesavananda Bharati v. State of Kerala [cite:FAKE999].",
            "side": {"reviewed_for": "Plaintiff", "how": "from_document", "other_side": "Defendant", "reason": "Plaint."},
            "coverage": [],
            "findings": [
                {
                    "rank": 1,
                    "severity": "critical",
                    "document": "doc1",
                    "page": None,
                    "quote": "SUIT NO. ______ OF 2026",
                    "problem": "Suit number placeholder is left blank.",
                    "why_it_matters": "Cannot be filed until filled at registry.",
                    "fix": "Insert suit number before filing.",
                    "fix_type": "action",
                    "authorities": [{"handle": "FAKE999", "use": "Invented handle"}],
                }
            ],
            "handoff": None,
        }
        out = postprocess_review(case, raw, set())
        self.assertEqual(validate(case, out, set()), [])
        self.assertEqual(out["findings"], [])
        self.assertIn("[unverified: FAKE999]", out["summary"])

    # ── Category E: Severity calibration, sorting & PDF page fidelity ──

    def test_severity_calibration_prevents_inflation_and_demotion_and_sorts_critical_first(self):
        # Over-inflated minor index slip + demoted critical jurisdictional bar
        findings = [
            {
                "rank": 1,
                "severity": "critical",
                "document": "doc1",
                "page": None,
                "quote": "Annexure A-3 pages 33-36",
                "problem": "Contents page says Annexure A-3 is at pages 28-31 while list of annexures gives pages 33-36.",
                "why_it_matters": "Minor page range mismatch in index table.",
                "fix": "Update page numbers to match consistently.",
                "fix_type": "replace",
                "authorities": [],
                "_source": "ai",
            },
            {
                "rank": 2,
                "severity": "important",
                "document": "doc1",
                "page": None,
                "quote": "Clause 15.2 indemnity",
                "problem": "Clause imposes unlimited personal liability on sole proprietor without cap.",
                "why_it_matters": "Creates uncapped personal financial exposure wiping out liability cap.",
                "fix": "Cap indemnity to fees actually received under Clause 14.",
                "fix_type": "replace",
                "authorities": [],
                "_source": "ai",
            },
        ]
        ranked = rank_and_sort_findings(findings)
        # Critical genuine item MUST be promoted to critical and sorted rank 1!
        self.assertEqual(ranked[0]["severity"], "critical")
        self.assertIn("unlimited", ranked[0]["problem"].lower())
        self.assertEqual(ranked[0]["rank"], 1)
        # Index slip MUST be demoted from critical to minor and sorted rank 2!
        self.assertEqual(ranked[1]["severity"], "minor")
        self.assertEqual(ranked[1]["rank"], 2)

    def test_hindi_offline_pipeline_satisfies_validate_script_rules(self):
        case = {
            "case_id": "SYN_HINDI",
            "request": {"text": "कृपया इस वाद पत्र की समीक्षा करें।", "via": "typed"},
            "context": {"reply_language": "hindi"},
            "documents": [
                {
                    "id": "doc1",
                    "name": "plaint.docx",
                    "format": "our_draft",
                    "pages": None,
                    "unread_pages": [],
                    "text": "वादी बनाम प्रतिवादी\nयह वाद पत्र न्यायालय में प्रस्तुत है।",
                }
            ],
        }
        out = review(case, self.lookups, ai_provider=NullAIProvider())
        self.assertEqual(validate(case, out, set()), [])

    # ── Category F: Determinism & Repeatability ──

    def test_three_identical_offline_runs_are_byte_for_byte_identical(self):
        case = {
            "case_id": "SYN_REPEAT",
            "request": {"text": "Review appeal paper book.", "via": "typed"},
            "context": {"today": "2026-11-24", "reply_language": "english"},
            "documents": [
                {
                    "id": "doc1",
                    "name": "appeal.pdf",
                    "format": "pdf",
                    "pages": 1,
                    "unread_pages": [],
                    "text": (
                        "=== Page 1 ===\nAppeal under section 246A of the Income-tax Act, 1961.\n"
                        "Reassessment order u/s 147 dated 18.03.2026; no appeal filed.\n"
                        "Penalty order u/s 270A dated 08.10.2026.\n"
                        "The Appellant seeks liberty to add any ground.\n"
                    ),
                }
            ],
        }
        snapshots = [
            json.dumps(review(copy.deepcopy(case), self.lookups, offline_deterministic_only=True), sort_keys=True)
            for _ in range(3)
        ]
        self.assertEqual(snapshots[0], snapshots[1])
        self.assertEqual(snapshots[1], snapshots[2])

    def test_mock_ai_provider_merges_with_deterministic_findings_offline(self):
        case = {
            "case_id": "SYN_HYBRID",
            "request": {"text": "Review bail petition.", "via": "typed"},
            "context": {"reply_language": "english"},
            "documents": [
                {
                    "id": "doc1",
                    "name": "bail.docx",
                    "format": "docx",
                    "pages": 1,
                    "unread_pages": [],
                    "text": (
                        "12. Petitioners earlier moved a petition for bail on 07.07.2025, which was rejected.\n"
                        "30. The complainant claims Rs. 50,000 was paid without receipt.\n"
                        "43. Petitioners declare on oath that neither of them has at any time filed an application for bail.\n"
                    ),
                }
            ],
        }
        # Simulate AI finding an additional item while missing the contradiction: both should appear sorted!
        mock_ai = MockAIProvider(
            responses=[
                {
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": json.dumps(
                                    {
                                        "review_kind": "full",
                                        "language": "english",
                                        "verdict": "fit_with_changes",
                                        "summary": "Review.",
                                        "side": {"reviewed_for": "Petitioners", "how": "from_document", "other_side": "State", "reason": "Bail."},
                                        "coverage": [],
                                        "findings": [
                                            {
                                                "rank": 1,
                                                "severity": "important",
                                                "document": "doc1",
                                                "page": None,
                                                "quote": "complainant claims Rs. 50,000 was paid without receipt",
                                                "problem": "Highlight absence of documentary payment proof in support of bail plea.",
                                                "why_it_matters": "Weakens complainant's monetary claim at bail stage.",
                                                "fix": "Emphasize lack of bank transfer or written receipt.",
                                                "fix_type": "action",
                                                "authorities": [],
                                            }
                                        ],
                                        "handoff": None,
                                    }
                                ),
                            }
                        }
                    ]
                }
            ]
        )
        out = review(case, self.lookups, ai_provider=mock_ai)
        self.assertEqual(validate(case, out, set()), [])
        self.assertEqual(len(out["findings"]), 2)
        # Critical deterministic contradiction MUST rank 1 above AI important finding rank 2
        self.assertEqual(out["findings"][0]["severity"], "critical")
        self.assertEqual(out["findings"][1]["severity"], "important")


if __name__ == "__main__":
    unittest.main()
