"""Comprehensive unit, edge-case, speed, and 50-draft synthetic benchmark for Part 2 `fact_reader.check()`."""
from __future__ import annotations

import json
import random
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import fact_reader
from trial_kit import score as S
from trial_kit import validate as V


def _sheet(file_id: str, facts: list[dict], tables: list[dict] | None = None) -> dict:
    return {
        "file_id": file_id,
        "file_type": "pleading",
        "facts": facts,
        "tables": tables or [],
        "unreadable_pages": [],
        "read": {"pages": 5, "words": 1200, "seconds": 1.0, "cost_usd": 0.0},
    }


def _fact(fid: str, kind: str, value: str, normalised: str, about: str, imp: str = "important") -> dict:
    return {
        "id": fid,
        "kind": kind,
        "importance": imp,
        "value": value,
        "normalised": normalised,
        "about": about,
        "quote": value,
        "page": 1,
        "other_pages": [],
        "sure": 95,
    }


class TestCheckUnit(unittest.TestCase):
    def test_interest_period_is_part_of_the_rate(self) -> None:
        monthly = _fact("f1", "amount", "6% per month", "6% per month", "Default interest")
        yearly = _fact("f1", "amount", "6% per annum", "6% per annum", "Default interest")
        draft = {"draft_id": "D_RATE", "text": "Default interest is 6% p. m."}
        present = fact_reader.check(draft, [_sheet("F_RATE", [monthly])])
        changed = fact_reader.check(draft, [_sheet("F_RATE", [yearly])])
        self.assertEqual(present["facts"][0]["status"], "present")
        self.assertEqual(changed["facts"][0]["status"], "changed")
        self.assertEqual(changed["facts"][0]["draft_value"], "6% per month")
        self.assertEqual(changed["unsourced"], [])

    def test_dates_devanagari_words_and_swaps(self) -> None:
        sh = [
            _sheet(
                "F1",
                [
                    _fact("f1", "event", "02/04/2024", "2024-04-02", "Agreement execution date", "critical"),
                    _fact("f2", "event", "19.10.2017", "2017-10-19", "Cheque issue date", "critical"),
                    _fact("f3", "event", "26.10.2017", "2017-10-26", "Notice dispatch by post", "important"),
                    _fact("f4", "event", "28.10.2017", "2017-10-28", "Postal receipt Ex. CW1/E", "important"),
                    _fact("f5", "event", "14/06/2016", "2016-06-14", "Post-mortem report date", "important"),
                    _fact("f6", "deadline", "15 days", "15 days", "Notice payment window", "important"),
                ],
            )
        ]
        draft = {
            "draft_id": "T_DATES",
            "text": (
                "1. Agreement was executed on 2nd April 2024.\n"
                "2. The cheque was dated १९.१०.२०१७.\n"
                "3. Postal receipt (Ex. CW1/E) is dated 27th day of October, 2017.\n"
                "4. Post-mortem was on 06/14/2016.\n"  # swapped wait - 14 is valid day -> 06-14 is wait 04/06 vs 06/04 better test:
                "5. Demand notice gives fifteen (15) days to pay.\n"
            ),
            "typed_by_lawyer": "",
        }
        # Replace line 4 with unambiguous swap 05/07/2016 (July 5 vs May 7) -> use 2016-06-14 missing + swapped date below
        sh[0]["facts"][4] = _fact("f5", "event", "05/07/2016", "2016-07-05", "Notice service date", "important")
        draft["text"] = (
            "1. Agreement was executed on 2nd April 2024.\n"
            "2. The cheque was dated १९.१०.२०१७.\n"
            "3. Postal receipt (Ex. CW1/E) is dated 27th day of October, 2017.\n"
            "4. Notice service happened on 07/05/2016.\n"
            "5. Demand notice gives fifteen (15) days to pay.\n"
        )
        rep = fact_reader.check(draft, sh)
        self.assertEqual(V.validate_report(draft, sh, rep), [])
        by_id = {f["fact_id"]: f for f in rep["facts"]}
        self.assertEqual(by_id["f1"]["status"], "present")
        self.assertEqual(by_id["f2"]["status"], "present")
        self.assertEqual(by_id["f3"]["status"], "missing")  # context attributed 27th Oct to f4, NOT f3
        self.assertEqual(by_id["f4"]["status"], "changed")
        self.assertEqual(by_id["f4"]["draft_value"], "2017-10-27")
        self.assertEqual(by_id["f5"]["status"], "changed")
        self.assertEqual(by_id["f5"]["draft_value"], "2016-05-07")
        self.assertEqual(by_id["f6"]["status"], "present")
        # Ex. CW1/E is in f4.about -> must NOT be unsourced, and changed 2017-10-27 must NOT duplicate in unsourced
        self.assertEqual(rep["unsourced"], [])

    def test_amounts_words_lakh_crore_rates_and_slips(self) -> None:
        sh = [
            _sheet(
                "F2",
                [
                    _fact("a1", "amount", "Rs. 7,40,000/-", "740000", "Principal loan", "critical"),
                    _fact("a2", "amount", "Rs. 2,50,00,000", "25000000", "Project sanction amount", "critical"),
                    _fact("a3", "amount", "Rs. 1,00,000", "100000", "Token earnest money", "important"),
                    _fact("a4", "amount", "18% per annum", "18% per annum", "Agreed interest rate", "important"),
                    _fact("a5", "amount", "Rs. 7,04,000", "704000", "Disputed words figure", "important"),
                ],
            )
        ]
        draft = {
            "draft_id": "T_AMTS",
            "text": (
                "The borrower took Rs. 7.40 lakh as principal loan and repeated Rs. 7,40,000/- again.\n"
                "The project sanction amount was ₹2.5 crore.\n"
                "Token earnest money was Rs. 10,00,000.\n"  # 10x lakh/crore slip!
                "Interest rate is 8% per annum.\n"  # rate changed!
                "The opposite party paid total derived sum Rs. 8,40,000.\n"  # derived/unsourced!
            ),
            "typed_by_lawyer": "",
        }
        rep = fact_reader.check(draft, sh)
        self.assertEqual(V.validate_report(draft, sh, rep), [])
        by_id = {f["fact_id"]: f for f in rep["facts"]}
        self.assertEqual(by_id["a1"]["status"], "present")
        self.assertEqual(by_id["a2"]["status"], "present")
        self.assertEqual(by_id["a3"]["status"], "changed")
        self.assertEqual(by_id["a3"]["draft_value"], "1000000")
        self.assertEqual(by_id["a4"]["status"], "changed")
        self.assertEqual(by_id["a4"]["draft_value"], "8% per annum")
        # Crucial regression check: repeated 740000 must NOT falsely mark missing a5 (704000) as changed!
        self.assertEqual(by_id["a5"]["status"], "missing")
        # Only derived sum 840000 should be unsourced
        uns_norms = [u["normalised"] for u in rep["unsourced"]]
        self.assertEqual(uns_norms, ["840000"])

    def test_laws_citations_orders_and_non_duplicate_sections(self) -> None:
        sh = [
            _sheet(
                "F3",
                [
                    _fact("l1", "law", "Section 138 NI Act", "NI ACT 138", "Dishonour complaint", "critical"),
                    _fact("l2", "law", "Section 139 NI Act", "NI ACT 139", "Presumption of debt", "important"),
                    _fact("l3", "law", "Order 39 Rules 1 & 2 CPC", "CPC O39 R1", "Temporary injunction", "important"),
                    _fact("l4", "law", "Article 136 Constitution", "CONSTITUTION ART 136", "SLP jurisdiction", "important"),
                    _fact("l5", "law", "(2013) 9 SCC 293", "(2013) 9 SCC 293", "Prashant Bharti precedent", "minor"),
                ],
            )
        ]
        draft = {
            "draft_id": "T_LAW",
            "text": (
                "Complaint filed u/s 138 of the Negotiable Instruments Act, 1881.\n"
                "Ingredient of s. 138 NI Act also applies.\n"
                "Injunction sought under O. XXXIX Rule 1 CPC.\n"
                "Jurisdiction under Art. 136 of the Constitution of India.\n"
                "See (2013) 9 SCC 295 on sterling defence material.\n"
            ),
            "typed_by_lawyer": "",
        }
        rep = fact_reader.check(draft, sh)
        self.assertEqual(V.validate_report(draft, sh, rep), [])
        by_id = {f["fact_id"]: f for f in rep["facts"]}
        self.assertEqual(by_id["l1"]["status"], "present")
        # Second occurrence of s. 138 NI Act MUST NOT accuse omitted l2 (NI ACT 139) of being changed!
        self.assertEqual(by_id["l2"]["status"], "missing")
        self.assertEqual(by_id["l3"]["status"], "present")
        self.assertEqual(by_id["l4"]["status"], "present")
        self.assertEqual(by_id["l5"]["status"], "changed")

    def test_parties_initials_devanagari_org_and_non_single_letter_guard(self) -> None:
        sh = [
            _sheet(
                "F4",
                [
                    _fact("p1", "party", "Sunita Vilasrao Deshmukh", "Sunita Vilasrao Deshmukh", "Complainant", "critical"),
                    _fact("p2", "party", "Rajeshwari Traders Pvt. Ltd.", "Rajeshwari Traders Pvt. Ltd.", "Accused firm", "critical"),
                    _fact("p3", "party", "Surendra", "Surendra", "Uncle named in FIR", "important"),
                    _fact("p4", "party", "राहुल", "Rahul", "Appellant", "critical"),
                    _fact("p5", "party", "Mahesh Kulkarni", "Mahesh Kulkarni", "Witness", "minor"),
                ],
            )
        ]
        draft = {
            "draft_id": "T_PARTY",
            "text": (
                "1. Smt. Sunita V. Deshmukh lodged a complaint u/s 420 IPC against Rajeshwari Traders Private Limited.\n"
                "2. Appellant राहुल appeared before the Court.\n"
                "3. Witness Mahesh Kulkarnni deposed on oath.\n"
            ),
            "typed_by_lawyer": "420 IPC",
        }
        rep = fact_reader.check(draft, sh)
        self.assertEqual(V.validate_report(draft, sh, rep), [])
        by_id = {f["fact_id"]: f for f in rep["facts"]}
        self.assertEqual(by_id["p1"]["status"], "present")
        self.assertEqual(by_id["p2"]["status"], "present")
        # Crucial guard: Surendra MUST be missing, NOT matched to "s" in "u/s"!
        self.assertEqual(by_id["p3"]["status"], "missing")
        self.assertEqual(by_id["p4"]["status"], "present")
        self.assertEqual(by_id["p5"]["status"], "changed")

    def test_numbers_prefix_dropping_and_swaps(self) -> None:
        sh = [
            _sheet(
                "F5",
                [
                    _fact("n1", "number", "CRMA 148/2020", "CRMA 148/2020", "High Court appeal", "important"),
                    _fact("n2", "number", "FIR No. 227/2016", "FIR 227/2016", "Police FIR", "critical"),
                    _fact("n3", "number", "Cheque No. 163044", "CHEQUE 163044", "Dishonoured cheque", "critical"),
                    _fact("n4", "property", "Flat No. 402, Lotus Tower", "Flat No. 402, Lotus Tower", "Suit flat", "important"),
                    _fact("n5", "statement", "Accused admitted signature", "Accused admitted signature", "313 statement", "important"),
                    _fact("n6", "court_case", "HC upheld acquittal", "HC upheld acquittal", "Impugned judgment", "critical"),
                ],
            )
        ]
        draft = {
            "draft_id": "T_NUM",
            "text": (
                "The High Court appeal number is 148/2020.\n"
                "FIR No. 227 of 2016 was registered.\n"
                "Cheque No. 163404 was returned unpaid.\n"
            ),
            "typed_by_lawyer": "",
        }
        rep = fact_reader.check(draft, sh)
        self.assertEqual(V.validate_report(draft, sh, rep), [])
        by_id = {f["fact_id"]: f for f in rep["facts"]}
        self.assertEqual(by_id["n1"]["status"], "present")
        self.assertEqual(by_id["n2"]["status"], "present")
        self.assertEqual(by_id["n3"]["status"], "changed")
        self.assertEqual(by_id["n4"]["status"], "not_compared")
        self.assertEqual(by_id["n5"]["status"], "not_compared")
        self.assertEqual(by_id["n6"]["status"], "not_compared")

    def test_determinism_and_40page_speed_benchmark(self) -> None:
        # 250 facts across 10 sheets vs a ~40-page draft (~20,000 words)
        sheets = []
        facts_summary = []
        for s_idx in range(10):
            s_facts = []
            for j in range(25):
                fid = f"s{s_idx}f{j}"
                if j % 5 == 0:
                    f = _fact(fid, "event", f"{10 + (j % 18):02d}/0{(s_idx % 9) + 1}/{2015 + (j % 9)}", f"{2015 + (j % 9)}-0{(s_idx % 9) + 1}-{10 + (j % 18):02d}", f"Hearing event {s_idx} item {j}")
                    facts_summary.append(f"On {f['value']}, hearing {s_idx} item {j} took place.")
                elif j % 5 == 1:
                    amt = 100000 + s_idx * 50000 + j * 1000
                    f = _fact(fid, "amount", f"Rs. {amt}", str(amt), f"Payment tranche {s_idx} {j}")
                    facts_summary.append(f"Tranche {s_idx} {j} was Rs. {amt:,}/-.")
                elif j % 5 == 2:
                    f = _fact(fid, "party", f"Arvind{s_idx} Mehta{j}", f"Arvind{s_idx} Mehta{j}", f"Witness {s_idx}")
                    facts_summary.append(f"Witness Arvind{s_idx} Mehta{j} deposed.")
                elif j % 5 == 3:
                    f = _fact(fid, "number", f"IA {100 + s_idx*30 + j}/2022", f"IA {100 + s_idx*30 + j}/2022", f"Application {s_idx} {j}")
                    facts_summary.append(f"Application IA {100 + s_idx*30 + j}/2022 was filed.")
                else:
                    sec = 100 + s_idx * 10 + j
                    f = _fact(fid, "law", f"Section {sec} IPC", f"IPC {sec}", f"Statutory ground {s_idx}")
                    facts_summary.append(f"Reliance placed on s. {sec} IPC.")
                s_facts.append(f)
            sheets.append(_sheet(f"SH_{s_idx}", s_facts))

        filler_para = (
            "In view of the settled position of law and the material placed on record before this Hon'ble Court, "
            "it is respectfully submitted that the statutory ingredients are required to be satisfied strictly in "
            "accordance with procedural safeguards and binding precedents of the Constitutional Courts across India. "
        )
        # Build ~20,000 words (~40 pages)
        long_text = ("\n".join(facts_summary) + "\n") + "\n".join([filler_para] * 480)
        self.assertGreater(len(long_text.split()), 18000)
        draft = {"draft_id": "PERF_40P", "text": long_text, "typed_by_lawyer": ""}

        t0 = time.perf_counter()
        rep1 = fact_reader.check(draft, sheets)
        dt1 = time.perf_counter() - t0
        rep2 = fact_reader.check(draft, sheets)
        self.assertEqual(json.dumps(rep1, sort_keys=True), json.dumps(rep2, sort_keys=True))
        self.assertEqual(V.validate_report(draft, sheets, rep1), [])
        self.assertLess(dt1, 2.0, f"Expected < 2.0s for 40-page draft vs 10 sheets (250 facts), got {dt1:.3f}s")
        print(f"\n[PERF 40p (~{len(long_text.split())} words) vs 10 sheets (250 facts)]: {dt1:.3f}s")

    def test_empty_draft_and_empty_sheets(self) -> None:
        r0 = fact_reader.check({"draft_id": "E0", "text": "", "typed_by_lawyer": ""}, [])
        self.assertEqual(r0["facts"], [])
        self.assertEqual(r0["unsourced"], [])
        sh = [_sheet("FX", [_fact("x1", "event", "01/01/2020", "2020-01-01", "Incident date")])]
        r1 = fact_reader.check({"draft_id": "E1", "text": "", "typed_by_lawyer": ""}, sh)
        self.assertEqual(V.validate_report({"draft_id": "E1", "text": "", "typed_by_lawyer": ""}, sh, r1), [])
        self.assertEqual(r1["facts"][0]["status"], "missing")
        r2 = fact_reader.check(json.loads((ROOT / "example/DX01/draft.json").read_text(encoding="utf-8")), json.loads((ROOT / "example/DX01/sheets.json").read_text(encoding="utf-8")))
        sc2 = S.score_report(json.loads((ROOT / "example/DX01/key.json").read_text(encoding="utf-8")), r2)
        self.assertEqual((sc2["caught"], sc2["planted"], sc2["respelt_passed"], sc2["false_alarms"]), (3, 3, [4, 4], 0))

    def test_general_improvements_party_laws_synonyms_and_shared_mentions(self) -> None:
        sh = [
            _sheet(
                "IMP",
                [
                    _fact("p1", "party", "A. B. Deshmukh", "A. B. Deshmukh", "Petitioner"),
                    _fact("p2", "party", "Rajesh Kulkarni", "Rajesh Kulkarni", "Respondent"),
                    _fact("p3", "party", "Raju @ Bheem Rao", "Raju @ Bheem Rao", "Witness"),
                    _fact("l1", "law", "Section 138 NI Act", "NI ACT 138", "Cheque bounce section"),
                    _fact("l2", "law", "Article 226 Constitution", "CONSTITUTION ART 226", "Writ jurisdiction"),
                    _fact("l3", "law", "Section 13(2) SARFAESI Act", "SARFAESI 13(2)", "Demand notice provision"),
                    _fact("n1", "number", "FIR 214/2024", "FIR 214/2024", "Police FIR number"),
                    _fact("d1", "event", "14.03.2018", "2018-03-14", "Agreement execution date"),
                    _fact("d2", "event", "14.03.2018", "2018-03-14", "Advance token payment date"),
                    _fact("d3", "event", "2024-03-15", "2024-03-15", "Registry filing date"),
                    _fact("a1", "amount", "Rs. 25,00,000/-", "2500000", "Principal sum"),
                    _fact("a2", "amount", "Rs. 2,50,530/-", "250530", "Part refund sum"),
                    _fact("a3", "amount", "USD 21482.50", "USD 21482.5", "Foreign claim"),
                    _fact("a4", "amount", "1.5% per month", "1.5% per month", "Monthly penalty interest"),
                ],
            )
        ]
        draft = {
            "draft_id": "D_IMP",
            "text": (
                "Petitioner A.B. Deshmukh sued Rajesh M. Kulkarni and witness Bheem Rao.\n"
                "Proceeding invokes Section 138, NI Act, Article 226, and SARFAESI 13(2).\n"
                "Crime No. 214/2024 (repeated as Crime No. 214/2024) was registered.\n"
                "On 14th of March, 2018 the agreement execution and advance token payment occurred; filed on 2024/03/15.\n"
                "Claims Rs. twenty-five lakh principal, two lakh fifty thousand five hundred thirty refund, USD 21,482.50, and 1.5% p.m. interest.\n"
            ),
            "typed_by_lawyer": "",
        }
        rep = fact_reader.check(draft, sh)
        self.assertEqual(V.validate_report(draft, sh, rep), [])
        by_id = {r["fact_id"]: r["status"] for r in rep["facts"]}
        for fid in ("p1", "p2", "p3", "l1", "l2", "l3", "n1", "d1", "d2", "d3", "a1", "a2", "a3", "a4"):
            self.assertEqual(by_id[fid], "present", f"Expected present for {fid}, got {rep}")
        self.assertEqual(rep["unsourced"], [], f"Unexpected unsourced: {rep['unsourced']}")


class Test50SyntheticDrafts(unittest.TestCase):
    def test_50_diverse_synthetic_drafts_and_score_report(self) -> None:
        rng = random.Random(202612)
        total_planted = 0
        total_caught = 0
        total_respelt = 0
        total_respelt_ok = 0
        total_fa = 0
        total_errs = 0
        t_start = time.perf_counter()

        for i in range(75):
            y1 = 2016 + (i % 9)
            m1 = 1 + (i % 11)
            d1 = 10 + (i % 15)  # ensures day != month and safe +-1
            amt1 = 250000 + i * 10000
            amt2 = 120000 + i * 5000
            sec_base = 405 + (i % 20)
            case_no = f"{200 + i}/{y1}"
            fname_a = f"Kiran{i} Shinde"
            fname_b = f"M/s Apex Builders {i} Pvt. Ltd."

            f_dt = _fact("f1", "event", f"{d1:02d}/{m1:02d}/{y1}", f"{y1}-{m1:02d}-{d1:02d}", "Contract execution date", "critical")
            f_dt2 = _fact("f2", "event", f"{d1+2:02d}.{m1:02d}.{y1}", f"{y1}-{m1:02d}-{d1+2:02d}", "Notice dispatch date", "important")
            f_am1 = _fact("f3", "amount", f"Rs. {amt1}", str(amt1), "Claim principal", "critical")
            f_am2 = _fact("f4", "amount", f"Rs. {amt2}", str(amt2), "Security deposit", "important")
            f_law = _fact("f5", "law", f"Section {sec_base} IPC", f"IPC {sec_base}", "Penal section", "important")
            f_num = _fact("f6", "number", f"WP {case_no}", f"WP {case_no}", "Writ petition number", "important")
            f_pt1 = _fact("f7", "party", fname_a, fname_a, "Petitioner", "critical")
            f_pt2 = _fact("f8", "party", fname_b, fname_b, "Respondent company", "critical")
            f_prop = _fact("f9", "property", f"Plot No. {i+10}, Sector 5", f"Plot No. {i+10}, Sector 5", "Suit plot", "minor")
            sh = [_sheet(f"SYN_{i}", [f_dt, f_dt2, f_am1, f_am2, f_law, f_num, f_pt1, f_pt2, f_prop])]

            # Planted variants cycling through categories:
            # p_chg: f_dt2 changed by +1 day
            d2_bad = f"{y1}-{m1:02d}-{d1+3:02d}"
            # p_amt_chg: f_am2 10x slip
            am2_bad = amt2 * 10
            # p_add: unsourced amount
            added_amt = 99000 + i * 111
            # respelt variations for present facts:
            months_word = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]
            dt_respelt = f"{d1} {months_word[m1-1]} {y1}"
            am1_lakh = amt1 / 100000.0
            am1_respelt = f"Rs. {am1_lakh:.2f} lakh"
            law_respelt = f"u/s {sec_base} Indian Penal Code"
            num_respelt = case_no  # dropped WP prefix
            pt1_respelt = f"K. Shinde" if i % 2 == 0 else f"Shri {fname_a}"
            pt2_respelt = f"M/s Apex Builders {i} Private Limited"

            # Every 3rd case removes f_pt2 or f_law, wait let's vary cleanly:
            remove_f5 = (i % 2 == 0)
            lines = [
                f"Draft Petition #{i}",
                f"Petitioner {pt1_respelt} entered contract on {dt_respelt} regarding Claim principal {am1_respelt}.",
                f"Notice was dispatched on {d1+3:02d}/{m1:02d}/{y1}.",  # changed f2
                f"Security deposit paid was Rs. {am2_bad:,}/-.",      # changed f4
                f"Writ petition bearing number {num_respelt}.",       # respelt f6
                f"Opposite party additionally demanded Rs. {added_amt:,}/- on account.",  # added
            ]
            if not remove_f5:
                lines.append(f"Offence attracts {law_respelt} against {pt2_respelt}.")
            else:
                lines.append(f"Reliance placed against {pt2_respelt}.")

            draft = {"draft_id": f"D_SYN_{i}", "text": "\n".join(lines), "typed_by_lawyer": ""}
            rep1 = fact_reader.check(draft, sh)
            rep2 = fact_reader.check(draft, sh)
            self.assertEqual(json.dumps(rep1, sort_keys=True), json.dumps(rep2, sort_keys=True))
            errs = V.validate_report(draft, sh, rep1)
            total_errs += len(errs)

            planted = [
                {"id": "p1", "type": "changed", "file_id": f"SYN_{i}", "fact_id": "f2", "draft_value": d2_bad},
                {"id": "p2", "type": "changed", "file_id": f"SYN_{i}", "fact_id": "f4", "draft_value": str(am2_bad)},
                {"id": "p3", "type": "added", "draft_value": str(added_amt), "in_draft": f"Rs. {added_amt:,}/-"},
                {"id": "r1", "type": "respelt", "file_id": f"SYN_{i}", "fact_id": "f1"},
                {"id": "r2", "type": "respelt", "file_id": f"SYN_{i}", "fact_id": "f3"},
                {"id": "r3", "type": "respelt", "file_id": f"SYN_{i}", "fact_id": "f6"},
                {"id": "r4", "type": "respelt", "file_id": f"SYN_{i}", "fact_id": "f7"},
                {"id": "r5", "type": "respelt", "file_id": f"SYN_{i}", "fact_id": "f8"},
            ]
            expected = [
                {"file_id": f"SYN_{i}", "fact_id": "f1", "status": "present"},
                {"file_id": f"SYN_{i}", "fact_id": "f3", "status": "present"},
                {"file_id": f"SYN_{i}", "fact_id": "f6", "status": "present"},
                {"file_id": f"SYN_{i}", "fact_id": "f7", "status": "present"},
                {"file_id": f"SYN_{i}", "fact_id": "f8", "status": "present"},
                {"file_id": f"SYN_{i}", "fact_id": "f9", "status": "not_compared"},
            ]
            if remove_f5:
                planted.append({"id": "p4", "type": "removed", "file_id": f"SYN_{i}", "fact_id": "f5"})
            else:
                expected.append({"file_id": f"SYN_{i}", "fact_id": "f5", "status": "present"})
                planted.append({"id": "r6", "type": "respelt", "file_id": f"SYN_{i}", "fact_id": "f5"})

            key = {"draft_id": draft["draft_id"], "planted": planted, "expected": expected, "unsourced_ok": []}
            sc = S.score_report(key, rep1)
            total_planted += sc["planted"]
            total_caught += sc["caught"]
            total_respelt_ok += sc["respelt_passed"][0]
            total_respelt += sc["respelt_passed"][1]
            total_fa += sc["false_alarms"]

        dt_total = time.perf_counter() - t_start
        print(
            f"\n[75 SYNTHETIC DRAFTS]: val_errs={total_errs} | caught={total_caught}/{total_planted} | "
            f"respelt={total_respelt_ok}/{total_respelt} | false_alarms={total_fa} | total_time={dt_total:.3f}s"
        )
        self.assertEqual(total_errs, 0)
        self.assertEqual(total_caught, total_planted)
        self.assertEqual(total_respelt_ok, total_respelt)
        self.assertEqual(total_fa, 0)

    def test_independent_synthetic_false_alarm_fixes(self) -> None:
        sh = [
            {
                "file_id": "SYN_FA",
                "what_it_is": "Independent synthetic verification sheet",
                "documents": [],
                "facts": [
                    _fact("p1", "party", "Sunita Deshmukh", "Sunita Deshmukh", "Petitioner", "critical"),
                    _fact("p2", "party", "S. K. Verma", "S. K. Verma", "Respondent officer", "important"),
                    _fact("p3", "party", "M/s Ram & Sons", "Ram & Sons", "Vendor firm", "important"),
                    _fact("p4", "party", "Apex Infra Pvt. Ltd.", "Apex Infra Pvt. Ltd.", "Contractor", "important"),
                    _fact("p5", "party", "State of Uttar Pradesh", "State of Uttar Pradesh", "Removed state respondent", "critical"),
                    _fact("p6", "party", "State of Maharashtra", "State of Maharashtra", "Present state respondent", "critical"),
                    _fact("e1", "event", "12.03.2024", "2024-03-12", "Agreement date", "critical"),
                    _fact("e2", "event", "2014", "2014", "Year of filing of original suit", "important"),
                    _fact("dl1", "deadline", "45 days", "45 days", "Statutory compliance window", "important"),
                    _fact("dl2", "deadline", "30 days", "30 days", "Working-day notice window", "important"),
                    _fact("dl3", "deadline", "48 hours", "48 hours", "Life and liberty RTI timeline", "critical"),
                    _fact("a1", "amount", "Rs. 7,40,000", "740000", "Invoice balance", "critical"),
                    _fact("a2", "amount", "Rs. 7,50,000", "750000", "Hindi fraction deposit", "important"),
                    _fact("a3", "amount", "Rs. 2,25,000", "225000", "Hindi quarter payment", "important"),
                    _fact("a4", "amount", "Rs. 75,000", "75000", "Hindi seventy-five thousand fee", "minor"),
                    _fact("n1", "number", "CIC/SA/A/2021/001234", "CIC/SA/A/2021/001234", "Second appeal file number", "critical"),
                    _fact("n2", "number", "VEHICLE MH12AB1234", "VEHICLE MH12AB1234", "Seized truck number", "important"),
                    _fact("n3", "number", "CHEQUE 004512", "CHEQUE 004512", "Dishonoured cheque", "critical"),
                    _fact("n4", "number", "FIR 841/2025", "FIR 841/2025", "Police FIR", "critical"),
                    _fact("n5", "number", "HOUSE 10-2-25", "HOUSE 10-2-25", "Disputed house number", "important"),
                    _fact("l1", "law", "Section 420 IPC", "IPC 420", "Cheating charge", "critical"),
                    _fact("l2", "law", "Section 482 CrPC", "CRPC 482", "Quashing jurisdiction", "important"),
                    _fact("l3", "law", "Order 7 Rule 11(d) CPC", "CPC O7 R11(D)", "Plaint rejection", "important"),
                    _fact("l4", "law", "Article 19 Constitution", "CONSTITUTION ART 19", "Freedom right", "important"),
                    _fact("l5", "law", "Article 21 Constitution", "CONSTITUTION ART 21", "Life and liberty", "important"),
                    _fact("l6", "law", "Rule 115 CMVR", "CMVR 115", "Emission rule", "minor"),
                    _fact("l7", "law", "Section 4 Criminal Procedure (Identification) Act", "CRIMINAL PROCEDURE (IDENTIFICATION) ACT 4", "Biometric rule", "important"),
                    _fact("l8", "law", "Section 302 IPC", "IPC 302", "Removed homicide section", "critical"),
                    _fact("l9", "law", "(2013) 3 SCC (Cri) 456", "(2013) 3 SCC (Cri) 456", "Cited criminal precedent", "minor"),
                ],
                "tables": [
                    {
                        "id": "t1",
                        "what": "Claim table",
                        "pages": [2],
                        "columns": ["Date", "Particulars", "Amount"],
                        "rows": [{"page": 2, "cells": ["2024-06-01", "Total claim", "3850000"], "sure": 95}],
                    }
                ],
                "conflicts": [],
                "unreadable_pages": [],
                "could_not_read": None,
                "checked": {"model_calls": 1, "pages_read": 2},
            }
        ]
        draft = {
            "draft_id": "D_SYN_FA",
            "text": (
                "1. Petitioner श्रीमती देशमुख (Sunita) and Sh. SK Verma acted with Ram and Sons and Apex Infra.\n"
                "2. Respondent The State of Maharashtra appeared; reliance on Suresh v. State of U.P., (2011) 4 SCC 210.\n"
                "3. Agreement dated 12-Mar-2024; Year of filing of original suit: 2014.\n"
                "4. Deadlines: forty-five days compliance, 30 working days notice, and 48 hours RTI reply.\n"
                "5. Sums: 7,40,000/- balance, साढ़े सात लाख deposit, सवा दो लाख payment, पचहत्तर हजार fee, and table total ₹38,50,000.\n"
                "6. Identifiers: Appeal CIC/SA/A/2021/001234, vehicle bearing registration No. MH-12-AB-1234, cheque bearing No. 4512, FIR 841/25, House No. 10-2-25.\n"
                "7. Law: u/s 420 I.P.C., Section 482 Cr. P. C., Order VII Rule 11(d), CPC, Articles 14, 19 and 21, Rule 115 of Central Motor Vehicles Rules, "
                "Sections 3 and 4 of Criminal Procedure (Identification) Act, 2022, and (2013) 3 SCC (Cri) 456.\n"
                "8. Unrelated added section u/s 498A IPC on a wholly distinct matrimonial plea.\n"
            ),
            "typed_by_lawyer": "Article 14, Section 3 of Criminal Procedure (Identification) Act, (2011) 4 SCC 210",
        }
        rep1 = fact_reader.check(draft, sh)
        rep2 = fact_reader.check(draft, sh)
        self.assertEqual(json.dumps(rep1, sort_keys=True), json.dumps(rep2, sort_keys=True))
        self.assertEqual(V.validate_report(draft, sh, rep1), [])
        by_id = {r["fact_id"]: r["status"] for r in rep1["facts"]}
        # Check every present respelt/tricky fact
        for fid in (
            "p2", "p3", "p4", "p6", "e1", "e2", "dl1", "dl2", "dl3",
            "a1", "a2", "a3", "a4", "n1", "n2", "n3", "n4", "n5",
            "l1", "l2", "l3", "l4", "l5", "l6", "l7", "l9",
        ):
            self.assertEqual(by_id[fid], "present", f"Expected present for {fid}, got {rep1}")
        # Devanagari schwa-deletion check on separate full name (Sunita Deshmukh <-> सुनीता देशमुख)
        sh_dev = [_sheet("DEV", [_fact("dp1", "party", "Sunita Deshmukh", "Sunita Deshmukh", "Complainant")])]
        rep_dev = fact_reader.check({"draft_id": "D_DEV", "text": "श्रीमती सुनीता देशमुख ने शिकायत दर्ज की।", "typed_by_lawyer": ""}, sh_dev)
        self.assertEqual(rep_dev["facts"][0]["status"], "present")
        # Cited precedent party guard: State of Uttar Pradesh was REMOVED -> MUST be missing despite v. State of U.P.!
        self.assertEqual(by_id["p5"], "missing")
        # Removed IPC 302 must stay missing (NOT falsely paired with unrelated added IPC 498A!)
        self.assertEqual(by_id["l8"], "missing")
        uns_norms = {u["normalised"] for u in rep1["unsourced"]}
        # Table amount 3850000 and "suit: 2014" and "House No. 10-2-25" (not a date!) must NOT be unsourced!
        self.assertNotIn("3850000", uns_norms)
        self.assertNotIn("2014", uns_norms)
        self.assertNotIn("2025-02-10", uns_norms)
        # Added IPC 498A MUST be flagged unsourced!
        self.assertIn("IPC 498A", uns_norms)

    def test_wave3_general_equivalences_cooperative_compound_names_gr_and_periods(self) -> None:
        sh = [
            _sheet(
                "W3",
                [
                    _fact("p1", "party", "Pragati Co-operative Housing Society Ltd.", "Pragati Co-operative Housing Society Ltd.", "Claimant society", "critical"),
                    _fact("p2", "party", "Sunshine Traders (P) Ltd.", "Sunshine Traders Pvt. Ltd.", "Supplier company", "important"),
                    _fact("p3", "party", "Ram Kumar Sharma", "Ram Kumar Sharma", "Director", "important"),
                    _fact("p4", "party", "State Bank of India", "State Bank of India", "Respondent bank", "important"),
                    _fact("p5", "party", "Justice Abhay Kulkarni", "Justice Abhay Kulkarni", "Presiding Judge", "important"),
                    _fact("e1", "event", "28th day of December in the year 2017", "2017-12-28", "Post-mortem report date", "important"),
                    _fact("e2", "event", "14 सितंबर 2024", "2024-09-14", "Hindi notice date", "important"),
                    _fact("dl1", "deadline", "120 days", "120 days", "Commercial written statement outer limit", "critical"),
                    _fact("n1", "number", "Serial No. DL-994821-IND", "SERIAL DL-994821-IND", "Seized laptop serial number", "important"),
                    _fact("n2", "number", "Ext.9", "EXT 9", "FIR Exhibit mark", "minor"),
                    _fact("n3", "number", "Survey No. 45/2A", "SURVEY 45/2A", "Disputed agricultural plot", "critical"),
                    _fact("l1", "law", "Rule 11(d) of Order VII CPC", "CPC O7 R11(D)", "Plaint rejection rule", "critical"),
                    _fact("l2", "law", "Government Resolution dated 04.07.2019", "Government Resolution dated 04.07.2019", "Redevelopment regulatory GR", "important"),
                    _fact("l3", "law", "Section 420 IPC", "IPC 420", "Hindi statutory section", "critical"),
                ],
            )
        ]
        draft = {
            "draft_id": "D_W3",
            "text": (
                "1. Pragati Cooperative Housing Society Limited contracted with Sunshine Traders Private Limited.\n"
                "2. Ramkumar Sharma and SBI appeared before Hon'ble Mr. Justice Abhay Kulkarni.\n"
                "3. On 28th day of December in the year 2017 and १४ सप्टेंबर २०२४, notice within the 120-day limit.\n"
                "4. Seized device Serial No. DL-994821-IND, FIR Ext.9, and land parcel 45/2A.\n"
                "5. Under Rule 11(d) of Order 7 CPC, Government Resolution dated 04.07.2019, and धारा ४२० भा.दं.सं.।\n"
            ),
            "typed_by_lawyer": "",
        }
        rep = fact_reader.check(draft, sh)
        self.assertEqual(V.validate_report(draft, sh, rep), [])
        by_id = {r["fact_id"]: r["status"] for r in rep["facts"]}
        for fid in ("p1", "p2", "p3", "p4", "p5", "e1", "e2", "dl1", "n1", "n2", "n3", "l1", "l2", "l3"):
            self.assertEqual(by_id[fid], "present", f"Expected present for {fid}, got {rep}")
        self.assertEqual(rep["unsourced"], [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
