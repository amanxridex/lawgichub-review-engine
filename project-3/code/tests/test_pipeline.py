"""Unit tests for the Project 3 Python 3.11 tribunal pipeline."""

from __future__ import annotations

import os
import sys
import unittest

_TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
_CODE_DIR = os.path.dirname(_TESTS_DIR)
_P3_DIR = os.path.dirname(_CODE_DIR)
for p in (_P3_DIR, _CODE_DIR):
    if p not in sys.path:
        sys.path.insert(0, p)

import helpers  # noqa: E402
from clean import canonical_text_hash, clean_decision_text, extract_digital_signature_info, split_pre_and_p_tag  # noqa: E402
from classify import classify_decision, detect_actual_body  # noqa: E402
from dedup import deduplicate_kept_records  # noqa: E402
from extract import (  # noqa: E402
    build_h2_2,
    check_and_anonymise_victim,
    extract_case_numbers,
    extract_outcome,
    extract_parties,
    extract_pronounced_date,
    infer_case_type_and_year,
)
from pipeline import process_single_document  # noqa: E402


class TestClean(unittest.TestCase):
    def test_tdsat_browser_print_and_hash(self):
        raw = (
            "6/7/2018\n"
            "TELECOM DISPUTES SETTLEMENT & APPELLATE TRIBUNAL\n"
            "file:///D:/JUDGEMANT/11.03.2010/PNo.196(C)of09.htm\n"
            "1/6\n"
            "TELECOM DISPUTES SETTLEMENT & APPELLATE TRIBUNAL\n"
            "NEW DELHI\n"
            "DATED 11th MARCH, 2010\n"
            "Petition No. 196(C) of 2009\n"
            "Alpha Ltd. ... Petitioner\nVs.\nBeta Ltd. ... Respondent\n"
            "1. Reasons follow on 10thOctober, 2024.\n"
            "2/6\nScanned with OKEN Scanner\n/pkb/"
        )
        cleaned, hints = clean_decision_text(raw, "tdsat")
        self.assertTrue(hints["browser_print"])
        self.assertNotIn("file:///", cleaned)
        self.assertNotIn("6/7/2018", cleaned)
        self.assertNotIn("OKEN Scanner", cleaned)
        self.assertIn("10th October, 2024", cleaned)
        pre, body = split_pre_and_p_tag(cleaned, "tdsat")
        self.assertIn("Alpha Ltd.", pre)
        self.assertTrue(body.startswith("1. Reasons"))

    def test_digital_signature_capture(self):
        raw = "ORDER\n(Order Pronounced on Monday, 30th June 2025)\nDigitally signed by MAHESH DINKAR PATHAK\nDate: 2025.06.30 14:00:00 +05'30'"
        ds = extract_digital_signature_info(raw)
        self.assertEqual(ds["date"], "2025-06-30")
        self.assertIn("MAHESH", ds["signer"])


class TestClassifyAndBody(unittest.TestCase):
    def test_sebi_misfiled_in_sat(self):
        raw = (
            "BEFORE THE ADJUDICATING OFFICER\n"
            "SECURITIES AND EXCHANGE BOARD OF INDIA\n"
            "ADJUDICATION ORDER NO. Order/PM/AB/2019-20/4214\n"
            "In respect of: Shri Test PAN: ABCDE1234F\n"
            "1. Detailed background and findings on PFUTP violations spanning multiple pages. " * 25
            + "\nDate: August 30, 2019\nPRASANTA MAHAPATRA\nADJUDICATING OFFICER"
        )
        cleaned, _ = clean_decision_text(raw, "sat")
        self.assertEqual(detect_actual_body("sat", cleaned), "SEBI")
        res = classify_decision("sat", "sat/pdf/sebi/2019/ao-4214.pdf", raw, cleaned)
        self.assertTrue(res.should_load)
        self.assertEqual(res.order_type, "final")

    def test_rera_settled_without_of_dropped(self):
        raw = (
            "BEFORE THE MAHARASHTRA REAL ESTATE REGULATORY AUTHORITY, MUMBAI\n"
            "COMPLAINT NO. CC006000000196403\n"
            "Janardan Yadav\nVS\nRaghvendra Construction Pvt. Ltd.\n"
            "Order\n28th December 2023\n"
            "1. Parties confirm that the matter is settled amicably. Withdrawal application is on record.\n"
            "2. In view of above the matter stands disposed as withdrawn.\n"
            "(Ajoy Mehta)\nChairperson, MahaRERA"
        )
        cleaned, _ = clean_decision_text(raw, "rera")
        res = classify_decision("rera", "rera/pdf/maharashtra/unknown/CC006000000196403.pdf", raw, cleaned)
        self.assertFalse(res.should_load)
        self.assertEqual(res.skip_reason, "withdrawn")

    def test_cci_sec26_1_vs_post_dg_final(self):
        sec26_1 = (
            "COMPETITION COMMISSION OF INDIA\nCase No. 46 of 2014\nDate: 12.09.2014\n"
            "In Re: Albion InfoTel ... Informant\nAnd\nGoogle Inc. ... Opposite Party\n"
            "1. Prima facie case appears made out. " * 20
            + "\nThe Commission directs the Director General to cause an investigation under Section 26(1) of the Act."
        )
        r1 = classify_decision("cci", "cci/pdf/cci/2014/antitrust-1.pdf", sec26_1, sec26_1)
        self.assertFalse(r1.should_load)
        self.assertEqual(r1.skip_reason, "procedural_order")

        post_dg = (
            "COMPETITION COMMISSION OF INDIA\nCase No. 04/2009\nDate of Decision: 11.08.2011\n"
            "Shri M.P. Mehrotra\nInformant\nJet Airways Ltd.\nOpposite Parties\nFINAL ORDER\n"
            "1. Commission directed investigation u/s 26(1). " * 15
            + "The DG submitted its report finding no contravention. The matter is closed forthwith."
        )
        r2 = classify_decision("cci", "cci/pdf/cci/2012/antitrust-390-1.pdf", post_dg, post_dg)
        self.assertTrue(r2.should_load)
        self.assertEqual(r2.order_type, "final")

    def test_atfp_order_procedural_vs_judgement(self):
        proc = (
            "FPA-PMLA-209/HYD/2011\nAPPELLATE TRIBUNAL UNDER SAFEMA AT NEW DELHI\n"
            "M. Suryanarayana Raju\nVersus\nThe Deputy Director, ED\nCORAM\nJUSTICE MUNISHWAR NATH BHANDARI : CHAIRMAN\n"
            "ORDER\n26.04.2024\n"
            + ("List of 160 appellant lines... \n" * 50)
            + "Arguments heard partly on legal heir application. Orders reserved on the application. List the appeals on 05.07.2024.\n"
            "(Munishwar Nath Bhandari)\nChairman"
        )
        r1 = classify_decision("atfp", "atfp/pdf/delhi/2024/order-Order_XYZ.pdf", proc, proc)
        self.assertFalse(r1.should_load)

        unreasoned = (
            "FPA-PMLA-4658/IDR/2022\nAPPELLATE TRIBUNAL UNDER SAFEMA AT NEW DELHI\n"
            "IDBI Bank Ltd.\nVersus\nThe Deputy Director, ED\nCORAM\nSHRI G.C. MISHRA : MEMBER\n"
            "FINAL ORDER\n11.11.2025\n"
            "Counsel submitted appellant approached Special Court. As prayed, this Appeal is disposed of subject to Special Court order.\n"
            "(G.C. Mishra)\nMember"
        )
        r2 = classify_decision("atfp", "atfp/pdf/delhi/2025/Judgement_ABC.pdf", unreasoned, unreasoned)
        self.assertFalse(r2.should_load)
        self.assertEqual(r2.skip_reason, "unreasoned_order")


class TestExtractAndDedup(unittest.TestCase):
    def test_garbled_dates_never_fabricated(self):
        for bad_line in (
            "TELECOM DISPUTES SETTLEMENT & APPELLATE TRIBUNAL\nDated [० March, 2016\nPetition No. 181 of 2015\n hearing was held on 01.02.2016",
            "TELECOM DISPUTES SETTLEMENT & APPELLATE TRIBUNAL\nDated 59 March, 2016\nPetition No. 843 of 2012",
            "TELECOM DISPUTES SETTLEMENT & APPELLATE TRIBUNAL\nDated           March, 2016\nTelecommunication Petition No. 57 of 2015",
        ):
            iso, _, probs = extract_pronounced_date("TDSAT", "tdsat", bad_line, bad_line, {})
            self.assertEqual(iso, "", f"Fabricated date on {bad_line!r}")
            self.assertTrue(probs)

        rera_bad = "COMPLAINT NO. CC006000000197730\nInterim Order\nSeptember 76,2027\n1. Hearing held on 01.09.2021."
        iso, _, _ = extract_pronounced_date("MAHARERA", "rera", rera_bad, rera_bad, {})
        self.assertEqual(iso, "")

    def test_h2_2_formatting_with_and_without_date(self):
        self.assertEqual(
            build_h2_2(["Alpha Pvt. Ltd."], [], "2022-01-28"),
            "In re Alpha Pvt. Ltd. on 28 January, 2022",
        )
        self.assertEqual(
            build_h2_2(["Alpha Pvt. Ltd."], [], ""),
            "In re Alpha Pvt. Ltd.",
        )
        self.assertEqual(build_h2_2([], [], "2022-01-28"), "")

    def test_victim_check_avoids_false_positives_and_redacts_true_posh(self):
        fp1 = "The customer premises is located in a posh area in South Delhi."
        _, _, _, m1 = check_and_anonymise_victim(fp1, ["Vishaka Pankaj"], ["Reliance"])
        self.assertFalse(m1["is_sensitive"])

        fp2 = "Respondent cited Section 376 Austrian Commercial Code on agency."
        _, _, _, m2 = check_and_anonymise_victim(fp2, ["SEBI"], [])
        self.assertFalse(m2["is_sensitive"])

        tp = "Appeal under the Sexual Harassment of Women at Workplace (Prevention, Prohibition and Redressal) Act, 2013 filed by Anita Sharma against XYZ Corp."
        red_txt, apps, _, m3 = check_and_anonymise_victim(tp, ["Anita Sharma"], ["XYZ Corp"])
        self.assertTrue(m3["is_sensitive"])
        self.assertNotIn("Anita Sharma", red_txt)
        self.assertEqual(apps, ["[COMPLAINANT/VICTIM REDACTED]"])

    def test_dedup_collapses_consolidated_clones(self):
        common_text = (
            "BEFORE THE MAHARASHTRA REAL ESTATE REGULATORY AUTHORITY, MUMBAI\n"
            "Complaint No. CC006000000262023\nComplaint No. CC006000000262040\n"
            "A. Buyer\nVersus\nB. Builder Pvt. Ltd.\nOrder\n28th August, 2025\n"
            + ("1. Detailed merits analysis under Section 18 RERA Act, 2016 directing execution of agreement. " * 20)
            + "\n(Manoj Saunik)\nChairperson, MahaRERA"
        )
        r1, _ = process_single_document("rera/pdf/maharashtra/unknown/CC006000000262023.pdf", common_text, pages=5, delivery_date="20261210")
        r2, _ = process_single_document("rera/pdf/maharashtra/unknown/CC006000000262040.pdf", common_text, pages=5, delivery_date="20261210")
        self.assertIsNotNone(r1)
        self.assertIsNotNone(r2)
        kept, man = deduplicate_kept_records([r1, r2])
        self.assertEqual(len(kept), 1)
        self.assertEqual(len(kept[0]["_meta"]["case_numbers"]), 2)
        dup_entries = [m for m in man if str(m["status"]).startswith("duplicate of ")]
        loaded_entries = [m for m in man if m["status"] == "loaded"]
        self.assertEqual(len(dup_entries), 1)
        self.assertEqual(len(loaded_entries), 1)
        self.assertEqual(dup_entries[0]["status"], f"duplicate of {kept[0]['url']}")
        self.assertEqual(dup_entries[0]["file_path"], "")
        self.assertEqual(loaded_entries[0]["file_path"], "rera/rows/maharashtra/2025.jsonl.gz")
        for col in helpers.COLS:
            self.assertIn(col, kept[0])

    def test_format_md_schema_and_held_recoveries(self):
        # 1. Strict row + 24-key _meta schema check on TDSAT stacked petition + V.
        tdsat_raw = (
            "TELECOM DISPUTES SETTLEMENT & APPELLATE TRIBUNAL\nNEW DELHI\n"
            "Petition No. 111 of 2011\nAND\nPetition No. 136 of 2011\n"
            "Alpha Cable Network\nV.\nBeta Broadcasters Ltd.\n"
            "BEFORE:\nHON'BLE MR. JUSTICE S.K. SINHA, CHAIRPERSON\n"
            "ORDER\n14th October, 2011\n"
            + ("1. Detailed tariff dispute analysis under TRAI Act, 1997 with reasoned findings. " * 20)
            + "\nThe appeal is allowed and the matter is remanded back for fresh computation."
        )
        row, _ = process_single_document("tdsat/pdf/delhi/2011/tdsat_070110005572011_557.pdf", tdsat_raw, pages=3, delivery_date="20261210")
        self.assertIsNotNone(row)
        self.assertEqual(row["h2_1"], row["court_name"])
        self.assertIsInstance(row["doc_citations"], str)
        self.assertIsInstance(row["doc_bench"], str)
        self.assertEqual(row["source_database"], "tribunal_tdsat_20261210")
        self.assertEqual(row["original_id"], "557")
        self.assertIn("Alpha Cable Network vs Beta Broadcasters Ltd.", row["h2_2"])
        expected_meta_keys = {
            "tribunal", "bench", "source_id", "case_numbers", "case_type", "case_year",
            "parties", "order_type", "outcome", "sort", "date_evidence", "text_hash",
            "victim_check", "language", "hindi_share", "pdf_url", "source_page_url",
            "fetched_at", "pdf_sha256", "pages", "chars", "ocr", "ocr_engine", "problems",
        }
        self.assertTrue(expected_meta_keys.issubset(set(row["_meta"].keys())))
        self.assertEqual(row["_meta"]["outcome"], "remanded")
        self.assertEqual(row["_meta"]["case_year"], 2011)
        self.assertEqual(row["_meta"]["language"], "en")

        # 2. Inline Petitioner/Respondent without separator + ATFP solo + RERA numbered/bidi + CCI MRTP + SEBI legacy
        c_tdsat, _ = clean_decision_text("Home Cable Pvt. Ltd. Petitioner\nMedia Pro Pvt. Ltd. Respondent\nBEFORE:\nORDER", "tdsat")
        self.assertEqual(extract_parties("tdsat", "TDSAT", c_tdsat), (["Home Cable Pvt. Ltd."], ["Media Pro Pvt. Ltd."]))

        c_rera, _ = clean_decision_text("\u202d1. Complaint No. CC006000000192842\u202c\n\u202dJohn Doe\u202c\n\u202dV\u202c\n\u202dABC Builders\u202c\nCORAM", "rera")
        self.assertEqual(extract_parties("rera", "MAHARERA", c_rera), (["John Doe"], ["ABC Builders"]))

        c_sebi, _ = clean_decision_text("BEFORE THE ADJUDICATING OFFICER\nSECURITIES AND EXCHANGE BOARD OF INDIA\nIn respect of \nMCS Share Transfer Agent Limited\nIn the matter of MCS", "sat")
        self.assertEqual(extract_parties("sat", "SEBI", c_sebi), (["MCS Share Transfer Agent Limited"], []))

        c_sebi_tbl, _ = clean_decision_text("BEFORE THE ADJUDICATING OFFICER\nSECURITIES AND EXCHANGE BOARD OF INDIA\nIN RESPECT OF;\nSr.\nNo.\nName of the Entities and PAN No.\n1\nChetan Dogra\nPAN No. ABNPD1798C\nIn the matter of Nature Hue", "sat")
        self.assertEqual(extract_parties("sat", "SEBI", c_sebi_tbl), (["Chetan Dogra"], []))

        sebi_w_sat_cite = "Order in OPG Securities\nWTM/KV/MRD/MRD-PoD-3/30755/2024-25\nBEFORE THE SECURITIES AND EXCHANGE BOARD OF INDIA\nCORAM: KAMLESH C. VARSHNEY, WHOLE TIME MEMBER\nPASSED BY HON'BLE\nSECURITIES APPELLATE TRIBUNAL"
        self.assertEqual(detect_actual_body("sat", sebi_w_sat_cite), "SEBI")

        cns_cci = extract_case_numbers("cci", "Case No. RTPE 3/2008", "cci/pdf/cci/2010/antitrust-599-0.pdf")
        self.assertEqual(cns_cci, ["Case No. RTPE 3/2008"])
        self.assertEqual(infer_case_type_and_year(cns_cci, "cci", "CCI"), ("MRTP Transfer", 2008))

        # 3. Dropped status prefix matches FORMAT.md ("not loaded: ...")
        _, d_manifest = process_single_document("atfp/pdf/delhi/2024/order-short.pdf", "ORDER\nAdjourned.", delivery_date="20261210")
        self.assertTrue(d_manifest["status"].startswith("not loaded: "))
        self.assertEqual(d_manifest["file_path"], "")


if __name__ == "__main__":
    unittest.main()
