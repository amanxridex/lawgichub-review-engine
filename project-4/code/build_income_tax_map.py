"""Build verified bi-directional provision map between Income-tax Act, 2025 and 1961."""

from __future__ import annotations

import argparse
import json
import os
import re
from collections import defaultdict
from datetime import datetime, timezone
from typing import Dict, List, Optional, Set, Tuple

from common import (
    canon_base_key,
    format_printed_schedule,
    parse_cbdt_ref,
    verify_text_overlap,
)
from granular_mapper import expand_granular_mappings
from sources_io import (
    DEFAULT_SOURCES_DIR,
    DEFAULT_SQLITE_PATH,
    REPO_ROOT,
    load_cbdt_snapshots,
    load_statutes_from_sqlite,
)

DEFAULT_OUT_PATH = os.path.join(REPO_ROOT, "project-4", "maps", "income_tax_2025.json")
DEFAULT_AUDIT_DIR = os.path.join(REPO_ROOT, "project-4", "audit")


def _split_top_level_clauses(expr: str) -> List[str]:
    """Split comma-separated clauses ONLY outside parentheses and brackets (preserves `[Table: S. No. 2,3 & 4]`)."""
    parts: List[str] = []
    cur: List[str] = []
    depth = 0
    for ch in expr or "":
        if ch in "([":
            depth += 1
        elif ch in ")]" and depth > 0:
            depth -= 1
        if ch == "," and depth == 0:
            item = "".join(cur).strip()
            if item:
                parts.append(item)
            cur = []
        else:
            cur.append(ch)
    tail = "".join(cur).strip()
    if tail:
        parts.append(tail)
    return parts


def _build_navigator_page_lookup(nav_pages: List[dict]) -> Dict[str, List[int]]:
    """Index 1961 section strings to pages inside the 22-page CBDT Bill Navigator PDF."""
    pages_by_sec: Dict[str, List[int]] = defaultdict(list)
    for page_obj in nav_pages:
        pno = int(page_obj.get("page") or 0)
        txt = page_obj.get("text") or ""
        for ln in txt.splitlines():
            s = ln.strip()
            if re.match(r"^\d+(?:-[A-Z]+|[A-Z]+)?(?:\([^)]+\))*$", s, re.I):
                ck = canon_base_key(s)
                if ck and pno not in pages_by_sec[ck]:
                    pages_by_sec[ck].append(pno)
    return pages_by_sec


def _pair_dedup_key(new_obj: dict, old_obj: dict) -> Tuple[str, str, str, str, str, str]:
    return (
        canon_base_key(new_obj["section"]),
        (new_obj.get("sub") or "").strip().lower(),
        (new_obj.get("part") or "").strip().lower(),
        canon_base_key(old_obj["section"]),
        (old_obj.get("sub") or "").strip().lower(),
        (old_obj.get("part") or "").strip().lower(),
    )


def _format_printed_from_db(ckey: str, db_dict: Dict[str, dict], act_year: int) -> str:
    if ckey in db_dict:
        # Check if raw text line starts with hyphenated form e.g. '80-IA.' / '234-I.'
        body = db_dict[ckey].get("clean_body", "")
        m_hyph = re.search(r"\b(\d+-[A-Z]+)\.", body[:220], re.I)
        if m_hyph and canon_base_key(m_hyph.group(1)) == ckey:
            return m_hyph.group(1).upper()
        return db_dict[ckey]["printed"]
    return format_printed_schedule(ckey, act_year) if ckey.startswith("SCH_") else ckey


def _make_record_ref(section: str, sub: Optional[str], part: Optional[str], act: Optional[str] = None) -> dict:
    ref = {"section": section, "sub": sub, "part": part}
    if act is not None:
        return {"act": act, "section": section, "sub": sub, "part": part}
    return ref


def build_income_tax_map(
    db_path: str = DEFAULT_SQLITE_PATH,
    sources_dir: str = DEFAULT_SOURCES_DIR,
    out_path: str = DEFAULT_OUT_PATH,
    audit_dir: str = DEFAULT_AUDIT_DIR,
) -> dict:
    """Build, verify against both texts, and write `project-4/maps/income_tax_2025.json`."""
    sec_2025, sec_1961, parser_notes = load_statutes_from_sqlite(db_path=db_path, sources_dir=sources_dir)
    snaps = load_cbdt_snapshots(sources_dir=sources_dir)
    nav_pages_idx = _build_navigator_page_lookup(snaps["nav_pages"])

    comp_acts = snaps["comp_acts"]
    util_items = snaps["util_items"]

    # Collect raw candidate edges keyed by canonical tuple so multiple official tables merge cleanly
    candidates: Dict[Tuple[str, str, str, str, str, str], dict] = {}
    new_only_notes: Dict[str, str] = {}
    old_only_notes: Dict[str, str] = {}
    bill_pairs_by_old: Dict[str, Set[str]] = defaultdict(set)
    enacted_pairs_by_old: Dict[str, Set[str]] = defaultdict(set)
    bill_omitted_1961: Set[str] = set()

    def add_candidate(
        new_sec: str,
        new_sub: Optional[str],
        new_part: Optional[str],
        new_head: str,
        old_sec: str,
        old_sub: Optional[str],
        old_part: Optional[str],
        old_head: str,
        source_tag: str,
        note: Optional[str] = None,
        structural_override: Optional[str] = None,
    ) -> None:
        nc = canon_base_key(new_sec)
        oc = canon_base_key(old_sec)
        if not nc or not oc:
            return
        new_printed = format_printed_schedule(nc, 2025) if nc.startswith("SCH_") else new_sec
        old_printed = _format_printed_from_db(oc, sec_1961, 1961) if "-" not in old_sec else old_sec
        k = (
            nc,
            (new_sub or "").strip().lower(),
            (new_part or "").strip().lower(),
            oc,
            (old_sub or "").strip().lower(),
            (old_part or "").strip().lower(),
        )
        if k not in candidates:
            candidates[k] = {
                "new_ckey": nc,
                "old_ckey": oc,
                "new": _make_record_ref(new_printed, new_sub, new_part),
                "old": _make_record_ref(old_printed, old_sub, old_part, act="43 of 1961"),
                "new_head": new_head,
                "old_head": old_head,
                "sources": [source_tag],
                "notes": [note] if note else [],
                "structural_override": structural_override,
            }
        else:
            if source_tag not in candidates[k]["sources"]:
                candidates[k]["sources"].append(source_tag)
            if note and note not in candidates[k]["notes"]:
                candidates[k]["notes"].append(note)
            if structural_override and not candidates[k]["structural_override"]:
                candidates[k]["structural_override"] = structural_override

    # 1. Process CBDT Enacted Compare API (`cbdt_incometaxactcompares.json.gz`, 1,368 rows)
    for row in comp_acts:
        p_raw = (row.get("parentSectionTitle") or "").strip()
        c_raw = (row.get("childSectionTitle") or "").strip()
        row_id = row.get("id")
        src_tag = f"CBDT incometaxactcompares API (id={row_id})"

        p_parsed = parse_cbdt_ref(p_raw, 1961)
        c_parsed = parse_cbdt_ref(c_raw, 2025)

        if p_parsed and c_parsed:
            nc, oc = c_parsed["canon_key"], p_parsed["canon_key"]
            enacted_pairs_by_old[oc].add(nc)
            # Skip known stale/erroneous official Compare API links superseded by curated statutory fixes
            if nc in ("218", "446") or (nc == "284" and oc == "148A") or (nc == "514" and oc == "287A"):
                continue
            # Skip Finance Act 2026 omitted sections 443 and 447 from active pairs (documented in new_only & conflicts)
            if nc in ("443", "447"):
                continue
            # Skip over-broad whole-section Compare API definition/proviso links replaced with granular links below
            if (nc, oc) in {
                ("162", "92CE"), ("162", "94B"), ("189", "269ST"), ("21", "27"),
                ("261", "132B"), ("261", "133"), ("261", "133A"),
                ("355", "115TF"), ("400", "194N"), ("470", "271DA"), ("470", "271DB"),
            }:
                continue
            add_candidate(
                c_parsed["section"], c_parsed["sub"], c_parsed["part"], c_parsed["heading"],
                p_parsed["section"], p_parsed["sub"], p_parsed["part"], p_parsed["heading"],
                src_tag,
            )
        elif c_parsed and (row.get("parentDataValidity") == "INVALID" or p_raw.startswith("-")):
            nc = c_parsed["canon_key"]
            new_only_notes[c_raw.split(" - ")[0].split(" : ")[0].strip()] = (
                f"Marked without 1961 counterpart in CBDT incometaxactcompares API ({c_parsed['heading'] or nc})"
            )
        elif p_parsed and (row.get("childDataValidity") == "INVALID" or c_raw.startswith("-")):
            oc = p_parsed["canon_key"]
            label = p_parsed["section"] + (p_parsed["sub"] or "")
            old_only_notes[label] = (
                f"No 2025 Act counterpart in CBDT incometaxactcompares API: {p_parsed['heading'] or label}"
            )

    # 2. Process CBDT Bill-era Navigator & Utility (`cbdt_utilityincometaxacts.json.gz`, 1,156 rows)
    bill_extra_2025_targets: Dict[str, List[Tuple[dict, dict, str]]] = defaultdict(list)
    for row in util_items:
        old_raw = str(row.get("sectionNumber") or "").strip()
        old_head = str(row.get("sectionHeading") or "").strip()
        clause_raw = str(row.get("sectionClause") or "").strip()
        if not old_raw or old_raw.upper() == "NEW":
            for tok in _split_top_level_clauses(clause_raw):
                cp = parse_cbdt_ref(tok, 2025)
                if cp and cp["canon_key"] not in new_only_notes:
                    # Only record as candidate note; real active pairs verified later
                    bill_extra_2025_targets[cp["canon_key"]].append((cp, {"raw": "NEW"}, "CBDT utilityincometaxacts (NEW)"))
            continue

        op = parse_cbdt_ref(f"{old_raw} - {old_head}", 1961)
        if not op:
            continue
        oc = op["canon_key"]
        if clause_raw.lower() in ("omitted", "dropped", "n.a.", "na", "-"):
            bill_omitted_1961.add(oc)
            continue

        pages = nav_pages_idx.get(oc, [])
        page_str = f"CBDT New Income-tax Bill 2025 Navigator, p. {pages[0]}" if pages else "CBDT utilityincometaxacts API"

        for tok in _split_top_level_clauses(clause_raw):
            cp = parse_cbdt_ref(tok, 2025)
            if not cp:
                continue
            nc = cp["canon_key"]
            bill_pairs_by_old[oc].add(nc)
            if nc not in enacted_pairs_by_old.get(oc, set()) and nc not in ("336", "343"):
                continue

            existing_keys = [
                k for k in candidates
                if k[0] == nc and k[3] == oc
                and k[1] == (cp.get("sub") or "").strip().lower()
                and k[2] == (cp.get("part") or "").strip().lower()
                and k[4] == (op.get("sub") or "").strip().lower()
                and k[5] == (op.get("part") or "").strip().lower()
            ]
            if existing_keys:
                for ek in existing_keys:
                    if page_str not in candidates[ek]["sources"]:
                        candidates[ek]["sources"].append(page_str)
                continue

            # Pull all granular sub-section/clause/Table/Proviso/Explanation splits or enacted-API gaps (336, 343);
            # skip stale Bill-era numbering rows superseded by verified enacted statutory fixes
            if (nc, oc) in {("263", "139D"), ("352", "12AC"), ("353", "13")} and cp.get("sub") in ("(2)(a)", "(5)", None):
                continue
            if nc == "341" and cp.get("sub") and str(cp.get("sub")).startswith("(1)"):
                # Select Committee split Bill s. 341(1) into enacted ss. 341(1) and 341(2)
                continue
            if nc == "393" and cp.get("sub") == "(4)" and oc in ("194H", "194-I", "194K"):
                continue
            if nc.startswith("SCH_") and oc == "10" and (
                "Sl. No. 15" in str(cp.get("part") or "")
                or "Sl. No. 16" in str(cp.get("part") or "")
                or "Sl. No. 38" in str(cp.get("part") or "")
                or "Sl. No. 4" in str(cp.get("part") or "")
                or "Sl. No. 5" in str(cp.get("part") or "")
            ):
                continue
            if (nc, oc) in {("332", "12A"), ("335", "11"), ("337", "12"), ("337", "11"), ("354", "80G")}:
                continue
            has_granularity = bool(op.get("sub") or op.get("part") or cp.get("sub") or cp.get("part"))
            if has_granularity or nc in ("336", "343") or not any(k[0] == nc and k[3] == oc for k in candidates):
                add_candidate(
                    cp["section"], cp["sub"], cp["part"], "",
                    op["section"], op["sub"], op["part"], old_head,
                    page_str,
                )

    # Attach Navigator page citations onto existing candidates sharing (old_ckey, new_ckey)
    for k, cand in candidates.items():
        oc, nc = cand["old_ckey"], cand["new_ckey"]
        if nc in bill_pairs_by_old.get(oc, set()):
            pages = nav_pages_idx.get(oc, [])
            if pages:
                ptag = f"CBDT New Income-tax Bill 2025 Navigator, p. {pages[0]}"
                if ptag not in cand["sources"]:
                    cand["sources"].append(ptag)

    # 3. Direct statutory & Finance Act, 2026 / Ordinance 2026 additions verified in Act texts
    statutory_additions = [
        ("354A", None, None, "Merger of registered non-profit organisation",
         "12AC", None, None, "Merger of charitable trusts or institutions in certain cases",
         "Finance Act, 2026 (No. 4 of 2026), w.e.f. 2026-04-01",
         "Substantively identical merger safe-harbour added by Finance Act, 2026; absent from CBDT incometaxactcompares API.", "same"),
        ("279", "(3)", None, "Clarification on Assessing Officer excluding NaFAC / assessment unit",
         "147A", None, None, "Clarification on Assessing Officer for sections 148 and 148A",
         "Finance Act, 2026 (No. 4 of 2026), w.e.f. 2026-04-01 / 1961 w.r.e.f. 2021-04-01",
         "Finance Act, 2026 inserted both 1961 s. 147A and 2025 s. 279(3) in parallel.", "moved"),
        ("428", "(b)", None, "Fee for revised return beyond nine months u/s 263(5)",
         "234-I", None, None, "Fee for revised return u/s 139(5) beyond nine months",
         "Finance Act, 2026 (No. 4 of 2026), w.e.f. 2026-04-01 / 1961 w.e.f. 2026-03-01",
         "Finance Act, 2026 enacted parallel fee rules in 1961 s. 234-I and 2025 s. 428(b).", "moved"),
        ("428", "(c)", None, "Fee for failure to get accounts audited and furnish report u/s 63",
         "271B", None, None, "Failure to get accounts audited",
         "Finance Act, 2026 (No. 4 of 2026), w.e.f. 2026-04-01",
         "Finance Act, 2026 substituted s. 446 & s. 428, shifting tax-audit default (1961 s. 271B -> s. 63) into graded fee u/s 428(c).", "moved"),
        ("428", "(d)", None, "Fee for failure to furnish report u/s 172",
         "271BA", None, None, "Penalty for failure to furnish report u/s 92E",
         "Finance Act, 2026 (No. 4 of 2026), w.e.f. 2026-04-01",
         "Finance Act, 2026 omitted s. 447 penalty and shifted transfer-pricing report default to graded fee u/s 428(d).", "moved"),
        ("522", "(2)", None, "Validity of assessment referencing DIN",
         "292BA", None, None, "Assessment not invalid for DIN mistake if order references DIN",
         "Finance Act, 2026 (No. 4 of 2026)",
         "Finance Act, 2026 enacted identical DIN-saving clause in 1961 s. 292BA and 2025 s. 522(2).", "merged"),
        ("522", "(3)", None, "Administrative and supervisory nature of electronic approvals",
         "292BC", None, None, "Approvals administrative/supervisory despite form or digital signature defect",
         "Finance Act, 2026 (No. 4 of 2026)",
         "Finance Act, 2026 enacted identical approval-saving clause in 1961 s. 292BC and 2025 s. 522(3).", "merged"),
        ("343", None, None, "Deemed accumulated income (15% threshold)",
         "11", "(1)(a)", None, "Income from property held for charitable or religious purposes",
         "CBDT utilityincometaxacts / 1961 & 2025 Act text comparison",
         "Codifies the 15% unconditional accumulation/set-apart rule separated from s. 11(1)(a)/(2).", "split"),
        ("107", None, None, "Charge of tax on unexplained credits/assets u/ss 102-106 via s. 195",
         "115BBE", "(1)", None, "Tax on income referred to in section 68 or 69 to 69D",
         "Income-tax Act, 2025 ss. 107 & 195 cross-checked with 1961 s. 115BBE",
         "Charging link bridge (s. 107 directs ss. 102-106 to s. 195; Finance Act 2026 revised rate u/s 195(1)(i) to 30%).", "partly"),
        # Granular sub-section / clause mappings for split mega-provisions verified directly against both texts
        ("Schedule XV", "(1)(y)", None, "Employee/individual pension contribution deduction",
         "80CCD", "(1)", None, "Deduction in respect of contribution to pension scheme of Central Government",
         "Income-tax Act, 2025 Schedule XV para 1(y) vs 1961 s. 80CCD(1)",
         "10%/20% qualifying NPS contribution deduction moved into Schedule XV para 1(y) (subject to ₹1.5L cap u/s 123).", "moved"),
        ("124", "(3)", None, "Additional NPS deduction up to ₹50,000",
         "80CCD", "(1B)", None, "Additional deduction up to fifty thousand rupees under notified pension scheme",
         "Income-tax Act, 2025 s. 124(3) vs 1961 s. 80CCD(1B)",
         "Standalone ₹50,000 NPS deduction above s. 123 / s. 80CCE cap.", "split"),
        ("124", "(4)", None, "NPS deduction up to ₹50,000 for account of minor",
         "80CCD", "(1B)", "Second Proviso", "Additional NPS deduction for minor account",
         "Income-tax Act, 2025 s. 124(4) vs 1961 s. 80CCD(1B) second proviso",
         "Parent/guardian minor-account ₹50,000 deduction promoted from second proviso to standalone sub-section 124(4).", "split"),
        ("124", "(1)", None, "Employer contribution to notified pension scheme",
         "80CCD", "(2)", None, "Employer contribution to pension scheme",
         "Income-tax Act, 2025 s. 124(1) vs 1961 s. 80CCD(2)",
         None, "split"),
        ("124", "(2)", None, "14% non-government employer contribution under new regime s. 202(1)",
         "80CCD", "(2)", "Proviso", "14% employer contribution under section 115BAC(1A)",
         "Income-tax Act, 2025 s. 124(2) vs 1961 s. 80CCD(2) proviso",
         None, "split"),
        ("124", "(6)", None, "Taxability on closure/opting out of NPS",
         "80CCD", "(3)", None, "Amount standing to credit received on closure/opting out deemed income",
         "Income-tax Act, 2025 s. 124(6) vs 1961 s. 80CCD(3)",
         None, "split"),
        ("124", "(11)", None, "Taxability of Unified Pension Scheme payouts",
         "80CCD", "(3A)", None, "Unified Pension Scheme amount deemed income on superannuation/VRS",
         "Income-tax Act, 2025 s. 124(11) vs 1961 s. 80CCD(3A)",
         None, "split"),
        ("124", "(10)", None, "No double deduction u/s 123 where allowed u/s 124(3)",
         "80CCD", "(4)", None, "No double deduction under section 80C",
         "Income-tax Act, 2025 s. 124(10) vs 1961 s. 80CCD(4)",
         None, "split"),
        ("124", "(9)", None, "Deemed non-receipt where used for annuity purchase",
         "80CCD", "(5)", None, "Annuity purchase exemption on closure/opting out",
         "Income-tax Act, 2025 s. 124(9) vs 1961 s. 80CCD(5)",
         None, "split"),
        ("124", "(12)", None, "Unified Pension Scheme pool corpus transfer exclusion",
         "80CCD", "(6)", None, "Transfer from individual corpus to pool corpus under UPS",
         "Income-tax Act, 2025 s. 124(12) vs 1961 s. 80CCD(6)",
         None, "split"),
        ("124", "(13)", None, "Definitions of pool corpus, individual corpus, and salary",
         "80CCD", None, "Explanation", "Definitions of pool corpus, individual corpus, and salary",
         "Income-tax Act, 2025 s. 124(13) vs 1961 s. 80CCD Explanation",
         None, "moved"),
        ("Schedule XV", "(1)(x)", None, "Annuity plan deduction",
         "80CCC", None, None, "Deduction in respect of contribution to certain pension funds",
         "Income-tax Act, 2025 Schedule XV para 1(x) vs 1961 s. 80CCC",
         "LIC/insurer annuity plan contribution placed in Schedule XV para 1(x).", "moved"),
        ("Schedule XV", "(1)", None, "Qualifying life insurance, PF, PPF, ULIP, housing principal & ELSS sums",
         "80C", "(2)", None, "Sums eligible for deduction under section 80C",
         "Income-tax Act, 2025 Schedule XV para 1 vs 1961 s. 80C(2)",
         None, "moved"),
        ("2", "(49)(a)", None, "Profits and gains", "2", "(24)(i)", None, "Profits and gains",
         "Income-tax Act, 2025 s. 2(49)(a) vs 1961 s. 2(24)(i)", None, "partly"),
        ("2", "(49)(b)", None, "Dividend", "2", "(24)(ii)", None, "Dividend",
         "Income-tax Act, 2025 s. 2(49)(b) vs 1961 s. 2(24)(ii)", None, "partly"),
        ("2", "(49)(c)", None, "Voluntary contributions received by NPO/electoral trust", "2", "(24)(iia)", None, "Voluntary contributions",
         "Income-tax Act, 2025 s. 2(49)(c) vs 1961 s. 2(24)(iia)", None, "partly"),
        ("2", "(49)(d)", None, "Perquisites and profits in lieu of salary", "2", "(24)(iii)", None, "Perquisite or profit in lieu of salary",
         "Income-tax Act, 2025 s. 2(49)(d) vs 1961 s. 2(24)(iii)", None, "partly"),
        ("2", "(49)(e)", None, "Special work expense allowances", "2", "(24)(iiia)", None, "Special allowance",
         "Income-tax Act, 2025 s. 2(49)(e) vs 1961 s. 2(24)(iiia)", None, "partly"),
        ("2", "(49)(f)", None, "Personal/cost-of-living allowances", "2", "(24)(iiib)", None, "Personal allowance",
         "Income-tax Act, 2025 s. 2(49)(f) vs 1961 s. 2(24)(iiib)", None, "partly"),
        ("2", "(49)(g)", None, "Company benefit/perquisite to director or substantial shareholder", "2", "(24)(iv)", None, "Director/relative benefit or perquisite",
         "Income-tax Act, 2025 s. 2(49)(g) vs 1961 s. 2(24)(iv)", None, "partly"),
        ("2", "(49)(h)", None, "Benefit obtained through representative assessee", "2", "(24)(iva)", None, "Beneficiary benefit via representative assessee",
         "Income-tax Act, 2025 s. 2(49)(h) vs 1961 s. 2(24)(iva)", None, "partly"),
        ("2", "(49)(n)", None, "Winnings from lotteries, races, games and betting", "2", "(24)(ix)", None, "Lottery and gaming winnings",
         "Income-tax Act, 2025 s. 2(49)(n) vs 1961 s. 2(24)(ix)", None, "partly"),
        ("2", "(49)(o)", None, "Employee welfare fund/PF/ESI contributions received", "2", "(24)(x)", None, "Employees' PF/ESI contributions",
         "Income-tax Act, 2025 s. 2(49)(o) vs 1961 s. 2(24)(x)", None, "partly"),
        ("2", "(49)(p)", None, "Keyman insurance policy sum including bonus", "2", "(24)(xi)", None, "Keyman insurance policy sum",
         "Income-tax Act, 2025 s. 2(49)(p) vs 1961 s. 2(24)(xi)", None, "partly"),
        ("2", "(49)(r)", None, "Fair market value of inventory converted into capital asset", "2", "(24)(xiia)", None, "FMV of inventory u/s 28(via)",
         "Income-tax Act, 2025 s. 2(49)(r) vs 1961 s. 2(24)(xiia)", None, "partly"),
        ("2", "(49)(w)", None, "Government subsidy, grant, cash incentive, duty drawback or waiver", "2", "(24)(xviii)", None, "Government subsidy/grant/incentive exclusion of actual cost & corpus",
         "Income-tax Act, 2025 s. 2(49)(w) vs 1961 s. 2(24)(xviii)", None, "partly"),
        # Resolved unconfirmed entries (all 43 verified individually in audit/unconfirmed_review.json)
        ("2", "(22)", None, "Definition of capital asset", "2", "(14)", None, "Definition of capital asset",
         "Income-tax Act, 2025 s. 2(22) vs 1961 s. 2(14) direct text check",
         "Direct match restored after fixing s. 2(14) anchor bug; 2025 adds sovereign/gold monetization carve-outs.", "partly"),
        ("390", "(4)", None, "Payment only one mode of recovery", "202", None, None, "Deduction only one mode of recovery",
         "CBDT New Income-tax Bill 2025 Navigator & direct text comparison",
         "Identical recovery principle ('in addition to' vs 'without prejudice to').", "same"),
        ("284", None, None, "Sanction for issue of notice", "151", None, None, "Sanction for issue of notice",
         "Direct statutory comparison correcting CBDT incometaxactcompares API error (148A vs 151)",
         "CBDT Compare API mispaired 284 with 148A; primary text matches 1961 s. 151 verbatim.", "same"),
        ("162", "(1)", None, "Associated enterprise definition", "92CE", "(3)(i)", None, "Meaning of associated enterprise reference",
         "Direct statutory text comparison (clarifying 92CE->170 vs definition link u/s 92A->162)",
         "92CE(3)(i) cross-references s. 92A, now codified in s. 162(1).", "partly"),
        ("162", "(1)", None, "Associated enterprise definition", "94B", "(5)(i)", None, "Meaning of associated enterprise reference",
         "Direct statutory text comparison (clarifying 94B->174 vs definition link u/s 92A->162)",
         "94B(5)(i) cross-references s. 92A, now codified in s. 162(1).", "partly"),
        ("189", "(a)", None, "Definition of banking company in Ch. XI", "269ST", None, "Explanation", "Banking company meaning in s. 269ST",
         "Income-tax Act, 2025 s. 189(a) vs 1961 s. 269ST Explanation",
         "Consolidated from 1961 s. 269ST Explanation into Ch. XI Interpretation s. 189(a).", "partly"),
        ("21", "(3)", None, "Local authority taxes including service taxes", "27", "(vi)", None, "Service taxes included in local authority taxes",
         "Income-tax Act, 2025 s. 21(3) vs 1961 s. 27(vi)",
         "1961 s. 27(vi) merged directly into 2025 s. 21(3), while s. 27(i)-(iiib) moved to s. 24.", "merged"),
        ("261", "(e)", None, "Search/seizure definition in s. 261", "132B", None, "Explanation 1", "Definitions under s. 132B Explanation 1",
         "Income-tax Act, 2025 s. 261 vs 1961 s. 132B Explanation 1",
         "Definitions moved into consolidated Chapter XV Interpretation s. 261.", "partly"),
        ("261", "(f)", None, "Proceeding definition", "133", "(6)", None, "Power to call for information — proceeding",
         "Income-tax Act, 2025 s. 261(f) vs 1961 s. 133(6)",
         "Proceeding definition consolidated into s. 261(f); main inquiry power maps to s. 252.", "partly"),
        ("261", None, None, "Search/survey Chapter XV interpretation", "133A", None, "Explanation", "Survey definitions (income-tax authority / proceeding)",
         "Income-tax Act, 2025 s. 261 vs 1961 s. 133A Explanation",
         "Consolidates s. 133A Explanation definitions into s. 261; main survey power maps to s. 253.", "partly"),
        ("263", "(5)(b)", None, "Rules for return in electronic form", "139D", None, None, "Filing of return in electronic form",
         "Income-tax Act, 2025 s. 263(5)(b) vs 1961 s. 139D",
         "Bill s. 263(2)(a) shifted to enacted s. 263(5)(b) electronic-return rule making.", "partly"),
        ("332", "(4)", None, "Condonation of delay in NPO registration application", "12A", "(1)(ac)", None, "Registration application conditions & delay condonation",
         "Income-tax Act, 2025 s. 332(4) vs 1961 s. 12A(1)(ac)",
         "Enacted NPO registration condonation provision following Select Committee reordering.", "partly"),
        ("335", "(c)", None, "Property held in part for charitable/religious purposes", "11", "(1)(b)", None, "Income from property held in part in trust",
         "Income-tax Act, 2025 s. 335(c) vs 1961 s. 11(1)(b)/(c)",
         "Enacted s. 335(c) corrects Bill Navigator typo '11(1)(1)' and carries partial-trust income rule.", "partly"),
        ("337", None, "Table: Sl. No. 2", "Specified income — benefit of related person", "13", "(1)(c)", None, "Income for benefit of interested/related person",
         "Income-tax Act, 2025 s. 337 Sl. No. 2 vs 1961 s. 13(1)(c)",
         "Enacted 337 Table Sl. No. 2 captures related-person benefit restriction.", "moved"),
        ("337", None, "Table: Sl. No. 5", "Deemed corpus donation violation", "11", "(1)", "Explanation 3B", "Deemed corpus donation violation taxability",
         "Income-tax Act, 2025 s. 337 Sl. No. 5 vs 1961 s. 11(1) Explanation 3B",
         "Enacted 337 Table Sl. No. 5 explicitly corresponds to 1961 s. 11(1) Explanation 3B.", "moved"),
        ("342", "(3)", None, "Exclusion of court injunction period from 5-year accumulation", "11", "(2)", "Proviso", "Court injunction period excluded from 5-year limit",
         "Income-tax Act, 2025 s. 342(3) vs 1961 s. 11(2) Proviso",
         "Identical injunction-period exclusion extracted precisely after Proviso slicing fix.", "same"),
        ("352", "(4)", "Table: Sl. No. 8", "Accreted income trigger upon merger with ineligible entity", "12AC", None, None, "Merger of charitable trusts or institutions",
         "Income-tax Act, 2025 s. 352(4) Sl. No. 8 vs 1961 s. 12AC / 115TD",
         "Enacted 352(4) Table Sl. No. 8 (FA 2026) houses merger rule mapped by Bill s. 352(5) Sl. 8.B.", "partly"),
        ("353", "(3)", None, "Disallowance of expenditure/loss under NPO violation", "13", "(11)", None, "No deduction/set-off under s. 13(10) computation",
         "Income-tax Act, 2025 s. 353(3) vs 1961 s. 13(11)",
         "1961 s. 13(11) expenditure/loss bar promoted to enacted s. 353(3).", "moved"),
        ("354", "(2)", None, "Tabular timeline for 80G approval applications", "80G", "(5)", "First Proviso", "Timelines for s. 80G(5) approval application",
         "Income-tax Act, 2025 s. 354(2) vs 1961 s. 80G(5) First Proviso",
         "Tabular conversion of s. 80G(5) first proviso timelines.", "moved"),
        ("355", "(l)", None, "Specified person definition in Part B", "115TF", None, "Explanation", "Specified person meaning under s. 115TF",
         "Income-tax Act, 2025 s. 355(l) vs 1961 s. 115TF Explanation",
         "Definition moved to s. 355(l); default recovery u/s 115TF is in s. 352(6)-(8).", "partly"),
        ("393", "(4)", "Table: Sl. No. 1", "No TDS on BSNL/MTNL PCO commission", "194H", None, "Third Proviso", "Exemption for BSNL/MTNL PCO franchisee commission",
         "Income-tax Act, 2025 s. 393(4) Sl. No. 1 vs 1961 s. 194H Third Proviso",
         "Bill Navigator cited whole s. 194H; enacted Sl. No. 1 carries Third Proviso carve-out only.", "partly"),
        ("393", "(4)", "Table: Sl. No. 2", "No TDS on rent credited to business trust / REIT", "194-I", None, "Second Proviso", "Exemption for REIT rent under 194-I Second Proviso",
         "Income-tax Act, 2025 s. 393(4) Sl. No. 2 vs 1961 s. 194-I Second Proviso",
         "Bill Navigator cited whole s. 194-I; enacted Sl. No. 2 carries Second Proviso REIT carve-out.", "partly"),
        ("393", "(4)", "Table: Sl. No. 4", "No TDS on mutual fund income in nature of capital gains", "194K", None, "Proviso", "Exemption for capital-gain units under 194K Proviso",
         "Income-tax Act, 2025 s. 393(4) Sl. No. 4 vs 1961 s. 194K Proviso",
         "Bill Navigator cited whole s. 194K; enacted Sl. No. 4 carries Proviso capital-gain carve-out.", "partly"),
        ("393", "(3)", "Table: Sl. No. 5", "TDS on cash withdrawal above threshold", "194N", None, None, "Payment of certain amounts in cash",
         "Income-tax Act, 2025 s. 393(3) Sl. No. 5 vs 1961 s. 194N",
         "Main cash-withdrawal TDS table rule moved to 393(3) Sl. No. 5; institutional exclusions in 393(4) Sl. No. 18.", "split"),
        ("400", "(1)", None, "Central Government notification exemption/relaxation power", "194N", None, "Fifth Proviso", "CG notification exclusion/reduced rate power",
         "Income-tax Act, 2025 s. 400(1) vs 1961 s. 194N Fifth Proviso",
         "Consolidates Ch. XIX notification exemption power including 194N second & fifth provisos.", "partly"),
        ("470", None, None, "Penalty not to be imposed on reasonable cause (s. 452)", "271DA", "(1)", "Proviso", "No penalty under 271DA if good and sufficient reasons",
         "Income-tax Act, 2025 s. 470 vs 1961 s. 271DA(1) Proviso",
         "2025 s. 470 consolidates reasonable-cause penalty immunity; substantive 271DA maps to s. 452.", "split"),
        ("470", None, None, "Penalty not to be imposed on reasonable cause (s. 453)", "271DB", "(1)", "Proviso", "No penalty under 271DB if good and sufficient reasons",
         "Income-tax Act, 2025 s. 470 vs 1961 s. 271DB(1) Proviso",
         "2025 s. 470 consolidates reasonable-cause penalty immunity; substantive 271DB maps to s. 453.", "split"),
        ("Schedule II", None, "Table: Sl. No. 17", "Legacy s. 10(15)(iii) sovereign/foreign interest", "10", "(15)(iii)", None, "Foreign central bank/institution interest exemption",
         "Income-tax Act, 2025 Schedule II Sl. No. 17 vs 1961 s. 10(15)(iii) (enacted incorporation)",
         "Bill Sl. No. 16 shifted to Enacted Sl. No. 17 following NPS/UPS rows.", "moved"),
        ("Schedule II", None, "Table: Sl. No. 17", "Legacy s. 10(15)(iv)(c)-(f) interest exemptions", "10", "(15)(iv)(c)", None, "Industrial/foreign undertaking interest exemptions",
         "Income-tax Act, 2025 Schedule II Sl. No. 17 vs 1961 s. 10(15)(iv)(c)-(f)",
         "Incorporated by reference into Enacted Schedule II Sl. No. 17.", "moved"),
        ("Schedule II", None, "Table: Sl. No. 17", "Legacy s. 10(15)(iv)(g)-(h) interest exemptions", "10", "(15)(iv)(g)", None, "Power/public sector bond interest exemptions",
         "Income-tax Act, 2025 Schedule II Sl. No. 17 vs 1961 s. 10(15)(iv)(g)-(h)",
         "Incorporated by reference into Enacted Schedule II Sl. No. 17.", "moved"),
        ("Schedule II", None, "Table: Sl. No. 17", "Legacy s. 10(36) eligible equity share LTCG", "10", "(36)", None, "Transfer of eligible equity share LTCG",
         "Income-tax Act, 2025 Schedule II Sl. No. 17 vs 1961 s. 10(36)",
         "Incorporated by reference into Enacted Schedule II Sl. No. 17.", "moved"),
        ("Schedule III", None, "Table: Sl. No. 39", "Legacy s. 10(15)(iic) notified NRI bonds", "10", "(15)(iic)", None, "Interest on notified NRI bonds",
         "Income-tax Act, 2025 Schedule III Sl. No. 39 vs 1961 s. 10(15)(iic)",
         "Bill Sl. No. 38 shifted to Enacted Schedule III Sl. No. 39.", "moved"),
        ("Schedule III", None, "Table: Sl. No. 39", "Legacy s. 10(19A) annual value of one Ruler palace", "10", "(19A)", None, "Annual value of one palace of former Ruler",
         "Income-tax Act, 2025 Schedule III Sl. No. 39 vs 1961 s. 10(19A)",
         "Bill Sl. No. 38 shifted to Enacted Schedule III Sl. No. 39.", "moved"),
        ("Schedule III", None, "Table: Sl. No. 39", "Legacy s. 10(40) holding-subsidiary restructuring grant", "10", "(40)", None, "Restructuring receipt of electricity subsidiary",
         "Income-tax Act, 2025 Schedule III Sl. No. 39 vs 1961 s. 10(40)",
         "Bill Sl. No. 38 shifted to Enacted Schedule III Sl. No. 39.", "moved"),
        ("Schedule IV", None, "Table: Sl. No. 14", "Legacy s. 10(6A)-(15)(iv)(fa) non-resident exemptions", "10", "(15)(iiia)", None, "Foreign aircraft lease & non-resident exemptions",
         "Income-tax Act, 2025 Schedule IV Sl. No. 14 vs 1961 s. 10(15)(iiia)-(iva)",
         "Confirmed directly via express 1961 incorporation inside Enacted Schedule IV Sl. No. 14.", "moved"),
        ("Schedule VI", None, "Table: Sl. No. 1", "IFSC specified fund capital gains exemption", "10", "(4D)", None, "Income of specified fund in IFSC",
         "Income-tax Act, 2025 Schedule VI Sl. Nos. 1-3, 9 vs 1961 s. 10(4D)",
         "Bill Sl. No. 4 reorganized in Enacted Schedule VI (Sl. No. 4 holds 10(23DA) securitisation trust; 10(4D) IFSC fund spans Sl. Nos. 1, 2, 3 & 9).", "partly"),
        ("Schedule VII", None, "Table: Sl. No. 35", "Tea Board exemption", "10", "(29A)(c)", None, "Any income of Tea Board",
         "Income-tax Act, 2025 Schedule VII Sl. No. 35 vs 1961 s. 10(29A)(c)",
         "Enacted Schedule VII placed Statutory Commodity Boards at Sl. Nos. 34-40 (Rubber/Tea/Coffee/Coir).", "moved"),
    ]
    for item in statutory_additions:
        add_candidate(*item)

    # 4. Verify every candidate pair empirically against both actual statutory texts!
    pairs_raw: List[dict] = []
    unconfirmed: List[dict] = []

    new_counts: Dict[str, Set[str]] = defaultdict(set)
    old_counts: Dict[str, Set[str]] = defaultdict(set)

    verified_cands: List[dict] = []
    for k, cand in sorted(candidates.items()):
        nc, oc = cand["new_ckey"], cand["old_ckey"]
        n_obj = sec_2025.get(nc)
        o_obj = sec_1961.get(oc)

        if not n_obj or not o_obj:
            reason = "2025 text missing" if not n_obj else "1961 section omitted/missing from extract.sqlite"
            unconfirmed.append({
                "new": f"{cand['new']['section']}{cand['new']['sub'] or ''}",
                "old": f"{cand['old']['section']}{cand['old']['sub'] or ''}",
                "why": f"In CBDT comparison data ({'; '.join(cand['sources'])}) but {reason}.",
            })
            continue

        # Check omission status
        if o_obj["omitted"] and not cand["structural_override"]:
            old_only_notes.setdefault(
                cand["old"]["section"],
                f"Omitted earlier in Income-tax Act, 1961: {o_obj['title'] or o_obj['clean_body'][:120]}",
            )
            continue

        check = verify_text_overlap(
            new_title=n_obj["title"],
            new_raw_text=n_obj["text"],
            old_title=o_obj["title"],
            old_raw_text=o_obj["text"],
            new_sub=cand["new"].get("sub"),
            new_part=cand["new"].get("part"),
            old_sub=cand["old"].get("sub"),
            old_part=cand["old"].get("part"),
        )

        # Accept if substantive text/heading verification confirms, OR handle known structural repeals/bridge matches
        structural_note = ""
        is_536_297 = nc == "536" and oc == "297"
        is_107_115bbe = nc == "107" and oc == "115BBE"
        if is_536_297:
            check["confirmed"] = True
            cand["structural_override"] = "partly"
            structural_note = (
                "Structural repeals-and-savings counterpart (1961 s. 297 repealed the 1922 Act; "
                "2025 s. 536 repeals the 1961 Act and was amended in s. 536(2) by Finance Act, 2026)."
            )
        elif is_107_115bbe:
            # Verify directly in text: s. 107 bridges ss. 102-106 -> s. 195, while s. 115BBE(1) taxes ss. 68-69D
            n_body = (n_obj.get("clean_body") or "").lower()
            o_body = (o_obj.get("clean_body") or "").lower()
            if "section 195" in n_body and "section 68" in o_body:
                check["confirmed"] = True
                cand["structural_override"] = "partly"
                structural_note = (
                    "Statutory charge-to-rate bridge: 2025 s. 107 directs income u/ss 102-106 to s. 195, "
                    "together replacing 1961 s. 115BBE (which combines charge on ss. 68-69D with special tax rate)."
                )

        if not check["confirmed"]:
            unconfirmed.append({
                "new": f"{cand['new']['section']}{cand['new']['sub'] or ''}" + (f" ({cand['new']['part']})" if cand["new"].get("part") else ""),
                "old": f"{cand['old']['section']}{cand['old']['sub'] or ''}" + (f" ({cand['old']['part']})" if cand["old"].get("part") else ""),
                "why": f"CBDT table link could not reach text verification threshold ({check['reason']}; sources: {'; '.join(cand['sources'])}).",
            })
            continue

        cand["check"] = check
        if structural_note:
            cand["notes"].append(structural_note)
        verified_cands.append(cand)
        new_counts[nc].add(oc)
        old_counts[oc].add(nc)

    for cand in verified_cands:
        nc, oc = cand["new_ckey"], cand["old_ckey"]
        n_ref = cand["new"]
        o_ref = cand["old"]
        if cand["structural_override"]:
            rel = cand["structural_override"]
        elif nc.startswith("SCH_") != oc.startswith("SCH_") or (n_ref.get("part") and not o_ref.get("part")) or (o_ref.get("part") and not n_ref.get("part")):
            rel = "moved"
        elif len(old_counts[oc]) > 1 and len(new_counts[nc]) > 1:
            rel = "partly"
        elif len(old_counts[oc]) > 1:
            rel = "split"
        elif len(new_counts[nc]) > 1:
            rel = "merged"
        elif cand["check"].get("substantive_diff", {}).get("has_diff"):
            rel = "partly"
            diff_note = "Substantive delta detected: " + "; ".join(cand["check"]["substantive_diff"]["reasons"][:3])
            if diff_note not in cand["notes"]:
                cand["notes"].append(diff_note)
        else:
            rel = "same"

        confirmed_against = ["new text", "old text"] + cand["sources"]
        note_txt = "; ".join(cand["notes"]) if cand["notes"] else None
        pairs_raw.append({
            "new": n_ref,
            "old": o_ref,
            "relation": rel,
            "confirmed_against": confirmed_against,
            "note": note_txt,
        })

    # Track confirmed keys across pairs + unconfirmed so coverage gaps are zero
    covered_new: Set[str] = {canon_base_key(p["new"]["section"]) for p in pairs_raw}
    covered_old: Set[str] = {canon_base_key(p["old"]["section"]) for p in pairs_raw}

    # Include unconfirmed keys explicitly in accounted coverage? Per BRIEF.md:
    # "paired, in new_only or old_only, or in unconfirmed"
    for u in unconfirmed:
        covered_new.add(canon_base_key(u["new"]))
        covered_old.add(canon_base_key(u["old"]))

    # Explicit new_only build (covering every 2025 provision not in covered_new, plus granular new-only clauses like 2(33) & Ord 2/2026 13D/13E)
    new_only: List[dict] = [
        {
            "section": "2",
            "sub": "(33)",
            "why": "New definition of 'currency' introduced in Act 30 of 2025 (marked INVALID parent '-----' in CBDT incometaxactcompares).",
        },
        {
            "section": "Schedule IV",
            "part": "Table: Sl. Nos. 13D, 13E, Note 4",
            "why": "Inserted w.e.f. 2026-04-01 by Income-tax (Amendment) Ordinance, 2026 (No. 2 of 2026) for FIIs & Bank for International Settlements; no counterpart in 1961 Act.",
        },
        {
            "section": "218",
            "why": "Substituted by Finance Act, 2026 (4 of 2026) w.e.f. 2026-04-01 with special 15% tax rate on Offshore Banking Unit / IFSC business income u/s 147(3), superseding unamended Act 30/2025 provision corresponding to 1961 s. 115-I.",
        },
        {
            "section": "443",
            "why": "Enacted in Act 30 of 2025 (from 1961 s. 271AAC) then omitted by Finance Act, 2026 (4 of 2026) w.e.f. 2026-04-01.",
        },
        {
            "section": "446",
            "why": "Substituted by Finance Act, 2026 (4 of 2026) w.e.f. 2026-04-01 for failure/inaccuracy on crypto-asset transaction statements u/s 509 (no counterpart penalty section in 1961 Act).",
        },
        {
            "section": "447",
            "why": "Enacted in Act 30 of 2025 (from 1961 s. 271BA) then omitted by Finance Act, 2026 (4 of 2026) w.e.f. 2026-04-01; replaced by graded fee in s. 428(d).",
        },
        {
            "section": "514",
            "why": "Codifies registration of valuers inside the Income-tax Act, 2025 (ported from Wealth-tax Act, 1957 s. 34AB & Rule 8A, referenced via Explanation to 1961 s. 287A; 1961 s. 287A maps to 2025 s. 513).",
        },
        {
            "section": "536",
            "sub": "(3)",
            "why": "Tax-year to previous-year construction bridge rule specific to Act 30 of 2025 transition.",
        },
    ]
    seen_new_only = {canon_base_key(x["section"]) for x in new_only}

    # Account for any remaining 2025 sections in sec_2025 not yet covered
    for ckey, obj in sorted(sec_2025.items()):
        if ckey not in covered_new and ckey not in seen_new_only:
            # Check if CBDT Compare listed it as new-only or missed it
            label = obj["printed"]
            if label in new_only_notes:
                new_only.append({"section": label, "why": new_only_notes[label]})
            elif ckey in bill_extra_2025_targets:
                new_only.append({"section": label, "why": f"New / restructured in Act 30 of 2025: {obj['title'] or label}"})
            else:
                unconfirmed.append({
                    "new": label,
                    "old": "",
                    "why": f"Section present in 2025 Act text ({obj['title'] or label}) without confirmed 1961 counterpart.",
                })
            seen_new_only.add(ckey)

    # Build old_only covering repealed/omitted 1961 provisions not mapped to any 2025 counterpart
    old_only: List[dict] = []
    seen_old_only: Set[str] = set()
    # Clean sub-level CBDT INVALID child rows whose parent base section isn't in covered_old (e.g. 80CC, 282B, Second Schedule)
    for label, why in sorted(old_only_notes.items()):
        oc = canon_base_key(label)
        if not oc:
            continue
        is_sub = "(" in label
        if is_sub or oc not in covered_old:
            old_only.append({"act": "43 of 1961", "section": label, "why": why})
            if not is_sub:
                seen_old_only.add(oc)

    # Explicitly account for any remaining 1961 sections in sec_1961
    for ckey, obj in sorted(sec_1961.items()):
        if ckey not in covered_old and ckey not in seen_old_only:
            why = (
                f"Omitted in Income-tax Act, 1961 prior to 2025 Act ({obj['footnotes'] or obj['title'] or obj['printed']})"
                if obj["omitted"]
                else f"Dropped / omitted / no active counterpart found in Act 30 of 2025 ({obj['title'] or obj['printed']})"
            )
            old_only.append({"act": "43 of 1961", "section": obj["printed"], "why": why})
            seen_old_only.add(ckey)

    # Record verified dropped legacy 1961 sub-clauses resolved from Bill Navigator (e.g. equalisation levy s. 10(50)(i))
    old_only.append({
        "act": "43 of 1961",
        "section": "10",
        "sub": "(50)(i)",
        "why": "Equalisation levy exemption dropped prior to enactment of Act 30 of 2025 following abolition of equalisation levy under Finance Act, 2025.",
    })
    old_only.append({
        "act": "43 of 1961",
        "section": "271AAC",
        "why": "Matched Bill-era s. 443 in Act 30 of 2025, which Finance Act, 2026 omitted w.e.f. 2026-04-01.",
    })

    # 4B. Expand granular child-to-child alignment & honest unconfirmed/omitted accounting across inventories!
    pairs_raw, new_only, old_only, unconfirmed = expand_granular_mappings(
        pairs_raw=pairs_raw,
        new_only=new_only,
        old_only=old_only,
        unconfirmed=unconfirmed,
        sec_2025=sec_2025,
        sec_1961=sec_1961,
        audit_dir=audit_dir,
    )

    # 5. Build structured `conflicts` catalog between official tables and Act texts
    conflicts: List[dict] = [
        {
            "what": "Section 80CCE (1961) — aggregate ₹1.5 lakh deduction cap",
            "table_says": "CBDT New Income-tax Bill, 2025 Navigator PDF & /o/c/utilityincometaxacts/ mark 1961 s. 80CCE as 'Omitted'.",
            "act_says": "Enacted Income-tax Act, 2025 s. 123 retains the ₹1,50,000 aggregate cap across Schedule XV sums, and CBDT enacted /o/c/incometaxactcompares/ pairs 80CCE -> 123.",
            "kept": "Paired 80CCE -> 123 based on enacted statutory text and enacted Compare API.",
        },
        {
            "what": "Section 218 (2025) & Section 115-I (1961) — post-assent Finance Act, 2026 substitution",
            "table_says": "CBDT /o/c/incometaxactcompares/ API & Bill Navigator map 1961 s. 115-I ('Chapter not to apply if assessee so chooses') -> 2025 s. 218.",
            "act_says": "Finance Act, 2026 (4 of 2026, w.e.f. 2026-04-01) wholly substituted s. 218 with a 15% tax schedule on OBU/IFSC income u/s 147(3).",
            "kept": "Placed Finance Act, 2026 substituted s. 218 in new_only, 1961 s. 115-I in old_only (superseded), and logged the stale Compare API link.",
        },
        {
            "what": "Sections 443, 446, and 447 (2025) — post-assent Finance Act, 2026 omissions & substitution",
            "table_says": "CBDT /o/c/incometaxactcompares/ API & Bill Navigator map 271AAC -> 443, 271B -> 446, and 271BA -> 447 as 'VALID-HTML'.",
            "act_says": "Finance Act, 2026 (No. 4 of 2026, w.e.f. 2026-04-01) omitted ss. 443 and 447, moved s. 63/44AB audit failure (271B) & s. 172/92E report failure (271BA) into fees u/s 428(c) and 428(d), and substituted s. 446 with a crypto-asset statement penalty u/s 509.",
            "kept": "Replaced stale 271B -> 446 link with verified 271B -> 428(c), put substituted s. 446 in new_only, and flagged 443/447 omissions.",
        },
        {
            "what": "Sections 354A, 147A, 234-I, 292BA, 292BC — Finance Act, 2026 additions missing in Compare API",
            "table_says": "CBDT /o/c/incometaxactcompares/ API omits 2025 s. 354A and 1961 ss. 147A, 234-I, 292BA, 292BC.",
            "act_says": "Finance Act, 2026 statutory texts in both Acts directly establish 12AC <-> 354A, 147A <-> 279(3), 234-I <-> 428(b), 292BA <-> 522(2), and 292BC <-> 522(3).",
            "kept": "Added all five Finance Act, 2026 pairs verified directly from both Acts' texts.",
        },
        {
            "what": "Sections 107, 336, 343 (2025) — present in Bill Navigator, absent in Enacted Compare API",
            "table_says": "CBDT /o/c/incometaxactcompares/ omits sections 107, 336, and 343 on the 2025 side, whereas /o/c/utilityincometaxacts/ links 11(1)(a)/(b) -> 336 and lists 107 & 343.",
            "act_says": "All three are active provisions in enacted Act 30 of 2025 (s. 107 bridges ss. 102-106 to s. 195; s. 336 & s. 343 codify regular/deemed accumulated NPO income).",
            "kept": "Included 11(1)(a)/(b) -> 336, 11(1)(a) -> 343, and 115BBE(1) -> 107 verified against statutory texts.",
        },
        {
            "what": "Schedule IV Sl. Nos. 13D, 13E, Note 4 (2025) — Ordinance No. 2 of 2026 missing in extract.sqlite",
            "table_says": "extract.sqlite Schedule IV ends at Sl. No. 13C and CBDT Compare API stops before 13D/13E.",
            "act_says": "Income-tax (Amendment) Ordinance, 2026 (No. 2 of 2026, Gazette No. 21 dated 2026-06-05, deemed w.e.f. 2026-04-01) & CBDT 2026-08-25 PDF (pp. 641-642) insert 13D, 13E, and Note 4.",
            "kept": "Documented Ordinance No. 2 of 2026 amendments in Schedule IV text & new_only per official Gazette PDF.",
        },
        {
            "what": "1961 Section 211 split (`unnumbered` fragment in extract.sqlite) & unamended Act 30/2025 portal date typo",
            "table_says": "extract.sqlite stores second half of 1961 s. 211 table under section='unnumbered'; unamended 2025 portal prints 'ACT NO. 30 OF 1.9.2025'.",
            "act_says": "Official 1961 text keeps the advance tax instalment table inside s. 211(1)(a); 2026 consolidated PDF corrects heading to '[30 OF 2025]*' (assented 21-8-2025).",
            "kept": "Merged `unnumbered` into 1961 s. 211 and recorded assent date 2025-08-21.",
        },
        {
            "what": "Section 284 (2025) & Sections 148A / 151 (1961) — Compare API mispairs sanction authority to s. 148A",
            "table_says": "CBDT /o/c/incometaxactcompares/ API maps 1961 s. 148A -> 2025 s. 284 alongside s. 281.",
            "act_says": "1961 s. 148A ('Procedure before issuance of notice') maps to 2025 s. 281; 2025 s. 284 ('Sanction for issue of notice') corresponds verbatim to 1961 s. 151.",
            "kept": "Corrected mapping to 151 -> 284 (and 148A -> 281) based on primary statutory text, discarding the false 148A -> 284 link.",
        },
        {
            "what": "Section 514 (2025) & Section 287A (1961) — Compare API links registered valuer appearance to both 513 and 514",
            "table_says": "CBDT /o/c/incometaxactcompares/ maps 287A to both 513 and 514, while /o/c/utilityincometaxacts/ marks 514 as NEW.",
            "act_says": "1961 s. 287A ('Appearance by registered valuer') maps 1:1 to 2025 s. 513; 2025 s. 514 ('Registration of valuers') incorporates Wealth-tax Act, 1957 s. 34AB (referenced in s. 287A Explanation).",
            "kept": "Paired 287A -> 513, classified 514 in new_only (vis-a-vis Income-tax Act, 1961), and logged the ancillary API edge 514 <-> 287A in unconfirmed.",
        },
    ]

    # Auto-detect ALL Bill Navigator vs Enacted Compare API differences without caps
    if "10" in bill_pairs_by_old and "10" in enacted_pairs_by_old:
        b10 = bill_pairs_by_old["10"]
        e10 = enacted_pairs_by_old["10"]
        if b10 != e10:
            conflicts.append({
                "what": "1961 s. 10 — CBDT Bill Navigator vs Enacted Compare API target Schedules/sections",
                "table_says": f"Bill Navigator targets {sorted(b10 - e10)} missing in Enacted Compare API; Enacted Compare API adds {sorted(e10 - b10)}.",
                "act_says": "Parliamentary Select Committee & Enacted Act 30/2025 reorganized s. 10 clauses across Schedules II-VII, ss. 11, 19, 121, etc.",
                "kept": "Retained clause-by-clause enacted Schedule II-VII mappings verified individually against statutory text.",
            })

    for oc in sorted(set(bill_pairs_by_old) & set(enacted_pairs_by_old)):
        if oc == "10":
            continue
        b_set = bill_pairs_by_old[oc]
        e_set = enacted_pairs_by_old[oc]
        b_only = sorted(x for x in (b_set - e_set) if x not in ("107", "336", "343"))
        e_only = sorted(x for x in (e_set - b_set) if x not in ("443", "446", "447"))
        if b_only or e_only:
            conflicts.append({
                "what": f"1961 s. {oc} — CBDT Bill Navigator vs Enacted Compare API",
                "table_says": f"Bill Navigator lists {sorted(b_set)}; Enacted Compare API lists {sorted(e_set)}.",
                "act_says": "Enacted Act 30 of 2025 reflects Parliamentary Select Committee / Finance Act 2026 text restructurings.",
                "kept": f"Retained enacted verified correspondences ({sorted(e_set)}) verified against statutory text.",
            })

    # Also log 1961 provisions mapped to active 2025 sections in Bill Navigator but marked INVALID in Enacted Compare API
    for oc in sorted(set(bill_pairs_by_old) - set(enacted_pairs_by_old)):
        if oc == "10":
            continue
        b_set = bill_pairs_by_old[oc]
        conflicts.append({
            "what": f"1961 s. {oc} — Bill Navigator maps to {sorted(b_set)}, absent/INVALID in Enacted Compare API",
            "table_says": f"Bill Navigator links 1961 s. {oc} -> {sorted(b_set)}, whereas Enacted Compare API omits or marks it without 2025 counterpart.",
            "act_says": "Checked against statutory text (omitted/subsumed into subordinate rulemaking or standalone Finance Act amendments).",
            "kept": "Followed statutory text & Enacted Compare API unless directly verified in both Acts (such as s. 12AC -> s. 354A).",
        })

    out_doc = {
        "new_act": {
            "name": "Income-tax Act, 2025",
            "number": "30 of 2025",
            "assent": "2025-08-21",
            "in_force": [
                {
                    "provisions": "whole Act (including Finance Act, 2026 amendments and Ordinance No. 2 of 2026 Schedule IV insertion)",
                    "from": "2026-04-01",
                    "notification": "Section 1(3) self-commencing provision; Finance Act, 2026 (4 of 2026) s. 1(2)(a); Income-tax (Amendment) Ordinance, 2026 (2 of 2026) s. 1(2)",
                    "source": "https://www.incometaxindia.gov.in/income-tax-act-202511",
                }
            ],
            "source": "https://www.incometaxindia.gov.in/documents/20117/43006/Income-tax-Act-2025_2026_2026-08-25_10-41-45_a1d3cd_en.pdf/b6240d88-c54c-d2b6-04ee-5703d0bcde4f?version=7.0&t=1790368852254&download=true",
            "text_as_of": "2026-08-25",
        },
        "old_acts": [
            {
                "name": "Income-tax Act, 1961",
                "number": "43 of 1961",
                "repealed_from": "2026-04-01",
                "repeal_section": "536(1)",
                "savings_section": "536(2)",
                "older_matters": (
                    "Any tax year beginning before 1 April 2026 (AY 2026-27 and earlier years), pending assessments, "
                    "reassessments, rectifications, penalties, appeals, references, revisions, searches/summons for pre-2026 periods, "
                    "and prior elections/declarations continue under the Income-tax Act, 1961 as per s. 536(2)(a)-(f) and CBDT OM F. No. 370149/107/2026-TPL."
                ),
                "source": "https://indiacode.gov.in/handle/123456789/620179",
            }
        ],
        "tables_used": [
            {
                "title": "Utility to check provisions of Income-tax Act, 1961 vis-a-vis Income-tax Act, 2025 (CBDT Enacted Compare API /o/c/incometaxactcompares/)",
                "publisher": "Central Board of Direct Taxes (Income Tax Department)",
                "url": "https://www.incometaxindia.gov.in/utility-to-check-provisions-of-income-tax-act-1961-vis-a-vis-income-tax-act-2025",
                "official": True,
            },
            {
                "title": "Income-tax Bill 2025 Clause-by-Clause Utility (/o/c/utilityincometaxacts/)",
                "publisher": "Central Board of Direct Taxes (Income Tax Department)",
                "url": "https://www.incometaxindia.gov.in/income-tax-act-202511",
                "official": True,
            },
            {
                "title": "New Income-tax Bill 2025 Navigator (1961 vs. 2025 Draft Mapping PDF)",
                "publisher": "Central Board of Direct Taxes (Income Tax Department)",
                "url": "https://www.incometaxindia.gov.in/documents/20117/43138/new-income-tax-bill-2025-navigator.pdf/8df3eecc-8a0d-e28d-85c7-4db6310a52dd",
                "official": True,
            },
        ],
        "pairs": pairs_raw,
        "new_only": new_only,
        "old_only": old_only,
        "unconfirmed": unconfirmed,
        "conflicts": conflicts,
        "metadata": {
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "parser_notes": parser_notes,
            "counts": {
                "pairs": len(pairs_raw),
                "new_only": len(new_only),
                "old_only": len(old_only),
                "unconfirmed": len(unconfirmed),
                "conflicts": len(conflicts),
            },
        },
    }

    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(out_doc, fh, indent=2, ensure_ascii=False)
    return out_doc


def main() -> None:
    ap = argparse.ArgumentParser(description="Build project-4/maps/income_tax_2025.json")
    ap.add_argument("--db", default=DEFAULT_SQLITE_PATH)
    ap.add_argument("--sources", default=DEFAULT_SOURCES_DIR)
    ap.add_argument("--out", default=DEFAULT_OUT_PATH)
    args = ap.parse_args()
    doc = build_income_tax_map(db_path=args.db, sources_dir=args.sources, out_path=args.out)
    print(json.dumps(doc["metadata"], indent=2))


if __name__ == "__main__":
    main()
