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
        pages = [first, second, repeated] + ["Supporting material."] * 5
        file = {
            "file_id": "T_PARTIAL",
            "pages": len(pages),
            "text": "\n".join(f"=== Page {i} ===\n{body}" for i, body in enumerate(pages, 1)),
        }

        def handle(_system, prompt, _call):
            if "EXTRACTED FACTS" in prompt:
                return {"drop_ids": ["f1", "f2"]}
            if "=== Page 8 ===" in prompt:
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
        self.assertEqual(sheet["checked"]["pages_read"], 7)
        self.assertEqual(sheet["checked"]["failed_batches"][0]["pages"], [8])
        self.assertEqual(sheet["facts"][0]["page"], 3)
        self.assertEqual(sheet["facts"][0]["quote"], repeated)
        self.assertEqual(sheet["facts"][0]["other_pages"], [1])
        self.assertEqual(set(sheet["conflicts"][0]["facts"]), {"f1", "f2"})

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


if __name__ == "__main__":
    unittest.main(verbosity=2)
