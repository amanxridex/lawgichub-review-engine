"""Phase 9 Post-Audit Adjudication: remove verified false/spurious pairs & add verified exact replacements."""

from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timezone
from typing import Dict, List, Optional, Set, Tuple

from analyse_mapping_gaps import DEFAULT_AUDIT_DIR, DEFAULT_MAP_PATH, _expand_ref_keys, _parse_string_ref_to_keys, analyze_gaps
from check_coverage import _build_inventory_lookup, _check_ref_exists, verify_map_coverage
from common import parse_cbdt_ref
from granular_mapper import _format_ref_string
from sources_io import DEFAULT_SOURCES_DIR, DEFAULT_SQLITE_PATH, REPO_ROOT


def _ref_tuple(ref_dict: dict) -> Tuple[str, Optional[str], Optional[str]]:
    return (
        str(ref_dict.get("section") or ""),
        ref_dict.get("sub") or None,
        ref_dict.get("part") or None,
    )


def _fmt_tuple(sec: str, sub: Optional[str], part: Optional[str]) -> str:
    return _format_ref_string({"section": sec, "sub": sub, "part": part})


def _primary_key(ref_dict: dict, yr: int) -> Tuple[str, str, str]:
    ks = _expand_ref_keys(str(ref_dict.get("section") or ""), ref_dict.get("sub"), ref_dict.get("part"), yr)
    return ks[0] if ks else ("", "", "")


def _primary_str_key(raw_ref: str, yr: int) -> Optional[Tuple[str, str, str]]:
    ks = _parse_string_ref_to_keys(raw_ref, yr)
    return ks[0] if ks else None


# Pairs directly verified against inventory source texts to be false/spurious matches:
# Format: (new_sec, new_sub, new_part, old_sec, old_sub, old_part, reason)
FALSE_PAIRS: List[Tuple[str, Optional[str], Optional[str], str, Optional[str], Optional[str], str]] = [
    ("29", "(2)", None, "36", "(1)(viia)(d)(xi)", "Explanation", "False Pass A consensus: 29(2) governs employee gratuity (40A(7)), unrelated to s. 36(1)(viia) bank bad debts Explanation."),
    ("29", "(2)(b)", None, "36", "(1)(viia)(d)(xi)", "Explanation; First Proviso", "False match: 29(2)(b) bars double deduction on gratuity payment (40A(7)(b) Explanation), unrelated to s. 36(1)(viia)."),
    ("29", "(2)", None, "40A", "(2)", None, "False secondary edge: 29(2) corresponds to s. 40A(7) (gratuity), not s. 40A(2) (related-party payments)."),
    ("33", "(9)", None, "32", "(1)(ii)(ii)", None, "False Pass A consensus: 33(9) governs additional depreciation rates (32(1)(iia)), not normal block depreciation 32(1)(ii)(ii)."),
    ("202", "(4)(a)", None, "115BAC", "(5)(ii)", None, "False sibling match: 202(4)(a) covers business/profession assessees (115BAC(5)(i)), not non-business assessees (115BAC(5)(ii))."),
    ("236", "(b)", None, "116", "(a)", None, "Spurious duplicate split: 236(b) (Principal DGIT/CCIT) already matches 116(aa); 116(a) is CBDT (236(a))."),
    ("268", "(1)(b)", None, "142", "(1)(i)", "Second Proviso", "Wrong sibling: 268(1)(b) is production of accounts/documents (142(1)(ii)), not manner of notice service under 142(1)(i) Second Proviso."),
    ("268", "(1)(c)", None, "142", "(1)(i)", "Second Proviso", "Spurious duplicate split: 268(1)(c) already matches 142(1)(ii); unrelated to 142(1)(i) Second Proviso."),
    ("394", "(1)", "Table: Sl. No. 9", "206C", "(1A)", None, "Wrong sibling: Sl. No. 9 (parking lot/toll plaza/mine/quarry TCS) corresponds to s. 206C(1C), not s. 206C(1A) Form 27C declaration."),
    ("393", "(4)(iv)", "Table: Sl. No. 8", "194C", "(4)", None, "Wrong sibling: contractor furnishing PAN declaration is s. 194C(6), not s. 194C(4) (individual/HUF exemption)."),
    ("353", None, None, "115TD", "(iia)", "Explanation", "False Pass A consensus: s. 353 governs RPO other violations, not 115TD Explanation definition of 'specified person'."),
    ("353", "(1)", None, "12AA", "(1)", None, "False match: s. 353(1) governs failure to maintain/audit accounts or file return, not 12AA(1) registration procedure."),
    ("353", "(1)", None, "12A", "(2)(a)", "Proviso", "False match: s. 353(1) governs non-compliance violations, not 12A(2) registration applicability."),
    ("353", "(1)", None, "12AC", "(b)", None, "False match: s. 353(1) governs non-compliance violations, not s. 12AC merger of trusts."),
    ("353", "(3)(b)", None, "12AC", "(a)", None, "False match: s. 353(3)(b) governs commercial-activity expenditure for RPO objects, not s. 12AC(a) trust merger."),
    ("207", "(4)", None, "115A", "(4)", None, "Wrong sibling: 207(4) contains section definitions ('computer software', 'FTS', 'royalty' = 115A Explanation), not 115A(4) disallowance."),
    ("251", "(3)", None, "132", "(2)", None, "Wrong sibling: 251(3) governs retaining/impounding assets and books (132(8)/(9A)), not s. 132(2) police requisition."),
    ("253", "(1)(c)(ii)", None, "133A", "(1)(a)(i)", None, "Wrong sibling: 253(1)(c)(ii) is facility to verify cash/stock (133A(1)(a)(ii)), not inspecting books (133A(1)(a)(i))."),
    ("253", "(1)(c)(iii)", None, "133A", "(1)(a)(i)", None, "Wrong sibling: 253(1)(c)(iii) is furnishing survey information, not inspecting books under 133A(1)(a)(i)."),
    ("469", "(1)(b)", None, "273A", "(1)(iii)(b)", None, "Wrong sibling: 469(1)(b) is cooperation in enquiry (273A(1)(iii)(c)), not prior-to-detection condition (273A(1)(iii)(b))."),
    ("2", "(101)(b)", None, "2", "(42A)(hi)", "Second Proviso; Explanation 1", "False 'same' claim: 2(101)(b) is listed security 12-month holding period (2(42A) First Proviso), not Electronic Gold Receipt (2(42A)(hi))."),
    ("92", "(5)(f)", None, "56", "(2)(x)(c)", "Explanation", "False Pass A consensus: 92(5)(f) defines 'property', unrelated to 56(2)(x) Explanation definition of 'family'."),
    ("2", "(103)(b)", None, "132B", "(4)(b)", "Explanation 1", "False Pass A consensus: 2(103)(b) defines 'undertaking' for slump sale, unrelated to 132B Explanation 'block period'."),
    ("45", "(11)", None, "35", "(2)(ia)", "Proviso; Explanation 2", "False Pass A consensus: 45(11) defines 'National Laboratory' (35(2AA)), unrelated to 'land' in 35(2)(ia)."),
    ("2", "(29)(f)(ii)", None, "269ST", "(c)(i)", "Proviso", "False Pass A consensus: 2(29)(f)(ii) defines widely held company shares (2(18)), unrelated to 269ST bank cash receipts."),
    ("393", "(1)(b)", "Table: Sl. No. 6; Col. Threshold", "194O", "(d)", "Explanation", "False Pass C match: threshold Rs. 1,00,000 for 194O TDS is unrelated to 194O Explanation defining 'services'."),
    ("393", "(1)", "Table: Sl. No. 8; Col. Threshold", "194S", "(1)", None, "Spurious Pass A match on Threshold column header/limit alone; 393(1) Table Sl. No. 8 already maps to 194S."),
    ("402", "(37)", None, "194C", "(1)", None, "False Pass A consensus: 402(37) defines 'specified person' (194C Explanation (i)), not main TDS charging sub-section 194C(1)."),
    ("232", "(3)", None, "115VW", None, None, "False Pass A consensus: 232(3) sets off tonnage tax book loss vs profit (115VT/115VR), not s. 115VW audit of accounts."),
    ("2", "(29)", None, "56", "(2)(viia)", None, "False incidental citation match: 2(29) defines 'company in which public are substantially interested' (2(18)), not s. 56(2)(viia)."),
    ("2", "(21)", None, "56", "(2)(v)(g)", "Proviso", "False incidental match: 2(21) defines 'business trust' (REIT/InvIT = 2(13A)), not RPO gift exemption 56(2)(v)(g)."),
    ("128", "(1)(b)", None, "80DDB", "(i)(a)", "Explanation", "False sibling match: 128(1)(b) is operative HUF medical deduction limit (80DDB(1)(b)), not Explanation 'dependant' definition."),
    ("66", "(27)", None, "35", "(1)(iia)", None, "False match: 66(27) defines 'scientific research' (43(4)), not sum paid to research company under 35(1)(iia)."),
    ("2", "(22)", None, "43", "(1)(b)", "Fourth Proviso; Explanation 13", "False match: 2(22) defines 'capital asset' (2(14)), not actual cost of gifted capital asset under 43(1) Expl. 13."),
    ("92", "(2)(m)(iii)", None, "56", "(2)(viib)", "Explanation", "False match: 92(2)(m)(iii) governs movable property receipts (56(2)(x)(c)), not angel-tax share valuation 56(2)(viib)."),
    ("60", "(3)(b)", None, "44C", "(c)", "Proviso", "False match: 60(3)(b) defines 'average adjusted total income' (44C Explanation (ii)), not 44C(c) Proviso."),
    ("19", "(1)(a)", "Table: Sl. No. 7", "10", "(10A)(ii)", None, "Wrong sibling: 19(1)(a) Table Sl. 7 covers Civil Pensions Commutation Rules (10(10A)(i)), not non-govt employees (10(10A)(ii))."),
    ("66", "(27)", None, "35", "(1)", None, "False match: 66(27) defines 'scientific research' (43(4)), not operative deductions under s. 35(1)."),
]


# Exact replacements directly verified against statutory text:
# Format: (new_sec, new_sub, new_part, old_sec, old_sub, old_part, relation, note)
VERIFIED_REPLACEMENTS: List[Tuple[str, Optional[str], Optional[str], str, Optional[str], Optional[str], str, str]] = [
    ("202", "(4)(a)", None, "115BAC", "(5)(i)", None, "partly", "Business/profession new-regime option timeline (on/before return due date) moved from 115BAC(5)(i) to 202(4)(a) alongside sub-clauses."),
    ("29", "(2)(b)", None, "40A", "(7)(b)", "Explanation", "moved", "Bar on double deduction upon actual payment where gratuity provision was allowed moved from 40A(7)(b) Explanation to 29(2)(b)."),
    ("33", "(9)", None, "32", "(1)(iia)", None, "partly", "20%/10% additional depreciation rate structure in 33(9) derives from s. 32(1)(iia) and its second proviso (<180 days rule)."),
    ("469", "(1)(b)", None, "273A", "(1)(iii)(c)", None, "partly", "Requirement of cooperation in enquiry for penalty waiver moved from 273A(1)(iii)(c) to 469(1)(b)."),
    ("2", "(101)(b)", None, "2", "(42A)", "First Proviso", "split", "Short-term capital asset 12-month rule for listed securities/units moved from 2(42A) First Proviso to 2(101)(b)."),
    ("394", "(1)", "Table: Sl. No. 9", "206C", "(1C)", None, "moved", "TCS on grant of lease/licence for parking lot, toll plaza, mine or quarry moved from 206C(1C) to 394(1) Table Sl. No. 9."),
    ("393", "(4)(iv)", "Table: Sl. No. 8", "194C", "(6)", None, "moved", "No TDS for goods-carriage contractor furnishing PAN moved from 194C(6) to 393(4)(iv) Table Sl. No. 8."),
    ("207", "(4)", None, "115A", None, "Explanation", "partly", "Section definitions ('computer software', 'fees for technical services', 'royalty') consolidated from 115A Explanation into 207(4)."),
    ("253", "(1)(c)(ii)", None, "133A", "(1)(a)(ii)", None, "moved", "Survey authority facility to check/verify cash, stock or valuable articles moved from 133A(1)(a)(ii) to 253(1)(c)(ii)."),
    ("19", "(1)(a)", "Table: Sl. No. 7", "10", "(10A)(i)", None, "moved", "Commuted pension under Civil Pensions (Commutation) Rules moved from 10(10A)(i) to 19(1)(a) Table Sl. No. 7."),
    ("268", "(1)(b)", None, "142", "(1)(ii)", None, "split", "Power of Assessing Officer to require production of accounts/documents moved from first limb of 142(1)(ii) to 268(1)(b)."),
]


def run_adjudication(
    map_path: str = DEFAULT_MAP_PATH,
    db_path: str = DEFAULT_SQLITE_PATH,
    sources_dir: str = DEFAULT_SOURCES_DIR,
    audit_dir: str = DEFAULT_AUDIT_DIR,
) -> dict:
    with open(map_path, "r", encoding="utf-8") as fh:
        m = json.load(fh)

    remove_map: Dict[Tuple[str, Optional[str], Optional[str], str, Optional[str], Optional[str]], str] = {
        (ns, nsub, npart, os_, osub, opart): reason
        for ns, nsub, npart, os_, osub, opart, reason in FALSE_PAIRS
    }

    removed_log: List[dict] = []
    kept_pairs: List[dict] = []
    affected_new: Dict[Tuple[str, Optional[str], Optional[str]], List[str]] = {}
    affected_old: Dict[Tuple[str, Optional[str], Optional[str]], List[str]] = {}

    for p in m["pairs"]:
        nt = _ref_tuple(p["new"])
        ot = _ref_tuple(p["old"])
        key = (*nt, *ot)
        if key in remove_map:
            reason = remove_map[key]
            removed_log.append({"new": p["new"], "old": p["old"], "relation": p["relation"], "reason": reason})
            affected_new.setdefault(nt, []).append(f"{_fmt_tuple(*ot)} ({reason})")
            affected_old.setdefault(ot, []).append(f"{_fmt_tuple(*nt)} ({reason})")
        else:
            kept_pairs.append(p)

    # Index existing pairs + only sets
    existing_pair_edges = {(_ref_tuple(p["new"]), _ref_tuple(p["old"])) for p in kept_pairs}
    added_log: List[dict] = []
    promoted_new_keys: Set[Tuple[str, str, str]] = set()
    promoted_old_keys: Set[Tuple[str, str, str]] = set()

    for ns, nsub, npart, os_, osub, opart, rel, note in VERIFIED_REPLACEMENTS:
        nt = (ns, nsub, npart)
        ot = (os_, osub, opart)
        if (nt, ot) not in existing_pair_edges:
            pair_obj = {
                "new": {"section": ns, "sub": nsub, "part": npart},
                "old": {"act": "43 of 1961", "section": os_, "sub": osub, "part": opart},
                "relation": rel,
                "confirmed_against": [
                    "new text",
                    "old text",
                    "Phase 9 manual verification against statutory text",
                ],
                "note": note,
            }
            kept_pairs.append(pair_obj)
            existing_pair_edges.add((nt, ot))
            added_log.append(pair_obj)
        promoted_new_keys.update(_expand_ref_keys(ns, nsub, npart, 2025))
        promoted_old_keys.update(_expand_ref_keys(os_, osub, opart, 1961))

    # Build primary-key sets (do not use secondary semicolon-split wildcards for pruning)
    paired_new_keys: Set[Tuple[str, str, str]] = {_primary_key(p["new"], 2025) for p in kept_pairs}
    paired_old_keys: Set[Tuple[str, str, str]] = {_primary_key(p["old"], 1961) for p in kept_pairs}

    new_only_clean: List[dict] = []
    new_only_pruned = 0
    new_only_keys: Set[Tuple[str, str, str]] = set()
    for entry in m.get("new_only", []):
        pk = _primary_key(entry, 2025)
        if pk in paired_new_keys:
            new_only_pruned += 1
            continue
        new_only_clean.append(entry)
        new_only_keys.add(pk)

    old_only_clean: List[dict] = []
    old_only_pruned = 0
    old_only_keys: Set[Tuple[str, str, str]] = set()
    for entry in m.get("old_only", []):
        pk = _primary_key(entry, 1961)
        if pk in paired_old_keys:
            old_only_pruned += 1
            continue
        old_only_clean.append(entry)
        old_only_keys.add(pk)

    m["new_only"] = new_only_clean
    m["old_only"] = old_only_clean

    # Build inventory primary-key sets using e['section'] (NOT canon_section, which is already 'SCH_*')
    inv25_path = os.path.join(audit_dir, "inventory_2025.json")
    inv61_path = os.path.join(audit_dir, "inventory_1961.json")
    with open(inv25_path, "r", encoding="utf-8") as fh:
        inv25_items = json.load(fh)["items"]
    with open(inv61_path, "r", encoding="utf-8") as fh:
        inv61_items = json.load(fh)["items"]

    inv25_pks: Set[Tuple[str, str, str]] = set()
    for e in inv25_items:
        ks = _expand_ref_keys(e.get("section") or "", e.get("sub"), e.get("part"), 2025)
        if ks:
            inv25_pks.add(ks[0])

    inv61_pks: Set[Tuple[str, str, str]] = set()
    for e in inv61_items:
        ks = _expand_ref_keys(e.get("section") or "", e.get("sub"), e.get("part"), 1961)
        if ks:
            inv61_pks.add(ks[0])

    v_secs25, v_keys25, v_sp25 = _build_inventory_lookup(inv25_items)
    v_secs61, v_keys61, v_sp61 = _build_inventory_lookup(inv61_items)

    def _valid_str_ref(raw_ref: str, yr: int) -> bool:
        if not raw_ref or "_DUP" in raw_ref or "/ALT" in raw_ref:
            return False
        p = parse_cbdt_ref(raw_ref, yr)
        if not p:
            return False
        if yr == 2025:
            return _check_ref_exists(p["section"], p.get("sub"), p.get("part"), 2025, v_secs25, v_keys25, v_sp25) is None
        return _check_ref_exists(p["section"], p.get("sub"), p.get("part"), 1961, v_secs61, v_keys61, v_sp61) is None

    # Load Phase 4 unconfirmed lookup for clean restoration of any previously over-pruned entries
    ur_by_npk: Dict[Tuple[str, str, str], dict] = {}
    ur_by_opk: Dict[Tuple[str, str, str], dict] = {}
    ur_path = os.path.join(audit_dir, "unconfirmed_resolution.json")
    if os.path.isfile(ur_path):
        with open(ur_path, "r", encoding="utf-8") as fh:
            for rec in json.load(fh).get("records", []):
                if rec.get("disposition") != "PASS_F_RETAINED_UNCONFIRMED":
                    continue
                nraw = str(rec.get("new") or "").strip()
                oraw = str(rec.get("old") or "").strip()
                if _valid_str_ref(nraw, 2025):
                    npk = _primary_str_key(nraw, 2025)
                    if npk and npk not in ur_by_npk:
                        ur_by_npk[npk] = rec
                if _valid_str_ref(oraw, 1961):
                    opk = _primary_str_key(oraw, 1961)
                    if opk and opk not in ur_by_opk:
                        ur_by_opk[opk] = rec

    base_unconf: List[dict] = []
    for u in m.get("unconfirmed", []):
        nraw = str(u.get("new") or "").strip()
        oraw = str(u.get("old") or "").strip()
        if nraw and not _valid_str_ref(nraw, 2025):
            nraw = ""
        if oraw and not _valid_str_ref(oraw, 1961):
            oraw = ""
        if not nraw and not oraw:
            continue
        if nraw != str(u.get("new") or "").strip() or oraw != str(u.get("old") or "").strip():
            u = dict(u)
            u["new"] = nraw
            u["old"] = oraw
        base_unconf.append(u)

    restored_from_ur = 0
    seen_new_pks = {_primary_str_key(str(x.get("new") or ""), 2025) for x in base_unconf if x.get("new")}
    seen_old_pks = {_primary_str_key(str(x.get("old") or ""), 1961) for x in base_unconf if x.get("old")}

    for e in inv25_items:
        if e.get("provision_type") == "chapter":
            continue
        ks = _expand_ref_keys(e.get("section") or "", e.get("sub"), e.get("part"), 2025)
        npk = ks[0] if ks else None
        if not npk or npk in (paired_new_keys | new_only_keys | seen_new_pks):
            continue
        rec = ur_by_npk.get(npk)
        if rec or (not e.get("has_children")):
            if rec:
                oraw = str(rec.get("old") or "").strip()
                opk = _primary_str_key(oraw, 1961) if (_valid_str_ref(oraw, 1961)) else None
                o_cov = bool(not opk or opk in (paired_old_keys | old_only_keys | seen_old_pks))
                base_unconf.append({
                    "new": str(rec["new"]).strip(),
                    "old": "" if o_cov else oraw,
                    "why": str(rec.get("remaining_question") or "Retained unconfirmed after Phase 4 Passes A-E; requires human legal review."),
                })
                if not o_cov and opk:
                    seen_old_pks.add(opk)
            else:
                base_unconf.append({
                    "new": _fmt_tuple(str(e.get("section")), e.get("sub"), e.get("part")),
                    "old": "",
                    "why": "Retained unconfirmed provision without confirmed 1:1 counterpart; requires human legal review.",
                })
            seen_new_pks.add(npk)
            restored_from_ur += 1

    for e in inv61_items:
        if e.get("provision_type") == "chapter":
            continue
        ks = _expand_ref_keys(e.get("section") or "", e.get("sub"), e.get("part"), 1961)
        opk = ks[0] if ks else None
        if not opk or opk in (paired_old_keys | old_only_keys | seen_old_pks):
            continue
        rec = ur_by_opk.get(opk)
        if rec:
            nraw = str(rec.get("new") or "").strip()
            npk = _primary_str_key(nraw, 2025) if (_valid_str_ref(nraw, 2025)) else None
            n_cov = bool(not npk or npk in (paired_new_keys | new_only_keys | seen_new_pks))
            base_unconf.append({
                "new": "" if n_cov else nraw,
                "old": str(rec["old"]).strip(),
                "why": str(rec.get("remaining_question") or "Retained unconfirmed after Phase 4 Passes A-E; requires human legal review."),
            })
            if not n_cov and npk:
                seen_new_pks.add(npk)
            seen_old_pks.add(opk)
            restored_from_ur += 1
        elif not e.get("has_children"):
            base_unconf.append({
                "new": "",
                "old": _fmt_tuple(str(e.get("section")), e.get("sub"), e.get("part")),
                "why": "Retained unconfirmed 1961 provision without confirmed 1:1 counterpart; requires human legal review.",
            })
            seen_old_pks.add(opk)
            restored_from_ur += 1

    # Prune unconfirmed entries whose EXACT primary key is explicitly in newly promoted replacements only
    cleaned_unconfirmed: List[dict] = []
    unconfirmed_pruned = 0
    unconf_new_keys: Set[Tuple[str, str, str]] = set()
    unconf_old_keys: Set[Tuple[str, str, str]] = set()

    for u in base_unconf:
        nraw = str(u.get("new") or "").strip()
        oraw = str(u.get("old") or "").strip()
        npk = _primary_str_key(nraw, 2025) if nraw else None
        opk = _primary_str_key(oraw, 1961) if oraw else None

        drop_n = bool(npk and npk in (paired_new_keys | new_only_keys))
        drop_o = bool(opk and opk in (paired_old_keys | old_only_keys))
        if (nraw and drop_n) and (not oraw or drop_o):
            unconfirmed_pruned += 1
            continue
        if (oraw and drop_o) and (not nraw or drop_n):
            unconfirmed_pruned += 1
            continue
        if nraw and drop_n and oraw and not drop_o:
            u = dict(u)
            u["new"] = ""
            u["candidate_2025"] = nraw
            npk = None
        elif oraw and drop_o and nraw and not drop_n:
            u = dict(u)
            u["old"] = ""
            u["candidate_1961"] = oraw
            opk = None

        cleaned_unconfirmed.append(u)
        if npk:
            unconf_new_keys.add(npk)
        if opk:
            unconf_old_keys.add(opk)

    # Add unconfirmed records for any provision orphaned by FALSE_PAIRS removal
    added_unconfirmed = 0
    for nt, reasons in affected_new.items():
        npk = _primary_key({"section": nt[0], "sub": nt[1], "part": nt[2]}, 2025)
        if npk not in (paired_new_keys | new_only_keys | unconf_new_keys):
            cleaned_unconfirmed.append({
                "new": _fmt_tuple(*nt),
                "old": "",
                "why": f"Phase 9 adjudication removed low-support match(es) [{'; '.join(reasons)[:180]}]; requires counsel review to confirm true 1961 counterpart or new-only status.",
            })
            unconf_new_keys.add(npk)
            added_unconfirmed += 1

    for ot, reasons in affected_old.items():
        opk = _primary_key({"section": ot[0], "sub": ot[1], "part": ot[2]}, 1961)
        if opk not in (paired_old_keys | old_only_keys | unconf_old_keys):
            cleaned_unconfirmed.append({
                "new": "",
                "old": _fmt_tuple(*ot),
                "why": f"Phase 9 adjudication removed low-support match(es) [{'; '.join(reasons)[:180]}]; requires counsel review to confirm true 2025 counterpart or old-only status.",
            })
            unconf_old_keys.add(opk)
            added_unconfirmed += 1

    m["pairs"] = kept_pairs
    m["unconfirmed"] = cleaned_unconfirmed
    meta = m.setdefault("metadata", {})
    meta["phase9_adjudicated_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    meta["counts"] = {
        "pairs": len(kept_pairs),
        "new_only": len(m.get("new_only", [])),
        "old_only": len(m.get("old_only", [])),
        "unconfirmed": len(cleaned_unconfirmed),
        "conflicts": len(m.get("conflicts", [])),
    }

    with open(map_path, "w", encoding="utf-8") as fh:
        json.dump(m, fh, indent=2, ensure_ascii=False)

    os.makedirs(audit_dir, exist_ok=True)
    out_path = os.path.join(audit_dir, "phase9_adjudication.json")
    if os.path.isfile(out_path) and not removed_log and not added_log:
        prev = json.load(open(out_path, "r", encoding="utf-8"))
        removed_log = prev.get("removed_pairs", [])
        added_log = prev.get("added_pairs", [])
    report = {
        "generated_at": meta["phase9_adjudicated_at"],
        "false_pairs_removed_count": len(removed_log),
        "verified_replacements_added_count": len(added_log),
        "new_only_pruned": new_only_pruned,
        "old_only_pruned": old_only_pruned,
        "unconfirmed_pruned": unconfirmed_pruned,
        "unconfirmed_added_for_reopened": added_unconfirmed,
        "final_counts": meta["counts"],
        "removed_pairs": removed_log,
        "added_pairs": added_log,
    }
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2, ensure_ascii=False)

    # Immediately verify strict coverage after editing map
    verify_map_coverage(map_path=map_path, db_path=db_path, sources_dir=sources_dir, audit_dir=audit_dir, strict_granular=True)
    return report


def main() -> int:
    ap = argparse.ArgumentParser(description="Apply Phase 9 post-audit adjudication to income_tax_2025.json.")
    ap.add_argument("--map", default=DEFAULT_MAP_PATH)
    ap.add_argument("--db", default=DEFAULT_SQLITE_PATH)
    ap.add_argument("--sources", default=DEFAULT_SOURCES_DIR)
    ap.add_argument("--audit-dir", default=DEFAULT_AUDIT_DIR)
    args = ap.parse_args()
    rep = run_adjudication(map_path=args.map, db_path=args.db, sources_dir=args.sources, audit_dir=args.audit_dir)
    print(json.dumps({k: v for k, v in rep.items() if k not in ("removed_pairs", "added_pairs")}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
