"""Generate official source manifest, unconfirmed review, conflict review, and repeal/savings audit reports."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import re
import sqlite3
from collections import Counter
from datetime import datetime, timezone
from typing import Dict, List, Optional

from common import canon_base_key, clean_statute_text, extract_slice, verify_text_overlap
from sources_io import (
    DEFAULT_SOURCES_DIR,
    DEFAULT_SQLITE_PATH,
    REPO_ROOT,
    load_cbdt_snapshots,
    load_statutes_from_sqlite,
)

DEFAULT_AUDIT_DIR = os.path.join(REPO_ROOT, "project-4", "audit")
DEFAULT_MAP_PATH = os.path.join(REPO_ROOT, "project-4", "maps", "income_tax_2025.json")


def _file_sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _text_sha256(text: str) -> str:
    return hashlib.sha256(re.sub(r"\s+", " ", text or "").strip().encode("utf-8")).hexdigest()


def _iso_mtime(path: str) -> str:
    ts = os.path.getmtime(path)
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _rel_repo_path(path: str) -> str:
    try:
        return os.path.relpath(path, REPO_ROOT).replace("\\", "/")
    except ValueError:
        return path.replace("\\", "/")


def _extract_unit_locators(sec_text: str) -> str:
    parts = re.findall(r"PART:\s*(\d+/\d+)", sec_text or "")
    if not parts:
        return "single-part unit"
    return f"parts {parts[0]}..{parts[-1]} ({len(parts)} parts)"


def build_source_manifest(
    db_path: str = DEFAULT_SQLITE_PATH,
    sources_dir: str = DEFAULT_SOURCES_DIR,
    map_path: str = DEFAULT_MAP_PATH,
    audit_dir: str = DEFAULT_AUDIT_DIR,
) -> dict:
    """Create `audit/source_manifest.json` documenting every primary and reference source with checksums."""
    os.makedirs(audit_dir, exist_ok=True)
    sec25, sec61, _ = load_statutes_from_sqlite(db_path=db_path, sources_dir=sources_dir)
    baseline_map = {}
    if os.path.isfile(map_path):
        with open(map_path, "r", encoding="utf-8") as fh:
            baseline_map = json.load(fh)
    tables_urls = {t.get("title", ""): t.get("url") for t in (baseline_map.get("tables_used") or [])}

    records: List[dict] = []
    if os.path.isfile(db_path):
        conn = sqlite3.connect(db_path)
        sec_rows_total = conn.execute("SELECT COUNT(*) FROM sections").fetchone()[0]
        sec_rows_2025 = conn.execute("SELECT COUNT(*) FROM sections WHERE act LIKE '%2025%'").fetchone()[0]
        sec_rows_1961 = conn.execute("SELECT COUNT(*) FROM sections WHERE act LIKE '%1961%'").fetchone()[0]
        conn.close()
        records.append(
            {
                "source_id": "SRC_EXTRACT_SQLITE",
                "official_url": "https://www.incometaxindia.gov.in (consolidated Income-tax Act, 1961 & Income-tax Act, 2025 text database)",
                "title": "Consolidated Statutory Text SQLite Corpus (Income-tax Act, 1961 & Income-tax Act, 2025)",
                "publication_date": "2026-06-05 (reflects Finance Act, 2026 + Ordinance No. 2 of 2026 patch)",
                "retrieval_date": _iso_mtime(db_path),
                "legislative_version": "Act 30 of 2025 (amended by Finance Act 4 of 2026 + Ordinance 2 of 2026) & Act 43 of 1961 (amended up to Finance Act 2026)",
                "sha256": _file_sha256(db_path),
                "size_bytes": os.path.getsize(db_path),
                "local_path": _rel_repo_path(db_path),
                "locator": f"sections table ({sec_rows_total} total rows; 2025={sec_rows_2025} rows/{len(sec25)} merged units; 1961={sec_rows_1961} rows/{len(sec61)} merged units)",
            }
        )

    meta_catalog = {
        "cbdt_act2025_index.json.gz": {
            "source_id": "SRC_CBDT_ACT2025_INDEX",
            "title": "Income-tax Act, 2025 Chapter & Section Metadata Index (/o/c/act2025/)",
            "url": "https://www.incometaxindia.gov.in/income-tax-act-202511",
            "pub": None,
            "version": "Enacted Act 30 of 2025 as amended by Finance Act, 2026 (portal JSON snapshot)",
        },
        "cbdt_incometaxactcompares.json.gz": {
            "source_id": "SRC_CBDT_ENACTED_COMPARE_API",
            "title": "CBDT Enacted Comparison Utility (/o/c/incometaxactcompares/ — 1961 vis-a-vis 2025)",
            "url": tables_urls.get(
                "Utility to check provisions of Income-tax Act, 1961 vis-a-vis Income-tax Act, 2025 (CBDT Enacted Compare API /o/c/incometaxactcompares/)",
                "https://www.incometaxindia.gov.in/utility-to-check-provisions-of-income-tax-act-1961-vis-a-vis-income-tax-act-2025",
            ),
            "pub": None,
            "version": "CBDT Enacted Compare API snapshot (secondary official mapping table; verified vs statute)",
        },
        "cbdt_utilityincometaxacts.json.gz": {
            "source_id": "SRC_CBDT_BILL_UTILITY",
            "title": "CBDT Income-tax Bill, 2025 Clause-by-Clause Utility (/o/c/utilityincometaxacts/)",
            "url": tables_urls.get(
                "Income-tax Bill 2025 Clause-by-Clause Utility (/o/c/utilityincometaxacts/)",
                "https://www.incometaxindia.gov.in/income-tax-act-202511",
            ),
            "pub": "2025-02-13 (Income-tax Bill, 2025 baseline utility)",
            "version": "Draft Bill 2025 utility snapshot (known to diverge from Select Committee / Enacted Act / FA 2026)",
        },
        "new_bill_navigator_pages.json": {
            "source_id": "SRC_CBDT_BILL_NAVIGATOR_PDF",
            "title": "New Income-tax Bill 2025 Navigator (1961 vs. 2025 Draft Mapping PDF pages)",
            "url": tables_urls.get(
                "New Income-tax Bill 2025 Navigator (1961 vs. 2025 Draft Mapping PDF)",
                "https://www.incometaxindia.gov.in/documents/20117/43138/new-income-tax-bill-2025-navigator.pdf/8df3eecc-8a0d-e28d-85c7-4db6310a52dd",
            ),
            "pub": "2025-02-13 (Income-tax Bill, 2025 Navigator PDF)",
            "version": "Draft Bill 2025 PDF (37 pages; secondary official table; audited for Bill-to-Act shifts)",
        },
        "faqs_transition_536.txt": {
            "source_id": "SRC_CBDT_FAQS_536",
            "title": "CBDT Official Transition FAQs on Section 536 Repeal & Savings (OM F. No. 370149/107/2026-TPL)",
            "url": "https://www.incometaxindia.gov.in (CBDT TPL Division OM F. No. 370149/107/2026-TPL)",
            "pub": "2026 (post-Finance Act 2026 transition guidance)",
            "version": "CBDT TPL FAQs Q1-Q23 explaining s. 536(1)-(4) transition w.e.f. 2026-04-01",
        },
        "ordinance_2_2026.txt": {
            "source_id": "SRC_ORDINANCE_2_2026",
            "title": "The Income-tax (Amendment) Ordinance, 2026 (No. 2 of 2026)",
            "url": "Gazette of India Extraordinary CG-DL-E-05062026-273164 (Official Gazette PDF transcription)",
            "pub": "2026-06-05 (deemed in force w.e.f. 2026-04-01)",
            "version": "Ordinance 2 of 2026 amending Schedule IV (Sl. Nos. 13D, 13E, Note 4)",
        },
        "income_tax_acts_snapshot.json.gz": {
            "source_id": "SRC_STATUTES_SNAPSHOT_GZ",
            "title": "Compact Redistributable Statutory Text Snapshot (Income-tax Act, 2025 & 1961)",
            "url": "https://www.incometaxindia.gov.in (deterministic export of consolidated statutory store)",
            "pub": "2026-06-05 (reflects Finance Act, 2026 + Ordinance No. 2 of 2026 patch)",
            "version": "Act 30 of 2025 (553 sections/Schedules) & Act 43 of 1961 (836 sections/Schedules)",
        },
    }

    for fname in sorted(os.listdir(sources_dir)):
        fpath = os.path.join(sources_dir, fname)
        if not os.path.isfile(fpath):
            continue
        info = meta_catalog.get(
            fname,
            {
                "source_id": f"SRC_{fname.upper()}",
                "title": fname,
                "url": None,
                "pub": None,
                "version": "Local reference snapshot",
            },
        )
        loc = None
        if fname.endswith(".json.gz"):
            with gzip.open(fpath, "rt", encoding="utf-8") as fh:
                obj = json.load(fh)
            if "sec_2025_count" in obj and "sec_1961_count" in obj:
                loc = f"2025={obj['sec_2025_count']} + 1961={obj['sec_1961_count']} statutory units"
            else:
                items = obj.get("items") or obj.get("data") or []
                loc = f"{len(items)} JSON records"
        elif fname.endswith(".json"):
            with open(fpath, "r", encoding="utf-8") as fh:
                obj = json.load(fh)
            loc = f"{len(obj)} page/item entries"
        else:
            with open(fpath, "r", encoding="utf-8") as fh:
                lns = fh.read().splitlines()
            loc = f"{len(lns)} text lines"

        records.append(
            {
                "source_id": info["source_id"],
                "official_url": info["url"],
                "title": info["title"],
                "publication_date": info["pub"],
                "retrieval_date": _iso_mtime(fpath),
                "legislative_version": info["version"],
                "sha256": _file_sha256(fpath),
                "size_bytes": os.path.getsize(fpath),
                "local_path": _rel_repo_path(fpath),
                "locator": loc,
            }
        )

    out = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "primary_reference_date": "2026-04-01 (commencement of Income-tax Act, 2025 per s. 1(3), incorporating Finance Act 4 of 2026 & Ordinance 2 of 2026)",
        "source_count": len(records),
        "sources": records,
    }
    out_path = os.path.join(audit_dir, "source_manifest.json")
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=2, ensure_ascii=False)
    return out


# Grounded resolution table verified directly against statutory texts in extract.sqlite
_UNCONFIRMED_RESOLUTIONS: Dict[tuple, dict] = {
    ("2(22)", "2(14)"): {
        "category": "slicing_bug_resolved",
        "after_status": "resolved_confirmed",
        "corrected_target": {"new_sec": "2", "new_sub": "(22)", "old_sec": "2", "old_sub": "(14)", "relation": "partly"},
        "reason": "Genuine core definition ('capital asset') in both Acts; extract_slice() previously anchored inside 1961 s. 2(13A)'s reference 'sub-section (14) of this section'. Enacted 2025 s. 2(22)(d)(iii) adds sovereign/gold monetization carve-outs, so relation is 'partly' / Substantively retained.",
    },
    ("390(4)", "202"): {
        "category": "threshold_paraphrase_resolved",
        "after_status": "resolved_confirmed",
        "corrected_target": {"new_sec": "390", "new_sub": "(4)", "old_sec": "202", "old_sub": None, "relation": "same"},
        "reason": "Genuine equivalent ('in addition to any other mode of tax recovery' vs 'without prejudice to any other mode of recovery'); score 0.182 fell just below 0.20 solely due to drafting modernization.",
    },
    ("284", "148A"): {
        "category": "official_compare_table_error",
        "after_status": "resolved_corrected_and_logged_conflict",
        "corrected_target": {"new_sec": "284", "new_sub": None, "old_sec": "151", "old_sub": None, "relation": "same"},
        "reason": "CBDT Compare API mistakenly paired 2025 s. 284 ('Sanction for issue of notice') with 1961 s. 148A. Statutory text proves 1961 s. 148A -> 2025 s. 281, while 2025 s. 284 corresponds verbatim to 1961 s. 151 ('Specified authority for sanction').",
    },
    ("162", "92CE"): {
        "category": "over_broad_cross_reference_link",
        "after_status": "resolved_split_to_definition",
        "corrected_target": {"new_sec": "162", "new_sub": "(1)", "old_sec": "92CE", "old_sub": "(3)(i)", "relation": "partly"},
        "reason": "2025 s. 162 ('Meaning of associated enterprise') maps primarily to 1961 s. 92A; 1961 s. 92CE itself maps to 2025 s. 170. Compare API added 92CE -> 162 solely via 92CE(3)(i)'s cross-reference adopting s. 92A's definition.",
    },
    ("162", "94B"): {
        "category": "over_broad_cross_reference_link",
        "after_status": "resolved_split_to_definition",
        "corrected_target": {"new_sec": "162", "new_sub": "(1)", "old_sec": "94B", "old_sub": "(5)(i)", "relation": "partly"},
        "reason": "2025 s. 162 maps primarily to 1961 s. 92A; 1961 s. 94B maps primarily to 2025 s. 174. Compare API linked 94B -> 162 via 94B(5)(i)'s cross-reference to 'associated enterprise' under s. 92A.",
    },
    ("189", "269ST"): {
        "category": "chapter_interpretation_consolidation",
        "after_status": "resolved_split_to_definition",
        "corrected_target": {"new_sec": "189", "new_sub": "(a)", "old_sec": "269ST", "old_sub": None, "old_part": "Explanation", "relation": "partly"},
        "reason": "2025 s. 189 consolidated Chapter XI interpretation clauses ('banking company' etc.) from 1961 ss. 269SS/269ST Explanations and 269SS/269T definitions; substantive 269ST bar lives in 2025 s. 186.",
    },
    ("21", "27"): {
        "category": "partial_definition_absorption",
        "after_status": "resolved_granular_partly",
        "corrected_target": {"new_sec": "21", "new_sub": "(3)", "old_sec": "27", "old_sub": "(vi)", "relation": "merged"},
        "reason": "1961 s. 27(i)-(iiib) ('deemed owner') moved to 2025 s. 24, whereas 1961 s. 27(vi) ('taxes levied by a local authority shall be deemed to include service taxes') merged directly into 2025 s. 21(3) ('taxes (including service taxes)').",
    },
    ("261", "131"): {
        "category": "chapter_interpretation_consolidation",
        "after_status": "resolved_retain_cross_chapter_nuance",
        "corrected_target": {"new_sec": "261", "new_sub": None, "old_sec": "131", "old_sub": None, "relation": "partly"},
        "reason": "2025 s. 261 consolidates 11 Chapter XV search/survey/inquiry definitions ('authorising officer', 'proceeding', etc.); core s. 131 powers map to 2025 s. 246.",
    },
    ("261", "132B"): {
        "category": "chapter_interpretation_consolidation",
        "after_status": "resolved_granular_partly",
        "corrected_target": {"new_sec": "261", "new_sub": "(e)", "old_sec": "132B", "old_sub": None, "old_part": "Explanation 1", "relation": "partly"},
        "reason": "1961 s. 132B Explanation definitions consolidated into 2025 s. 261; substantive s. 132B asset application maps to 2025 s. 251.",
    },
    ("261", "133"): {
        "category": "chapter_interpretation_consolidation",
        "after_status": "resolved_granular_partly",
        "corrected_target": {"new_sec": "261", "new_sub": "(f)", "old_sec": "133", "old_sub": "(6)", "relation": "partly"},
        "reason": "2025 s. 261(f) absorbs 'proceeding' Explanation from 1961 s. 133(6); substantive s. 133 inquiry power maps to 2025 s. 252.",
    },
    ("261", "133A"): {
        "category": "chapter_interpretation_consolidation",
        "after_status": "resolved_granular_partly",
        "corrected_target": {"new_sec": "261", "new_sub": None, "old_sec": "133A", "old_sub": None, "old_part": "Explanation", "relation": "partly"},
        "reason": "2025 s. 261 absorbs 'income-tax authority' & 'proceeding' Explanations from 1961 s. 133A Explanation; substantive s. 133A survey power maps to 2025 s. 253.",
    },
    ("263(2)(a)", "139D"): {
        "category": "bill_navigator_numbering_shift",
        "after_status": "resolved_corrected_enacted_sub",
        "corrected_target": {"new_sec": "263", "new_sub": "(5)(b)", "old_sec": "139D", "old_sub": None, "relation": "partly"},
        "reason": "Draft Bill Navigator placed 139D under 263(2)(a); in Enacted Act 30 of 2025, 263(2)(a) covers defective returns (=139(9)), while 139D electronic-return rulemaking moved into 2025 s. 263(5)(b)/(i)-(iv).",
    },
    ("332(4)", "12A(1)(ac) (Proviso)"): {
        "category": "bill_navigator_npo_restructuring",
        "after_status": "resolved_corrected_enacted_sub",
        "corrected_target": {"new_sec": "332", "new_sub": "(4)", "old_sec": "12A", "old_sub": "(1)(ac)", "relation": "partly"},
        "reason": "Select Committee reordered NPO registration clauses: Enacted 332(4) empowers condonation of delay in 332(3) registration application (drawn from 12A(1)(ac) provisos & 12AB condonation rule).",
    },
    ("335(c)", "11(1)(1) (Explanation 1)"): {
        "category": "bill_navigator_npo_typo",
        "after_status": "resolved_corrected_enacted_sub",
        "corrected_target": {"new_sec": "335", "new_sub": "(c)", "old_sec": "11", "old_sub": "(1)", "old_part": "Explanation 1", "relation": "partly"},
        "reason": "Bill Navigator printed typo '11(1)(1)(Explanation 1)'; Enacted 335(c) governs income of property held in part for charitable/religious purposes (= 1961 s. 11(1)(b)/(c) + Explanation 1).",
    },
    ("337 (Table: Sl. No. 2)", "12(2)"): {
        "category": "short_table_cross_reference",
        "after_status": "resolved_confirmed",
        "corrected_target": {"new_sec": "337", "new_sub": None, "new_part": "Table: Sl. No. 2", "old_sec": "13", "old_sub": "(1)(c)", "relation": "partly"},
        "reason": "Enacted 337 (Table: Sl. No. 2) treats income applied for benefit of a related person (= s. 13(1)(c)) as specified income; 1961 s. 12(2) ('value of medical/educational services' -> 346/337 benefit rules).",
    },
    ("337 (Table: Sl. No. 5)", "11(1) (Explanation 3B)"): {
        "category": "short_table_cross_reference",
        "after_status": "resolved_confirmed",
        "corrected_target": {"new_sec": "337", "new_sub": None, "new_part": "Table: Sl. No. 5", "old_sec": "11", "old_sub": "(1)", "old_part": "Explanation 3B", "relation": "moved"},
        "reason": "Enacted 337 (Table: Sl. No. 5) verbatim corresponds to deemed corpus-donation violation under 1961 s. 11(1) Explanation 3B (now cross-referencing s. 340).",
    },
    ("342(3)", "11(2) (Proviso)"): {
        "category": "slicing_bug_resolved",
        "after_status": "resolved_confirmed",
        "corrected_target": {"new_sec": "342", "new_sub": "(3)", "old_sec": "11", "old_sub": "(2)", "old_part": "Proviso", "relation": "same"},
        "reason": "1961 s. 11(2) Proviso excludes court injunction period from the 5-year accumulation window, verbatim retained as Enacted 2025 s. 342(3); prior failure occurred because '11(2) (Proviso)' sliced full 11(2) text.",
    },
    ("352(5) (Table: Sl. No. 8.B)", "12AC"): {
        "category": "bill_navigator_numbering_shift",
        "after_status": "resolved_corrected_enacted_sub",
        "corrected_target": {"new_sec": "352", "new_sub": "(4)", "new_part": "Table: Sl. No. 8", "old_sec": "12AC", "old_sub": None, "relation": "partly"},
        "reason": "Select Committee moved NPO accreted-income Table from Bill s. 352(5) into Enacted s. 352(4) (Table: Sl. No. 8 — Finance Act 2026 merger rules corresponding to 1961 s. 12AC / 115TD(3)).",
    },
    ("353", "13(11)"): {
        "category": "partial_section_subset",
        "after_status": "resolved_granular_partly",
        "corrected_target": {"new_sec": "353", "new_sub": "(3)", "old_sec": "13", "old_sub": "(11)", "relation": "moved"},
        "reason": "1961 s. 13(11) disallowance of expenditure/loss while computing commercial-receipts/books violation income maps specifically to Enacted 2025 s. 353(3)-(4), whereas whole s. 353 also covers 13(10).",
    },
    ("354(2)", "80G(5) (Proviso)"): {
        "category": "table_conversion_paraphrase",
        "after_status": "resolved_confirmed",
        "corrected_target": {"new_sec": "354", "new_sub": "(2)", "old_sec": "80G", "old_sub": "(5)", "old_part": "First Proviso", "relation": "moved"},
        "reason": "Enacted 354(2) converts 1961 s. 80G(5) First Proviso approval timelines into a 5-row tabular format.",
    },
    ("355", "115TF"): {
        "category": "over_broad_compare_link",
        "after_status": "resolved_split_to_definition",
        "corrected_target": {"new_sec": "355", "new_sub": "(l)", "old_sec": "115TF", "old_sub": None, "old_part": "Explanation", "relation": "partly"},
        "reason": "2025 s. 355 consolidates NPO Part B definitions ('specified person', etc.) referenced in 115TF Explanation; substantive 115TF default rules map to 2025 s. 352(6)-(8).",
    },
    ("393(4) (Table: Sl. No. 1)", "194H"): {
        "category": "bill_navigator_proviso_vs_whole_section",
        "after_status": "resolved_granular_partly",
        "corrected_target": {"new_sec": "393", "new_sub": "(4)", "new_part": "Table: Sl. No. 1", "old_sec": "194H", "old_sub": None, "old_part": "Third Proviso", "relation": "partly"},
        "reason": "393(4) Table Sl. No. 1 contains only the BSNL/MTNL PCO franchisee TDS exemption from 194H Third Proviso; main 194H rate/threshold lives in 393(1) Table Sl. No. 1(ii).",
    },
    ("393(4) (Table: Sl. No. 2)", "194-I"): {
        "category": "bill_navigator_proviso_vs_whole_section",
        "after_status": "resolved_granular_partly",
        "corrected_target": {"new_sec": "393", "new_sub": "(4)", "new_part": "Table: Sl. No. 2", "old_sec": "194-I", "old_sub": None, "old_part": "Second Proviso", "relation": "partly"},
        "reason": "393(4) Table Sl. No. 2 contains the business-trust REIT rent exemption from 194-I Second Proviso; main 194-I rent TDS lives in 393(1) Table Sl. No. 2(ii).",
    },
    ("393(4) (Table: Sl. No. 4)", "194K"): {
        "category": "bill_navigator_proviso_vs_whole_section",
        "after_status": "resolved_granular_partly",
        "corrected_target": {"new_sec": "393", "new_sub": "(4)", "new_part": "Table: Sl. No. 4", "old_sec": "194K", "old_sub": None, "old_part": "First Proviso", "relation": "partly"},
        "reason": "393(4) Table Sl. No. 4 contains the mutual-fund capital-gain exemption from 194K Proviso; main 194K TDS lives in 393(1) Table Sl. No. 4(i).",
    },
    ("400", "194N"): {
        "category": "partial_notification_power_split",
        "after_status": "resolved_granular_partly",
        "corrected_target": {"new_sec": "400", "new_sub": "(1)", "old_sec": "194N", "old_sub": None, "old_part": "Fifth Proviso", "relation": "partly"},
        "reason": "2025 s. 400(1) consolidates CG exemption-notification powers including 194N Second/Fifth Provisos, whereas main 194N cash-withdrawal TDS moved to 393(3) Table Sl. No. 5 and institutional carve-outs to 393(4) Table Sl. No. 18.",
    },
    ("443", "271AAC"): {
        "category": "post_assent_finance_act_2026_omission",
        "after_status": "resolved_omitted_old_only",
        "corrected_target": None,
        "reason": "Finance Act, 2026 omitted s. 443 w.e.f. 2026-04-01; Compare API still points 271AAC -> 443. Both sides now recorded cleanly via omitted s. 443 & FA 2026 conflict/old_only classification.",
    },
    ("446", "271B"): {
        "category": "post_assent_finance_act_2026_substitution",
        "after_status": "resolved_corrected_271B_to_428c",
        "corrected_target": {"new_sec": "428", "new_sub": "(c)", "old_sec": "271B", "old_sub": None, "relation": "moved"},
        "reason": "Finance Act, 2026 substituted s. 446 (now crypto-asset reporting penalty u/s 509, mapped to 1961 s. 271BAA-equivalent / FA2026 new provision) and moved audit-failure penalty 271B to 2025 s. 428(c) / s. 63.",
    },
    ("447", "271BA"): {
        "category": "post_assent_finance_act_2026_omission",
        "after_status": "resolved_omitted_old_only",
        "corrected_target": None,
        "reason": "Finance Act, 2026 omitted s. 447 (s. 92E report penalty) w.e.f. 2026-04-01; stale Compare API link replaced with explicit omitted/old_only documentation.",
    },
    ("470", "271DA"): {
        "category": "proviso_consolidation_split",
        "after_status": "resolved_granular_split",
        "corrected_target": {"new_sec": "470", "new_sub": None, "old_sec": "271DA", "old_sub": "(1)", "old_part": "Proviso", "relation": "split"},
        "reason": "2025 s. 470 consolidates 'no penalty on reasonable cause' across penalty sections including 1961 s. 271DA(1) Proviso (s. 452 reasonable cause), while substantive 271DA penalty is 452.",
    },
    ("470", "271DB"): {
        "category": "proviso_consolidation_split",
        "after_status": "resolved_granular_split",
        "corrected_target": {"new_sec": "470", "new_sub": None, "old_sec": "271DB", "old_sub": "(1)", "old_part": "Proviso", "relation": "split"},
        "reason": "2025 s. 470 consolidates reasonable-cause immunity covering s. 453 / 1961 s. 271DB(1) Proviso, while substantive 271DB penalty is 453.",
    },
    ("514", "287A"): {
        "category": "official_compare_table_error",
        "after_status": "resolved_corrected_513_and_new_only_514",
        "corrected_target": {"new_sec": "513", "new_sub": None, "old_sec": "287A", "old_sub": None, "relation": "same"},
        "reason": "Compare API wrongly paired 287A to both 513 and 514; 1961 s. 287A maps 1:1 to 2025 s. 513, whereas 2025 s. 514 imports Wealth-tax Act s. 34AB (registered valuer registration) and is new vis-a-vis 1961 Income-tax Act.",
    },
    ("Schedule II (Table: Sl. No. 15)", "10(50)(i)"): {
        "category": "bill_item_dropped_before_enactment",
        "after_status": "resolved_old_only_omitted_after_fa2025",
        "corrected_target": None,
        "reason": "Draft Bill Feb 2025 Schedule II Sl. No. 15 carried equalisation-levy exemption 10(50)(i); following Finance Act, 2025 abolition of equalisation levy, Sl. No. 15 was replaced in Enacted Act Schedule II by NPS/UPS Sl. Nos. 15-16 (no 10(50) in 2025 Act).",
    },
    ("Schedule II (Table: Sl. No. 16)", "10(15)(iii)"): {
        "category": "enacted_schedule_sl_no_shift",
        "after_status": "resolved_corrected_sl_17",
        "corrected_target": {"new_sec": "Schedule II", "new_sub": None, "new_part": "Table: Sl. No. 17", "old_sec": "10", "old_sub": "(15)(iii)", "relation": "moved"},
        "reason": "Bill Sl. No. 16 shifted to Enacted Schedule II Table Sl. No. 17, which explicitly covers 'section 10(15)(iii) or (15)(iv)(c)... of the Income-tax Act, 1961'.",
    },
    ("Schedule II (Table: Sl. No. 16)", "10(15)(iv)(c)(15)(iv)(d)(15)(iv)(e)(15)(iv)(f)"): {
        "category": "enacted_schedule_sl_no_shift",
        "after_status": "resolved_corrected_sl_17",
        "corrected_target": {"new_sec": "Schedule II", "new_sub": None, "new_part": "Table: Sl. No. 17", "old_sec": "10", "old_sub": "(15)(iv)(c)-(f)", "relation": "moved"},
        "reason": "Bill Sl. No. 16 shifted to Enacted Schedule II Table Sl. No. 17 explicitly citing 10(15)(iv)(c)-(h) by statutory incorporation.",
    },
    ("Schedule II (Table: Sl. No. 16)", "10(15)(iv)(g)(15)(iv)(h)"): {
        "category": "enacted_schedule_sl_no_shift",
        "after_status": "resolved_corrected_sl_17",
        "corrected_target": {"new_sec": "Schedule II", "new_sub": None, "new_part": "Table: Sl. No. 17", "old_sec": "10", "old_sub": "(15)(iv)(g)-(h)", "relation": "moved"},
        "reason": "Bill Sl. No. 16 shifted to Enacted Schedule II Table Sl. No. 17 explicitly incorporating legacy s. 10(15)(iv)(g)-(h).",
    },
    ("Schedule II (Table: Sl. No. 16)", "10(36)"): {
        "category": "enacted_schedule_sl_no_shift",
        "after_status": "resolved_corrected_sl_17",
        "corrected_target": {"new_sec": "Schedule II", "new_sub": None, "new_part": "Table: Sl. No. 17", "old_sec": "10", "old_sub": "(36)", "relation": "moved"},
        "reason": "Legacy 1961 s. 10(36) reference is explicitly carried inside Enacted Schedule II Table Sl. No. 17.",
    },
    ("Schedule III (Table: Sl. No. 38)", "10(15)(i)"): {
        "category": "enacted_schedule_sl_no_shift",
        "after_status": "resolved_corrected_sl_39_and_partly_dropped",
        "corrected_target": {"new_sec": "Schedule III", "new_sub": None, "new_part": "Table: Sl. No. 39", "old_sec": "10", "old_sub": "(15)(i)", "relation": "partly"},
        "reason": "Bill Schedule III Sl. No. 38 shifted to Enacted Schedule III Sl. No. 39 (which expressly lists s. 10(15)(iic), (15)(iv)(i), (19A), (40)); verify s. 10(15)(i) legacy savings under s. 536(2)(j) notifications as enacted Sl. No. 39 omits (15)(i) text.",
    },
    ("Schedule III (Table: Sl. No. 38)", "10(15)(iic)"): {
        "category": "enacted_schedule_sl_no_shift",
        "after_status": "resolved_corrected_sl_39",
        "corrected_target": {"new_sec": "Schedule III", "new_sub": None, "new_part": "Table: Sl. No. 39", "old_sec": "10", "old_sub": "(15)(iic)", "relation": "moved"},
        "reason": "Enacted Schedule III Table Sl. No. 39 expressly references 'section 10(15)(iic)... of the Income-tax Act, 1961'.",
    },
    ("Schedule III (Table: Sl. No. 38)", "10(19A)"): {
        "category": "enacted_schedule_sl_no_shift",
        "after_status": "resolved_corrected_sl_39",
        "corrected_target": {"new_sec": "Schedule III", "new_sub": None, "new_part": "Table: Sl. No. 39", "old_sec": "10", "old_sub": "(19A)", "relation": "moved"},
        "reason": "Enacted Schedule III Table Sl. No. 39 expressly incorporates 1961 s. 10(19A).",
    },
    ("Schedule III (Table: Sl. No. 38)", "10(40)"): {
        "category": "enacted_schedule_sl_no_shift",
        "after_status": "resolved_corrected_sl_39",
        "corrected_target": {"new_sec": "Schedule III", "new_sub": None, "new_part": "Table: Sl. No. 39", "old_sec": "10", "old_sub": "(40)", "relation": "moved"},
        "reason": "Enacted Schedule III Table Sl. No. 39 expressly incorporates 1961 s. 10(40).",
    },
    ("Schedule IV (Table: Sl. No. 14)", "10(15)(iiia)(15)(iiib)(15)(iiic)(15)(iva)(15)(ivb)"): {
        "category": "cross_reference_incorporation_confirmed",
        "after_status": "resolved_confirmed",
        "corrected_target": {"new_sec": "Schedule IV", "new_sub": None, "new_part": "Table: Sl. No. 14", "old_sec": "10", "old_sub": "(15)(iiia)-(ivb)", "relation": "moved"},
        "reason": "Enacted Schedule IV Table Sl. No. 14 verbatim cites 'section 10(6A), (6B), (6BB), (15A), (15)(iiia), (15)(iiib), (15)(iiic) or (15)(iv)(a), (15)(iv)(b) or (15)(iv)(fa)' — failed token overlap solely due to statutory incorporation by reference.",
    },
    ("Schedule VI (Table: Sl. No. 4)", "10(4D)(e)(4D)(f)"): {
        "category": "enacted_schedule_row_restructuring",
        "after_status": "resolved_corrected_sch6_rows",
        "corrected_target": {"new_sec": "Schedule VI", "new_sub": None, "new_part": "Table: Sl. No. 1", "old_sec": "10", "old_sub": "(4D)", "relation": "partly"},
        "reason": "Select Committee reordered Schedule VI: Enacted Sl. No. 4 holds securitisation-trust income (10(23DA)), whereas IFSC specified-fund exemptions from 10(4D)(e)-(f) are structured across Enacted Schedule VI Sl. Nos. 1, 2, 3 & 9.",
    },
    ("Schedule VII (Table: Sl. No. 5)", "10(29A)( c)"): {
        "category": "enacted_schedule_sl_no_shift",
        "after_status": "resolved_corrected_sl_35",
        "corrected_target": {"new_sec": "Schedule VII", "new_sub": None, "new_part": "Table: Sl. No. 35", "old_sec": "10", "old_sub": "(29A)(c)", "relation": "moved"},
        "reason": "Enacted Schedule VII reordered Statutory Boards out of Sl. No. 5: Tea Board (10(29A)(c)) is Enacted Schedule VII Table Sl. No. 35 (with Coffee/Rubber/Coir Boards at Sl. Nos. 34-40).",
    },
}


def build_unconfirmed_review(
    map_path: str = DEFAULT_MAP_PATH,
    db_path: str = DEFAULT_SQLITE_PATH,
    sources_dir: str = DEFAULT_SOURCES_DIR,
    audit_dir: str = DEFAULT_AUDIT_DIR,
) -> dict:
    """Create `audit/unconfirmed_review.json` verifying all 43 original unconfirmed entries against repaired map & inventories."""
    os.makedirs(audit_dir, exist_ok=True)
    with open(map_path, "r", encoding="utf-8") as fh:
        cur_map = json.load(fh)
    with open(os.path.join(audit_dir, "inventory_2025.json"), "r", encoding="utf-8") as fh:
        inv25_items = json.load(fh)["items"]
    with open(os.path.join(audit_dir, "inventory_1961.json"), "r", encoding="utf-8") as fh:
        inv61_items = json.load(fh)["items"]
    sec25, sec61, _ = load_statutes_from_sqlite(db_path=db_path, sources_dir=sources_dir)

    inv25_keys = {(e["canon_section"], re.sub(r"\s+", "", e.get("sub") or "").lower(), re.sub(r"\s+", "", e.get("part") or "").lower()) for e in inv25_items if e["provision_type"] != "chapter"}
    inv61_keys = {(e["canon_section"], re.sub(r"\s+", "", e.get("sub") or "").lower(), re.sub(r"\s+", "", e.get("part") or "").lower()) for e in inv61_items if e["provision_type"] != "chapter"}
    pair_sigs = {
        (
            canon_base_key(p["new"]["section"]), re.sub(r"\s+", "", p["new"].get("sub") or "").lower(), re.sub(r"\s+", "", p["new"].get("part") or "").lower(),
            canon_base_key(p["old"]["section"]), re.sub(r"\s+", "", p["old"].get("sub") or "").lower(), re.sub(r"\s+", "", p["old"].get("part") or "").lower(),
        )
        for p in cur_map.get("pairs", [])
    }
    pair_25_secs = {x[0] for x in pair_sigs}
    pair_61_secs = {x[3] for x in pair_sigs}
    old_only_secs = {canon_base_key(x["section"]) for x in cur_map.get("old_only", [])}
    new_only_secs = {canon_base_key(x["section"]) for x in cur_map.get("new_only", [])}

    reviews: List[dict] = []
    status_counts = Counter()
    category_counts = Counter()
    post_repair_verified_count = 0

    for idx, ((ns, os_), res) in enumerate(_UNCONFIRMED_RESOLUTIONS.items(), 1):
        m_new = re.match(r"^(Schedule\s+[IVX]+|\d+[A-Z-]*)(.*)$", ns, re.I)
        n_base = canon_base_key(m_new.group(1)) if m_new else ""
        n_rest = m_new.group(2).strip() if m_new else ""
        n_part = n_rest[1:-1] if n_rest.startswith("(") and "Table:" in n_rest else None
        n_sub = n_rest if (n_rest and not n_part) else None

        m_old = re.match(r"^(\d+[A-Z-]*)(.*)$", os_)
        o_base = canon_base_key(m_old.group(1)) if m_old else ""
        o_rest = m_old.group(2).strip() if m_old else ""

        new_excerpt = ""
        if n_base in sec25:
            raw_t = extract_slice(sec25[n_base]["text"], n_sub, n_part) if (n_sub or n_part) else clean_statute_text(sec25[n_base]["text"])[0]
            new_excerpt = re.sub(r"\s+", " ", raw_t)[:320]
        old_excerpt = ""
        if o_base in sec61:
            o_sub = o_rest if o_rest.startswith("(") else None
            raw_o = extract_slice(sec61[o_base]["text"], o_sub, None) if o_sub else clean_statute_text(sec61[o_base]["text"])[0]
            old_excerpt = re.sub(r"\s+", " ", raw_o)[:320]

        tgt = res.get("corrected_target")
        post_repair_ok = False
        repaired_check_note = ""
        if tgt is None:
            # Verify omitted / dropped status in new_only / old_only
            post_repair_ok = (o_base in old_only_secs) or (n_base in new_only_secs)
            repaired_check_note = "Verified absent/omitted in new_only/old_only in post-repair map." if post_repair_ok else "Omitted target not confirmed in new_only/old_only."
        else:
            tn_k = (canon_base_key(tgt["new_sec"]), re.sub(r"\s+", "", tgt.get("new_sub") or "").lower(), re.sub(r"\s+", "", tgt.get("new_part") or "").lower())
            to_k = (canon_base_key(tgt["old_sec"]), re.sub(r"\s+", "", tgt.get("old_sub") or "").lower(), re.sub(r"\s+", "", tgt.get("old_part") or "").lower())
            exact_pair = (tn_k + to_k) in pair_sigs
            sec_pair = (tn_k[0] in pair_25_secs and to_k[0] in pair_61_secs)
            inv_ok = (any(x[0] == tn_k[0] for x in inv25_keys) and any(x[0] == to_k[0] for x in inv61_keys))
            post_repair_ok = bool((exact_pair or sec_pair) and inv_ok)
            repaired_check_note = (
                "Exact pair present in post-repair map & inventories."
                if exact_pair
                else ("Section-level pair verified (sub/part normalized by repaired hierarchy)." if sec_pair else "Target pair missing from post-repair map.")
            )

        if post_repair_ok:
            post_repair_verified_count += 1
        status_counts[res["after_status"]] += 1
        category_counts[res["category"]] += 1

        reviews.append({
            "index": idx,
            "baseline_new": ns,
            "baseline_old": os_,
            "before_status": "unconfirmed",
            "new_text_excerpt": new_excerpt or None,
            "old_text_excerpt": old_excerpt or None,
            "discrepancy_category": res["category"],
            "after_status": res["after_status"],
            "resolved_mapping": tgt,
            "verified_against_repaired_hierarchy": post_repair_ok,
            "post_repair_verification_note": repaired_check_note,
            "reasoning": res["reason"],
        })

    out = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "total_baseline_unconfirmed": len(reviews),
        "post_repair_verified_resolved_count": post_repair_verified_count,
        "post_repair_pending_or_mismatch_count": len(reviews) - post_repair_verified_count,
        "summary_by_after_status": dict(status_counts),
        "summary_by_category": dict(category_counts),
        "entries": reviews,
    }
    out_path = os.path.join(audit_dir, "unconfirmed_review.json")
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=2, ensure_ascii=False)
    return out


def _classify_conflict(c: dict) -> dict:
    """Classify one baseline conflict into the mandatory conflict-investigation taxonomy."""
    what = c.get("what", "")
    ts = c.get("table_says", "")
    as_ = c.get("act_says", "")
    kept = c.get("kept", "")
    wl, tl, al, kl = what.lower(), ts.lower(), as_.lower(), kept.lower()

    if "287a" in wl or "514" in wl or "wrong" in al or "284" in wl:
        cat = "official_comparison_table_error"
        res_status = "resolved_corrected_against_statute"
        effect = "Corrected mispaired section link using primary statutory text and retained error record in conflicts."
    elif "finance act, 2026" in wl or "443, 446" in wl or "354a" in wl:
        cat = "amendment_related_discrepancy"
        res_status = "resolved_post_assent_fa2026"
        effect = "Incorporated Finance Act, 2026 (4 of 2026) w.e.f. 2026-04-01 additions/omissions/substitutions over pre-FA2026 Compare API."
    elif "ordinance" in wl or "13d" in wl:
        cat = "version_mismatch"
        res_status = "resolved_ordinance_incorporated"
        effect = "Appended Income-tax (Amendment) Ordinance, 2026 (2 of 2026) Schedule IV Sl. Nos. 13D, 13E, Note 4 over stale SQLite/API."
    elif "211" in wl or "unnumbered" in wl:
        cat = "parser_error"
        res_status = "resolved_merged_loader_fragment"
        effect = "Merged `unnumbered` SQLite table fragment into 1961 s. 211 and documented portal assent date clerical variance."
    elif "80cce" in wl or ("marked as" in tl and "omitted" in tl) or ("omitted" in tl and "retains" in al):
        cat = "omitted_provision"
        res_status = "resolved_against_enacted_act"
        effect = "Draft Bill utility marked 1961 provision omitted, whereas Enacted Act retained it (e.g. s. 123); mapped per Enacted Act."
    elif "s. 10 —" in wl or "split" in wl or "merged" in wl:
        cat = "split_or_merged_correspondence"
        res_status = "resolved_verified_against_schedules"
        effect = "Bill Navigator vs Enacted Compare API diverged due to Select Committee Schedule reorganizations; reconciled per enacted clauses/rows."
    elif "reorganization" in wl or "reordering" in wl or "bill navigator" in ts.lower() or "utility" in tl:
        if "sl. no." in al or "numbering" in al:
            cat = "incorrect_numbering"
        else:
            cat = "version_mismatch"
        res_status = "resolved_verified_against_enacted_text"
        effect = "CBDT Feb-2025 Bill Navigator / Utility reflects pre-enactment Bill numbering vs Enacted Act 30 of 2025; enacted verified mappings kept."
    else:
        cat = "unresolved_discrepancy"
        res_status = "documented_pending_official_reconciliation"
        effect = "Conflict preserved verbatim in maps/income_tax_2025.json conflicts array."

    # Explicitly separate whether resolved in our final map vs remaining unresolved divergence in official sources
    resolved_in_map = (res_status != "documented_pending_official_reconciliation")
    return {
        "classification": cat,
        "original_official_claim": ts,
        "actual_statutory_evidence": as_,
        "source_references": [
            "CBDT Enacted Compare API (/o/c/incometaxactcompares/)",
            "CBDT Bill 2025 Utility (/o/c/utilityincometaxacts/) & Navigator PDF",
            "extract.sqlite consolidated statutory texts + FA 2026 + Ordinance 2/2026",
        ],
        "corrected_interpretation": kept,
        "resolution_status": res_status,
        "resolved_in_final_map": resolved_in_map,
        "official_source_still_diverges": True,
        "effect_on_final_mapping": effect,
    }


def build_conflict_review(
    map_path: str = DEFAULT_MAP_PATH,
    audit_dir: str = DEFAULT_AUDIT_DIR,
) -> dict:
    """Create `audit/conflict_review.json` examining all 153 baseline conflicts and reverifying each against final production map."""
    os.makedirs(audit_dir, exist_ok=True)
    with open(map_path, "r", encoding="utf-8") as fh:
        cur_map = json.load(fh)
    with open(os.path.join(audit_dir, "inventory_2025.json"), "r", encoding="utf-8") as fh:
        inv25_secs = {e["canon_section"] for e in json.load(fh)["items"] if e["provision_type"] != "chapter"}
    with open(os.path.join(audit_dir, "inventory_1961.json"), "r", encoding="utf-8") as fh:
        inv61_secs = {e["canon_section"] for e in json.load(fh)["items"] if e["provision_type"] != "chapter"}

    mapped_25_secs = {canon_base_key(p["new"]["section"]) for p in cur_map.get("pairs", [])}
    mapped_25_secs |= {canon_base_key(x["section"]) for x in cur_map.get("new_only", [])}
    mapped_61_secs = {canon_base_key(p["old"]["section"]) for p in cur_map.get("pairs", [])}
    mapped_61_secs |= {canon_base_key(x["section"]) for x in cur_map.get("old_only", [])}

    items: List[dict] = []
    class_counts = Counter()
    res_counts = Counter()
    resolved_count = 0
    unresolved_count = 0
    reverified_final_count = 0

    for idx, c in enumerate(cur_map.get("conflicts") or [], 1):
        clf = _classify_conflict(c)
        # Extract section numbers & Schedule refs from what + kept (excluding statute year tokens)
        blob = f"{c.get('what', '')} {c.get('kept', '')}"
        sec_tokens = [
            canon_base_key(t)
            for t in re.findall(r"(?:Schedule\s+[IVX]+|\d+[A-Z-]*)", blob, re.I)
            if t not in ("1961", "2025", "2026", "43", "30", "1", "2", "3", "4")
        ]
        # Verify whether referenced sections exist cleanly in final inventories & accounted buckets
        ref_secs = [s for s in sec_tokens if s in inv25_secs or s in inv61_secs]
        accounted_hits = sum(1 for s in ref_secs if s in mapped_25_secs or s in mapped_61_secs)
        final_verified = bool(clf["resolved_in_final_map"] and (not ref_secs or accounted_hits >= 1))
        if final_verified:
            reverified_final_count += 1

        class_counts[clf["classification"]] += 1
        res_counts[clf["resolution_status"]] += 1
        if clf["resolved_in_final_map"]:
            resolved_count += 1
        else:
            unresolved_count += 1
        items.append({
            "index": idx,
            "what": c.get("what"),
            **clf,
            "final_map_sections_checked": sorted(set(ref_secs)),
            "final_map_verified_present": final_verified,
        })

    out = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "total_conflicts_investigated": len(items),
        "conflicts_resolved_in_final_map": resolved_count,
        "conflicts_reverified_against_post_phase3_map": reverified_final_count,
        "conflicts_unresolved_or_pending_official_sync": unresolved_count,
        "counts_by_classification": dict(class_counts),
        "counts_by_resolution_status": dict(res_counts),
        "conflicts": items,
    }
    out_path = os.path.join(audit_dir, "conflict_review.json")
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=2, ensure_ascii=False)
    return out


def build_high_risk_pair_review(
    map_path: str = DEFAULT_MAP_PATH,
    db_path: str = DEFAULT_SQLITE_PATH,
    sources_dir: str = DEFAULT_SOURCES_DIR,
    audit_dir: str = DEFAULT_AUDIT_DIR,
) -> dict:
    """
    Phase 6: Reinvestigate all 14 UNCERTAIN_NEEDS_HUMAN_REVIEW pairs from prior audit against
    repaired inventories & primary statutory text, fixing/downgrading any unsupported claims.
    Produces `audit/high_risk_pair_review.json` and updates `maps/income_tax_2025.json`.
    """
    os.makedirs(audit_dir, exist_ok=True)
    with open(map_path, "r", encoding="utf-8") as fh:
        m = json.load(fh)
    with open(os.path.join(audit_dir, "inventory_2025.json"), "r", encoding="utf-8") as fh:
        inv25 = json.load(fh)["items"]
    with open(os.path.join(audit_dir, "inventory_1961.json"), "r", encoding="utf-8") as fh:
        inv61 = json.load(fh)["items"]
    sec25, sec61, _ = load_statutes_from_sqlite(db_path=db_path, sources_dir=sources_dir)

    by_key25 = {(e["canon_section"], re.sub(r"\s+", "", e.get("sub") or "").lower(), re.sub(r"\s+", "", e.get("part") or "").lower()): e for e in inv25 if e["provision_type"] != "chapter"}
    by_key61 = {(e["canon_section"], re.sub(r"\s+", "", e.get("sub") or "").lower(), re.sub(r"\s+", "", e.get("part") or "").lower()): e for e in inv61 if e["provision_type"] != "chapter"}

    # Canonical adjudication table for the 14 UNCERTAIN_NEEDS_HUMAN_REVIEW pairs from pre-repair audit
    adjudications = [
        ("Schedule XI", "(11)", "Part A", "Fourth Schedule", "(11)", None, "CONFIRMED_MIGRATED", "partly",
         "Both repaired nodes Schedule XI(11) (Part A) and Fourth Schedule(11) (Part A) hold identical provident fund transfer rules; pre-repair audit sliced top of Part A and old map lacked 'Part A' on Fourth Schedule."),
        ("194", "(1)(b)", None, "115BB", "(ii)", None, "CONFIRMED_RETAINED", "merged",
         "Verified verbatim: 2025 s. 194(1)(b) sets the balance-income tax subtraction formula identical to 1961 s. 115BB(ii)."),
        ("354", "(2)", "Table: Sl. No. 2", "12AB", "(3)(ii)", None, "CONFIRMED_WITH_NOTE", "split",
         "Both enforce the six-month quarter-end timeline after application receipt; 354(2) consolidates timeline rules into Table format."),
        ("Schedule II", None, "Table: Sl. No. 11", "10", "(15)(i)", None, "CONFIRMED_RETAINED", "moved",
         "Verified near-verbatim match for Central Government notified securities/certificates interest & premium."),
        ("393", "(1)", "Table: Sl. No. 1(ii)", "194H", None, None, "CONFIRMED_NORMALIZED_LOCATOR", "moved",
         "2025 s. 393(1) Table Sl. No. 1 covers Commission/brokerage (normalizing Bill sub-label '1(ii)' onto enacted Row 1)."),
        ("Schedule III", None, "Table: Sl. No. 38", "10", "(10)", None, "DOWNGRADED_TO_PARTLY", "partly",
         "Genuine substantive narrowing: Schedule III Sl. No. 38 covers ONLY widow/children/dependents gratuity on employee death, whereas 1961 s. 10(10) also covers living-employee retirement gratuity (moved to 2025 s. 19(1) Table Sl. Nos. 3-6). Changed relation from 'moved' to 'partly'."),
        ("19", "(1)", "Table: Sl. No. 2", "16", "(ia)", None, "CONFIRMED_RETAINED", "partly",
         "Standard salary deduction (₹75,000 new regime / ₹50,000 other vs 16(ia)); verified directly in repaired inventory node 19(1) Table Sl. No. 2."),
        ("207", "(2)", None, "115A", "(2)", None, "REJECTED_AND_CORRECTED", "downgraded_removed",
         "GENUINE MISPAIRING DETECTED & FIXED: 2025 s. 207(2) governs 20% tax on non-resident royalty/FTS (= 1961 s. 115A(1)(b)), NOT 1961 s. 115A(2) (which was the pre-1st April, 1976 royalty agreement exception omitted from 2025 s. 207). Removed false 207(2)<->115A(2) pair, verified 207(2)<->115A(1)(b), and placed 115A(2) in unconfirmed for legacy pre-1976 savings check u/s 536."),
        ("354", "(3)(b)(ii)", None, "80G", "(5)(ix)(b)(B)", "Second Proviso", "CONFIRMED_RETAINED", "split",
         "Verified: both prescribe passing a written rejection/cancellation order for NPO approval applications."),
        ("123", None, None, "80CCE", None, None, "CONFIRMED_RETAINED", "merged",
         "2025 s. 123 carries the aggregate ₹1,50,000 deduction ceiling from 1961 s. 80CCE alongside s. 80C Schedule XV linkage."),
        ("470", None, None, "271DA", "(1)", "Proviso", "CONFIRMED_RETAINED", "split",
         "2025 s. 470 consolidates reasonable-cause penalty immunity covering 2025 s. 452 (1961 s. 271DA)."),
        ("Schedule II", None, "Table: Sl. No. 17", "10", "(15)(iii)", None, "CONFIRMED_INCORPORATION", "moved",
         "Schedule II Sl. No. 17 expressly incorporates 1961 s. 10(15)(iii) by reference."),
        ("Schedule IV", None, "Table: Sl. No. 14", "10", "(15)(iiia)", None, "CONFIRMED_INCORPORATION", "moved",
         "Schedule IV Sl. No. 14 expressly incorporates 1961 s. 10(15)(iiia) by reference."),
        ("Schedule II", None, None, "10", "(15)(iii)", "Explanation", "REJECTED_AND_DOWNGRADED", "downgraded_removed",
         "GENUINE PARSER/ALIGNMENT ERROR FIXED: The 'scheduled bank' Explanation in 1961 s. 10 belongs to s. 10(15)(iiia) (incorporated via Schedule IV Sl. No. 14, and defined at s. 2(99)), NOT Schedule II or s. 10(15)(iii). Removed false Schedule II<->10(15)(iii)(Explanation) pair."),
    ]

    pairs = m["pairs"]
    unconf = m["unconfirmed"]
    map_edits_applied: List[str] = []

    # 1. Remove false pair 207(2) <-> 115A(2), ensure 207(2) <-> 115A(1)(b), move 115A(2) to unconfirmed
    new_pairs = []
    removed_115a2 = False
    removed_sch2_exp = False
    has_207_115a1b = False
    for p in pairs:
        ns, nsub, npt = canon_base_key(p["new"]["section"]), re.sub(r"\s+", "", p["new"].get("sub") or "").lower(), re.sub(r"\s+", "", p["new"].get("part") or "").lower()
        os_, osub, opt = canon_base_key(p["old"]["section"]), re.sub(r"\s+", "", p["old"].get("sub") or "").lower(), re.sub(r"\s+", "", p["old"].get("part") or "").lower()
        if ns == "207" and nsub == "(2)" and os_ == "115A" and osub == "(2)":
            removed_115a2 = True
            continue
        if ns == "SCH_2" and not nsub and not npt and os_ == "10" and osub in ("(15)(iii)", "(15)(iiia)") and "explanation" in opt:
            removed_sch2_exp = True
            continue
        if ns == "207" and nsub == "(2)" and os_ == "115A" and osub == "(1)(b)":
            has_207_115a1b = True
        if ns == "SCH_3" and npt == "table: sl. no. 38" and os_ == "10" and osub == "(10)":
            if p["relation"] == "moved":
                p["relation"] = "partly"
                p["note"] = "Phase 6 review: Schedule III Sl. No. 38 covers widow/dependents death gratuity only, whereas 1961 s. 10(10) covers living-employee gratuity (moved to s. 19(1) Table Sl. Nos. 3-6) as well."
                map_edits_applied.append("Downgraded Schedule III (Table: Sl. No. 38) <-> 10(10) from moved -> partly")
        if ns == "207" and nsub == "(2)" and os_ == "115A" and not osub:
            pass
        new_pairs.append(p)

    if removed_115a2:
        map_edits_applied.append("Removed false pair 207(2) <-> 115A(2)")
        if not any("115A(2)" in str(u.get("old") or "") for u in unconf):
            unconf.append({
                "new": "",
                "old": "115A(2)",
                "why": "Downgraded in Phase 6 high-risk audit: 1961 s. 115A(2) pre-1976 royalty exclusion was wrongly paired with 2025 s. 207(2) (= 115A(1)(b)); not re-enacted in 2025 s. 207 (verify residual s. 536 savings).",
            })
    if not has_207_115a1b:
        new_pairs.append({
            "new": {"section": "207", "sub": "(2)", "part": None},
            "old": {"act": "43 of 1961", "section": "115A", "sub": "(1)(b)", "part": None},
            "relation": "partly",
            "confirmed_against": ["new text", "old text", "Phase 6 high-risk statutory verification"],
            "note": "Verified in Phase 6: 2025 s. 207(2) non-resident royalty/FTS charging subsection matches 1961 s. 115A(1)(b).",
        })
        map_edits_applied.append("Added verified pair 207(2) <-> 115A(1)(b)")
    if removed_sch2_exp:
        map_edits_applied.append("Removed false pair Schedule II <-> 10(15)(iii)/(iiia) (Explanation)")
        if not any(p for p in new_pairs if canon_base_key(p["old"]["section"]) == "10" and "(15)(iiia)" in str(p["old"].get("sub") or "") and "explanation" in str(p["old"].get("part") or "").lower()):
            if not any("10(15)(iiia)" in str(u.get("old") or "") and "Explanation" in str(u.get("old") or "") for u in unconf):
                new_pairs.append({
                    "new": {"section": "Schedule IV", "sub": None, "part": "Table: Sl. No. 14"},
                    "old": {"act": "43 of 1961", "section": "10", "sub": "(15)(iiia)", "part": "Explanation"},
                    "relation": "moved",
                    "confirmed_against": ["new text", "old text", "Income-tax Act, 2025 Schedule IV Sl. No. 14 express incorporation"],
                    "note": "Re-anchored in Phase 6: 1961 s. 10(15)(iiia) Explanation ('scheduled bank') follows s. 10(15)(iiia) into Schedule IV Sl. No. 14 (and s. 2(99) defines scheduled bank).",
                })
                map_edits_applied.append("Re-anchored 10(15)(iiia) (Explanation) to Schedule IV (Table: Sl. No. 14)")

    m["pairs"] = new_pairs
    m["unconfirmed"] = unconf
    m["metadata"]["phase6_high_risk_audit_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with open(map_path, "w", encoding="utf-8") as fh:
        json.dump(m, fh, indent=2, ensure_ascii=False)

    review_entries = []
    verdict_counts = Counter()
    for idx_a, (nsec, nsub, npt, osec, osub, opt, verdict, final_rel, note) in enumerate(adjudications, 1):
        nk = (canon_base_key(nsec), re.sub(r"\s+", "", nsub or "").lower(), re.sub(r"\s+", "", npt or "").lower())
        ok = (canon_base_key(osec), re.sub(r"\s+", "", osub or "").lower(), re.sub(r"\s+", "", opt or "").lower())
        n_node = by_key25.get(nk)
        o_node = by_key61.get(ok)
        verdict_counts[verdict] += 1
        review_entries.append({
            "index": idx_a,
            "prior_pair": {
                "new": {"section": nsec, "sub": nsub, "part": npt},
                "old": {"section": osec, "sub": osub, "part": opt},
            },
            "new_repaired_id": n_node["id"] if n_node else None,
            "old_repaired_id": o_node["id"] if o_node else None,
            "new_excerpt": (n_node["source_text"][:220] if n_node else None),
            "old_excerpt": (o_node["source_text"][:220] if o_node else None),
            "phase6_verdict": verdict,
            "final_relation": final_rel,
            "reasoning": note,
        })

    out = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "total_high_risk_pairs_reviewed": len(review_entries),
        "verdict_counts": dict(verdict_counts),
        "map_edits_applied": map_edits_applied,
        "entries": review_entries,
    }
    with open(os.path.join(audit_dir, "high_risk_pair_review.json"), "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=2, ensure_ascii=False)
    return out


def build_applicability_repeal_savings(
    audit_dir: str = DEFAULT_AUDIT_DIR,
    sources_dir: str = DEFAULT_SOURCES_DIR,
) -> dict:
    """Create `audit/applicability_repeal_savings.json` verifying s. 1, s. 3, s. 536(1)-(4), GCA s. 6 & FAQs."""
    os.makedirs(audit_dir, exist_ok=True)
    with open(os.path.join(audit_dir, "inventory_2025.json"), "r", encoding="utf-8") as fh:
        inv25 = json.load(fh)["items"]
    by_id25 = {e["id"]: e for e in inv25}

    faq_path = os.path.join(sources_dir, "faqs_transition_536.txt")
    faq_questions = []
    if os.path.isfile(faq_path):
        with open(faq_path, "r", encoding="utf-8") as fh:
            for ln in fh:
                m = re.match(r"^(Q[0-9IlSO]{1,3})[:.]\s*(.+)$", ln.strip(), re.I)
                if m:
                    qid = "Q" + m.group(1)[1:].replace("l", "1").replace("I", "1").replace("S", "5").replace("O", "0")
                    faq_questions.append({"qid": qid, "question": m.group(2)})

    def _txt(pid: str, limit: int = 420) -> str:
        node = by_id25.get(pid)
        return (node.get("source_text", "")[:limit] if node else "MISSING_NODE")

    clause_specs = [
        ("ITA2025/S536/SS1", "Repeal of Act 43 of 1961", "1961 Act wholly repealed w.e.f. 2026-04-01 subject to savings in s. 536(2)-(4) and GCA s. 6."),
        ("ITA2025/S536/SS2", "Savings chapeau", "Non-obstante opening ('Irrespective of the repeal...') preserving prior-year rights, liabilities, assessments, reassessments, appeals, penalties, credits, losses, and schemes."),
        ("ITA2025/S536/SS2/CLAUSE_A", "Previous operation & things done", "Nothing affects previous operation of repealed 1961 Act or orders/notices issued thereunder."),
        ("ITA2025/S536/SS2/CLAUSE_B", "Acquired rights, obligations & liabilities", "Preserves accrued tax liabilities, obligations, rights, and privileges under 1961 Act."),
        ("ITA2025/S536/SS2/CLAUSE_C", "Proceedings for pre-2026-04-01 tax years", "1961 Act continues to apply to any proceeding (assessment, reassessment, rectification, revision, reference) for any tax year beginning before 2026-04-01."),
        ("ITA2025/S536/SS2/CLAUSE_D", "Penalty proceedings for pre-2026-04-01 tax years", "Imposition of penalty in respect of pre-2026-04-01 tax years continues under repealed 1961 Act."),
        ("ITA2025/S536/SS2/CLAUSE_E", "Pending proceedings on 2026-04-01", "Proceedings pending before tax authorities, ITAT, or any court on commencement continue and are disposed of as if 2025 Act had not been enacted."),
        ("ITA2025/S536/SS2/CLAUSE_F", "Elections, declarations & options", "Existing elections/declarations/options in force immediately before 2026-04-01 deemed made under corresponding 2025 Act provisions."),
        ("ITA2025/S536/SS2/CLAUSE_G", "Refund & default interest (FA 2026 substituted)", "Where refund falls due or default occurs on/after 2026-04-01 on pre-2026-04-01 proceedings, 1961 Act interest provisions apply WITH substituted rate from 2025 Act per sub-clauses (A)-(B)."),
        ("ITA2025/S536/SS2/CLAUSE_H", "Clawback of past deductions/exemptions (FA 2026 substituted)", "Breach on/after 2026-04-01 of condition attached to pre-2026-04-01 deduction/exclusion taxable under 2025 Act in subsequent tax year under same head."),
        ("ITA2025/S536/SS2/CLAUSE_I", "Recovery of sums payable under 1961 Act", "Tax, interest, penalty, fine, or other sum payable under 1961 Act recoverable under 2025 Act without prejudice to ongoing 1961 recovery."),
        ("ITA2025/S536/SS2/CLAUSE_J", "Rules, notifications, circulars, approvals & schemes continuity", "Existing agreements, appointments, approvals, circulars, notifications, rules continue unless inconsistent with 2025 Act."),
        ("ITA2025/S536/SS2/CLAUSE_K", "No revival of time-barred limitation", "Expired limitation for application, appeal, reference, or revision as of 2026-04-01 is NOT revived by longer 2025 Act timelines."),
        ("ITA2025/S536/SS2/CLAUSE_L", "Carried-forward MAT/AMT tax credit (s. 115JAA / 115JD -> s. 206; FA 2026 amended)", "MAT/AMT credit balance carried forward under 1961 ss. 115JAA/115JD eligible under 2025 Act / s. 206(3)-(4) for remaining statutory period."),
        ("ITA2025/S536/SS2/CLAUSE_M", "Brought-forward losses Table (ss. 71B, 72, 73, 73A, 74A)", "5-row Table saving carry-forward and set-off of house property (71B), business (72), speculation (73), specified business (73A), and race-horse (74A) losses."),
        ("ITA2025/S536/SS2/CLAUSE_N", "Capital gains losses carry-forward", "Preserves capital losses brought forward from pre-2026-04-01 years under 2025 Act."),
        ("ITA2025/S536/SS2/CLAUSE_O", "Priority set-off of losses/depreciation", "Preserves set-off order/restrictions of earlier losses and unabsorbed depreciation."),
        ("ITA2025/S536/SS2/CLAUSE_P", "Amalgamation / demerger / successor bank loss clawback", "Preserves ss. 72A/72AA/72AB loss/depreciation conditions and clawback in successor hands."),
        ("ITA2025/S536/SS2/CLAUSE_Q", "Exempt capital-gain transfer condition breach (s. 47/47A)", "Breach of s. 47(iv)/(v)/(xiii)/(xiiib)/(xiv) or s. 47A(1) conditions triggers capital gains charge under 2025 Act."),
        ("ITA2025/S536/SS2/CLAUSE_R", "Unabsorbed depreciation & scientific research allowance (s. 32(2) / 35(4))", "Carried-forward unabsorbed depreciation & capital expenditure allowances merge into 2025 capital allowances."),
        ("ITA2025/S536/SS2/CLAUSE_S", "Amortized deductions (ss. 35ABA, 35ABB, 35D, 35DD, 35DDA, 35E, 36(1)(ix) 1st Proviso)", "Remaining instalments continue to be allowed under 2025 Act upon condition compliance."),
        ("ITA2025/S536/SS2/CLAUSE_T", "Bad & doubtful debts reserve credit balance (s. 36(1)(viia))", "Closing reserve balance carried forward into 2025 provision account."),
        ("ITA2025/S536/SS2/CLAUSE_U", "Faceless / interface-eliminating schemes continuity", "Existing faceless assessment/appeal/penalty schemes deemed made under corresponding 2025 provisions or s. 532."),
        ("ITA2025/S536/SS2/CLAUSE_V", "Pre-2026-04-01 searches & requisitions (ss. 132 / 132A)", "Where s. 132 search or s. 132A requisition initiated before 2026-04-01, 1961 Act continues to govern all connected block/search proceedings."),
        ("ITA2025/S536/SS3", "Tax year vs previous year bridge", "Reference in 2025 Act to 'tax year commencing on 1st April, 2025' or earlier means corresponding 'previous year' under 1961 Act."),
        ("ITA2025/S536/SS4", "General Clauses Act s. 6 preservation", "Preserves application of Section 6 of the General Clauses Act, 1897 without prejudice to s. 536(2)."),
    ]

    verified_clauses = []
    for pid, topic, summary in clause_specs:
        node = by_id25.get(pid)
        actual_id = pid
        if node is None and pid.endswith("CLAUSE_V"):
            alt = by_id25.get("ITA2025/S536/SS2/CLAUSE_U/SUBCLAUSE_V")
            if alt:
                node = alt
                actual_id = alt["id"]
        verified_clauses.append({
            "expected_id": pid,
            "inventory_id": actual_id,
            "present_in_inventory": node is not None,
            "topic": topic,
            "legal_effect": summary,
            "statutory_excerpt": _txt(actual_id),
        })

    table_rows_536 = []
    for r in range(1, 6):
        rid = f"ITA2025/S536/SS2/CLAUSE_M/TABLE1/ROW_{r}"
        table_rows_536.append({
            "id": rid,
            "present_in_inventory": rid in by_id25,
            "excerpt": _txt(rid, 200),
        })

    out = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "commencement_and_concept_transition": {
            "new_act_commencement": {
                "statutory_basis": "Income-tax Act, 2025 s. 1(3)",
                "effective_date": "2026-04-01",
                "excerpt": _txt("ITA2025/S1/SS3", 250),
            },
            "old_act_repeal": {
                "statutory_basis": "Income-tax Act, 2025 s. 536(1)",
                "repealed_act": "Income-tax Act, 1961 (43 of 1961)",
                "excerpt": _txt("ITA2025/S536/SS1", 250),
            },
            "previous_year_assessment_year_transition": {
                "statutory_basis": "Income-tax Act, 2025 s. 3(1)-(2) & s. 536(3)",
                "summary": "Replaces dual 'previous year' / 'assessment year' terminology with unified 'tax year' (12-month financial year starting 1st April). Pre-2026-04-01 references construed as corresponding 1961 'previous year' under s. 536(3).",
                "s3_excerpt": _txt("ITA2025/S3/SS1", 260),
                "s536_3_excerpt": _txt("ITA2025/S536/SS3", 260),
            },
            "finance_act_2026_post_assent_changes": {
                "footnotes_33_to_36": "Finance Act, 2026 (4 of 2026) w.e.f. 2026-04-01 substituted s. 536(2) opening words (fn 33), s. 536(2)(g) refund/default interest rate harmonization (fn 34), s. 536(2)(h) condition-breach clawback timing (fn 35), and s. 536(2)(l)(i)-(ii) MAT/AMT credit continuity referencing s. 206(3)-(4) (fn 36).",
            },
            "where_1961_act_remains_applicable_post_2026_04_01": [
                "All assessments, reassessments (ss. 147/148/148A), rectifications, revisions for PY/tax years beginning before 2026-04-01 [s. 536(2)(c)]",
                "Penalty proceedings for pre-2026-04-01 tax years [s. 536(2)(d)]",
                "Proceedings pending before any authority, ITAT, or court on 2026-04-01 [s. 536(2)(e)]",
                "Appeals/applications within unexpired 1961 limitation (without reviving expired limitation) [s. 536(2)(b),(c),(e),(k)]",
                "Refund/default interest rules for pre-2026-04-01 proceedings (at modified 2025 Act rate post-modification) [s. 536(2)(g)]",
                "Collection & recovery of 1961 Act demands alongside 2025 recovery machinery [s. 536(2)(i)]",
                "Searches u/s 132 or requisitions u/s 132A initiated prior to 2026-04-01 [s. 536(2)(v)]",
                "Schedule II Sl. No. 17, Schedule III Sl. No. 39, Schedule IV Sl. No. 14 legacy incorporating cross-references to 1961 s. 10 clauses",
                "Pre-1962 transitional legacy parallel: 1961 s. 297 (Indian Income-tax Act, 1922 repeal & savings)",
            ],
        },
        "s536_clause_by_clause_verification": verified_clauses,
        "s536_2_m_loss_table_rows": table_rows_536,
        "cbdt_transition_faqs": {
            "source_file": "sources/faqs_transition_536.txt",
            "reference": "CBDT TPL OM F. No. 370149/107/2026-TPL",
            "question_count": len(faq_questions),
            "questions": faq_questions,
        },
    }
    out_path = os.path.join(audit_dir, "applicability_repeal_savings.json")
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=2, ensure_ascii=False)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="Build Phase 5 & Phase 6 official investigation reports.")
    ap.add_argument("--db", default=DEFAULT_SQLITE_PATH)
    ap.add_argument("--sources", default=DEFAULT_SOURCES_DIR)
    ap.add_argument("--map", default=DEFAULT_MAP_PATH)
    ap.add_argument("--audit-dir", default=DEFAULT_AUDIT_DIR)
    ap.add_argument("--mode", choices=["all", "refresh-manifest-and-536", "phase4-conflicts", "phase5-6"], default="all")
    args = ap.parse_args()

    sm = build_source_manifest(db_path=args.db, sources_dir=args.sources, map_path=args.map, audit_dir=args.audit_dir)
    ar = build_applicability_repeal_savings(audit_dir=args.audit_dir, sources_dir=args.sources)
    summary = {
        "source_manifest_count": sm["source_count"],
        "s536_clauses_verified": sum(1 for x in ar["s536_clause_by_clause_verification"] if x["present_in_inventory"]),
        "s536_clauses_total": len(ar["s536_clause_by_clause_verification"]),
        "s536_table_rows_present": sum(1 for x in ar["s536_2_m_loss_table_rows"] if x["present_in_inventory"]),
        "faq_questions_indexed": ar["cbdt_transition_faqs"]["question_count"],
    }
    if args.mode in ("phase4-conflicts",):
        cr = build_conflict_review(map_path=args.map, audit_dir=args.audit_dir)
        summary.update({
            "conflicts_investigated": cr["total_conflicts_investigated"],
            "conflicts_resolved_in_map": cr["conflicts_resolved_in_final_map"],
            "conflicts_reverified_against_post_phase3_map": cr["conflicts_reverified_against_post_phase3_map"],
            "conflicts_unresolved_or_pending": cr["conflicts_unresolved_or_pending_official_sync"],
            "conflicts_by_classification": cr["counts_by_classification"],
        })
    if args.mode in ("all", "phase5-6"):
        hr = build_high_risk_pair_review(map_path=args.map, db_path=args.db, sources_dir=args.sources, audit_dir=args.audit_dir)
        ur = build_unconfirmed_review(map_path=args.map, db_path=args.db, sources_dir=args.sources, audit_dir=args.audit_dir)
        cr = build_conflict_review(map_path=args.map, audit_dir=args.audit_dir)
        summary.update({
            "unconfirmed_43_reviewed": ur["total_baseline_unconfirmed"],
            "unconfirmed_43_verified_post_repair": ur["post_repair_verified_resolved_count"],
            "conflicts_investigated": cr["total_conflicts_investigated"],
            "conflicts_resolved_in_map": cr["conflicts_resolved_in_final_map"],
            "conflicts_unresolved_or_pending": cr["conflicts_unresolved_or_pending_official_sync"],
            "conflicts_by_classification": cr["counts_by_classification"],
            "high_risk_14_verdicts": hr["verdict_counts"],
            "high_risk_map_edits": hr["map_edits_applied"],
        })
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
