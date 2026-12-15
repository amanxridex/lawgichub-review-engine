"""Unit tests for project-4 Income-tax Act, 2025 <-> 1961 provision crosswalk."""

from __future__ import annotations

import copy
import json
import os
import sys
import shutil
import tempfile
import unittest

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
CODE_DIR = os.path.dirname(TESTS_DIR)
if CODE_DIR not in sys.path:
    sys.path.insert(0, CODE_DIR)

from check_coverage import (
    ALLOWED_RELATIONS,
    DEFAULT_AUDIT_DIR,
    DEFAULT_MAP_PATH,
    CoverageValidationError,
    verify_map_coverage,
)
from granular_mapper import _format_ref_string, _norm_part, _norm_sub
from common import (
    canon_base_key,
    clean_statute_text,
    detect_substantive_differences,
    extract_slice,
    format_printed_schedule,
    parse_cbdt_ref,
    verify_text_overlap,
)
from sources_io import load_statutes_from_sqlite


class TestNormalizationAndSlicing(unittest.TestCase):
    def test_canon_base_key_and_schedules(self) -> None:
        self.assertEqual(canon_base_key("80-IA"), "80IA")
        self.assertEqual(canon_base_key("115V-O"), "115VO")
        self.assertEqual(canon_base_key("115V-I"), "115VI")
        self.assertEqual(canon_base_key("354A"), "354A")
        self.assertEqual(canon_base_key("Schedule XI"), "SCH_11")
        self.assertEqual(canon_base_key("Eleventh Schedule"), "SCH_11")
        self.assertEqual(canon_base_key("-----"), "")
        self.assertEqual(format_printed_schedule("SCH_4", 2025), "Schedule IV")
        self.assertEqual(format_printed_schedule("SCH_4", 1961), "Fourth Schedule")

    def test_parse_cbdt_ref_edge_cases(self) -> None:
        r_vo = parse_cbdt_ref("115V-O - Exclusion from provisions of section 115JB", 1961)
        self.assertIsNotNone(r_vo)
        self.assertEqual(r_vo["canon_key"], "115VO")
        self.assertEqual(r_vo["section"], "115V-O")
        self.assertIsNone(r_vo["sub"])

        r_exp = parse_cbdt_ref("11(1)(Explanation)(3B) - Application of income", 1961)
        self.assertIsNotNone(r_exp)
        self.assertEqual(r_exp["section"], "11")
        self.assertEqual(r_exp["sub"], "(1)")
        self.assertEqual(r_exp["part"], "Explanation 3B")

        r_sch = parse_cbdt_ref("Schedule II(Table: S. No. 13) - Bonds", 2025)
        self.assertIsNotNone(r_sch)
        self.assertEqual(r_sch["section"], "Schedule II")
        self.assertIsNone(r_sch["sub"])
        self.assertEqual(r_sch["part"], "Table: Sl. No. 13")

        r_sch_part_leak = parse_cbdt_ref(
            "Schedule II(4) - Balance payable in paragraph 8 of Part A of the Schedule XI", 2025
        )
        self.assertIsNotNone(r_sch_part_leak)
        self.assertEqual(r_sch_part_leak["part"], "Table: Sl. No. 4")

        r_bracket_tab = parse_cbdt_ref("393(1)[Table: S.No. 5(i)]", 2025)
        self.assertIsNotNone(r_bracket_tab)
        self.assertEqual(r_bracket_tab["section"], "393")
        self.assertEqual(r_bracket_tab["sub"], "(1)")
        self.assertEqual(r_bracket_tab["part"], "Table: Sl. No. 5(i)")

    def test_clean_statute_text_preserves_body_after_inline_footnotes(self) -> None:
        raw = (
            "| PART: 1/2] Tax to be deducted at source.\n"
            "393. (1) Where any income is credited...\n"
            "81. Substituted for 'serial number 3(iii)' by the Finance Act, 2026.\n"
            "Sl. No. Nature of income\n"
            "(ii) Any distributed income referred to in section 223\n"
            "Notes:\n"
            "Note 14: Sub. by Act No. 7 of 2025.\n"
        )
        body, notes = clean_statute_text(raw)
        self.assertIn("Any distributed income", body)
        self.assertNotIn("Note 14", body)
        self.assertIn("81. Substituted", notes)
        self.assertIn("Note 14", notes)

    def test_extract_slice_skips_date_rows_and_neighbor_omissions(self) -> None:
        sec2_fake = (
            '(2) "annual value", in relation to any property, means its annual value as determined under section 23; '
            '(3) [***] '
            '(4) "Appellate Tribunal" means the Appellate Tribunal constituted under section 252;'
        )
        s_av = extract_slice(sec2_fake, sub="(2)")
        self.assertIn("annual value", s_av)
        self.assertNotIn("Appellate Tribunal", s_av)
        res = verify_text_overlap("Definitions", sec2_fake, "Definitions", sec2_fake, new_sub="(2)", old_sub="(2)")
        self.assertTrue(res["confirmed"])

        sch2_fake = (
            "SCHEDULE II\nSl. No. Eligible persons\n"
            "1. Life insurance policy.\n3. 1st April, 2013 to 31st January, 2021 condition.\n"
            "3. Payment from a provident fund under the Provident Funds Act, 1925."
        )
        s_pf = extract_slice(sch2_fake, sub="(3)")
        self.assertIn("Provident Funds Act", s_pf)

    def test_explicit_1961_incorporation_confirmed(self) -> None:
        sch4_14 = "14. Any income falling under section 10(6A), (6B) of the Income-tax Act, 1961 (43 of 1961)."
        old_6a = "(6A) where in the case of a foreign company deriving royalty income from Government."
        ov = verify_text_overlap("Schedule IV", sch4_14, "Incomes not included", old_6a, old_sub="(6A)")
        self.assertTrue(ov["confirmed"])
        self.assertEqual(ov["reason"], "explicit_1961_incorporation")


class TestSqliteRepairsAndCrosswalk(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.sec_2025, cls.sec_1961, cls.notes = load_statutes_from_sqlite()

    def test_sqlite_repairs_and_omissions(self) -> None:
        # Repaired s. 2 / s. 3 split
        self.assertGreater(len(self.sec_2025["2"]["clean_body"]), 50000)
        self.assertTrue(self.sec_2025["3"]["text"].startswith("Definition of"))
        # Recovered Finance Act 2026 omitted sections 443 and 447 + Ordinance 2/2026 Schedule IV
        self.assertIn("443", self.sec_2025)
        self.assertIn("447", self.sec_2025)
        self.assertIn("13D.", self.sec_2025["SCH_4"]["text"])
        # Active 1961 sections must NOT be misflagged omitted
        for active_1961 in ("43D", "64", "66", "158BH", "115VI", "115VO"):
            self.assertFalse(self.sec_1961[active_1961]["omitted"], f"{active_1961} falsely omitted")
        # Merged unnumbered continuation in 211
        self.assertIn("15th June", self.sec_1961["211"]["clean_body"])
        self.assertIn("15th March", self.sec_1961["211"]["clean_body"])

    def test_generated_map_coverage_and_schema(self) -> None:
        self.assertTrue(os.path.isfile(DEFAULT_MAP_PATH), f"Missing generated map: {DEFAULT_MAP_PATH}")
        rep = verify_map_coverage(map_path=DEFAULT_MAP_PATH)
        self.assertEqual(rep["new_act_missing"], [])
        self.assertEqual(rep["old_act_missing"], [])
        self.assertGreaterEqual(rep["new_act_expected"], 553)
        self.assertGreaterEqual(rep["old_act_expected"], 836)

        with open(DEFAULT_MAP_PATH, "r", encoding="utf-8") as fh:
            doc = json.load(fh)
        paired_25 = {canon_base_key(p["new"]["section"]) for p in doc["pairs"]}
        new_only_25 = {canon_base_key(x["section"]) for x in doc["new_only"]}
        self.assertEqual(set(self.sec_2025.keys()) - paired_25 - new_only_25, set())
        self.assertGreater(len(doc["conflicts"]), 100)
        brief_checks = {
            ("124", "(3)", "80CCD", "(1B)"),
            ("Schedule II", None, "10", "(10D)"),
            ("2", "(49)(w)", "2", "(24)(xviii)"),
            ("Schedule XV", "(1)", "80C", "(2)"),
        }
        seen_tuples = {
            (p["new"]["section"], p["new"].get("sub"), p["old"]["section"], p["old"].get("sub"))
            for p in doc["pairs"]
        }
        self.assertTrue(brief_checks <= seen_tuples, f"Missing brief examples: {brief_checks - seen_tuples}")
        for p in doc["pairs"]:
            self.assertIn(p["relation"], ALLOWED_RELATIONS)
            self.assertEqual(p["old"].get("act"), "43 of 1961")
            self.assertGreaterEqual(len(p["confirmed_against"]), 2)
            if p["old"].get("sub"):
                self.assertNotIn(p["old"]["sub"], ("I", "O"), f"Broken 115V-I/O sub in pair: {p}")

        # Negative / Mutation tests: strict granular validator MUST fail whenever any provision is silently omitted
        # or invalid references/relations/evidence are introduced.
        mutations = [
            ("drop_top_section_101", lambda d: d.__setitem__("pairs", [p for p in d["pairs"] if p["new"]["section"] != "101"])),
            ("drop_subsection_124_3", lambda d: d.__setitem__("pairs", [p for p in d["pairs"] if not (p["new"]["section"] == "124" and p["new"].get("sub") == "(3)")])),
            ("drop_clause_2_49_a", lambda d: d.__setitem__("pairs", [p for p in d["pairs"] if not (p["new"]["section"] == "2" and p["new"].get("sub") == "(49)(a)")])),
            ("drop_clause_2_49_w_i", lambda d: d.__setitem__("pairs", [p for p in d["pairs"] if not (p["new"]["section"] == "2" and p["new"].get("sub") == "(49)(w)(i)")])),
            ("drop_proviso_80ccd_1b_2nd", lambda d: d.__setitem__("pairs", [p for p in d["pairs"] if not (p["old"]["section"] == "80CCD" and "Second Proviso" in str(p["old"].get("part")))])),
            ("drop_explanation_80ccd", lambda d: d.__setitem__("pairs", [p for p in d["pairs"] if not (p["old"]["section"] == "80CCD" and "Explanation" in str(p["old"].get("part")))])),
            ("drop_schedule_item_sch2_17", lambda d: d.__setitem__("pairs", [p for p in d["pairs"] if not (p["new"]["section"] == "Schedule II" and p["new"].get("part") == "Table: Sl. No. 17")])),
            ("invalid_subsection_124_99", lambda d: d["pairs"][0]["new"].__setitem__("sub", "(99)")),
            ("invalid_relation_enum", lambda d: d["pairs"][0].__setitem__("relation", "identical")),
            ("missing_evidence", lambda d: d["pairs"][0].__setitem__("confirmed_against", [])),
        ]
        for label, mutator in mutations:
            tampered = copy.deepcopy(doc)
            mutator(tampered)
            with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as tf:
                json.dump(tampered, tf)
                tmp_path = tf.name
            try:
                with self.assertRaises(AssertionError, msg=f"Validator failed to reject mutation: {label}"):
                    verify_map_coverage(map_path=tmp_path)
            finally:
                os.unlink(tmp_path)

    def test_substantive_difference_detector(self) -> None:
        old_s = "shall deduct income-tax at the rate of two per cent exceeding twenty thousand rupees within thirty days."
        new_s = "shall deduct income-tax at the rate of five per cent exceeding fifty thousand rupees within thirty days."
        diff = detect_substantive_differences(new_s, old_s)
        self.assertTrue(diff["has_diff"])
        self.assertTrue(any("rate_or_pct" in r for r in diff["reasons"]))
        self.assertTrue(any("monetary_threshold" in r for r in diff["reasons"]))


class TestPhase8CollisionRegressionsAndMutations(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        with open(os.path.join(DEFAULT_AUDIT_DIR, "inventory_2025.json"), "r", encoding="utf-8") as fh:
            cls.inv25 = json.load(fh)["items"]
        with open(os.path.join(DEFAULT_AUDIT_DIR, "inventory_1961.json"), "r", encoding="utf-8") as fh:
            cls.inv61 = json.load(fh)["items"]
        with open(DEFAULT_MAP_PATH, "r", encoding="utf-8") as fh:
            cls.doc = json.load(fh)
        cls.by_id25 = {e["id"]: e for e in cls.inv25}
        cls.by_id61 = {e["id"]: e for e in cls.inv61}

    def test_zero_dup_alt_orphans_or_empty_operative_leaves(self) -> None:
        for yr, items, by_id in ((2025, self.inv25, self.by_id25), (1961, self.inv61, self.by_id61)):
            self.assertEqual([e["id"] for e in items if "_DUP" in e["id"] or "/ALT" in e["id"]], [], f"_DUP/ALT found in {yr}")
            self.assertEqual(len(items), len(by_id), f"Exact duplicate IDs in {yr}")
            orphans = [e["id"] for e in items if e.get("parent_id") and e["parent_id"] not in by_id]
            self.assertEqual(orphans, [], f"Orphans in {yr}")

    def test_parser_collision_root_cause_regressions(self) -> None:
        def _has25(eid: str) -> None:
            self.assertTrue(eid in self.by_id25, f"Missing repaired 2025 ID: {eid}")

        def _has61(eid: str) -> None:
            self.assertTrue(eid in self.by_id61, f"Missing repaired 1961 ID: {eid}")

        # 1. Nested alphabetical & uppercase vs lowercase + `where,—` limb in s. 2(22) + clean 1961 s. 2(13A)/(14)
        _has25("ITA2025/S2/SS22/CLAUSE_C/SUBCLAUSE_IV")
        _has25("ITA2025/S2/SS22/WHERE/ITEM_B")
        _has25("ITA2025/S2/SS22/WHERE/ITEM_B/SUBITEM_IV")
        _has61("ITA1961/S2/SS13A/CLAUSE_I")
        _has61("ITA1961/S2/SS14/CLAUSE_B")
        # 2. Roman suffix continuity (ve -> vi..xviii) in 1961 s. 2(24) without nesting under CLAUSE_VE
        _has61("ITA1961/S2/SS24/CLAUSE_VE")
        _has61("ITA1961/S2/SS24/CLAUSE_VI")
        _has61("ITA1961/S2/SS24/CLAUSE_XVIII")
        # 3. Uppercase ITEM_BA -> lowercase Roman (i)/(ii) sub_item in 1961 s. 115A(1)(a)
        _has61("ITA1961/S115A/SS1/CLAUSE_A/SUBCLAUSE_III/ITEM_BA/SUBITEM_L_I")
        _has61("ITA1961/S115A/SS1/CLAUSE_A/SUBCLAUSE_III/ITEM_BA/SUBITEM_L_II")
        # 4. Schedule Part recovery & Table/Column separation (Fourth Schedule Part A, Schedule XI Part A, 204 Col A/B)
        _has61("ITA1961/SCHEDULE4/PART_A/PARA11")
        _has25("ITA2025/SCHEDULE11/PART_A/PARA11")
        _has25("ITA2025/S204/SS1/TABLE1/COL_A")
        _has25("ITA2025/S204/SS1/TABLE1/COL_B")
        # 5. Repeated numbering under statutory Limbs (32AB Deduction, 276B Punishment, 155 Limitation, 115JB Reductions)
        _has61("ITA1961/S32AB/SS1/DEDUCTION")
        _has61("ITA1961/S155/SS4A/CLAUSE_C/LIMITATION")
        _has61("ITA1961/S276B/CLAUSE_B/PUNISH")
        # 6. Prose Chapter false-positive eliminated while genuine omitted Chapters retained with is_omitted=True
        self.assertFalse("ITA1961/CH_XVII_D" in self.by_id61, "Stale prose chapter ITA1961/CH_XVII_D must not exist")
        self.assertTrue(self.by_id61["ITA1961/CH_VI_B"]["is_omitted"])
        self.assertTrue(self.by_id61["ITA1961/CH_XII_C"]["is_omitted"])
        # 7. Explanation section-scope & nested sibling continuation (80CCD & 10(23C)(iiiad))
        _has61("ITA1961/S80CCD/EXPLANATION/CLAUSE_I")
        _has61("ITA1961/S80CCD/EXPLANATION/CLAUSE_II")
        _has61("ITA1961/S10/CLAUSE_23C/SUBCLAUSE_IIIAD")
        # 8. Footnote & (Contd. from page N) continuation cleanup in clean_statute_text
        raw_pg = "2025.\n(Contd. from page 3)\nold text prior to substitution;”\n(2) Valid operative clause."
        body_pg, _ = clean_statute_text(raw_pg)
        self.assertNotIn("old text prior to substitution", body_pg)
        self.assertIn("Valid operative clause", body_pg)
        # 9. Round-trip parse_cbdt_ref fidelity on sample limb & nested explanation refs
        for sample_id, yr in (
            ("ITA2025/S2/SS22/WHERE/ITEM_B", 2025),
            ("ITA1961/S9/SS1/CLAUSE_I/EXPLANATION_U3/CLAUSE_IV/EXPLANATION6", 1961),
            ("ITA1961/S32AB/SS1/DEDUCTION/CLAUSE_I", 1961),
            ("ITA1961/SCHEDULE5/PARA1", 1961),
        ):
            nd = self.by_id25[sample_id] if yr == 2025 else self.by_id61[sample_id]
            pr = parse_cbdt_ref(_format_ref_string(nd), yr)
            self.assertIsNotNone(pr, sample_id)
            self.assertEqual(_norm_sub(pr.get("sub")), _norm_sub(nd.get("sub")), sample_id)
            self.assertEqual(_norm_part(pr.get("part")), _norm_part(nd.get("part")), sample_id)

    def test_migration_traceability_and_phase6_fixes(self) -> None:
        with open(os.path.join(DEFAULT_AUDIT_DIR, "canonical_id_migration.json"), "r", encoding="utf-8") as fh:
            mig = json.load(fh)
        self.assertGreaterEqual(mig["total_old_ids_tracked"], 21000)
        with open(os.path.join(DEFAULT_AUDIT_DIR, "parser_collision_resolution.json"), "r", encoding="utf-8") as fh:
            pcr = json.load(fh)
        self.assertEqual(pcr["baseline_dup_entries_total"], 391)
        self.assertEqual(pcr["resolved_dup_entries_count"], 391)
        self.assertEqual(pcr["unresolved_dup_entries_count"], 0)

        # Phase 6 & Phase 9 mispairing fixes verified against repaired statutory text
        pair_set = {
            (canon_base_key(p["new"]["section"]), _norm_sub(p["new"].get("sub")), canon_base_key(p["old"]["section"]), _norm_sub(p["old"].get("sub")))
            for p in self.doc["pairs"]
        }
        self.assertNotIn(("207", "(2)", "115A", "(2)"), pair_set)
        self.assertIn(("207", "(2)", "115A", "(1)(b)"), pair_set)
        self.assertIn(("138", "", "80IA", ""), pair_set)
        self.assertNotIn(("29", "(2)", "36", "(1)(viia)(d)(xi)"), pair_set)
        self.assertNotIn(("33", "(9)", "32", "(1)(ii)(ii)"), pair_set)
        self.assertNotIn(("202", "(4)(a)", "115BAC", "(5)(ii)"), pair_set)
        self.assertIn(("33", "(9)", "32", "(1)(iia)"), pair_set)
        self.assertIn(("202", "(4)(a)", "115BAC", "(5)(i)"), pair_set)
        self.assertIn(("469", "(1)(b)", "273A", "(1)(iii)(c)"), pair_set)

    def test_expanded_mutation_rejections(self) -> None:
        # 1. Map-level mutations tested against verify_map_coverage (raises CoverageValidationError even under python -O!)
        first_only = copy.deepcopy(self.doc["pairs"][0]["old"])
        first_only["why"] = "Contradictory duplicate old_only mutation test entry."
        map_mutations = [
            ("contradictory_pair_and_old_only", lambda d: d["old_only"].append(first_only)),
            ("fabricated_evidence", lambda d: d["pairs"][0].__setitem__("confirmed_against", ["new text", "old text", "fabricated_source_dummy"])),
            ("generic_unconfirmed_why", lambda d: d["unconfirmed"][0].__setitem__("why", "TBD")),
            ("invalid_unconfirmed_sub_ref", lambda d: d["unconfirmed"][0].__setitem__("new", "124(999)")),
            ("duplicate_pair_edge", lambda d: d["pairs"].append(copy.deepcopy(d["pairs"][0]))),
            ("missing_proviso_80ccd_1b_2nd", lambda d: d.__setitem__("pairs", [p for p in d["pairs"] if not (p["old"]["section"] == "80CCD" and "Second Proviso" in str(p["old"].get("part")))])),
        ]
        for label, mutator in map_mutations:
            tampered = copy.deepcopy(self.doc)
            mutator(tampered)
            with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as tf:
                json.dump(tampered, tf)
                tmp_path = tf.name
            try:
                with self.assertRaises(CoverageValidationError, msg=f"Map mutation NOT rejected: {label}"):
                    verify_map_coverage(map_path=tmp_path)
            finally:
                os.unlink(tmp_path)

        # 2. Inventory-level mutations on an isolated temporary audit copy
        with tempfile.TemporaryDirectory() as tmp_audit:
            shutil.copy(os.path.join(DEFAULT_AUDIT_DIR, "inventory_1961.json"), os.path.join(tmp_audit, "inventory_1961.json"))
            shutil.copy(os.path.join(DEFAULT_AUDIT_DIR, "parser_exceptions.json"), os.path.join(tmp_audit, "parser_exceptions.json"))
            inv25_path_tmp = os.path.join(tmp_audit, "inventory_2025.json")

            inv_mutators = [
                ("misleading_dup_suffix_id", lambda items: items[10].__setitem__("id", items[10]["id"] + "_DUP2")),
                ("duplicate_exact_id", lambda items: items.append(copy.deepcopy(items[10]))),
                ("orphaned_parent_id", lambda items: items[10].__setitem__("parent_id", "ITA2025/NONEXISTENT_PARENT")),
                ("missing_operative_source_span", lambda items: next(x for x in items if not x["has_children"] and x["is_operative"] and x["provision_type"] == "clause").__setitem__("source_text", "")),
            ]
            with open(os.path.join(DEFAULT_AUDIT_DIR, "inventory_2025.json"), "r", encoding="utf-8") as fh:
                base_inv25 = json.load(fh)
            for label, inv_mut in inv_mutators:
                t_inv = copy.deepcopy(base_inv25)
                inv_mut(t_inv["items"])
                with open(inv25_path_tmp, "w", encoding="utf-8") as fh:
                    json.dump(t_inv, fh)
                with self.assertRaises(CoverageValidationError, msg=f"Inventory mutation NOT rejected: {label}"):
                    verify_map_coverage(map_path=DEFAULT_MAP_PATH, audit_dir=tmp_audit)


class TestAuditTruncationAndIntegrity(unittest.TestCase):
    def test_synthetic_anomaly_sets_no_truncation_and_invariant_failure(self) -> None:
        from audit_sample import AuditIntegrityError, build_and_verify_anomaly_artifacts, write_flagged_pair_artifacts

        for n_anom in (0, 1, 25, 26, 50, 51, 52, 100, 500, 2000):
            rows = []
            # Mix passing rows and exactly n_anom flagged rows
            for i in range(1, n_anom + 6):
                flagged = i <= n_anom
                rows.append({
                    "audit_id": i,
                    "pair_index": i - 1,
                    "sample_group": "stratified_random",
                    "category": "subsection",
                    "relation": "same" if not flagged else "partly",
                    "new": {"section": "10", "sub": f"({i})", "part": None},
                    "old": {"section": "10", "sub": f"({i})", "part": None},
                    "verdict": "UNCERTAIN_NEEDS_HUMAN_REVIEW" if flagged else "PASS",
                    "ng4_cont": 0.1 if flagged else 0.9,
                    "ng4_jacc": 0.05 if flagged else 0.85,
                    "flags": ["low_ngram_overlap(c4=0.10,j4=0.05)"] if flagged else [],
                    "new_excerpt": f"new {i}",
                    "old_excerpt": f"old {i}",
                })

            anomalies, integrity = build_and_verify_anomaly_artifacts(rows)
            self.assertEqual(len(anomalies), n_anom)
            self.assertEqual(integrity["reported_anomaly_count"], n_anom)
            self.assertEqual(integrity["actual_anomaly_count"], n_anom)
            self.assertEqual(integrity["sum_check"] if "sum_check" in integrity else integrity["verdict_counts_sum"], len(rows))
            self.assertEqual([a["audit_id"] for a in anomalies], list(range(1, n_anom + 1)))

            with tempfile.TemporaryDirectory() as tmpd:
                rep = write_flagged_pair_artifacts(tmpd, anomalies, integrity, rows)
                self.assertTrue(rep["json_csv_parity"])
                self.assertEqual(rep["json_record_count"], n_anom)
                self.assertEqual(rep["csv_record_count"], n_anom)

        # Negative invariant check: mismatched verdict count or dropped anomaly MUST raise AuditIntegrityError
        rows_bad = [
            {"audit_id": 1, "verdict": "UNCERTAIN_NEEDS_HUMAN_REVIEW"},
            {"audit_id": 2, "verdict": "PASS"},
        ]
        with self.assertRaises(AuditIntegrityError):
            build_and_verify_anomaly_artifacts(rows_bad, verdict_counts={"PASS": 2})

        anoms_ok, integ_ok = build_and_verify_anomaly_artifacts(rows_bad)
        with tempfile.TemporaryDirectory() as tmpd:
            # Passing truncated anomalies list against full audit_rows triggers parity failure if mismatched
            anoms_truncated = anoms_ok[:0]
            integ_fake = dict(integ_ok)
            with self.assertRaises(AuditIntegrityError):
                build_and_verify_anomaly_artifacts([rows_bad[0], rows_bad[0]])
            with self.assertRaises(AuditIntegrityError):
                write_flagged_pair_artifacts(tmpd, anoms_truncated, integ_fake, rows_bad)


class TestNumericNormalizerAndAdjudication(unittest.TestCase):
    def test_spelled_percentages_lakh_crore_bounds_dates_and_context(self) -> None:
        from numeric_normalizer import (
            compare_numeric_with_context,
            extract_bound_operators,
            extract_dates,
            extract_monetary_rupees,
            extract_percentages,
            words_to_number,
        )

        self.assertEqual(str(words_to_number("twenty")), "20")
        self.assertEqual(str(words_to_number("twelve and one-half")), "12.5")
        self.assertEqual(str(words_to_number("ten crore")), "100000000")
        self.assertEqual(str(words_to_number("one lakh and twenty-five thousand")), "125000")
        self.assertEqual(extract_percentages("at the rate of twenty per cent and 12.5%"), {"20", "12.5"})
        self.assertEqual(extract_percentages("exceeds by fifteen per cent"), {"15"})
        self.assertEqual(extract_monetary_rupees("exceeds ` 125000 or two lakh rupees"), {"125000", "200000"})
        self.assertEqual(extract_dates("on or after the 1st day of April, 2026"), {"2026-04-01"})

        # Bound operators MUST NOT conflate "not exceeding" (<=) with "less than" (<) or "at least" (>=) with "more than" (>)
        self.assertEqual(extract_bound_operators("not exceeding twenty per cent"), {"LTE"})
        self.assertEqual(extract_bound_operators("less than twenty per cent"), {"LT"})
        self.assertEqual(extract_bound_operators("not less than forty per cent"), {"GTE"})
        self.assertEqual(extract_bound_operators("at least 40%"), {"GTE"})
        self.assertEqual(extract_bound_operators("if the capital gains exceed the cost"), {"GT"})
        self.assertEqual(extract_bound_operators("authority not below the rank of Commissioner"), set())
        cmp_bound = compare_numeric_with_context(
            "deduction not exceeding 20% of total income",
            "deduction less than twenty per cent of total income",
        )
        self.assertFalse(cmp_bound["safe_for_same_after_norm"])
        self.assertTrue(any("bound_operator_mismatch" in f for f in cmp_bound["flags"]))

        # Legal conservatism: same 20% for DIFFERENT entity/base MUST NOT auto-pass
        cmp_ctx = compare_numeric_with_context(
            "20% on dividend in case of Foreign Institutional Investor",
            "twenty per cent on royalty in case of domestic company",
        )
        self.assertTrue(cmp_ctx["numeric_equal"])
        self.assertFalse(cmp_ctx["context_compatible"])
        self.assertFalse(cmp_ctx["safe_for_same_after_norm"])

        # True match (Audit #409 case): both 20% and same entity/income/consequence
        cmp_ok = compare_numeric_with_context(
            "20% in case of Foreign Institutional Investor on income in respect of securities",
            "at the rate of twenty per cent in case of Foreign Institutional Investor on income in respect of securities",
        )
        self.assertTrue(cmp_ok["safe_for_same_after_norm"])

    def test_flagged_pair_adjudication_complete(self) -> None:
        from adjudicate_flagged_pairs import PERMITTED_OUTCOMES, _baseline_adjudication_specs

        specs = _baseline_adjudication_specs()
        self.assertEqual(len(specs), 52)
        audit_ids = {s["audit_id"] for s in specs}
        self.assertIn(562, audit_ids)
        self.assertIn(563, audit_ids)
        self.assertIn(409, audit_ids)
        self.assertIn(454, audit_ids)
        for s in specs:
            self.assertIn(s["outcome"], PERMITTED_OUTCOMES)


class TestHardenedValidatorsAndPhase3(unittest.TestCase):
    def test_numeric_compound_lakhs_and_brackets(self) -> None:
        from numeric_normalizer import extract_monetary_rupees, extract_percentages

        self.assertEqual(extract_percentages("(iv) Timber [Two] per cent"), {"2"})
        self.assertEqual(extract_percentages("Rate: 86[2%]"), {"2"})
        # Compound lakhs MUST NOT emit spurious prefix '200000'
        self.assertEqual(extract_monetary_rupees("exceeding two lakh and fifty thousand rupees"), {"250000"})

    def test_abolished_detector_word_boundaries_and_fa2026_ibid(self) -> None:
        from final_resolve_unconfirmed import _detect_abolished_or_sunset_1961, _detect_fa2026_insertion_evidence

        # Active 132A / 32AD / 17(2)(viii) fringe benefits MUST NOT trigger false old_only!
        self.assertIsNone(_detect_abolished_or_sunset_1961("requisitioned under section 132A", "139(8A)(c)", None, 0.20))
        self.assertIsNone(_detect_abolished_or_sunset_1961("deduction under section 32AD", "115BAC(2)(i)", None, 0.20))
        self.assertIsNone(_detect_abolished_or_sunset_1961("value of any other fringe benefit or amenity", "17(2)(viii)", None, 0.20))
        # Express repealed s. 155(4A) MUST fire even if generic text has >0.56 overlap elsewhere
        self.assertIsNotNone(_detect_abolished_or_sunset_1961("amount so transferred to reserve", "155(4A)(c)(i)", None, 0.70))

        # Finance Act 2026 'ibid.' resolves backward to prior non-ibid footnote
        fake_sec = {"text": "6. Substituted for 'x.', by the Finance Act, 2026, w.e.f. 1-4-2026.\n7. Inserted, ibid."}
        fake_node = {"id": "ITA2025/S439/SS11/CLAUSE_G", "section": "439", "source_text": "7[(g) income referred to in section 195(1)(b).]"}
        ev = _detect_fa2026_insertion_evidence(fake_node, fake_sec)
        self.assertIsNotNone(ev)
        self.assertIn("2026", ev)

    def test_coverage_rejects_unconfirmed_overlap_and_bad_integrity(self) -> None:
        import copy
        from check_coverage import CoverageValidationError, verify_map_coverage
        from sources_io import REPO_ROOT

        map_path = os.path.join(REPO_ROOT, "project-4", "maps", "income_tax_2025.json")
        with open(map_path, "r", encoding="utf-8") as fh:
            orig_map = json.load(fh)

        with tempfile.TemporaryDirectory() as tmpd:
            # Test overlapping single-sided unconfirmed vs existing pair -> must raise CoverageValidationError
            bad_map = copy.deepcopy(orig_map)
            first_pair_new = bad_map["pairs"][0]["new"]
            ref_s = f"{first_pair_new['section']}{first_pair_new.get('sub') or ''}"
            if first_pair_new.get("part"):
                ref_s += f" ({first_pair_new['part']})"
            bad_map["unconfirmed"].append({"new": ref_s, "old": "", "why": "Synthetic contradiction test entry"})
            mpath = os.path.join(tmpd, "bad_map.json")
            with open(mpath, "w", encoding="utf-8") as fh:
                json.dump(bad_map, fh)
            # Point audit_dir to minimal copy of inventories so check_coverage checks bad_map fast
            for fn in ("inventory_2025.json", "inventory_1961.json", "parser_exceptions.json", "audit_integrity_report.json"):
                src_f = os.path.join(REPO_ROOT, "project-4", "audit", fn)
                if os.path.isfile(src_f):
                    with open(src_f, "r", encoding="utf-8") as rfh, open(os.path.join(tmpd, fn), "w", encoding="utf-8") as wfh:
                        wfh.write(rfh.read())
            with self.assertRaises(CoverageValidationError):
                verify_map_coverage(map_path=mpath, audit_dir=tmpd, strict_granular=True)

            # Test bad audit_integrity_report triggers CoverageValidationError
            with open(os.path.join(tmpd, "bad_map.json"), "w", encoding="utf-8") as fh:
                json.dump(orig_map, fh)
            integ_p = os.path.join(tmpd, "audit_integrity_report.json")
            with open(integ_p, "r", encoding="utf-8") as fh:
                integ = json.load(fh)
            integ["reported_anomaly_count"] = max(0, integ["actual_anomaly_count"] - 1)
            with open(integ_p, "w", encoding="utf-8") as fh:
                json.dump(integ, fh)
            with self.assertRaises(CoverageValidationError):
                verify_map_coverage(map_path=mpath, audit_dir=tmpd, strict_granular=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
