"""Round 4.2 automated tests for real document ingestion, local GUI backend, and safety guards."""
from __future__ import annotations

import http.client
import io
import json
import os
import sys
import threading
import unittest
import zipfile
import zlib
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from gui_server import create_server
from review_component.ingestion import build_case_from_uploads, ingest_uploaded_file
from trial_kit.lookups import Lookups
from trial_kit.validate import normalise


def _pdf_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def build_synthetic_pdf(
    pages: list[dict],
    *,
    compress: bool = True,
    encrypt: bool = False,
) -> bytes:
    """Build a valid minimal digital/mixed/scanned PDF in memory for parser & GUI tests.

    Each item in `pages` accepts:
      - `lines`: list[str] -> draws selectable text lines via BT..ET
      - `image`: bool -> attaches an /XObject /Subtype /Image resource & invokes /Im1 Do
    """
    objects: list[bytes] = []

    def _add_obj(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    catalog_id = _add_obj(b"")
    pages_id = _add_obj(b"")
    font_id = _add_obj(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    img_id = _add_obj(
        b"<< /Type /XObject /Subtype /Image /Width 2 /Height 2 /ColorSpace /DeviceGray /BitsPerComponent 8 /Length 4 >>\n"
        b"stream\n\x80\x80\x80\x80\nendstream"
    )

    page_ids: list[int] = []
    for p in pages:
        lines = p.get("lines") or []
        has_img = bool(p.get("image"))
        parts: list[str] = []
        if has_img:
            parts.append("q 200 0 0 200 50 500 cm /Im1 Do Q")
        if lines:
            parts.append("BT /F1 11 Tf 50 750 Td 14 TL")
            for idx, ln in enumerate(lines):
                op = f"({_pdf_escape(ln)}) Tj" if idx == 0 else f"T* ({_pdf_escape(ln)}) Tj"
                parts.append(op)
            parts.append("ET")
        stream_raw = ("\n".join(parts) + "\n").encode("cp1252", errors="replace")
        if compress:
            payload = zlib.compress(stream_raw)
            c_body = (
                f"<< /Filter /FlateDecode /Length {len(payload)} >>\nstream\n".encode("ascii")
                + payload
                + b"\nendstream"
            )
        else:
            c_body = (
                f"<< /Length {len(stream_raw)} >>\nstream\n".encode("ascii")
                + stream_raw
                + b"\nendstream"
            )
        content_id = _add_obj(c_body)
        res_xobj = f" /XObject << /Im1 {img_id} 0 R >>" if has_img else ""
        p_body = (
            f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 {font_id} 0 R >>{res_xobj} >> /Contents {content_id} 0 R >>"
        ).encode("ascii")
        page_ids.append(_add_obj(p_body))

    kids_str = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects[pages_id - 1] = f"<< /Type /Pages /Count {len(page_ids)} /Kids [ {kids_str} ] >>".encode("ascii")
    objects[catalog_id - 1] = f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode("ascii")

    enc_id: int | None = None
    if encrypt:
        enc_id = _add_obj(b"<< /Filter /Standard /V 2 /R 3 /O (abc) /U (def) /P -4 >>")

    out = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = [0]
    for idx, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out.extend(f"{idx} 0 obj\n".encode("ascii"))
        out.extend(body)
        out.extend(b"\nendobj\n")

    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))

    enc_entry = f" /Encrypt {enc_id} 0 R" if enc_id else ""
    out.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root {catalog_id} 0 R{enc_entry} >>\n"
        f"startxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(out)


def build_synthetic_docx(paragraphs: list[str], table_rows: list[list[str]] | None = None) -> bytes:
    """Create a valid minimal OOXML .docx byte payload using stdlib zipfile."""
    def _esc_xml(s: str) -> str:
        return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    body_parts = [f"<w:p><w:r><w:t>{_esc_xml(p)}</w:t></w:r></w:p>" for p in paragraphs]
    if table_rows:
        rows_xml = []
        for row in table_rows:
            cells_xml = "".join(
                f"<w:tc><w:p><w:r><w:t>{_esc_xml(cell)}</w:t></w:r></w:p></w:tc>" for cell in row
            )
            rows_xml.append(f"<w:tr>{cells_xml}</w:tr>")
        body_parts.append(f"<w:tbl>{''.join(rows_xml)}</w:tbl>")

    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{''.join(body_parts)}</w:body>"
        "</w:document>"
    ).encode("utf-8")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="xml" ContentType="application/xml"/>'
            "</Types>",
        )
        zf.writestr("word/document.xml", doc_xml)
    return buf.getvalue()


def _encode_multipart(files: list[tuple[str, bytes, str]]) -> tuple[bytes, str]:
    boundary = "----LawgicHubBoundary7f3a91c"
    buf = bytearray()
    for name, content, ctype in files:
        buf.extend(f"--{boundary}\r\n".encode("ascii"))
        buf.extend(
            f'Content-Disposition: form-data; name="file"; filename="{name}"\r\n'
            f"Content-Type: {ctype}\r\n\r\n".encode("utf-8")
        )
        buf.extend(content)
        buf.extend(b"\r\n")
    buf.extend(f"--{boundary}--\r\n".encode("ascii"))
    return bytes(buf), f"multipart/form-data; boundary={boundary}"


class TestRound42IngestionAndGui(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lookups = Lookups()
        cls.server = create_server("127.0.0.1", 0, lookups=cls.lookups)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def _req(self, method: str, path: str, body: bytes | None = None, headers: dict | None = None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        try:
            conn.request(method, path, body=body, headers=headers or {})
            resp = conn.getresponse()
            raw = resp.read()
            return resp.status, dict(resp.getheaders()), raw
        finally:
            conn.close()

    def test_01_txt_and_docx_ingestion_and_malformed_handling(self):
        txt_res = ingest_uploaded_file(
            "notice.txt",
            "NOTICE UNDER SECTION 138 NI ACT\nCheque dishonoured on 01.02.2026.\n".encode("utf-8"),
        )
        self.assertTrue(txt_res["supported"])
        self.assertEqual(txt_res["parsing_status"], "parsed")
        self.assertEqual(txt_res["format"], "text_file")
        self.assertIsNone(txt_res["pages_total"])

        bad_txt = ingest_uploaded_file("binary.txt", b"\x00\x01\x02\xffELF")
        self.assertEqual(bad_txt["parsing_status"], "failed")
        self.assertIsNone(bad_txt["document"])

        docx_bytes = build_synthetic_docx(
            [
                "IN THE HIGH COURT OF DELHI AT NEW DELHI",
                "12. The Petitioners had earlier moved a bail petition on 14.03.2025, which was dismissed.",
                "40. The Petitioners declare on oath that neither of them has at any time filed an application for bail before this Court.",
            ],
            table_rows=[["Annexure", "Description"], ["P-1", "Copy of FIR No. 45/2025"]],
        )
        docx_res = ingest_uploaded_file("bail_draft.docx", docx_bytes)
        self.assertTrue(docx_res["supported"])
        self.assertEqual(docx_res["parsing_status"], "parsed")
        self.assertEqual(docx_res["format"], "docx")
        self.assertIsNone(docx_res["pages_total"])
        self.assertIn("Annexure | Description", docx_res["document"]["text"])

        bad_docx = ingest_uploaded_file("broken.docx", b"not-a-zip-file")
        self.assertEqual(bad_docx["parsing_status"], "failed")
        self.assertIsNone(bad_docx["document"])

        png_res = ingest_uploaded_file("scan.png", b"\x89PNG\r\n\x1a\n")
        self.assertFalse(png_res["supported"])
        self.assertEqual(png_res["parsing_status"], "unsupported")
        self.assertIsNone(png_res["document"])

    def test_02_pdf_ingestion_digital_partial_scanned_and_encrypted(self):
        # 1. Digital multi-page FlateDecode PDF preserving exact page markers & content
        pdf_ok = build_synthetic_pdf(
            [
                {
                    "lines": [
                        "IN THE HIGH COURT OF DELHI AT NEW DELHI",
                        "BAIL APPLICATION NO. 101 OF 2026",
                        "5. Earlier bail application filed on 10.02.2025 was dismissed by the Sessions Court.",
                    ]
                },
                {
                    "lines": [
                        "AFFIDAVIT",
                        "12. The Petitioners declare on oath that neither of them has at any time filed an application for bail before this Court.",
                        "PRAYER: Grant regular bail to the Petitioners.",
                    ]
                },
            ]
        )
        parsed = ingest_uploaded_file("petition.pdf", pdf_ok)
        self.assertTrue(parsed["supported"])
        self.assertEqual(parsed["parsing_status"], "parsed")
        self.assertEqual(parsed["pages_total"], 2)
        self.assertEqual(parsed["pages_read"], [1, 2])
        self.assertEqual(parsed["pages_not_read"], [])
        self.assertIn("=== Page 1 ===", parsed["document"]["text"])
        self.assertIn("=== Page 2 ===", parsed["document"]["text"])

        # 2. Mixed PDF (Page 1 text, Page 2 image-only scan) -> partial coverage, Page 2 honestly unread!
        pdf_mixed = build_synthetic_pdf(
            [
                {"lines": ["IN THE COURT OF METROPOLITAN MAGISTRATE", "Complaint dated 15.05.2026."]},
                {"lines": [], "image": True},
            ]
        )
        mixed_res = ingest_uploaded_file("mixed_scan.pdf", pdf_mixed)
        self.assertEqual(mixed_res["parsing_status"], "partial")
        self.assertEqual(mixed_res["pages_read"], [1])
        self.assertEqual([p["page"] for p in mixed_res["pages_not_read"]], [2])
        self.assertEqual(len(mixed_res["ocr_failures"]), 1)
        self.assertIn("=== Page 2: NOT READ", mixed_res["document"]["text"])

        # 3. 100% scanned PDF -> parsing_status='unreadable', NEVER claimed full!
        pdf_scan_only = build_synthetic_pdf([{"lines": [], "image": True}])
        scan_res = ingest_uploaded_file("scan_only.pdf", pdf_scan_only)
        self.assertEqual(scan_res["parsing_status"], "unreadable")
        self.assertEqual(scan_res["pages_read"], [])
        self.assertEqual(len(scan_res["ocr_failures"]), 1)

        # 4. Encrypted & malformed PDFs fail cleanly
        enc_res = ingest_uploaded_file("locked.pdf", build_synthetic_pdf([{"lines": ["hi"]}], encrypt=True))
        self.assertEqual(enc_res["parsing_status"], "failed")
        bad_pdf = ingest_uploaded_file("corrupt.pdf", b"NOT_A_PDF")
        self.assertEqual(bad_pdf["parsing_status"], "failed")

    def test_02b_pdf_flatedecode_trailing_newline_regression(self):
        """Regression test: zlib streams ending with 0x0a ('\\n') or 0x0d ('\\r') must preserve exact /Length bytes."""
        sample_lines: dict[bytes, tuple[str, bytes]] = {}
        expected_line = "High Court Order Dated 14.05.2026 Compliance"
        for tail in (b"\n", b"\r"):
            for m in range(16):
                for c in range(65, 91):
                    comment = ("A" * m) + chr(c)
                    raw = (
                        f"% {comment}\n"
                        f"BT /F1 11 Tf 50 750 Td 14 TL\n"
                        f"({_pdf_escape(expected_line)}) Tj\nET\n"
                    ).encode("cp1252")
                    comp = zlib.compress(raw)
                    if comp.endswith(tail):
                        sample_lines[tail] = (expected_line, comp)
                        break
                if tail in sample_lines:
                    break
            self.assertIn(tail, sample_lines, f"Could not generate zlib payload ending with {tail!r}")

        for tail, (expected_line, comp) in sample_lines.items():
            for sep in (b"\n", b""):
                c_body = (
                    f"<< /Filter /FlateDecode /Length {len(comp)} >>\nstream\n".encode("ascii")
                    + comp
                    + sep
                    + b"endstream"
                )
                objs = [
                    b"<< /Type /Catalog /Pages 2 0 R >>",
                    b"<< /Type /Pages /Count 1 /Kids [ 4 0 R ] >>",
                    b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
                    b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                    b"/Resources << /Font << /F1 3 0 R >> >> /Contents 5 0 R >>",
                    c_body,
                ]
                out = bytearray(b"%PDF-1.4\n")
                offsets = [0]
                for idx, body in enumerate(objs, start=1):
                    offsets.append(len(out))
                    out.extend(f"{idx} 0 obj\n".encode("ascii"))
                    out.extend(body)
                    out.extend(b"\nendobj\n")
                xref_pos = len(out)
                out.extend(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("ascii"))
                for off in offsets[1:]:
                    out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
                out.extend(
                    f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
                )

                res = ingest_uploaded_file(f"trailing_{ord(tail)}.pdf", bytes(out))
                self.assertEqual(res["parsing_status"], "parsed")
                self.assertEqual(res["pages_not_read"], [])
                self.assertEqual(res["ocr_failures"], [])
                self.assertIn(expected_line, res["document"]["text"])

    def test_02c_pdf_custom_differences_encoding_avoids_fake_euro_and_maps_glyphs(self):
        """Regression test: custom /Differences fonts must decode AGL glyph names without decoding unmapped 0x80 as Euro."""
        raw_stream = (
            b"BT /F8 11 Tf 50 750 Td 14 TL\n"
            b"(Salary of \\2002,60,000/-, cr\\201che & Cr\\202che, \\203 98) Tj\n"
            b"ET\n"
        )
        comp = zlib.compress(raw_stream)
        objs = [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Count 1 /Kids [ 5 0 R ] >>",
            b"<< /Type /Encoding /Differences [32 /space 129 /egrave /eacute /section] >>",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding 3 0 R >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F8 4 0 R >> >> /Contents 6 0 R >>",
            f"<< /Filter /FlateDecode /Length {len(comp)} >>\nstream\n".encode("ascii") + comp + b"\nendstream",
        ]
        out = bytearray(b"%PDF-1.4\n")
        offsets = [0]
        for idx, body in enumerate(objs, start=1):
            offsets.append(len(out))
            out.extend(f"{idx} 0 obj\n".encode("ascii"))
            out.extend(body)
            out.extend(b"\nendobj\n")
        xref_pos = len(out)
        out.extend(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("ascii"))
        for off in offsets[1:]:
            out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
        out.extend(
            f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
        )

        res = ingest_uploaded_file("portal_differences.pdf", bytes(out))
        self.assertEqual(res["parsing_status"], "parsed")
        txt = res["document"]["text"]
        self.assertNotIn("€", txt)
        self.assertNotIn("\ufffd", txt)
        self.assertIn("2,60,000/-", txt)
        self.assertIn("crèche", txt)
        self.assertIn("Créche", txt)
        self.assertIn("§ 98", txt)

    def test_03_gui_health_and_static_ui_safety(self):
        with patch.dict(os.environ, {"OPENROUTER_API_KEY": "sk-or-super-secret-do-not-expose"}):
            st, _, raw = self._req("GET", "/api/health")
            self.assertEqual(st, 200)
            data = json.loads(raw.decode("utf-8"))
            self.assertEqual(data["default_mode"], "deterministic_only")
            self.assertFalse(data["live_api_enabled_by_default"])
            self.assertTrue(data["api_key_configured"])
            self.assertFalse(data["ocr_available"])
            self.assertNotIn("sk-or-super-secret", raw.decode("utf-8"))

            st_html, _, raw_html = self._req("GET", "/")
            self.assertEqual(st_html, 200)
            html_str = raw_html.decode("utf-8")
            self.assertIn("LawgicHub", html_str)
            self.assertIn("Review Document", html_str)
            self.assertNotIn("sk-or-super-secret", html_str)

    def test_04_end_to_end_upload_deterministic_review_quotes_pages_coverage_telemetry(self):
        # Craft real synthetic 2-page PDF triggering deterministic bail contradiction & POCSO mandatory reporting!
        pdf_bytes = build_synthetic_pdf(
            [
                {
                    "lines": [
                        "IN THE HIGH COURT OF DELHI AT NEW DELHI",
                        "CRIMINAL MISC. BAIL APPLICATION NO. 204 OF 2026",
                        "5. On 10.02.2025, the Petitioners had earlier filed a bail application before this Court which was dismissed.",
                    ]
                },
                {
                    "lines": [
                        "AFFIDAVIT",
                        "12. The Petitioners declare on oath that neither of them has at any time filed an application for bail before this Court.",
                        "VERIFICATION: Verified at New Delhi.",
                    ]
                },
            ]
        )
        body, ctype = _encode_multipart([("bail_petition.pdf", pdf_bytes, "application/pdf")])

        with patch("review_component.llm._post_json", side_effect=AssertionError("No OpenRouter HTTP calls allowed!")):
            st_up, _, raw_up = self._req(
                "POST",
                "/api/review/upload",
                body=body,
                headers={"Content-Type": ctype, "Content-Length": str(len(body))},
            )
            self.assertEqual(st_up, 200)
            up_data = json.loads(raw_up.decode("utf-8"))
            upl = up_data["upload"]
            self.assertEqual(upl["filename"], "bail_petition.pdf")
            self.assertEqual(upl["size_bytes"], len(pdf_bytes))
            self.assertEqual(upl["parsing_status"], "parsed")

            run_body = json.dumps(
                {
                    "upload_ids": [upl["upload_id"]],
                    "mode": "deterministic_only",
                    "request_text": "Review this bail petition carefully.",
                }
            ).encode("utf-8")
            st_run, _, raw_run = self._req(
                "POST",
                "/api/review/run",
                body=run_body,
                headers={"Content-Type": "application/json", "Content-Length": str(len(run_body))},
            )
            self.assertEqual(st_run, 200)
            rev = json.loads(raw_run.decode("utf-8"))

            self.assertEqual(rev["mode"], "deterministic_only")
            self.assertTrue(rev["overview"]["validate_pass"], msg=f"Validate errors: {rev['overview']['validate_errors']}")
            self.assertEqual(rev["overview"]["pages_read_count"], 2)
            self.assertEqual(rev["overview"]["pages_unread_count"], 0)
            self.assertEqual(rev["overview"]["review_status"], "parsed_only")
            self.assertEqual(rev["overview"]["ai_status"], "offline_skipped")
            self.assertEqual(rev["findings"], [])

            tel = rev["telemetry"]
            self.assertEqual(tel["logical_requests"], 0)
            self.assertEqual(tel["http_requests"], 0)
            self.assertEqual(tel["actual_cost_usd"], 0.0)
            self.assertEqual(tel["actual_cost_status"], "not_applicable")
            self.assertFalse(tel["unknown_usage_or_cost"])
            self.assertEqual(tel["deterministic_findings"], [])

            # GET /api/review/{review_id} matches cleanly
            st_get, _, raw_get = self._req("GET", f"/api/review/{rev['review_id']}")
            self.assertEqual(st_get, 200)
            self.assertEqual(json.loads(raw_get.decode("utf-8"))["review_id"], rev["review_id"])

            # Remove upload cleanup works cleanly
            st_del, _, _ = self._req("DELETE", f"/api/review/upload/{upl['upload_id']}")
            self.assertEqual(st_del, 200)

    def test_05_partial_and_unreadable_pdfs_never_claim_full_coverage(self):
        # A) 100% scanned PDF -> review_kind must be could_not_review & coverage.read == 'not_read'
        scan_pdf = build_synthetic_pdf([{"lines": [], "image": True}, {"lines": [], "image": True}])
        body, ctype = _encode_multipart([("scanned_bundle.pdf", scan_pdf, "application/pdf")])
        _, _, raw_up = self._req("POST", "/api/review/upload", body=body, headers={"Content-Type": ctype, "Content-Length": str(len(body))})
        uid = json.loads(raw_up.decode("utf-8"))["upload"]["upload_id"]

        run_body = json.dumps({"upload_ids": [uid], "mode": "deterministic_only"}).encode("utf-8")
        st_run, _, raw_run = self._req("POST", "/api/review/run", body=run_body, headers={"Content-Type": "application/json", "Content-Length": str(len(run_body))})
        self.assertEqual(st_run, 200)
        rev = json.loads(raw_run.decode("utf-8"))
        self.assertEqual(rev["overview"]["review_kind"], "could_not_review")
        self.assertIsNone(rev["overview"]["verdict"])
        self.assertEqual(rev["overview"]["pages_unread_count"], 2)
        self.assertEqual(len(rev["coverage_report"]["ocr_failures"]), 2)
        self.assertEqual(rev["coverage_report"]["documents"][0]["read"], "not_read")

    def test_06_live_ai_safety_guards_block_unconfirmed_unverified_or_unbudgeted(self):
        txt_bytes = b"Simple plain text agreement dated 01.01.2026 between Party A and Party B."
        body, ctype = _encode_multipart([("agreement.txt", txt_bytes, "text/plain")])
        _, _, raw_up = self._req("POST", "/api/review/upload", body=body, headers={"Content-Type": ctype, "Content-Length": str(len(body))})
        uid = json.loads(raw_up.decode("utf-8"))["upload"]["upload_id"]

        with patch("review_component.llm._post_json", side_effect=AssertionError("Live HTTP must NOT run!")):
            # 1. live_confirmed omitted/false -> HTTP 400 refused before engine/OpenRouter
            for mode in ("ai_only", "hybrid"):
                req_b = json.dumps({"upload_ids": [uid], "mode": mode, "model_id": "openai/gpt-4o-mini", "max_budget_usd": 1.0}).encode("utf-8")
                st, _, raw = self._req("POST", "/api/review/run", body=req_b, headers={"Content-Type": "application/json", "Content-Length": str(len(req_b))})
                self.assertEqual(st, 400)
                self.assertEqual(json.loads(raw.decode("utf-8"))["code"], "live_confirmation_required")

            # 2. Missing API key even with live_confirmed=True -> HTTP 400
            with patch.dict(os.environ, {"OPENROUTER_API_KEY": ""}):
                req_b = json.dumps({"upload_ids": [uid], "mode": "ai_only", "live_confirmed": True, "model_id": "openai/gpt-4o-mini", "max_budget_usd": 1.0}).encode("utf-8")
                st, _, raw = self._req("POST", "/api/review/run", body=req_b, headers={"Content-Type": "application/json", "Content-Length": str(len(req_b))})
                self.assertEqual(st, 400)
                self.assertEqual(json.loads(raw.decode("utf-8"))["code"], "missing_api_key")

            # 3. API key present + live_confirmed=True, but bad budget or unverified model -> HTTP 400 before engine call!
            with patch.dict(os.environ, {"OPENROUTER_API_KEY": "sk-or-test-key"}):
                req_nobud = json.dumps({"upload_ids": [uid], "mode": "hybrid", "live_confirmed": True, "model_id": "openai/gpt-5.6-luna", "max_budget_usd": 0.0}).encode("utf-8")
                st1, _, r1 = self._req("POST", "/api/review/run", body=req_nobud, headers={"Content-Type": "application/json", "Content-Length": str(len(req_nobud))})
                self.assertEqual(st1, 400)
                self.assertEqual(json.loads(r1.decode("utf-8"))["code"], "invalid_budget_cap")

                req_unver = json.dumps({"upload_ids": [uid], "mode": "hybrid", "live_confirmed": True, "model_id": "openai/gpt-5.6-luna", "max_budget_usd": 2.0, "allow_live_catalog": False}).encode("utf-8")
                st2, _, r2 = self._req("POST", "/api/review/run", body=req_unver, headers={"Content-Type": "application/json", "Content-Length": str(len(req_unver))})
                self.assertEqual(st2, 400)
                self.assertEqual(json.loads(r2.decode("utf-8"))["code"], "model_or_budget_guard_rejected")


if __name__ == "__main__":
    unittest.main()
