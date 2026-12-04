"""Round 4.4 Stage 1–4 regression tests for trustworthy status, PDF revisions/text, classification & UI."""
from __future__ import annotations

import json
import os
import sys
import threading
import unittest
import urllib.request
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from gui_server import create_server
from review_component import MockAIProvider, review, run_deterministic_pipeline
from review_component.extractors import extract_events, infer_document_roles
from review_component.ingestion import ingest_uploaded_file
from review_component.limitation import LimitationEngine
from review_component.status import classify_case_documents
from tests.test_round4_2_gui import build_synthetic_pdf
from trial_kit.lookups import Lookups
from trial_kit.validate import validate


def _mock_ai_msg(payload: dict) -> dict:
    return {
        "id": "gen-r44-mock",
        "model": "mock/legal-reviewer-v1",
        "choices": [{"message": {"role": "assistant", "content": json.dumps(payload)}}],
        "usage": {"prompt_tokens": 100, "completion_tokens": 50, "cost": 0.0001},
    }


class TestStage1TrustworthyStatusModel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lookups = Lookups()

    def test_01_unsupported_sc_judgment_never_claims_fit_to_use(self):
        case = {
            "case_id": "R44_SC_JUDG",
            "request": {"text": "Review this document carefully.", "via": "typed"},
            "context": {"reply_language": "english"},
            "documents": [
                {
                    "id": "doc1",
                    "name": "SC_Appeal_Judgment.pdf",
                    "format": "pdf",
                    "pages": 2,
                    "unread_pages": [],
                    "text": (
                        "=== Page 1 ===\nREPORTABLE\nIN THE SUPREME COURT OF INDIA\n"
                        "CIVIL APPELLATE JURISDICTION\nCIVIL APPEAL NO. 10610 OF 2017\n"
                        "STATE OF UTTAR PRADESH & OTHERS ...APPELLANTS\nVERSUS\nMAWANA SUGARS LIMITED ...RESPONDENT\n"
                        "J U D G M E N T\nAMITAVA ROY,J.\nLeave granted.\n"
                        "=== Page 2 ===\nThe earlier High Court writ petition under Article 226 was disposed of.\n"
                        "The appeal is allowed in part. Date : 18-08-2017\n"
                    ),
                }
            ],
        }
        tel: dict = {}
        with patch("review_component.llm._post_json", side_effect=AssertionError("No OpenRouter call allowed!")):
            out = review(case, self.lookups, mode="deterministic_only", telemetry_out=tel)

        self.assertEqual(validate(case, out, set(tel["handles_seen"])), [])
        self.assertNotEqual(out.get("verdict"), "fit_to_use")
        self.assertIsNone(out.get("verdict"))
        self.assertEqual(out["review_kind"], "could_not_review")

        meta = out["metadata"]
        self.assertEqual(meta["review_status"], "unsupported_document_type")
        self.assertFalse(meta["substantive_review_complete"])
        self.assertEqual(meta["intended_review_kind"], "full")
        self.assertEqual(meta["ai_status"], "offline_skipped")

        rep = meta["review_status_report"]
        self.assertEqual(rep["ingestion"]["status"], "complete")
        self.assertEqual(rep["text_extraction"]["status"], "complete")
        self.assertEqual(rep["document_classification"]["primary_type"], "court_judgment")
        self.assertFalse(rep["document_classification"]["supported_for_deterministic_review"])
        self.assertEqual(rep["checks_executed"]["calculations_count"], 0)
        self.assertEqual(rep["authority_verification"]["status"], "prefetched_unused")
        self.assertEqual(rep["ai_execution"]["ai_status"], "offline_skipped")
        self.assertTrue(any(s["rule_id"] == "AI_SUBSTANTIVE_MERITS_AND_PRECEDENT_REVIEW" for s in rep["checks_skipped"]))

    def test_02_supported_doc_with_zero_findings_and_no_ai_is_parsed_only(self):
        case = {
            "case_id": "R44_PARSED_ONLY",
            "request": {"text": "Review this agreement.", "via": "typed"},
            "context": {"reply_language": "english"},
            "documents": [
                {
                    "id": "doc1",
                    "name": "service_agreement.docx",
                    "format": "docx",
                    "pages": None,
                    "unread_pages": [],
                    "text": (
                        "THIS SERVICE AGREEMENT is executed on 01.05.2026 between Alpha Pvt. Ltd. and Beta LLP.\n"
                        "Clause 1: Services shall be delivered against monthly invoices payable within 30 days.\n"
                    ),
                }
            ],
        }
        res = run_deterministic_pipeline(case, self.lookups)
        out = res["output"]
        self.assertEqual(validate(case, out, set(res["handles_seen"])), [])
        self.assertIsNone(out.get("verdict"))
        self.assertEqual(out["review_kind"], "could_not_review")
        self.assertEqual(out["metadata"]["review_status"], "parsed_only")
        self.assertFalse(out["metadata"]["substantive_review_complete"])

    def test_03_minor_deterministic_finding_without_ai_never_claims_fit_to_use(self):
        case = {
            "case_id": "R44_MINOR_ONLY",
            "request": {"text": "Review this plaint.", "via": "typed"},
            "context": {"reply_language": "english"},
            "documents": [
                {
                    "id": "doc1",
                    "name": "plaint_dup.docx",
                    "format": "docx",
                    "pages": 1,
                    "unread_pages": [],
                    "text": (
                        "IN THE CIVIL COURT\nO.S. No. 10 of 2026\n"
                        "1. The Plaintiff agreed to supply precision steel fasteners to the Defendant under the purchase order.\n"
                        "2. The Plaintiff agreed to supply precision steel fasteners to the Defendant under the purchase order.\n"
                        "VERIFICATION: Verified today.\n"
                    ),
                }
            ],
        }
        res = run_deterministic_pipeline(case, self.lookups)
        out = res["output"]
        self.assertEqual(validate(case, out, set(res["handles_seen"])), [])
        self.assertEqual(len(out["findings"]), 1)
        self.assertEqual(out["findings"][0]["severity"], "minor")
        self.assertEqual(out["verdict"], "fit_with_changes")
        self.assertEqual(out["metadata"]["review_status"], "partially_reviewed")
        self.assertFalse(out["metadata"]["substantive_review_complete"])
        self.assertTrue(out["metadata"]["partial_review"])

    def test_04_ai_full_coverage_vs_partial_pdf_fit_to_use_gating(self):
        ai_clean = {
            "review_kind": "full",
            "language": "english",
            "verdict": "fit_to_use",
            "summary": "Thorough legal review performed with no defects identified.",
            "side": {"reviewed_for": "Client", "how": "from_document", "other_side": "Vendor", "reason": "Contract."},
            "coverage": [{"document": "doc1", "read": "full", "pages_not_read": [], "note": "All read."}],
            "findings": [],
            "handoff": None,
        }
        full_case = {
            "case_id": "R44_AI_FULL",
            "request": {"text": "Review contract.", "via": "typed"},
            "context": {"reply_language": "english"},
            "documents": [
                {
                    "id": "doc1",
                    "name": "contract.docx",
                    "format": "docx",
                    "pages": None,
                    "unread_pages": [],
                    "text": "Agreement dated 01.05.2026 between Client and Vendor for software maintenance.",
                }
            ],
        }
        out_full = review(
            full_case,
            self.lookups,
            ai_provider=MockAIProvider([_mock_ai_msg(ai_clean)], model_id="mock/legal-reviewer-v1"),
            mode="ai_only",
            model_id="mock/legal-reviewer-v1",
        )
        self.assertEqual(out_full["verdict"], "fit_to_use")
        self.assertEqual(out_full["metadata"]["review_status"], "substantively_reviewed")
        self.assertTrue(out_full["metadata"]["substantive_review_complete"])

        partial_pdf_case = {
            "case_id": "R44_AI_PARTIAL_PDF",
            "request": {"text": "Review bundle.", "via": "typed"},
            "context": {"reply_language": "english"},
            "documents": [
                {
                    "id": "doc1",
                    "name": "partial.pdf",
                    "format": "pdf",
                    "pages": 2,
                    "unread_pages": [{"page": 2, "why": "Scanned image"}],
                    "text": "=== Page 1 ===\nAgreement dated 01.05.2026 between Client and Vendor.\n=== Page 2: NOT READ (Scanned image); nothing from it is here ===\n",
                }
            ],
        }
        out_part = review(
            partial_pdf_case,
            self.lookups,
            ai_provider=MockAIProvider([_mock_ai_msg(ai_clean)], model_id="mock/legal-reviewer-v1"),
            mode="ai_only",
            model_id="mock/legal-reviewer-v1",
        )
        self.assertEqual(validate(partial_pdf_case, out_part, set()), [])
        self.assertNotEqual(out_part["verdict"], "fit_to_use")
        self.assertEqual(out_part["verdict"], "fit_with_changes")
        self.assertEqual(out_part["metadata"]["review_status"], "partially_reviewed")
        self.assertFalse(out_part["metadata"]["substantive_review_complete"])
        self.assertTrue(out_part["metadata"]["partial_review"])

    def test_05_gui_api_exposes_9_dimension_status_and_warning_ui(self):
        srv = create_server("127.0.0.1", 0, lookups=self.lookups)
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5) as resp:
                html_str = resp.read().decode("utf-8")
            self.assertIn("Truthful Review Scope", html_str)
            self.assertIn("reviewScopeDetails", html_str)

            up_payload = json.dumps(
                {
                    "filename": "SC_Order.txt",
                    "text": "IN THE SUPREME COURT OF INDIA\nCIVIL APPEAL NO. 10610 OF 2017\nJ U D G M E N T\nLeave granted.\n",
                }
            ).encode("utf-8")
            req_up = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/review/upload",
                data=up_payload,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req_up, timeout=5) as r_up:
                uid = json.loads(r_up.read().decode("utf-8"))["upload"]["upload_id"]

            run_payload = json.dumps({"upload_ids": [uid], "mode": "deterministic_only"}).encode("utf-8")
            req_run = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/review/run",
                data=run_payload,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req_run, timeout=5) as r_run:
                rev = json.loads(r_run.read().decode("utf-8"))

            ov = rev["overview"]
            self.assertEqual(ov["review_status"], "unsupported_document_type")
            self.assertFalse(ov["substantive_review_complete"])
            self.assertIsNone(ov["verdict"])
            self.assertEqual(ov["review_kind"], "could_not_review")
            self.assertEqual(ov["intended_review_kind"], "full")
            self.assertTrue(ov["validate_pass"])
            self.assertIn("review_status_report", ov)
            self.assertGreaterEqual(len(ov["disclosure_reasons"]), 1)
        finally:
            srv.shutdown()
            srv.server_close()


def _append_incremental_pdf_revision(base_pdf: bytes, updated_objects: dict[int, bytes], new_trailer_extra: str = "") -> bytes:
    """Append a valid PDF incremental update referencing base xref via /Prev."""
    import re as _re

    sx_matches = list(_re.finditer(rb"startxref\s+(\d+)", base_pdf))
    prev_xref = int(sx_matches[-1].group(1))
    td_match = list(_re.finditer(rb"trailer\s*(<<[\s\S]*?>>)\s*startxref", base_pdf))[-1]
    base_size_m = _re.search(rb"/Size\s+(\d+)", td_match.group(1))
    base_root_m = _re.search(rb"/Root\s+(\d+\s+\d+\s+R)", td_match.group(1))
    old_size = int(base_size_m.group(1))
    new_size = max([old_size] + [onum + 1 for onum in updated_objects])
    root_ref = base_root_m.group(1).decode("ascii")

    out = bytearray(base_pdf)
    if not out.endswith(b"\n"):
        out.extend(b"\n")
    offsets: dict[int, int] = {}
    for onum in sorted(updated_objects):
        offsets[onum] = len(out)
        out.extend(f"{onum} 0 obj\n".encode("ascii"))
        out.extend(updated_objects[onum])
        out.extend(b"\nendobj\n")

    xref_pos = len(out)
    out.extend(b"xref\n")
    for onum in sorted(updated_objects):
        out.extend(f"{onum} 1\n{offsets[onum]:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer\n<< /Size {new_size} /Root {root_ref} /Prev {prev_xref}{(' ' + new_trailer_extra) if new_trailer_extra else ''} >>\n"
        f"startxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(out)


class TestStage2PdfIncrementalAndPositioning(unittest.TestCase):
    def test_01_incremental_revision_updates_page_content(self):
        base = build_synthetic_pdf([{"lines": ["Original Page One Text."]}], compress=False)
        # Base objects: 1=Catalog, 2=Pages, 3=Font, 4=Image, 5=Page1 Content, 6=Page1
        new_stream = b"BT /F1 11 Tf 50 750 Td (Updated Page One After Incremental Save.) Tj ET\n"
        inc_stream_obj = f"<< /Length {len(new_stream)} >>\nstream\n".encode("ascii") + new_stream + b"\nendstream"
        updated_pdf = _append_incremental_pdf_revision(base, {5: inc_stream_obj})

        res = ingest_uploaded_file("inc_page.pdf", updated_pdf)
        self.assertEqual(res["parsing_status"], "parsed")
        self.assertEqual(res["pdf_revisions_count"], 2)
        txt = res["document"]["text"]
        self.assertIn("Updated Page One After Incremental Save.", txt)
        self.assertNotIn("Original Page One Text.", txt)

    def test_02_incremental_revision_updates_catalog_annotations_and_signed_widget(self):
        base = build_synthetic_pdf([{"lines": ["Signed Supreme Court Order"]}], compress=True)
        # Base: 1=Catalog, 2=Pages, 3=Font, 4=Image, 5=Contents, 6=Page1
        updated_catalog = b"<< /Type /Catalog /Pages 2 0 R /AcroForm << /Fields [ 7 0 R ] /SigFlags 3 >> >>"
        updated_page1 = (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 3 0 R >> >> /Contents 5 0 R /Annots [ 7 0 R ] >>"
        )
        sig_widget = b"<< /Type /Annot /Subtype /Widget /FT /Sig /T (Signature1) /P 6 0 R /V 8 0 R /Rect [50 100 180 140] >>"
        sig_dict = (
            b"<< /Type /Sig /Filter /Adobe.PPKMS /SubFilter /adbe.pkcs7.sha1 "
            b"/Name (BALA PARVATHI) /M (D:20170819141652+05'30') /ByteRange [0 100 200 50] >>"
        )
        signed_pdf = _append_incremental_pdf_revision(
            base,
            {1: updated_catalog, 6: updated_page1, 7: sig_widget, 8: sig_dict},
        )
        res = ingest_uploaded_file("signed_inc.pdf", signed_pdf)
        self.assertEqual(res["parsing_status"], "parsed")
        self.assertEqual(res["pdf_revisions_count"], 2)
        self.assertTrue(res["acroform_present"])
        self.assertGreaterEqual(res["annotations_count"], 1)
        self.assertEqual(len(res["pdf_signatures"]), 1)
        sig = res["pdf_signatures"][0]
        self.assertEqual(sig["field_name"], "Signature1")
        self.assertEqual(sig["signer_name"], "BALA PARVATHI")
        self.assertEqual(sig["subfilter"], "/adbe.pkcs7.sha1")
        self.assertEqual(sig["page"], 1)
        self.assertFalse(sig["cryptographically_verified"])  # NEVER claim crypto validation without verifier!

    def test_03_ordinary_and_existing_sample_pdf_preserved(self):
        sample_path = os.path.join(ROOT, "gui_samples", "synthetic_bail_and_petition_review.pdf")
        if os.path.exists(sample_path):
            with open(sample_path, "rb") as fh:
                raw = fh.read()
            res = ingest_uploaded_file("synthetic_bail_and_petition_review.pdf", raw)
            self.assertEqual(res["parsing_status"], "parsed")
            self.assertGreaterEqual(res["pages_total"], 1)
            self.assertFalse(res["pages_not_read"])

    def test_04_malformed_or_truncated_incremental_revision_falls_back_cleanly(self):
        base = build_synthetic_pdf([{"lines": ["Valid Baseline Judgment Text."]}], compress=False)
        # Case A: truncated garbage appended after %%EOF
        truncated_tail = base + b"\n5 0 obj\n<< /Length 999 >>\nstream\nBROKEN_INCOMPLETE"
        res_a = ingest_uploaded_file("trunc_tail.pdf", truncated_tail)
        self.assertEqual(res_a["parsing_status"], "parsed")
        self.assertIn("Valid Baseline Judgment Text.", res_a["document"]["text"])
        self.assertTrue(len(res_a["parsing_warnings"]) >= 1)

        # Case B: second revision claims invalid startxref -> rolls back cleanly to base valid xref!
        bad_inc = base + b"\n99 0 obj\n<< /Bad 1 >>\nendobj\nstartxref\n9999999\n%%EOF\n"
        res_b = ingest_uploaded_file("bad_startxref.pdf", bad_inc)
        self.assertEqual(res_b["parsing_status"], "parsed")
        self.assertIn("Valid Baseline Judgment Text.", res_b["document"]["text"])
        self.assertTrue(len(res_b["parsing_warnings"]) >= 1)

    def test_05_text_positioning_preserves_inline_words_superscripts_lines_and_pages(self):
        # Craft raw content streams directly across ET->BT, Tm, superscript y+5.5, multi-line Td, and Page 2!
        p1_stream = (
            b"BT /F1 14 Tf 1 0 0 1 100 720 Tm (HEADING LINE ONE) Tj ET\n"
            b"BT /F2 14 Tf 100 680 Td (A) Tj ET\n"
            b"BT /F1 14 Tf 109.2 680 Td (ppeal) Tj ET\n"
            b"BT /F1 14 Tf 146 680 Td (dated 9) Tj ET\n"
            b"BT /F1 8.1 Tf 191 685.5 Td (th) Tj ET\n"
            b"BT /F1 14 Tf 204 680 Td (November, 2015) Tj ET\n"
            b"BT /F1 14 Tf 100 650 Td (Second distinct paragraph line.) Tj ET\n"
        )
        p2_stream = b"BT /F1 14 Tf 100 700 Td (Page Two Independent Content) Tj ET\n"

        # Minimal uncompressed 2-page PDF container
        objs = [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Count 2 /Kids [ 4 0 R 6 0 R ] >>",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R /F2 3 0 R >> >> /Contents 5 0 R >>",
            f"<< /Length {len(p1_stream)} >>\nstream\n".encode("ascii") + p1_stream + b"endstream",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> >> /Contents 7 0 R >>",
            f"<< /Length {len(p2_stream)} >>\nstream\n".encode("ascii") + p2_stream + b"endstream",
        ]
        out = bytearray(b"%PDF-1.4\n")
        offs = [0]
        for idx, body in enumerate(objs, start=1):
            offs.append(len(out))
            out.extend(f"{idx} 0 obj\n".encode("ascii") + body + b"\nendobj\n")
        xref_p = len(out)
        out.extend(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("ascii"))
        for o in offs[1:]:
            out.extend(f"{o:010d} 00000 n \n".encode("ascii"))
        out.extend(f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_p}\n%%EOF\n".encode("ascii"))

        res = ingest_uploaded_file("positioning.pdf", bytes(out))
        txt = res["document"]["text"]
        self.assertEqual(res["pages_total"], 2)
        self.assertIn("HEADING LINE ONE", txt)
        self.assertIn("Appeal dated 9th November, 2015", txt)
        self.assertNotIn("A\nppeal", txt)
        self.assertIn("Appeal dated 9th November, 2015\nSecond distinct paragraph line.", txt)
        self.assertIn("=== Page 2 ===\nPage Two Independent Content", txt)


class TestStage3ClassificationAndEventExtraction(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lookups = Lookups()

    def test_01_supreme_court_civil_appeal_not_classified_as_active_writ(self):
        case = {
            "case_id": "R44_SC_CA",
            "request": {"text": "Review this PDF.", "via": "typed"},
            "context": {"reply_language": "english"},
            "documents": [
                {
                    "id": "doc1",
                    "name": "48_2017_Order_18-Aug-2017.pdf",
                    "format": "pdf",
                    "pages": 2,
                    "unread_pages": [],
                    "text": (
                        "=== Page 1 ===\nREPORTABLE\nIN THE SUPREME COURT OF INDIA\n"
                        "CIVIL APPELLATE JURISDICTION\nCIVIL APPEAL NO. 10610 OF 2017\n"
                        "(ARISING OUT OF S.L.P. (C) NO. 3244 OF 2017)\n"
                        "STATE OF UTTAR PRADESH & OTHERS ...APPELLANTS\nVERSUS\nMAWANA SUGARS LIMITED ...RESPONDENT\n"
                        "J U D G M E N T\nAMITAVA ROY,J.\nLeave granted.\n"
                        "=== Page 2 ===\n18. The respondent had earlier approached the High Court in a writ petition under Article 226.\n"
                        "The appeal is allowed in the above terms.\n"
                    ),
                }
            ],
        }
        roles = infer_document_roles(case)
        self.assertTrue(roles["is_civil_appeal"])
        self.assertTrue(roles["is_supreme_court_judgment"])
        self.assertTrue(roles["is_final_judgment_or_order"])
        self.assertFalse(roles["is_pending_civil_appeal_limitation"])
        self.assertFalse(roles["is_writ_or_227"])
        self.assertFalse(roles["is_active_writ_or_227"])

        cls = classify_case_documents(case, roles=roles)
        self.assertEqual(cls["primary_type"], "court_judgment")
        self.assertEqual(cls["sub_type"], "supreme_court_civil_appeal_judgment")
        self.assertFalse(cls["supported_for_deterministic_review"])

        # Compare against a genuine active High Court writ petition -> MUST still classify as writ!
        writ_case = {
            "case_id": "R44_ACTIVE_WRIT",
            "request": {"text": "Review writ petition.", "via": "typed"},
            "context": {"reply_language": "english"},
            "documents": [
                {
                    "id": "doc1",
                    "name": "wp.docx",
                    "format": "docx",
                    "pages": 1,
                    "unread_pages": [],
                    "text": (
                        "IN THE HIGH COURT OF JUDICATURE AT ALLAHABAD\n"
                        "WRIT PETITION (C) NO. 4021 OF 2026\nPETITION UNDER ARTICLE 226 OF THE CONSTITUTION\n"
                        "The Petitioner seeks quashing of the notice dated 01.02.2026.\nVERIFICATION: Verified cleanly.\n"
                    ),
                }
            ],
        }
        writ_roles = infer_document_roles(writ_case)
        self.assertTrue(writ_roles["is_writ_or_227"])
        self.assertTrue(writ_roles["is_active_writ_or_227"])
        self.assertEqual(classify_case_documents(writ_case, roles=writ_roles)["sub_type"], "writ_or_227_petition")

    def test_02_distinguishes_judgments_orders_pleadings_applications_notices_and_agreements(self):
        samples = [
            ("order.pdf", "pdf", "=== Page 1 ===\nIN THE HIGH COURT OF DELHI\nORDER SHEET\nCORAM: HON'BLE JUDGE\nOrder pronounced.\n", "court_order"),
            ("ws.docx", "docx", "IN THE CITY CIVIL COURT\nWRITTEN STATEMENT ON BEHALF OF DEFENDANT\nPara-wise reply:\n1. Denied.\nVERIFICATION: Signed.\n", "pleading"),
            ("bail.docx", "docx", "IN THE SESSIONS COURT\nBAIL APPLICATION NO. 12 OF 2026\nThe Accused applies for regular bail u/s 483 BNSS.\n", "application_or_petition"),
            ("notice.docx", "docx", "STATUTORY DEMAND NOTICE UNDER SECTION 138 NI ACT\nCheque return memo dated 01.03.2026.\n", "ni138_notice_or_complaint"),
            ("contract.docx", "docx", "THIS SERVICE AGREEMENT is executed on 01.01.2026 between Party A and Party B. Contract price Rs. 1,00,000.\n", "agreement_or_contract"),
            ("demand.txt", "text_file", "LEGAL NOTICE DATED 10.02.2026\nYou are called upon to pay within 15 days.\n", "legal_notice"),
        ]
        for fname, fmt, txt, exp_type in samples:
            c = {
                "case_id": f"CLS_{exp_type}",
                "request": {"text": "Review document.", "via": "typed"},
                "context": {"reply_language": "english"},
                "documents": [{"id": "doc1", "name": fname, "format": fmt, "pages": 1 if fmt == "pdf" else None, "unread_pages": [], "text": txt}],
            }
            cls = classify_case_documents(c)
            self.assertEqual(cls["primary_type"], exp_type, f"Mismatch for {fname}: got {cls}")

    def test_03_report_md_exact_phrases_never_misclassified_as_tenancy_end_or_application_date(self):
        case = {
            "case_id": "R44_REPORT_PHRASES",
            "request": {"text": "Review this order.", "via": "typed"},
            "context": {"reply_language": "english"},
            "documents": [
                {
                    "id": "doc1",
                    "name": "48_2017_Order_18-Aug-2017.pdf",
                    "format": "pdf",
                    "pages": 30,
                    "unread_pages": [],
                    "text": (
                        "=== Page 1 ===\nREPORTABLE\nIN THE SUPREME COURT OF INDIA\nCIVIL APPEAL NO. 10610 OF 2017\n"
                        "J U D G M E N T\nAMITAVA ROY,J.\nLeave granted.\n"
                        "=== Page 5 ===\nfor its captive consumption in its distilleries till 6.6.2016,\n"
                        "=== Page 24 ===\n(equivalent of self-consumption of molasses up to 31.10.2015\n"
                        "=== Page 30 ===\nDate : 18-08-2017 This matter was called on for pronouncement of judgment.\n"
                    ),
                }
            ],
        }
        evs = extract_events(case)
        by_raw = {e.raw_text: e for e in evs}

        self.assertEqual(by_raw["6.6.2016"].event_type, "dated_event")
        self.assertEqual(by_raw["6.6.2016"].page, 5)
        self.assertIn("distilleries till 6.6.2016", by_raw["6.6.2016"].quote)

        self.assertEqual(by_raw["31.10.2015"].event_type, "dated_event")
        self.assertEqual(by_raw["31.10.2015"].page, 24)
        self.assertIn("self-consumption of molasses up to 31.10.2015", by_raw["31.10.2015"].quote)

        self.assertNotEqual(by_raw["18-08-2017"].event_type, "application_date")
        self.assertEqual(by_raw["18-08-2017"].event_type, "judgment_date")
        self.assertEqual(by_raw["18-08-2017"].page, 30)
        self.assertIn("18-08-2017", by_raw["18-08-2017"].quote)

        # Genuine tenancy context STILL extracts `tenancy_end` and `application_date` accurately
        lease_and_app_case = {
            "case_id": "R44_GENUINE_TENANCY_AND_APP",
            "request": {"text": "Review.", "via": "typed"},
            "context": {"reply_language": "english"},
            "documents": [
                {
                    "id": "doc1",
                    "name": "lease_application.docx",
                    "format": "docx",
                    "pages": None,
                    "unread_pages": [],
                    "text": (
                        "RENT AGREEMENT APPLICATION\n"
                        "The lease tenancy agreement commenced w.e.f. 01.08.2026 and expires till 31.08.2027.\n"
                        "Date: 15.04.2026\n"
                    ),
                }
            ],
        }
        evs2 = extract_events(lease_and_app_case)
        types2 = {e.raw_text: e.event_type for e in evs2}
        self.assertEqual(types2["31.08.2027"], "tenancy_end")
        self.assertEqual(types2["15.04.2026"], "application_date")

    def test_04_uncertain_trigger_or_comparison_reports_unresolved_never_invents_limitation(self):
        # Pending appeal mentions impugned decree date without filing date AND without context.today -> must be unresolved!
        incomplete_appeal = {
            "case_id": "R44_UNRES_APPEAL",
            "request": {"text": "Check first appeal limitation.", "via": "typed"},
            "context": {"reply_language": "english"},  # Note: NO context.today!
            "documents": [
                {
                    "id": "doc1",
                    "name": "first_appeal_draft.docx",
                    "format": "docx",
                    "pages": 1,
                    "unread_pages": [],
                    "text": (
                        "FIRST APPEAL UNDER SECTION 96 CPC\n"
                        "The judgment and decree dated 10.01.2026 was passed by the Senior Civil Judge.\n"
                    ),
                }
            ],
        }
        lim = LimitationEngine(resolver=None)
        recs, findings = lim.analyze_case(incomplete_appeal)
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0].status, "unresolved")
        self.assertIn("appeal_filing_date_or_context_today", recs[0].missing_facts)
        self.assertEqual(findings, [])


class TestStage4CoverageUI(unittest.TestCase):
    def test_01_coverage_ui_html_has_compact_ranges_scroll_wrapper_and_borders(self):
        html_path = os.path.join(ROOT, "gui_static", "index.html")
        with open(html_path, encoding="utf-8") as fh:
            html_str = fh.read()

        self.assertIn("function formatPageRanges(pages)", html_str)
        self.assertIn("table-scroll-wrap", html_str)
        self.assertIn("overflow-x: auto;", html_str)
        self.assertIn("border-right: 1px solid var(--border);", html_str)
        self.assertIn('id="covTableScrollWrap"', html_str)
        self.assertIn('id="covTable"', html_str)
        self.assertIn("Text Coverage", html_str)
        self.assertIn("cov-col-compact", html_str)
        self.assertIn('id="partyModeSelect"', html_str)
        self.assertIn('id="processingBanner"', html_str)
        self.assertIn('id="exportJsonBtn"', html_str)
        self.assertIn("restoreSessionIfPresent", html_str)

    def test_02_decided_sc_judgment_and_explicit_neutral_never_mislabeled_as_tax_assessee(self):
        from review_component.side import resolve_side

        sc_case = {
            "case_id": "R44_SIDE_SC_NON_TAX",
            "request": {"text": "Review this uploaded legal document carefully.", "via": "typed"},
            "context": {"reply_language": "english"},
            "documents": [
                {
                    "id": "doc1",
                    "name": "1072_2010_Order_09-Aug-2017.pdf",
                    "format": "pdf",
                    "pages": 2,
                    "unread_pages": [],
                    "text": (
                        "=== Page 1 ===\nREPORTABLE\nIN THE SUPREME COURT OF INDIA\n"
                        "CIVIL APPELLATE JURISDICTION\nCIVIL APPEAL NOS.9790-9791 OF 2017\n"
                        "N.A.L. LAYOUT RESIDENTS ASSOCIATION ...APPELLANT(S)\nVERSUS\n"
                        "BANGALORE DEVELOPMENT AUTHORITY & ORS ...RESPONDENT(S)\n"
                        "J U D G M E N T\nASHOK BHUSHAN, J.\n"
                        "=== Page 2 ===\nThe appeals are disposed of under the Land Acquisition Act, 1894.\n"
                    ),
                }
            ],
        }
        s1 = resolve_side(sc_case)
        self.assertEqual(s1.how, "not_needed")
        self.assertIsNone(s1.reviewed_for)
        self.assertNotIn("assessee", (s1.reason or "").lower())

        explicit_neutral = {
            "case_id": "R44_SIDE_NEUTRAL_EXPLICIT",
            "request": {"text": "Review draft.", "side": "neutral", "via": "typed"},
            "context": {"reply_language": "english"},
            "documents": [
                {
                    "id": "doc1",
                    "name": "appeal.docx",
                    "format": "docx",
                    "pages": None,
                    "unread_pages": [],
                    "text": "IN THE APPELLATE TRIBUNAL\nMEMORANDUM OF APPEAL\nAppellant v. Respondent\n",
                }
            ],
        }
        s2 = resolve_side(explicit_neutral)
        self.assertEqual(s2.how, "not_needed")
        self.assertIsNone(s2.reviewed_for)

        genuine_tax_appeal = {
            "case_id": "R44_SIDE_TAX_GENUINE",
            "request": {"text": "Review appeal paper book.", "via": "typed"},
            "context": {"reply_language": "english"},
            "documents": [
                {
                    "id": "doc1",
                    "name": "form35.pdf",
                    "format": "pdf",
                    "pages": 1,
                    "unread_pages": [],
                    "text": (
                        "=== Page 1 ===\nFORM NO. 35\nAppeal under section 246A of the Income-tax Act, 1961\n"
                        "Alpha Traders Pvt. Ltd., Appellant-Assessee\nVERSUS\nAssessing Officer\n"
                    ),
                }
            ],
        }
        s3 = resolve_side(genuine_tax_appeal)
        self.assertEqual(s3.how, "from_document")
        self.assertEqual(s3.reviewed_for, "Appellant-Assessee")
        self.assertIn("Tax appeal", s3.reason or "")


if __name__ == "__main__":
    unittest.main()
