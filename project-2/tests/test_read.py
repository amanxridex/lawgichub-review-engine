"""Offline unit, repair, validation & mock end-to-end tests for Part 1 `fact_reader.read()`."""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fact_reader.llm import OpenRouterClient
from fact_reader.reader import read
from trial_kit import score as S
from trial_kit import validate as V


def _mock_transport(handlers):
    idx = {"n": 0}

    def _call(payload, timeout):
        user_msg = payload["messages"][1]["content"]
        sys_msg = payload["messages"][0]["content"]
        idx["n"] += 1
        data = handlers(sys_msg, user_msg, idx["n"])
        return {
            "choices": [{"message": {"content": json.dumps(data, ensure_ascii=False)}}],
            "usage": {"prompt_tokens": 500, "completion_tokens": 250, "cost": 0.0004},
        }

    return _call


class TestReadOffline(unittest.TestCase):
    def test_partial_batch_failure_preserves_grounded_contradiction(self) -> None:
        first = "The delivery date is recorded as 12.01.2026."
        second = "The delivery date is recorded as 14.01.2026."
        repeated = "The final receipt records the delivery date as 12.01.2026."
        pages = [first, second, repeated] + ["Supporting material."] * 4
        file = {
            "file_id": "T_PARTIAL",
            "pages": len(pages),
            "text": "\n".join(f"=== Page {i} ===\n{body}" for i, body in enumerate(pages, 1)),
        }

        def handle(_system, prompt, _call):
            if "EXTRACTED FACTS" in prompt:
                return {"drop_ids": ["f1", "f2"]}
            if "=== Page 7 ===" in prompt:
                return {"facts": "malformed"}
            return {
                "facts": [
                    {
                        "kind": "event", "value": value, "normalised": normalised,
                        "about": "Delivery date", "page": i, "quote": quote,
                        "importance": "important", "sure": 94 if i == 3 else 90,
                    }
                    for i, value, normalised, quote in (
                        (1, "12.01.2026", "2026-01-12", first),
                        (2, "14.01.2026", "2026-01-14", second),
                        (3, "12.01.2026", "2026-01-12", repeated),
                    )
                ],
                "local_conflicts": [{"fact_positions": [2, 3], "about": "Conflicting delivery dates"}],
            }

        sheet = read(file, client=OpenRouterClient(transport=_mock_transport(handle)))
        self.assertEqual(V.validate_sheet(file, sheet), [])
        self.assertEqual(sheet["checked"]["pages_read"], 6)
        self.assertEqual(sheet["checked"]["failed_batches"][0]["pages"], [7])
        self.assertEqual(sheet["unreadable_pages"], [7])
        self.assertEqual(sheet["facts"][0]["page"], 3)
        self.assertEqual(sheet["facts"][0]["quote"], repeated)
        self.assertEqual(sheet["facts"][0]["other_pages"], [1])
        self.assertEqual(set(sheet["conflicts"][0]["facts"]), {"f1", "f2"})

    def test_truncation_bisects_until_single_pages_without_repeating_requests(self):
        import re

        line = "The signed order was dated 05.02.2026."
        text = "\n".join(
            f"=== Page {page} ===\n{line if page == 3 else 'Supporting material.'}"
            for page in range(1, 5)
        )
        file = {"file_id": "T_CUTOFF", "pages": 4, "text": text}
        calls = []

        def transport(payload, _timeout):
            pages = tuple(map(int, re.findall(r"(?m)^=== Page (\d+) ===", payload["messages"][1]["content"])))
            calls.append(pages)
            if len(pages) > 1:
                return {"choices": [{"finish_reason": "length", "message": {"content": '{"facts": ['}}]}
            if pages == (2,):
                # A parseable prefix still represents an incomplete reply.
                return {"choices": [{"finish_reason": "length", "message": {"content": '{"facts": []}'}}]}
            facts = [{
                "kind": "event", "value": "05.02.2026", "normalised": "2026-02-05",
                "about": "Signed order date", "page": 3, "quote": line, "importance": "critical",
            }] if pages == (3,) else []
            return {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps({"facts": facts})}}]}

        sheet = read(file, client=OpenRouterClient(transport=transport))
        self.assertEqual(calls, [(1, 2, 3, 4), (1, 2), (1,), (2,), (3, 4), (3,), (4,)])
        self.assertEqual(V.validate_sheet(file, sheet), [])
        self.assertEqual(sheet["checked"]["model_calls"], 7)
        self.assertEqual(sheet["checked"]["pages_read"], 3)
        self.assertEqual(sheet["unreadable_pages"], [2])
        self.assertEqual([batch["pages"] for batch in sheet["checked"]["failed_batches"]], [[2]])
        self.assertEqual([fact["page"] for fact in sheet["facts"]], [3])

    def test_empty_and_all_unreadable_file(self) -> None:
        empty_f = {"file_id": "T_EMPTY", "name": "empty.pdf", "pages": 0, "unreadable_pages": [], "language_hint": "english", "today": "2026-12-08", "text": ""}
        res = read(empty_f)
        self.assertEqual(V.validate_sheet(empty_f, res), [])
        self.assertEqual(res["facts"], [])
        self.assertTrue(res["could_not_read"])

        nr_f = {
            "file_id": "T_NR",
            "name": "scan_blank.pdf",
            "pages": 3,
            "unreadable_pages": [1, 2, 3],
            "language_hint": "english",
            "today": "2026-12-08",
            "text": (
                "=== Page 1: NOT READ (blur); nothing from it is here ===\n\n"
                "=== Page 2: NOT READ (upside down); nothing from it is here ===\n\n"
                "=== Page 3: NOT READ (blank); nothing from it is here ===\n"
            ),
        }
        res2 = read(nr_f)
        self.assertEqual(V.validate_sheet(nr_f, res2), [])
        self.assertEqual(res2["unreadable_pages"], [1, 2, 3])
        self.assertTrue(res2["could_not_read"])

    def test_api_outage_returns_valid_sheet_no_crash(self) -> None:
        def _boom(payload, timeout):
            raise RuntimeError("HTTP 401: API key expired")

        f = {
            "file_id": "T_ERR",
            "name": "notice.pdf",
            "pages": 1,
            "unreadable_pages": [],
            "language_hint": "english",
            "today": "2026-12-08",
            "text": "=== Page 1 ===\nNotice dated 04.05.2026 for Rs. 5,00,000/-.\n",
        }
        res = read(f, client=OpenRouterClient(api_key="dummy", transport=_boom))
        self.assertEqual(V.validate_sheet(f, res), [])
        self.assertEqual(res["facts"], [])
        self.assertIsNotNone(res["could_not_read"])

    def test_quote_repair_page_fix_value_wrong_repair_and_junk_filter(self) -> None:
        doc_text = (
            "=== Page 1 ===\n"
            "FIR No. 112/2025 dated 03.05.2025 lodged by Suresh Kulkarni.\n"
            "Mobile No. 9876543210, Pin 411001, Annexure IV, Contact email test@example.com.\n"
            "=== Page 2: NOT READ (torn); nothing from it is here ===\n"
            "=== Page 3 ===\n"
            "Charge sheet specifies loss Rs.\n"
            "10,87,500/- with [illegible] witness claim.\n"
            "Also FIR date typed as 05.05.2025 in supplementary sheet.\n"
        )
        f = {
            "file_id": "T_REPAIR",
            "name": "fir_bundle.pdf",
            "pages": 3,
            "unreadable_pages": [2],
            "language_hint": "english",
            "today": "2026-12-08",
            "text": doc_text,
        }

        def _handler(sys_p, user_p, call_n):
            if "SYNTHESIS" in sys_p or "EXTRACTED FACTS" in user_p:
                return {
                    "what_it_is": "FIR and supplementary sheet with date contradiction.",
                    "documents": [{"pages": "1-3", "what": "FIR and supplementary note"}],
                    "conflicts": [{"facts": ["f1", "f5"], "about": "FIR date 03.05.2025 vs 05.05.2025"}],
                    "drop_ids": [],
                    "critical_ids": ["f1", "f5"],
                }
            return {
                "facts": [
                    {
                        "kind": "event",
                        "value": "03.05.2025",
                        "normalised": "2025-05-03",
                        "about": "FIR lodging date",
                        "page": 99,  # WRONG hint page -> must auto-repair to page 1!
                        "quote": "FIR No. 112/2025 dated   03.05.2025  lodged by Suresh Kulkarni.",  # extra whitespace -> repair!
                        "importance": "critical",
                        "sure": 96,
                    },
                    {
                        "kind": "number",
                        "value": "FIR No. 112/2025",
                        "normalised": "FIR 112/2025",
                        "about": "Police FIR number",
                        "page": 1,
                        "quote": "FIR No. 112/2025 dated 03.05.2025 lodged by Suresh Kulkarni.",
                        "importance": "critical",
                        "sure": 98,
                    },
                    {
                        "kind": "party",
                        "value": "Suresh Kulkarni",
                        "normalised": "Shri Suresh Kulkarni",  # honorific -> auto-stripped!
                        "about": "Informant",
                        "page": 1,
                        "quote": "lodged by Suresh Kulkarni.",
                        "importance": "critical",
                        "sure": 97,
                    },
                    {
                        "kind": "amount",
                        "value": "Rs. 10,87,500/-",
                        "normalised": "10875000",  # 10x LLM slip! Must auto-fix to 1087500!
                        "about": "Cheating loss amount",
                        "page": 3,
                        "quote": "loss Rs. 10,87,500/- with [illegible] witness claim.",  # crosses \n -> repair + OCR cap sure <= 75!
                        "importance": "critical",
                        "sure": 95,
                    },
                    {
                        "kind": "event",
                        "value": "05.05.2025",
                        "normalised": "2025-05-05",
                        "about": "Supplementary sheet FIR date",
                        "page": 3,
                        "quote": "Also FIR date typed as 05.05.2025 in supplementary sheet.",
                        "importance": "important",
                        "sure": 92,
                    },
                    {
                        "kind": "event",
                        "value": "99.99.9999",
                        "normalised": "2025-01-01",
                        "about": "Hallucinated fake quote",
                        "page": 1,
                        "quote": "Completely invented sentence not anywhere in text",
                        "importance": "minor",
                        "sure": 90,
                    },
                    {
                        "kind": "number",
                        "value": "9876543210",
                        "normalised": "9876543210",
                        "about": "Mobile contact number",
                        "page": 1,
                        "quote": "Mobile No. 9876543210, Pin 411001",
                        "importance": "minor",
                        "sure": 95,
                    },
                    {
                        "kind": "number",
                        "value": "411001",
                        "normalised": "411001",
                        "about": "Postal pincode",
                        "page": 1,
                        "quote": "Mobile No. 9876543210, Pin 411001",
                        "importance": "minor",
                        "sure": 95,
                    },
                ],
                "tables": [
                    {
                        "what": "Summary table",
                        "pages": [3],
                        "columns": ["item", "amount"],
                        "rows": [{"page": 3, "cells": ["Loss", "1087500"], "sure": 90}],
                    }
                ],
            }

        res = read(f, client=OpenRouterClient(api_key="dummy", transport=_mock_transport(_handler)))
        self.assertEqual(V.validate_sheet(f, res), [])
        self.assertEqual(res["unreadable_pages"], [2])
        self.assertEqual(len(res["facts"]), 5)  # hallucinated + phone + pin dropped!
        by_n = {x["normalised"]: x for x in res["facts"]}
        self.assertEqual(by_n["2025-05-03"]["page"], 1)  # fixed from 99 -> 1!
        self.assertEqual(by_n["Suresh Kulkarni"]["normalised"], "Suresh Kulkarni")
        self.assertIn("1087500", by_n)  # 10875000 repaired to 1087500!
        self.assertLessEqual(by_n["1087500"]["sure"], 75)  # [illegible] cap!
        self.assertTrue(by_n["1087500"]["doubt"])
        self.assertEqual(len(res["conflicts"]), 1)
        self.assertEqual(len(res["tables"][0]["rows"]), 1)

    def test_unpaginated_and_hindi_multilingual_and_score_sheet_on_ex01(self) -> None:
        unpag_f = {
            "file_id": "T_HI",
            "name": "notice_hi.docx",
            "pages": None,
            "unreadable_pages": [],
            "language_hint": "mixed",
            "today": "2026-12-08",
            "text": "दिनांक १८.१२.२०१९ को श्री रमेश वर्मा द्वारा रु. २,५०,०००/- का भुगतान किया गया।\n",
        }

        def _h_hi(sys_p, user_p, call_n):
            if "EXTRACTED FACTS" in user_p:
                return {"what_it_is": "Hindi payment receipt notice.", "conflicts": []}
            return {
                "facts": [
                    {
                        "kind": "event",
                        "value": "१८.१२.२०१९",
                        "normalised": "2019-12-18",
                        "about": "Date of payment by Ramesh Verma",
                        "page": 1,  # unpaginated -> must coerce cleanly to None!
                        "quote": "दिनांक १८.१२.२०१९ को श्री रमेश वर्मा",
                        "importance": "critical",
                        "sure": 97,
                    },
                    {
                        "kind": "party",
                        "value": "रमेश वर्मा",
                        "normalised": "Ramesh Verma",
                        "about": "Payer",
                        "page": 1,
                        "quote": "श्री रमेश वर्मा द्वारा रु. २,५०,०००/-",
                        "importance": "critical",
                        "sure": 96,
                    },
                    {
                        "kind": "amount",
                        "value": "रु. २,५०,०००/-",
                        "normalised": "250000",
                        "about": "Amount paid",
                        "page": None,
                        "quote": "रु. २,५०,०००/- का भुगतान किया गया।",
                        "importance": "critical",
                        "sure": 96,
                    },
                ]
            }

        res_hi = read(unpag_f, client=OpenRouterClient(api_key="dummy", transport=_mock_transport(_h_hi)))
        self.assertEqual(V.validate_sheet(unpag_f, res_hi), [])
        self.assertTrue(all(x["page"] is None for x in res_hi["facts"]))

        # Also validate schema + score_sheet on example/EX01 using its worked sheet!
        ex_f = json.loads((ROOT / "example/EX01/file.json").read_text(encoding="utf-8"))
        ex_k = json.loads((ROOT / "example/EX01/key.json").read_text(encoding="utf-8"))
        ex_s = json.loads((ROOT / "example/EX01/sheet.json").read_text(encoding="utf-8"))

        def _h_ex(sys_p, user_p, call_n):
            if "EXTRACTED FACTS" in user_p:
                return {"what_it_is": ex_s["what_it_is"], "conflicts": ex_s.get("conflicts", [])}
            return {"facts": ex_s["facts"], "tables": ex_s.get("tables", [])}

        res_ex = read(ex_f, client=OpenRouterClient(api_key="dummy", transport=_mock_transport(_h_ex)))
        self.assertEqual(V.validate_sheet(ex_f, res_ex), [])
        sc = S.score_sheet(ex_f, ex_k, res_ex)
        self.assertEqual((sc["invented"], sc["wrong"], sc["junk"]), (0, 0, 0))
        self.assertGreaterEqual(sc["find_rate"], 0.99)

    def test_400_facts_cap_and_conflict_preservation(self) -> None:
        pages_lines = [f"=== Page {i} ===\nOn {(i%28)+1:02d}.05.2025 payment tranche {i} Rs. {10000+i} received.\n" for i in range(1, 45)]
        f_big = {
            "file_id": "T_CAP",
            "name": "big_450.pdf",
            "pages": 44,
            "unreadable_pages": [],
            "language_hint": "english",
            "today": "2026-12-08",
            "text": "".join(pages_lines),
        }

        def _h_cap(sys_p, user_p, call_n):
            if "EXTRACTED FACTS" in user_p:
                return {
                    "what_it_is": "Large multi-page ledger schedule.",
                    "conflicts": [{"facts": ["f415", "f418"], "about": "Conflicting totals at tail"}],
                }
            # Extract facts matching whatever page range was passed
            import re
            out = []
            for p_m in re.finditer(r"=== Page (\d+) ===\n([^\n]+)", user_p):
                pnum = int(p_m.group(1))
                line = p_m.group(2)
                for k in range(11):  # 44 * 11 = 484 facts (> 400 cap!)
                    dm = re.search(r"\d{2}\.05\.2025", line)
                    dstr = dm.group(0)
                    dd = dstr[:2]
                    out.append(
                        {
                            "kind": "amount",
                            "value": f"Rs. {10000 + pnum}",
                            "normalised": str(10000 + pnum),
                            "about": f"UniqueTag{pnum}x{k}",
                            "page": pnum,
                            "quote": line,
                            "importance": "critical" if pnum in (41, 42) and k == 0 else ("minor" if pnum < 35 else "important"),
                            "sure": 95,
                        }
                    )
            return {"facts": out}

        res_cap = read(f_big, client=OpenRouterClient(api_key="dummy", transport=_mock_transport(_h_cap)))
        self.assertEqual(V.validate_sheet(f_big, res_cap), [])
        self.assertEqual(len(res_cap["facts"]), 400)
        self.assertEqual(len(res_cap["conflicts"]), 1)

    def test_tighten_quote_rescues_distracted_numbers_and_word_amounts(self) -> None:
        doc_text = (
            "=== Page 1 ===\n"
            "ORDER SHEET NO: 8812/04 8819/04 7500Rs.\n"
            "Plaintiff sent five and a half lakh rupees from bank account (ending 4419) on 19 October 2024.\n"
            "Receipt acknowledges Rs. 1,40400/- one lakh Forty thousand Four hundred only.\n"
            "Final allowance settled at Rs,\n87,971.5 per computation.\n"
        )
        f = {
            "file_id": "T_TIGHT",
            "name": "distractor_test.pdf",
            "pages": 1,
            "unreadable_pages": [],
            "language_hint": "english",
            "today": "2026-12-09",
            "text": doc_text,
        }

        def _h_tight(sys_p, user_p, call_n):
            if "EXTRACTED FACTS" in user_p:
                return {"what_it_is": "Synthetic distractor test document.", "conflicts": []}
            return {
                "facts": [
                    {
                        "kind": "number",
                        "value": "8812/04",
                        "normalised": "ORDER 8812/04",
                        "about": "First order reference number",
                        "page": 1,
                        "quote": "ORDER SHEET NO: 8812/04 8819/04 7500Rs.",
                        "importance": "critical",
                        "sure": 96,
                    },
                    {
                        "kind": "number",
                        "value": "8819/04",
                        "normalised": "DOC 8819/04",
                        "about": "Second document reference number",
                        "page": 1,
                        "quote": "ORDER SHEET NO: 8812/04 8819/04 7500Rs.",
                        "importance": "critical",
                        "sure": 96,
                    },
                    {
                        "kind": "amount",
                        "value": "five and a half lakh rupees",
                        "normalised": "550000",
                        "about": "Loan disbursement sent from plaintiff account",
                        "page": 1,
                        "quote": "Plaintiff sent five and a half lakh rupees from bank account (ending 4419) on 19 October 2024.",
                        "importance": "critical",
                        "sure": 96,
                    },
                    {
                        "kind": "amount",
                        "value": "1,40400/-",
                        "normalised": "140400",
                        "about": "Receipt amount paid in words and figures",
                        "page": 1,
                        "quote": "1,40400/- one lakh Forty thousand Four hundred only",
                        "importance": "important",
                        "sure": 95,
                    },
                    {
                        "kind": "amount",
                        "value": "Rs,\n87,971.5",
                        "normalised": "87971.5",
                        "about": "Final allowance settled per computation",
                        "page": 1,
                        "quote": "Final allowance settled at Rs,\n87,971.5 per computation.",
                        "importance": "important",
                        "sure": 94,
                    },
                ]
            }

        res = read(f, client=OpenRouterClient(api_key="dummy", transport=_mock_transport(_h_tight)))
        self.assertEqual(V.validate_sheet(f, res), [])
        norms = {x["normalised"] for x in res["facts"]}
        self.assertIn("ORDER 8812/04", norms)
        self.assertIn("DOC 8819/04", norms)
        self.assertIn("550000", norms)
        self.assertIn("140400", norms)
        self.assertIn("87971.5", norms)
        self.assertEqual([x for x in res["facts"] if S._value_wrong(x)], [])

    def test_law_subsection_preservation_multi_section_split_and_kind_guard(self) -> None:
        doc_text = (
            "=== Page 1 ===\n"
            "Proceedings invoke Section 173(1) BNSS, Section 41(2) BNSS, Section 63(4)(c) BSA, "
            "and Sections 318(4) and 351(3) BNS.\n"
            "Endorsement mentions complaint date 18.04.2025, clip length 55 seconds, and statutory limit 14 days.\n"
        )
        f = {
            "file_id": "T_LAW_KIND",
            "name": "law_kind_test.pdf",
            "pages": 1,
            "unreadable_pages": [],
            "language_hint": "english",
            "today": "2026-12-10",
            "text": doc_text,
        }

        def _h(sys_p, user_p, call_n):
            if "EXTRACTED FACTS" in user_p:
                return {"what_it_is": "Synthetic statutory provision and kind-guard test.", "conflicts": []}
            return {
                "facts": [
                    {
                        "id": "b1",
                        "kind": "law",
                        "value": "Section 173(1) BNSS",
                        "normalised": "BNSS 173(1)",
                        "about": "FIR registration provision",
                        "page": 1,
                        "quote": "Proceedings invoke Section 173(1) BNSS, Section 41(2) BNSS",
                        "importance": "important",
                        "sure": 96,
                    },
                    {
                        "id": "b2",
                        "kind": "law",
                        "value": "Section 41(2) BNSS",
                        "normalised": "BNSS 41(2)",
                        "about": "Procedure provision",
                        "page": 1,
                        "quote": "Section 173(1) BNSS, Section 41(2) BNSS, Section 63(4)(c) BSA",
                        "importance": "important",
                        "sure": 96,
                    },
                    {
                        "id": "b3",
                        "kind": "law",
                        "value": "Section 63(4)(c) BSA",
                        "normalised": "BSA 63(4)(c)",
                        "about": "Electronic evidence certificate provision",
                        "page": 1,
                        "quote": "Section 41(2) BNSS, Section 63(4)(c) BSA, and Sections 318(4) and 351(3) BNS.",
                        "importance": "critical",
                        "sure": 96,
                    },
                    {
                        "id": "b4",
                        "kind": "law",
                        "value": "Sections 318(4) and 351(3) BNS",
                        "normalised": "BNS 318(4) and 351(3)",
                        "about": "Substantive penal provisions invoked",
                        "page": 1,
                        "quote": "and Sections 318(4) and 351(3) BNS.",
                        "importance": "critical",
                        "sure": 96,
                    },
                    {
                        "id": "b5",
                        "kind": "number",  # Misclassified date -> must become event 2025-04-18
                        "value": "18.04.2025",
                        "normalised": "18 04 2025",
                        "about": "Complaint date recorded in endorsement",
                        "page": 1,
                        "quote": "Endorsement mentions complaint date 18.04.2025, clip length 55 seconds",
                        "importance": "important",
                        "sure": 95,
                    },
                    {
                        "id": "b6",
                        "kind": "number",  # Bare clip length -> must be dropped
                        "value": "55 seconds",
                        "normalised": "55 SECONDS",
                        "about": "Approximate duration of audio clip",
                        "page": 1,
                        "quote": "complaint date 18.04.2025, clip length 55 seconds, and statutory limit 14 days.",
                        "importance": "minor",
                        "sure": 95,
                    },
                    {
                        "id": "b7",
                        "kind": "number",  # Statutory limit -> must reclassify to deadline
                        "value": "14 days",
                        "normalised": "14 DAYS",
                        "about": "Statutory limit for preliminary enquiry",
                        "page": 1,
                        "quote": "clip length 55 seconds, and statutory limit 14 days.",
                        "importance": "important",
                        "sure": 95,
                    },
                ]
            }

        res = read(f, client=OpenRouterClient(api_key="dummy", transport=_mock_transport(_h)))
        self.assertEqual(V.validate_sheet(f, res), [])
        by_norm = {x["normalised"]: x for x in res["facts"]}
        self.assertIn("BNSS 173(1)", by_norm)
        self.assertIn("BNSS 41(2)", by_norm)
        self.assertIn("BSA 63(4)(C)", by_norm)
        self.assertIn("BNS 318(4)", by_norm)
        self.assertIn("BNS 351(3)", by_norm)
        self.assertNotIn("BNSS 1731", by_norm)
        self.assertNotIn("BNS 31843513", by_norm)
        self.assertEqual(by_norm["2025-04-18"]["kind"], "event")
        self.assertEqual(by_norm["14 days"]["kind"], "deadline")
        self.assertNotIn("55 SECONDS", by_norm)

    def test_cross_batch_dedup_merge_groups_conflicts_importance_and_table_continuation(self) -> None:
        pages = []
        for p in range(1, 10):
            if p == 1:
                pages.append(
                    "=== Page 1 ===\n"
                    "Petition filed by Sh. Ramesh Verma against Sh. Ajay Kulkarni in Case No. 501/2025.\n"
                    "Complaint receipt stamp shows 24.02.2025 while memo mentions 15.03.2025.\n"
                    "Item A1 | 24.02.2025 | Complaint receipt\n"
                )
            elif p == 8:
                pages.append(
                    "=== Page 8 ===\n"
                    "Annexed notice repeats Ramesh Verma and Case No. 501/2025 and stamp date 24.02.2025.\n"
                    "Statement: Petitioner contends that no prior permission was taken before enquiry.\n"
                    "Item A2 | 15.03.2025 | Notice copy\n"
                )
            elif p == 9:
                pages.append(
                    "=== Page 9 ===\n"
                    "Further submission repeats that prior permission was absent before enquiry.\n"
                    "Item A3 | 21.04.2025 | Final filing\n"
                )
            else:
                pages.append(f"=== Page {p} ===\nRoutine procedural narrative on page {p} without extra facts.\n")
        f = {
            "file_id": "T_DEDUP_SYNTH",
            "name": "multi_batch_test.pdf",
            "pages": 9,
            "unreadable_pages": [],
            "language_hint": "english",
            "today": "2026-12-10",
            "text": "".join(pages),
        }

        def _h(sys_p, user_p, call_n):
            if "EXTRACTED FACTS" in user_p:
                # Find the two statement IDs to merge via merge_groups, and the two conflicting dates
                import re
                stmts = re.findall(r"\[(f\d+) \| statement \|", user_p)
                ev_24 = re.findall(r"\[(f\d+) \| event \| [^|]+ \| [^|]+ \| 2025-02-24 \|", user_p)
                ev_15 = re.findall(r"\[(f\d+) \| event \| [^|]+ \| [^|]+ \| 2025-03-15 \|", user_p)
                parties = re.findall(r"\[(f\d+) \| party \|", user_p)
                merge_groups = [{"keep": stmts[0], "merge": stmts[1:], "about": "Combined prior permission contention"}] if len(stmts) >= 2 else []
                imp_updates = {parties[-1]: "minor"} if parties else {}
                return {
                    "what_it_is": "Multi-batch synthetic petition.",
                    "merge_groups": merge_groups,
                    "conflicts": [{"facts": [ev_24[0], ev_15[0]], "about": "Complaint date 24.02.2025 vs 15.03.2025"}] if ev_24 and ev_15 else [],
                    "importance_updates": imp_updates,
                }
            if "=== Page 1 ===" in user_p:
                return {
                    "facts": [
                        {
                            "id": "b1",
                            "kind": "party",
                            "value": "Sh. Ramesh Verma",
                            "normalised": "Sh. Ramesh Verma",
                            "about": "Petitioner",
                            "page": 1,
                            "quote": "Petition filed by Sh. Ramesh Verma against Sh. Ajay Kulkarni",
                            "importance": "critical",
                            "sure": 96,
                        },
                        {
                            "id": "b2",
                            "kind": "party",
                            "value": "Sh. Ajay Kulkarni",
                            "normalised": "Ajay Kulkarni",
                            "about": "Respondent",
                            "page": 1,
                            "quote": "against Sh. Ajay Kulkarni in Case No. 501/2025.",
                            "importance": "critical",
                            "sure": 96,
                        },
                        {
                            "id": "b3",
                            "kind": "number",
                            "value": "Case No. 501/2025",
                            "normalised": "CASE 501/2025",
                            "about": "Main case identifier",
                            "page": 1,
                            "quote": "against Sh. Ajay Kulkarni in Case No. 501/2025.",
                            "importance": "critical",
                            "sure": 98,
                        },
                        {
                            "id": "b4",
                            "kind": "event",
                            "value": "24.02.2025",
                            "normalised": "2025-02-24",
                            "about": "Complaint receipt stamp date",
                            "page": 1,
                            "quote": "Complaint receipt stamp shows 24.02.2025 while memo mentions 15.03.2025.",
                            "importance": "critical",
                            "sure": 96,
                        },
                        {
                            "id": "b5",
                            "kind": "event",
                            "value": "15.03.2025",
                            "normalised": "2025-03-15",
                            "about": "Complaint date in memo",
                            "page": 1,
                            "quote": "while memo mentions 15.03.2025.",
                            "importance": "important",
                            "sure": 95,
                        },
                    ],
                    "local_conflicts": [{"facts": ["b4", "b5"], "about": "Receipt stamp 24.02.2025 vs memo 15.03.2025"}],
                    "tables": [
                        {
                            "what": "Annexure list",
                            "pages": [1],
                            "columns": ["Item", "Date", "Description"],
                            "rows": [{"cells": ["A1", "2025-02-24", "Complaint receipt"], "sure": 95}],  # missing row page -> fallback!
                        }
                    ],
                }
            return {
                "facts": [
                    {
                        "id": "b1",
                        "kind": "party",
                        "value": "Ramesh Verma",
                        "normalised": "Ramesh Verma",
                        "about": "Applicant named in annexed notice",
                        "page": 8,
                        "quote": "Annexed notice repeats Ramesh Verma and Case No. 501/2025",
                        "importance": "important",
                        "sure": 95,
                    },
                    {
                        "id": "b2",
                        "kind": "number",
                        "value": "Case No. 501/2025",
                        "normalised": "CASE 501/2025",
                        "about": "Case reference on annexure",
                        "page": 8,
                        "quote": "Annexed notice repeats Ramesh Verma and Case No. 501/2025",
                        "importance": "important",
                        "sure": 95,
                    },
                    {
                        "id": "b3",
                        "kind": "event",
                        "value": "24.02.2025",
                        "normalised": "2025-02-24",
                        "about": "Stamp date on complaint copy",
                        "page": 8,
                        "quote": "and Case No. 501/2025 and stamp date 24.02.2025.",
                        "importance": "important",
                        "sure": 95,
                    },
                    {
                        "id": "b4",
                        "kind": "statement",
                        "value": "no prior permission was taken before enquiry",
                        "normalised": "No prior permission was obtained before enquiry",
                        "about": "Petitioner's contention on enquiry permission",
                        "page": 8,
                        "quote": "Statement: Petitioner contends that no prior permission was taken before enquiry.",
                        "importance": "critical",
                        "sure": 95,
                    },
                    {
                        "id": "b5",
                        "kind": "statement",
                        "value": "prior permission was absent before enquiry",
                        "normalised": "Prior permission was absent prior to enquiry",
                        "about": "Repeated submission regarding lack of enquiry permission",
                        "page": 9,
                        "quote": "Further submission repeats that prior permission was absent before enquiry.",
                        "importance": "critical",
                        "sure": 95,
                    },
                ],
                "tables": [
                    {
                        "what": "Annexure list (continued)",
                        "pages": [8, 9],
                        "columns": ["Item", "Date", "Description"],
                        "rows": [
                            {"page": "8", "cells": ["A2", "2025-03-15", "Notice copy"], "sure": 95},
                            {"page": 9, "cells": ["A3", "2025-04-21", "Final filing"], "sure": 95},
                        ],
                    }
                ],
            }

        res = read(f, client=OpenRouterClient(api_key="dummy", transport=_mock_transport(_h)))
        self.assertEqual(V.validate_sheet(f, res), [])
        # Ramesh Verma, Case 501/2025, 24.02.2025 deduplicated deterministically; two critical statements merged by synthesis!
        parties = [x for x in res["facts"] if x["kind"] == "party"]
        self.assertEqual(len(parties), 2)
        rv = [x for x in parties if x["normalised"] == "Ramesh Verma"][0]
        self.assertIn(8, rv["other_pages"])
        ak = [x for x in parties if x["normalised"] == "Ajay Kulkarni"][0]
        self.assertEqual(ak["importance"], "minor")  # downgraded by importance_updates!
        stmts = [x for x in res["facts"] if x["kind"] == "statement"]
        self.assertEqual(len(stmts), 1)
        self.assertIn(9, stmts[0]["other_pages"])
        self.assertEqual(len(res["conflicts"]), 1)
        # Table rows kept even with missing/string row page!
        total_trows = sum(len(t["rows"]) for t in res["tables"])
        self.assertEqual(total_trows, 3)

    def test_bedrock_only_provider_enforcement_and_verification(self) -> None:
        captured_payloads = []

        def _fake_transport(payload, timeout):
            captured_payloads.append(payload)
            return {
                "id": "gen-test-1",
                "provider": "Amazon Bedrock",
                "usage": {"prompt_tokens": 100, "completion_tokens": 50, "cost": 0.0001},
                "choices": [{"finish_reason": "stop", "message": {"content": '{"ok": true}'}}],
            }

        cli = OpenRouterClient(api_key="dummy", transport=_fake_transport)
        res = cli.call_json("sys", "usr", call_label="test")
        self.assertEqual(res.data, {"ok": True})
        self.assertEqual(res.provider, "Amazon Bedrock")
        self.assertEqual(
            captured_payloads[0]["provider"],
            {"order": ["amazon-bedrock"], "allow_fallbacks": False, "data_collection": "deny"},
        )
        # Verify strict live provider mismatch rejection
        cli_live = OpenRouterClient(api_key="dummy")
        cli_live._http_post = lambda payload, timeout: {
            "id": "gen-bad",
            "provider": "OpenAI",
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "cost": 0.0001},
            "choices": [{"finish_reason": "stop", "message": {"content": '{"ok": true}'}}],
        }
        bad_res = cli_live.call_json("sys", "usr", call_label="live-check")
        self.assertIsNone(bad_res.data)
        self.assertIn("provider verification failed", bad_res.error or "")

    def test_state_act_spelled_out_and_noise_counts_labels_dropped(self) -> None:
        doc_text = (
            "=== Page 1 ===\n"
            "Under Section 37 of the Gujarat Municipalities Act, 1963, "
            "Item No. 3 notes 58 total councillors and 34 votes in favour of the motion.\n"
        )
        f = {
            "file_id": "T_NOISE_LAW",
            "name": "noise_law_test.pdf",
            "pages": 1,
            "unreadable_pages": [],
            "language_hint": "english",
            "today": "2026-12-10",
            "text": doc_text,
        }

        def _h(sys_p, user_p, call_n):
            if "EXTRACTED FACTS" in user_p:
                return {"what_it_is": "Synthetic state-act and noise filter test.", "conflicts": []}
            return {
                "facts": [
                    {
                        "id": "b1",
                        "kind": "law",
                        "value": "Section 37 of the Gujarat Municipalities Act, 1963",
                        "normalised": "Gujarat Municipalities Act 1963 37",
                        "about": "Statutory removal direction provision",
                        "page": 1,
                        "quote": "Under Section 37 of the Gujarat Municipalities Act, 1963,",
                        "importance": "critical",
                        "sure": 96,
                    },
                    {
                        "id": "b2",
                        "kind": "law",  # Bare Act without section -> must drop!
                        "value": "Gujarat Municipalities Act, 1963",
                        "normalised": "GM ACT",
                        "about": "Governing statute",
                        "page": 1,
                        "quote": "Under Section 37 of the Gujarat Municipalities Act, 1963,",
                        "importance": "minor",
                        "sure": 95,
                    },
                    {
                        "id": "b3",
                        "kind": "number",  # Internal ordinal label -> must drop!
                        "value": "Item No. 3",
                        "normalised": "ITEM NO. 3",
                        "about": "Agenda item label",
                        "page": 1,
                        "quote": "Item No. 3 notes 58 total councillors and 34 votes",
                        "importance": "minor",
                        "sure": 95,
                    },
                    {
                        "id": "b4",
                        "kind": "number",  # Bare small count -> must drop!
                        "value": "58",
                        "normalised": "58",
                        "about": "Total membership count",
                        "page": 1,
                        "quote": "Item No. 3 notes 58 total councillors and 34 votes",
                        "importance": "minor",
                        "sure": 95,
                    },
                    {
                        "id": "b5",
                        "kind": "amount",  # Non-monetary vote tally -> must drop!
                        "value": "34",
                        "normalised": "34",
                        "about": "Votes in favour of motion",
                        "page": 1,
                        "quote": "notes 58 total councillors and 34 votes in favour of the motion.",
                        "importance": "minor",
                        "sure": 95,
                    },
                ]
            }

        res = read(f, client=OpenRouterClient(api_key="dummy", transport=_mock_transport(_h)))
        self.assertEqual(V.validate_sheet(f, res), [])
        self.assertEqual(len(res["facts"]), 1)
        self.assertEqual(res["facts"][0]["normalised"], "Gujarat Municipalities Act 1963 37")

    def test_wave1b_semicolon_law_split_dated_deadline_dedup_property_guard_and_table_batching(self) -> None:
        pages = [
            f"=== Page {i} ===\nCol1 | Col2 | Col3\nVal{i}A | Val{i}B | {100+i}\n"
            for i in range(1, 6)
        ] + [
            "=== Page 6 ===\nArticles 14 and 16 of the Constitution.\nPublic notice dated 22.12.2023.\n"
            "One Sangha Co-ordinator post at Bankura.\nTest at NR Public School, Bankura.\n"
            "Bank guarantee has been secured along with lien flats admeasuring 1,300 sq. ft.\n"
        ]
        f = {
            "file_id": "T_W1B",
            "name": "w1b_test.pdf",
            "pages": 6,
            "unreadable_pages": [],
            "language_hint": "english",
            "today": "2026-12-10",
            "text": "".join(pages),
        }
        batch_calls = []

        def _h(sys_p, user_p, call_n):
            if "EXTRACTED FACTS" in user_p:
                return {"what_it_is": "Table-heavy + property/law test.", "conflicts": []}
            batch_calls.append(user_p.splitlines()[0])
            if "=== Page 6 ===" in user_p:
                return {
                    "facts": [
                        {"id": "b1", "kind": "law", "value": "Articles 14 and 16 of the Constitution", "normalised": "CONSTITUTION ART 14; CONSTITUTION 16", "about": "Equality grounds", "page": 6, "quote": "Articles 14 and 16 of the Constitution.", "importance": "critical", "sure": 96},
                        {"id": "b2", "kind": "event", "value": "22.12.2023", "normalised": "2023-12-22", "about": "Public notice date", "page": 6, "quote": "Public notice dated 22.12.2023.", "importance": "critical", "sure": 96},
                        {"id": "b3", "kind": "deadline", "value": "22.12.2023", "normalised": "2023-12-22", "about": "Public notice opening date", "page": 6, "quote": "Public notice dated 22.12.2023.", "importance": "important", "sure": 95},
                        {"id": "b4", "kind": "property", "value": "NR Public School, Bankura", "normalised": "NR Public School, Bankura", "about": "Exam venue", "page": 6, "quote": "Test at NR Public School, Bankura.", "importance": "minor", "sure": 95},
                        {"id": "b5", "kind": "property", "value": "Bank guarantee has been secured along with lien flats admeasuring 1,300 sq. ft.", "normalised": "Bank guarantee has been secured along with lien flats", "about": "Society states bank guarantee secured", "page": 6, "quote": "Bank guarantee has been secured along with lien flats admeasuring 1,300 sq. ft.", "importance": "important", "sure": 95},
                    ]
                }
            return {"facts": []}

        res = read(f, client=OpenRouterClient(api_key="dummy", transport=_mock_transport(_h)))
        self.assertEqual(V.validate_sheet(f, res), [])
        # Dense table pages 1-5 must split into multiple batches (instead of 1 giant 6-page batch)
        self.assertGreaterEqual(len(batch_calls), 2)
        norms = [x["normalised"] for x in res["facts"]]
        self.assertIn("CONSTITUTION ART 14", norms)
        self.assertIn("CONSTITUTION ART 16", norms)
        self.assertNotIn("NR Public School, Bankura", norms)
        # Dated deadline + event 2023-12-22 must merge into ONE canonical `event`
        evs_22 = [x for x in res["facts"] if x["normalised"] == "2023-12-22"]
        self.assertEqual(len(evs_22), 1)
        self.assertEqual(evs_22[0]["kind"], "event")
        # Assertion mislabelled `property` reclassified to `statement`
        bg_facts = [x for x in res["facts"] if "Bank guarantee" in x["normalised"]]
        self.assertEqual(len(bg_facts), 1)
        self.assertEqual(bg_facts[0]["kind"], "statement")

        # Also verify bilingual table cell gloss unwrapping and non-legal training code filtering
        from fact_reader.reader import _is_likely_non_fact, _norm_table_cell
        self.assertEqual(_norm_table_cell("विषय (Subject Name)"), "Subject Name")
        self.assertTrue(_is_likely_non_fact("party", "Unnamed petitioner", "Unnamed petitioner filed", "Generic placeholder", "Unnamed petitioner"))
        self.assertTrue(_is_likely_non_fact("number", "ABC/2020/09", "Reg No: ABC/2020/09", "Training institute certificate registration number", "ABC/2020/09"))

    def test_wave1_guards_word_dates_bengali_digits_table_header_and_medium_synthesis(self) -> None:
        pages = [
            (
                "=== Page 1 ===\n"
                "The Petitioner challenges recruitment under Article 16 and Rule 148 of the High Court Original Side Rules.\n"
                "Applicants required 35 years upper age limit, 12 months diploma course, and 15 days notice period.\n"
                "Office PIN 400 001, Page 1 of 9.\n"
                "Paper | Max Marks | Scored\n"
                "Theory | 100 | 82\n"
            ),
            *(f"=== Page {i} ===\nRoutine narrative page {i}.\n" for i in range(2, 8)),
            (
                "=== Page 8 ===\n"
                "Certificate records birth on FIFTEENTH day of APRIL nineteen hundred and NINETY TWO (issued 02.02.2010).\n"
                "Bengali notice dated ১২.০৫.২০২৪ prescribes 4 months diploma course.\n"
            ),
            (
                "=== Page 9 ===\n"
                "Pleading reiterates that the 12 months diploma course was mandatory.\n"
                "Another copy repeats that the 12 months diploma course was mandatory for candidates.\n"
            ),
        ]
        f = {
            "file_id": "T_WAVE1",
            "name": "wave1_synthetic.pdf",
            "pages": 9,
            "unreadable_pages": [],
            "language_hint": "mixed",
            "today": "2026-12-10",
            "text": "".join(pages),
        }
        seen_efforts = []

        def _handler(sys_p, user_p, call_n):
            if "EXTRACTED FACTS" in user_p:
                import re
                s12 = re.findall(r"\[(f\d+) \| statement \| [^\]]*12 months diploma", user_p)
                s4 = re.findall(r"\[(f\d+) \| statement \| [^\]]*4 months diploma", user_p)
                confs = [{"facts": [s12[0], s4[0]], "about": "12-month vs 4-month diploma requirement"}] if (s12 and s4) else []
                return {"what_it_is": "Synthetic recruitment challenge.", "conflicts": confs}
            if "=== Page 1 ===" in user_p:
                self.assertIn("TABLE ALERT", user_p)
                return {
                    "facts": [
                        {"id": "b1", "kind": "party", "value": "Petitioner", "normalised": "Petitioner", "about": "Bare role placeholder", "page": 1, "quote": "The Petitioner challenges recruitment under Article 16", "importance": "critical", "sure": 95},
                        {"id": "b2", "kind": "law", "value": "Article 16", "normalised": "CONSTITUTION 16", "about": "Equality of opportunity in public employment", "page": 1, "quote": "challenges recruitment under Article 16 and Rule 148", "importance": "critical", "sure": 96},
                        {"id": "b3", "kind": "law", "value": "Rule 148 of the High Court Original Side Rules", "normalised": "High Court Original Side Rules, Rule 148", "about": "Procedural rule invoked", "page": 1, "quote": "Article 16 and Rule 148 of the High Court Original Side Rules.", "importance": "minor", "sure": 95},
                        {"id": "b4", "kind": "deadline", "value": "35 years", "normalised": "35 years", "about": "Upper age limit for applicants", "page": 1, "quote": "Applicants required 35 years upper age limit, 12 months diploma course", "importance": "minor", "sure": 95},
                        {"id": "b5", "kind": "deadline", "value": "12 months", "normalised": "12 months", "about": "Minimum duration of diploma course certificate", "page": 1, "quote": "35 years upper age limit, 12 months diploma course, and 15 days notice", "importance": "minor", "sure": 95},
                        {"id": "b6", "kind": "deadline", "value": "15 days", "normalised": "15 days", "about": "Statutory notice period before filing", "page": 1, "quote": "12 months diploma course, and 15 days notice period.", "importance": "important", "sure": 95},
                        {"id": "b7", "kind": "number", "value": "400 001", "normalised": "400 001", "about": "Office postal PIN", "page": 1, "quote": "Office PIN 400 001, Page 1 of 9.", "importance": "minor", "sure": 95},
                        {"id": "b8", "kind": "number", "value": "Page 1 of 9", "normalised": "PAGE 1 OF 9", "about": "Footer page count", "page": 1, "quote": "Office PIN 400 001, Page 1 of 9.", "importance": "minor", "sure": 95},
                    ],
                    "tables": [
                        {
                            "what": "Score sheet",
                            "pages": [1],
                            "columns": ["Paper", "Max Marks", "Scored"],
                            "rows": [{"page": 1, "cells": ["Theory", "100", "82"], "sure": 95}],
                        }
                    ],
                }
            return {
                "facts": [
                    {"id": "b1", "kind": "event", "value": "FIFTEENTH day of APRIL nineteen hundred and NINETY TWO", "normalised": "1992-04-15", "about": "Applicant date of birth on certificate", "page": 8, "quote": "Certificate records birth on FIFTEENTH day of APRIL nineteen hundred and NINETY TWO (issued 02.02.2010).", "importance": "important", "sure": 92},
                    {"id": "b2", "kind": "event", "value": "১২.০৫.২০২৪", "normalised": "2024-05-12", "about": "Bengali recruitment notice date", "page": 8, "quote": "Bengali notice dated ১২.০৫.২০২৪ prescribes 4 months diploma course.", "importance": "important", "sure": 94},
                    {"id": "b3", "kind": "statement", "value": "prescribes 4 months diploma course", "normalised": "Bengali notice prescribes 4 months diploma course", "about": "Diploma requirement in Bengali notice", "page": 8, "quote": "Bengali notice dated ১২.০৫.২০২৪ prescribes 4 months diploma course.", "importance": "important", "sure": 95},
                    {"id": "b4", "kind": "statement", "value": "12 months diploma course was mandatory", "normalised": "Pleading states 12 months diploma course was mandatory", "about": "Diploma requirement pleaded by applicant", "page": 9, "quote": "Pleading reiterates that the 12 months diploma course was mandatory.", "importance": "important", "sure": 95},
                    {"id": "b5", "kind": "statement", "value": "12 months diploma course was mandatory for candidates", "normalised": "Pleading states 12 months diploma course was mandatory for candidates", "about": "Diploma requirement pleaded by applicant", "page": 9, "quote": "Another copy repeats that the 12 months diploma course was mandatory for candidates.", "importance": "important", "sure": 95},
                ]
            }

        inner = _mock_transport(_handler)

        def _transport(payload, timeout):
            seen_efforts.append((payload.get("reasoning") or {}).get("effort"))
            return inner(payload, timeout)

        res = read(f, client=OpenRouterClient(api_key="dummy", reasoning_effort="low", transport=_transport))
        self.assertEqual(V.validate_sheet(f, res), [])
        self.assertIn("low", seen_efforts)
        self.assertIn("medium", seen_efforts)
        self.assertEqual(seen_efforts[-2], "medium")  # Synthesis upgraded to medium!
        self.assertEqual(seen_efforts[-1], "low")     # Final conflict_audit uses low reasoning for speed
        norms = {x["normalised"]: x for x in res["facts"]}
        self.assertNotIn("Petitioner", norms)
        self.assertNotIn("35 years", norms)
        self.assertNotIn("12 months", norms)
        self.assertNotIn("400 001", norms)
        self.assertNotIn("PAGE 1 OF 9", norms)
        self.assertIn("15 days", norms)
        self.assertIn("CONSTITUTION ART 16", norms)
        self.assertEqual(S.norm_value("law", norms["High Court Original Side Rules, Rule 148"]["normalised"]), "highcourtoriginalsiderulesr148")
        self.assertIn("1992-04-15", norms)
        self.assertFalse(S._value_wrong(norms["1992-04-15"]))
        self.assertIn("2024-05-12", norms)
        # Conflicting 12-month vs 4-month statements NOT merged together, while duplicate 12-month statements across p.8 & p.9 DID merge!
        stmts = [x for x in res["facts"] if x["kind"] == "statement"]
        self.assertEqual(len(stmts), 2)
        self.assertEqual(len(res["conflicts"]), 1)
        # Grounded printed table header row prepended cleanly
        self.assertEqual(len(res["tables"][0]["rows"]), 2)
        self.assertEqual(res["tables"][0]["rows"][0]["cells"], ["Paper", "Max Marks", "Scored"])

    def test_wave2_inr_strip_devanagari_numbers_multisection_laws_and_noise_guards(self) -> None:
        doc_text = (
            "=== Page 1 ===\n"
            "BNS Section :- 125,118(1),118(2),117(2),3(5) and FIR No. 47/2024.\n"
            "Right to Information Act, 2005 Sections 5, 7 and 20 and Articles 14 and 16 of the Constitution.\n"
            "Maharashtra Land Revenue Code, 1966 Section 250.\n"
            "Cheque for Rs. 6,95,204/- (USD 2,500) and weekly delay fee 0.5% per week.\n"
            "Sentence of simple imprisonment for 1 year; exam duration 1 hour; lock-in period 36 months.\n"
            "अर्जदार यांनी फेरफार नोंद क्र.६१२ अन्वये हक्क नोंदवला.\n"
            "Unnamed wife of original tenant appeared; marksheet statement of marks serial BK7/09/R/021638; Annexure P/2.\n"
            "Items | Price\n"
            "Sarees and dresses. | Rs. 93,000/-\n"
        )
        f = {
            "file_id": "T_WAVE2",
            "name": "wave2_synthetic.pdf",
            "pages": 1,
            "unreadable_pages": [],
            "language_hint": "mixed",
            "today": "2026-12-10",
            "text": doc_text,
        }

        def _h_w2(sys_p, user_p, call_n):
            if "EXTRACTED FACTS" in user_p:
                return {
                    "what_it_is": "Synthetic multilingual wave-2 test document.",
                    "conflicts": [
                        {"facts": ["f1", "f2"], "about": "There is no contradiction between BNS 125 and 118(1)."},
                    ],
                }
            return {
                "facts": [
                    {"kind": "law", "value": "BNS Section :- 125,118(1),118(2),117(2),3(5)", "normalised": "BNS 125", "about": "Charged BNS offences", "page": 1, "quote": "BNS Section :- 125,118(1),118(2),117(2),3(5) and FIR No. 47/2024.", "importance": "critical", "sure": 96},
                    {"kind": "court_case", "value": "FIR No. 47/2024", "normalised": "FIR 47/2024", "about": "FIR number mislabelled as court_case", "page": 1, "quote": "117(2),3(5) and FIR No. 47/2024.", "importance": "critical", "sure": 96},
                    {"kind": "law", "value": "Right to Information Act, 2005 Sections 5, 7 and 20", "normalised": "Right to Information Act, 2005 Sections 5, 7 and 20", "about": "RTI PIO duties", "page": 1, "quote": "Right to Information Act, 2005 Sections 5, 7 and 20 and Articles 14", "importance": "important", "sure": 96},
                    {"kind": "law", "value": "Articles 14 and 16 of the Constitution", "normalised": "Constitution of India Arts. 14 and 16", "about": "Equality in public employment", "page": 1, "quote": "and Articles 14 and 16 of the Constitution.", "importance": "critical", "sure": 96},
                    {"kind": "law", "value": "Maharashtra Land Revenue Code, 1966 Section 250", "normalised": "Maharashtra Land Revenue Code, 1966 Section 250", "about": "Revenue appeal section", "page": 1, "quote": "Maharashtra Land Revenue Code, 1966 Section 250.", "importance": "important", "sure": 95},
                    {"kind": "law", "value": "Maharashtra Land Revenue Code, 1966", "normalised": "Maharashtra Land Revenue Code, 1966", "about": "Bare Act repeat", "page": 1, "quote": "Maharashtra Land Revenue Code, 1966 Section 250.", "importance": "minor", "sure": 95},
                    {"kind": "amount", "value": "Rs. 6,95,204/-", "normalised": "INR 695204", "about": "Cheque sum", "page": 1, "quote": "Cheque for Rs. 6,95,204/- (USD 2,500) and weekly", "importance": "critical", "sure": 96},
                    {"kind": "amount", "value": "USD 2,500", "normalised": "USD 2500", "about": "Foreign currency fee", "page": 1, "quote": "Rs. 6,95,204/- (USD 2,500) and weekly delay fee", "importance": "important", "sure": 95},
                    {"kind": "amount", "value": "0.5% per week", "normalised": "0.5% per week", "about": "Weekly delay charge", "page": 1, "quote": "and weekly delay fee 0.5% per week.", "importance": "important", "sure": 95},
                    {"kind": "deadline", "value": "1 year", "normalised": "1 year", "about": "Simple imprisonment sentence in default", "page": 1, "quote": "Sentence of simple imprisonment for 1 year; exam duration 1 hour", "importance": "minor", "sure": 95},
                    {"kind": "deadline", "value": "1 hour", "normalised": "1 hour", "about": "Written test duration", "page": 1, "quote": "for 1 year; exam duration 1 hour; lock-in period 36 months.", "importance": "minor", "sure": 95},
                    {"kind": "deadline", "value": "36 months", "normalised": "36 months", "about": "Lock-in lease period", "page": 1, "quote": "exam duration 1 hour; lock-in period 36 months.", "importance": "minor", "sure": 95},
                    {"kind": "number", "value": "फेरफार नोंद क्र.६१२", "normalised": "फेरफार नोंद क्र.६१२", "about": "Mutation entry number in Devanagari", "page": 1, "quote": "अर्जदार यांनी फेरफार नोंद क्र.६१२ अन्वये हक्क नोंदवला.", "importance": "critical", "sure": 95},
                    {"kind": "party", "value": "Unnamed wife of original tenant", "normalised": "Unnamed wife of original tenant", "about": "Unnamed family member", "page": 1, "quote": "Unnamed wife of original tenant appeared; marksheet", "importance": "important", "sure": 95},
                    {"kind": "number", "value": "BK7/09/R/021638", "normalised": "BK7/09/R/021638", "about": "University statement of marks serial code", "page": 1, "quote": "marksheet statement of marks serial BK7/09/R/021638; Annexure P/2.", "importance": "minor", "sure": 95},
                    {"kind": "number", "value": "P/2", "normalised": "P/2", "about": "Annexure label", "page": 1, "quote": "serial BK7/09/R/021638; Annexure P/2.", "importance": "minor", "sure": 95},
                ],
                "tables": [
                    {
                        "what": "Fake summary table",
                        "pages": [1],
                        "columns": ["Item", "Details"],
                        "rows": [{"page": 1, "cells": ["Forum", "High Court"], "sure": 95}],
                    },
                    {
                        "what": "Real price list",
                        "pages": [1],
                        "columns": ["Items", "Price"],
                        "rows": [{"page": 1, "cells": ["Sarees and dresses.", "Rs. 93,000/-"], "sure": 95}],
                    },
                ],
            }

        res = read(f, client=OpenRouterClient(api_key="dummy", transport=_mock_transport(_h_w2)))
        self.assertEqual(V.validate_sheet(f, res), [])
        norms = [x["normalised"] for x in res["facts"]]
        kinds = {(x["kind"], x["normalised"]) for x in res["facts"]}
        self.assertIn("695204", norms)
        self.assertNotIn("INR 695204", norms)
        self.assertIn("USD 2500", norms)
        self.assertIn("0.5% per week", norms)
        self.assertIn(("number", "FIR 47/2024"), kinds)
        for bns_s in ("BNS 125", "BNS 118(1)", "BNS 118(2)", "BNS 117(2)", "BNS 3(5)"):
            self.assertIn(("law", bns_s), kinds)
        for rti_s in ("5", "7", "20"):
            self.assertTrue(any(k == "law" and rti_s in n and "Information Act" in n for k, n in kinds))
        self.assertIn(("law", "Constitution of India Arts. 14 and 16"), kinds)
        self.assertNotIn(("law", "Maharashtra Land Revenue Code, 1966"), kinds)
        self.assertTrue(any(k == "number" and S.norm_value("number", n) == "612" for k, n in kinds))
        self.assertNotIn("1 year", norms)
        self.assertNotIn("1 hour", norms)
        self.assertNotIn("36 months", norms)
        self.assertNotIn("Unnamed wife of original tenant", norms)
        self.assertNotIn("BK7/09/R/021638", norms)
        self.assertNotIn("P/2", norms)
        self.assertEqual(res["conflicts"], [])  # Non-contradiction dropped cleanly
        self.assertEqual(len(res["tables"]), 1)  # Synthetic Item|Details dropped, real table preserved
        self.assertEqual(res["tables"][0]["rows"][1]["cells"], ["Sarees and dresses", "93000"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
