"""Round 3 adversarial authority, clause-isolation, statutory version, and effective-date test suite."""
from __future__ import annotations

import os
import sys
import unittest
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from review_component import NullAIProvider, review, run_deterministic_pipeline
from review_component.authority import AuthorityResolver
from review_component.limitation import (
    LIMITATION_RULES,
    RULE_CAPABILITY_REGISTRY,
    evaluate_deadline,
    get_rule_definition,
)
from review_component.tools import LookupTracker
from trial_kit.lookups import Lookups
from trial_kit.validate import validate


class _CustomLookup:
    """Controllable lookups test double supporting single, multi-version, and snippet payloads."""

    def __init__(self, section_map=None, search_hits=None):
        self._section_map = section_map or {}
        self._search_hits = search_hits or []

    def get_section(self, act, section, unit="section"):
        keys = [
            (str(act).lower(), str(section).lower(), str(unit).lower()),
            (str(act).lower(), str(section).lower(), "*"),
            ("*", str(section).lower(), str(unit).lower()),
            ("*", "*", "*"),
        ]
        for k in keys:
            if k in self._section_map:
                return self._section_map[k]
        return None

    def search_statutes(self, query, act=None, limit=10):
        return self._search_hits[:limit]

    def get_judgment(self, handle):
        return None

    def search_judgments(self, query, **kwargs):
        return []


class TestRound3AuthorityAdversarial(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lookups = Lookups()

    # ── 1. Correct Act, section, subsection & version ──

    def test_01_exact_act_unit_section_subsection_and_version_verified(self):
        resolver = AuthorityResolver(LookupTracker(self.lookups))
        r275 = get_rule_definition("IT_275_1_A")
        vs = resolver.verify_section(
            r275.act,
            r275.section,
            unit=r275.unit,
            expected_keywords=r275.expected_keywords,
            subsection=r275.subsection,
            relevant_date=date(2026, 3, 18),
            require_effective_date=True,
            required_propositions=r275.required_propositions,
            savings_applicable=True,
        )
        self.assertEqual(vs.verification_status, "verified")
        self.assertTrue(vs.is_authoritative)
        self.assertEqual(vs.subsection, "(1)(a)")
        self.assertEqual(vs.amendment_effective_date, "2025-04-01")
        self.assertEqual(vs.relevant_date, "2026-03-18")
        self.assertTrue(vs.version_applicable)
        self.assertEqual(vs.effective_date_status, "explicit_w_e_f")
        self.assertTrue(bool(vs.retrieved_at))
        self.assertIn("six months", vs.isolated_clause_text.lower())
        self.assertNotIn("(b)   the order of revision", vs.isolated_clause_text.lower())

    # ── 2. Correct section number but wrong subsection ──

    def test_02_wrong_subsection_and_unisolated_clause_fail_closed(self):
        # Case 2A: DB row itself specifies a different subsection label 275(1)(b)
        lk_sub_mismatch = _CustomLookup(
            {
                ("*", "*", "*"): {
                    "handle": "S-WRONG-SUB",
                    "act": "Income-tax Act, 1961",
                    "unit": "section",
                    "section": "275(1)(b)",
                    "title": "Penalty bar",
                    "text": "275. (1) No order imposing a penalty ... (b) the order of revision under section 263.",
                }
            }
        )
        res_mismatch = AuthorityResolver(LookupTracker(lk_sub_mismatch)).verify_section(
            "Income-tax Act, 1961", "275", unit="section", subsection="(1)(a)"
        )
        self.assertEqual(res_mismatch.verification_status, "wrong_subsection")
        self.assertFalse(res_mismatch.is_authoritative)

        # Case 2B: Real DB section 275 asked for nonexistent clause (1)(z) -> cannot isolate clause!
        res_missing_clause = AuthorityResolver(LookupTracker(self.lookups)).verify_section(
            "Income-tax Act, 1961", "275", unit="section", subsection="(1)(z)"
        )
        self.assertEqual(res_missing_clause.verification_status, "clause_not_isolated")
        self.assertFalse(res_missing_clause.is_authoritative)

    # ── 3. Correct number but wrong unit ──

    def test_03_wrong_unit_fails_closed(self):
        # Asking Limitation Act Art. 116 as `unit="section"` or Art. 5 returning `unit="section"`
        lk_wrong_unit = _CustomLookup(
            {
                ("*", "*", "*"): {
                    "handle": "S-UNIT",
                    "act": "Limitation Act, 1963",
                    "unit": "section",
                    "section": "5",
                    "title": "Extension of prescribed period",
                    "text": "5. Any appeal or any application ... sufficient cause.",
                }
            }
        )
        vs = AuthorityResolver(LookupTracker(lk_wrong_unit)).verify_section(
            "Limitation Act, 1963", "5", unit="article", expected_keywords=("sufficient cause",)
        )
        self.assertEqual(vs.verification_status, "wrong_unit")
        self.assertFalse(vs.is_authoritative)

        # Also in real SQLite DB: requesting Limitation Act "116" with WRONG unit="section" returns empty/mismatch -> must fail!
        vs_real = AuthorityResolver(LookupTracker(self.lookups)).verify_section(
            "Limitation Act, 1963", "116", unit="section"
        )
        self.assertFalse(vs_real.is_authoritative)
        self.assertIn(vs_real.verification_status, ("wrong_unit", "unavailable"))

        # And requesting Code on Social Security First Schedule with wrong unit="section" -> must fail or pick wrong text, never verify Schedule threshold under section!
        vs_ss_wrong_unit = AuthorityResolver(LookupTracker(self.lookups)).verify_section(
            "Code on Social Security, 2020", "1", unit="section", expected_keywords=("twenty or more employees", "ten or more persons")
        )
        self.assertEqual(vs_ss_wrong_unit.verification_status, "partial_match")
        self.assertFalse(vs_ss_wrong_unit.is_authoritative)

    # ── 4. Expected keywords found ONLY in a different subsection ──

    def test_04_keywords_only_in_sibling_subsection_rejected_at_clause_level(self):
        resolver = AuthorityResolver(LookupTracker(self.lookups))

        # Art. 116(b) asked for "ninety days" (which ONLY appears in Art. 116(a)!)
        vs_116b_leak = resolver.verify_section(
            "Limitation Act, 1963",
            "116",
            unit="article",
            subsection="(b)",
            expected_keywords=("ninety days", "decree"),
        )
        self.assertEqual(vs_116b_leak.verification_status, "partial_match")
        self.assertFalse(vs_116b_leak.is_authoritative)
        self.assertIn("ninety days", vs_116b_leak.missing_keywords)

        # Companies Act s.2(85) asked for "associate company" / "twenty per cent" (ONLY in s.2(6)!)
        vs_comp_leak = resolver.verify_section(
            "Companies Act, 2013",
            "2",
            unit="section",
            subsection="(85)",
            expected_keywords=("small company", "associate company"),
        )
        self.assertEqual(vs_comp_leak.verification_status, "partial_match")
        self.assertFalse(vs_comp_leak.is_authoritative)
        self.assertEqual(vs_comp_leak.missing_keywords, ("associate company",))

        # Income-tax s.275(1)(a) asked for "order of revision" (ONLY in s.275(1)(b)!)
        vs_275_leak = resolver.verify_section(
            "Income-tax Act, 1961",
            "275",
            unit="section",
            subsection="(1)(a)",
            expected_keywords=("six months", "order of revision"),
        )
        self.assertEqual(vs_275_leak.verification_status, "partial_match")
        self.assertFalse(vs_275_leak.is_authoritative)
        self.assertEqual(vs_275_leak.missing_keywords, ("order of revision",))

    # ── 5. Correct Act but outdated statutory text ──

    def test_05_outdated_statutory_text_and_unsaved_repeal_fail_closed(self):
        lk_outdated = _CustomLookup(
            {
                ("*", "*", "*"): {
                    "handle": "S-OLD-275",
                    "act": "Income-tax Act, 1961",
                    "unit": "section",
                    "section": "275",
                    "title": "Penalty limitation",
                    "text": "275. (1) No order imposing a penalty shall be passed after expiry of financial year or six months from month end.",
                    "effective_from": "2016-04-01",
                    "effective_to": "2025-03-31",
                    "version_status": "outdated",
                }
            }
        )
        vs_old = AuthorityResolver(LookupTracker(lk_outdated)).verify_section(
            "Income-tax Act, 1961",
            "275",
            unit="section",
            subsection="(1)",
            expected_keywords=("financial year",),
            relevant_date=date(2026, 3, 18),
        )
        self.assertEqual(vs_old.verification_status, "outdated_version")
        self.assertFalse(vs_old.is_authoritative)
        self.assertFalse(vs_old.version_applicable)

        # Also: effective_to exceeded WITHOUT version_status flag
        lk_expired = _CustomLookup(
            {
                ("*", "*", "*"): {
                    "handle": "S-EXP-275",
                    "act": "Income-tax Act, 1961",
                    "unit": "section",
                    "section": "275",
                    "title": "Penalty limitation",
                    "text": "275. (1) Superseded text before 2025 amendment.",
                    "effective_from": "2016-04-01",
                    "effective_to": "2025-04-01",
                }
            }
        )
        vs_exp = AuthorityResolver(LookupTracker(lk_expired)).verify_section(
            "Income-tax Act, 1961", "275", relevant_date=date(2025, 4, 1)
        )
        self.assertEqual(vs_exp.verification_status, "outdated_version")
        self.assertFalse(vs_exp.is_authoritative)

        # Income-tax Act, 1961 queried for post-01.04.2026 event WITHOUT s.536(2) savings -> repealed_not_saved!
        vs_repealed = AuthorityResolver(LookupTracker(self.lookups)).verify_section(
            "Income-tax Act, 1961",
            "275",
            unit="section",
            subsection="(1)(a)",
            expected_keywords=("six months", "end of the quarter"),
            relevant_date=date(2026, 8, 15),
            savings_applicable=False,
        )
        self.assertEqual(vs_repealed.verification_status, "repealed_not_saved")
        self.assertFalse(vs_repealed.is_authoritative)

    # ── 6. Correct Act but future-effective amendment (Real DB s.275 Note 22 + end-to-end!) ──

    def test_06_future_effective_amendment_fails_closed_real_db_and_end_to_end(self):
        # Real DB s.275 carries "Note 22: Sub. by Act No. 7 of 2025, w.e.f. 1-4-2025."
        # On assessment date 2024-05-10 (BEFORE 2025-04-01), that post-2025 text was NOT yet in force!
        r275 = get_rule_definition("IT_275_1_A")
        vs_future = AuthorityResolver(LookupTracker(self.lookups)).verify_section(
            r275.act,
            r275.section,
            unit=r275.unit,
            expected_keywords=r275.expected_keywords,
            subsection=r275.subsection,
            relevant_date=date(2024, 5, 10),
        )
        self.assertEqual(vs_future.verification_status, "future_effective_amendment")
        self.assertFalse(vs_future.is_authoritative)
        self.assertFalse(vs_future.version_applicable)
        self.assertEqual(vs_future.amendment_effective_date, "2025-04-01")

        # End-to-end check: pre-2025-04-01 assessment order MUST NOT emit critical s.275(1)(a) finding from post-2025 text!
        pre_2025_case = {
            "case_id": "R3_PRE2025_IT",
            "request": {"text": "Review penalty appeal.", "via": "typed"},
            "context": {"today": "2026-11-24", "reply_language": "english"},
            "documents": [
                {
                    "id": "d1",
                    "name": "appeal.docx",
                    "format": "docx",
                    "pages": 1,
                    "unread_pages": [],
                    "text": (
                        "Appeal under section 246A of the Income-tax Act, 1961.\n"
                        "Assessment order u/s 147 was passed on 10.05.2024. No appeal was filed against the assessment order.\n"
                        "Penalty order u/s 270A dated 15.05.2026.\n"
                    ),
                }
            ],
        }
        pipe = run_deterministic_pipeline(pre_2025_case, self.lookups)
        self.assertEqual(validate(pre_2025_case, pipe["output"], set(pipe["handles_seen"])), [])
        self.assertEqual(pipe["calculations"][0]["status"], "unresolved")
        self.assertEqual(pipe["calculations"][0]["verification_status"], "future_effective_amendment")
        self.assertEqual(pipe["calculations"][0]["rule_status"], "unverified_legal_rule")
        self.assertEqual(pipe["calculations"][0]["conclusion_type"], "unresolved_result")
        self.assertEqual(pipe["output"]["findings"], [])

    # ── 7. Old vs amended multi-version & Conflicting amendment versions ──

    def test_07_old_vs_amended_selection_and_conflicting_versions_fail_closed(self):
        old_v = {
            "handle": "S-V1",
            "act": "Test Act, 2000",
            "unit": "section",
            "section": "10",
            "title": "Limit",
            "text": "10. (1) Period shall be ninety days from order.",
            "effective_from": "2000-01-01",
            "effective_to": "2025-04-01",
        }
        new_v = {
            "handle": "S-V2",
            "act": "Test Act, 2000",
            "unit": "section",
            "section": "10",
            "title": "Limit",
            "text": "10. (1) Period shall be sixty days from quarter end.",
            "effective_from": "2025-04-01",
        }
        lk_dual = _CustomLookup({("*", "*", "*"): [old_v, new_v]})

        # Disambiguates cleanly on historical date 2024-06-01 -> selects old_v!
        vs_2024 = AuthorityResolver(LookupTracker(lk_dual)).verify_section(
            "Test Act, 2000", "10", subsection="(1)", expected_keywords=("ninety days",), relevant_date=date(2024, 6, 1)
        )
        self.assertEqual(vs_2024.verification_status, "verified")
        self.assertEqual(vs_2024.handle, "S-V1")

        # Disambiguates cleanly on post-amendment date 2026-01-15 -> selects new_v!
        vs_2026 = AuthorityResolver(LookupTracker(lk_dual)).verify_section(
            "Test Act, 2000", "10", subsection="(1)", expected_keywords=("sixty days",), relevant_date=date(2026, 1, 15)
        )
        self.assertEqual(vs_2026.verification_status, "verified")
        self.assertEqual(vs_2026.handle, "S-V2")

        # Conflicting overlapping versions on the same date -> conflicting_versions!
        overlap_a = {**old_v, "effective_to": "2027-01-01"}
        overlap_b = {**new_v}
        lk_conflict = _CustomLookup({("*", "*", "*"): [overlap_a, overlap_b]})
        vs_conf = AuthorityResolver(LookupTracker(lk_conflict)).verify_section(
            "Test Act, 2000", "10", relevant_date=date(2026, 1, 15)
        )
        self.assertEqual(vs_conf.verification_status, "conflicting_versions")
        self.assertFalse(vs_conf.is_authoritative)

    # ── 8. Missing effective-date evidence ──

    def test_08_missing_effective_date_fails_closed(self):
        # 8A: Real DB NI Act s.138 proviso (b) & BNSS s.262(1) omit commencement/substitution w.e.f. date in extract DB
        r_bnss = get_rule_definition("BNSS_262_1")
        vs_bnss = AuthorityResolver(LookupTracker(self.lookups)).verify_section(
            r_bnss.act,
            r_bnss.section,
            unit=r_bnss.unit,
            subsection=r_bnss.subsection,
            expected_keywords=r_bnss.expected_keywords,
            relevant_date=date(2026, 8, 29),
            require_effective_date=True,
        )
        self.assertEqual(vs_bnss.verification_status, "missing_effective_date")
        self.assertFalse(vs_bnss.is_authoritative)

        # 8B: BNSS s.531(2) savings test (pre-01.07.2024 pending FIR/complaint -> BNSS s.262(1) inapplicable!)
        pre_cutoff_crim = {
            "case_id": "R3_BNSS_SAVED",
            "request": {"text": "Review discharge application.", "via": "typed"},
            "context": {"today": "2026-11-24", "reply_language": "english"},
            "documents": [
                {
                    "id": "d1",
                    "name": "disc.docx",
                    "format": "docx",
                    "pages": 1,
                    "unread_pages": [],
                    "text": (
                        "DISCHARGE APPLICATION\n"
                        "FIR registered on 10.03.2024 under CrPC.\n"
                        "29.08.2026 - Copies supplied under section 230 BNSS.\n"
                        "Date: 16.11.2026\n"
                    ),
                }
            ],
        }
        res_crim = run_deterministic_pipeline(pre_cutoff_crim, self.lookups)
        self.assertEqual(res_crim["calculations"][0]["status"], "unresolved")
        self.assertEqual(res_crim["calculations"][0]["verification_status"], "not_applicable_due_to_savings")
        self.assertEqual(res_crim["output"]["findings"], [])

    # ── 9. Search-result snippet without full statutory text ──

    def test_09_search_snippet_only_fails_closed(self):
        lk_snip = _CustomLookup(
            section_map={},
            search_hits=[{"handle": "S-SNIP", "act": "Income-tax Act, 1961", "section": "275", "snippet": "...six months from quarter..."}],
        )
        vs_snip = AuthorityResolver(LookupTracker(lk_snip)).verify_section(
            "Income-tax Act, 1961", "275", allow_search_fallback=True
        )
        self.assertEqual(vs_snip.verification_status, "search_snippet_only")
        self.assertFalse(vs_snip.is_authoritative)

    # ── 10. Missing source ──

    def test_10_missing_source_fails_closed(self):
        vs_miss = AuthorityResolver(LookupTracker(_CustomLookup({}))).verify_section(
            "Nonexistent Act, 2020", "99"
        )
        self.assertEqual(vs_miss.verification_status, "unavailable")
        self.assertFalse(vs_miss.is_authoritative)

    # ── 11. Wrong Act with coincidentally matching section number & year ──

    def test_11_wrong_act_with_matching_section_number_and_year_fails_closed(self):
        lk_wrong_act = _CustomLookup(
            {
                ("*", "*", "*"): {
                    "handle": "S-WRONG-ACT",
                    "act": "Specific Relief Act, 1963",
                    "unit": "section",
                    "section": "12",
                    "title": "Specific performance of part of contract",
                    "text": "12. Except as otherwise hereinafter provided, court shall not direct specific performance.",
                }
            }
        )
        # Same enactment year 1963, same unit 'section', same number '12', DIFFERENT Act!
        vs = AuthorityResolver(LookupTracker(lk_wrong_act)).verify_section(
            "Limitation Act, 1963", "12", unit="section"
        )
        self.assertEqual(vs.verification_status, "wrong_act")
        self.assertFalse(vs.is_authoritative)

    # ── 12. Keywords present yet statutory text does NOT establish the legal proposition ──

    def test_12_all_keywords_present_without_legal_proposition_fails_closed(self):
        r275 = get_rule_definition("IT_275_1_A")
        lk_decoy = _CustomLookup(
            {
                ("*", "*", "*"): {
                    "handle": "S-DECOY",
                    "act": "Income-tax Act, 1961",
                    "unit": "section",
                    "section": "275",
                    "title": "Penalty limitation",
                    "text": (
                        "275. (1) Where proceedings are completed and the assessment order is not the subject matter of an appeal, "
                        "the period of six months from the end of the quarter shall not apply and penalty may be imposed within three years.\n"
                        "(a) the proceedings, in the course of which penalty is initiated, are completed, if not the subject matter of an appeal.\n"
                        "Notes:\nNote 22: Sub. by Act No. 7 of 2025, w.e.f. 1-4-2025."
                    ),
                }
            }
        )
        vs = AuthorityResolver(LookupTracker(lk_decoy)).verify_section(
            r275.act,
            r275.section,
            unit=r275.unit,
            expected_keywords=r275.expected_keywords,
            subsection=r275.subsection,
            relevant_date=date(2026, 3, 18),
            required_propositions=r275.required_propositions,
        )
        self.assertEqual(vs.verification_status, "proposition_not_established")
        self.assertFalse(vs.is_authoritative)

        # Also verify end-to-end: rule_engine suppresses critical POCSO finding if authority returns proposition decoy / wrong Act!
        pocso_case = {
            "case_id": "R3_POCSO_UNVERIFIED",
            "request": {"text": "Review representation.", "via": "typed"},
            "context": {"reply_language": "english"},
            "documents": [
                {
                    "id": "d1",
                    "name": "rep.docx",
                    "format": "docx",
                    "pages": 1,
                    "unread_pages": [],
                    "text": "Dear Sir,\nTo The Sports Board.\nCoach touches minor girl trainees on back and waist and sends late-night messages to 14-year-old trainee.",
                }
            ],
        }
        out = review(pocso_case, lk_decoy, ai_provider=NullAIProvider())
        self.assertEqual(validate(pocso_case, out, set()), [])
        self.assertEqual(out["findings"], [])  # Critical POCSO finding MUST NOT fire when authority verification failed!

    # ── Extra audit verification: every LIMITATION_RULE verifies cleanly at exact clause level in real SQLite ──

    def test_13_all_limitation_rules_verify_clause_and_proposition_in_sqlite(self):
        resolver = AuthorityResolver(LookupTracker(self.lookups))
        for rule in LIMITATION_RULES:
            vs = resolver.verify_section(
                rule.act,
                rule.section,
                unit=rule.unit,
                expected_keywords=rule.expected_keywords,
                subsection=rule.subsection or None,
                relevant_date=date(2026, 3, 18),
                required_propositions=rule.required_propositions,
                savings_applicable=True if "income-tax" in rule.act.lower() else None,
            )
            self.assertEqual(
                vs.verification_status,
                "verified",
                f"Rule {rule.rule_id} failed clause/proposition verification: {vs.verification_status} {vs.verification_notes}",
            )
            self.assertTrue(vs.is_authoritative)

    def test_14_all_rule_engine_clauses_verify_in_sqlite(self):
        resolver = AuthorityResolver(LookupTracker(self.lookups))
        checks = [
            ("Code of Civil Procedure, 1908", "VIII", "order", "rule 3", ("deal specifically with each allegation",), None, None),
            ("Code of Civil Procedure, 1908", "VIII", "order", "rule 5", ("taken to be admitted",), None, None),
            ("Code of Civil Procedure, 1908", "VI", "order", "rule 15", ("every pleading shall be verified", "numbered paragraphs"), None, None),
            ("Code on Social Security, 2020", "2", "section", "(26)", ("employee", "through a contractor"), None, None),
            ("Code on Social Security, 2020", "1", "schedule", None, ("twenty or more employees", "ten or more persons"), None, None),
            ("POCSO", "19", "section", "(1)", ("Special Juvenile Police Unit", "local police", "apprehension"), None, None),
            ("POCSO", "21", "section", "(1)", ("fails to report", "punished"), None, None),
            ("BSA", "63", "section", "(1)", ("electronic record", "admissible"), date(2026, 5, 18), None),
            ("BSA", "63", "section", "(4)", ("certificate",), date(2026, 5, 18), None),
            ("Income-tax Act, 1961", "270A", "section", "(7)", ("fifty per cent", "under-reported income"), date(2026, 3, 18), True),
            ("Hindu Marriage Act, 1955", "19", "section", "(iiia)", ("wife is the petitioner", "residing"), None, None),
            ("Companies Act, 2013", "2", "section", "(85)", ("small company", "paid-up share capital", "holding company or a subsidiary company"), None, None),
            ("Registration Act, 1908", "17", "section", "(1)(d)", ("leases of immovable property", "exceeding one year"), None, None),
            ("Income-tax Act, 2025", "536", "section", "(2)", ("repealed income-tax act", "continue to apply"), None, None),
        ]
        for act, sec, unit, sub, kws, rel_dt, sav in checks:
            vs = resolver.verify_section(
                act, sec, unit=unit, expected_keywords=kws, subsection=sub, relevant_date=rel_dt, savings_applicable=sav
            )
            self.assertEqual(vs.verification_status, "verified", f"{act} {unit} {sec} {sub}: {vs.verification_status} {vs.verification_notes}")
            self.assertTrue(vs.is_authoritative)


if __name__ == "__main__":
    unittest.main()
