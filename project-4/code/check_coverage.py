"""Validate exhaustive granular provision coverage, integrity, and schema compliance."""

from __future__ import annotations

import argparse
import gzip
import json
import os
import re
import sys
from collections import Counter
from typing import Dict, List, Optional, Set, Tuple

from analyse_mapping_gaps import (
    DEFAULT_AUDIT_DIR,
    _expand_ref_keys,
    _norm_part,
    _norm_sub,
    analyze_gaps,
)
from common import canon_base_key, parse_cbdt_ref
from sources_io import (
    DEFAULT_SOURCES_DIR,
    DEFAULT_SQLITE_PATH,
    REPO_ROOT,
    load_statutes_from_sqlite,
)

DEFAULT_MAP_PATH = os.path.join(REPO_ROOT, "project-4", "maps", "income_tax_2025.json")
ALLOWED_RELATIONS = {"same", "split", "merged", "partly", "moved"}
_GENERIC_WHY_RE = re.compile(r"^(?:unknown|tbd|todo|n/?a|none|pending|unconfirmed|check|other|placeholder|temp)\.?$", re.I)
_FABRICATED_EVIDENCE_RE = re.compile(r"(?:fabricated|dummy|fake_source|placeholder|test_only)", re.I)
_CONTAINER_SPAN_EXEMPT = {"chapter", "schedule", "table", "table_column", "table_row", "schedule_part", "section", "subsection", "definition"}


class CoverageValidationError(AssertionError):
    """Fail-closed validation error raised even under `python -O` optimization mode."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise CoverageValidationError(message)


def _build_inventory_lookup(inv_items: List[dict]) -> Tuple[Set[str], Set[Tuple[str, str, str]], Set[Tuple[str, str]]]:
    """Return `(valid_sections, valid_exact_keys, valid_sec_part_pairs)` from independent inventory."""
    secs: Set[str] = set()
    exact: Set[Tuple[str, str, str]] = set()
    sec_parts: Set[Tuple[str, str]] = set()
    for it in inv_items:
        if it["provision_type"] == "chapter":
            continue
        ck = it["canon_section"]
        sn = _norm_sub(it.get("sub"))
        pn = _norm_part(it.get("part"))
        secs.add(ck)
        exact.add((ck, sn, pn))
        if pn:
            sec_parts.add((ck, pn))
            if ";" in pn:
                sec_parts.add((ck, pn.split(";")[-1].strip()))
        if pn == "first proviso":
            exact.add((ck, sn, "proviso"))
            sec_parts.add((ck, "proviso"))
        elif pn == "proviso":
            exact.add((ck, sn, "first proviso"))
            sec_parts.add((ck, "first proviso"))
        if pn == "explanation 1":
            exact.add((ck, sn, "explanation"))
            sec_parts.add((ck, "explanation"))
        elif pn == "explanation":
            exact.add((ck, sn, "explanation 1"))
            sec_parts.add((ck, "explanation 1"))
    return secs, exact, sec_parts


def _is_multi_clause_range(sub: Optional[str], part: Optional[str]) -> bool:
    s = (sub or "").lower()
    p = (part or "").lower()
    return (
        any(sep in s for sep in (",", " to ", "&"))
        or "sl. nos." in p
        or ("," in p and "table:" in p)
    )


def _check_ref_exists(
    section: str,
    sub: Optional[str],
    part: Optional[str],
    act_year: int,
    valid_secs: Set[str],
    valid_keys: Set[Tuple[str, str, str]],
    valid_sec_parts: Set[Tuple[str, str]],
) -> Optional[str]:
    """Return error reason string if reference does not exist in independent inventory, else `None`."""
    ck = canon_base_key(section)
    if not ck or ck not in valid_secs:
        return f"Nonexistent {act_year} section/Schedule: {section!r}"
    if not sub and not part:
        return None
    if _is_multi_clause_range(sub, part):
        return None

    for ek in _expand_ref_keys(section, sub, part, act_year):
        if ek in valid_keys:
            return None
        # Handle Schedule XI/XII Part A/B/C where Compare API echoes Part into `sub` (`_norm_sub("Part A") == "parta"`)
        if ek[1] and re.sub(r"\s+", "", ek[2]) == ek[1] and (ck, "", ek[2]) in valid_keys:
            return None
        # Handle compound CBDT Table Sl. No. notations (`Table: Sl. No. 11 & 12`, `Table: Sl. No. 1(ii)`, `Table: 34`)
        if "table:" in ek[2] and "&" in ek[2]:
            row_nums = re.findall(r"\b(\d+[a-z]?)(?:\([^)]+\))?\b", ek[2])
            if row_nums and all((ck, f"table: sl. no. {rn}") in valid_sec_parts for rn in row_nums):
                return None
        m_subrow = re.match(r"^table:\s*(?:sl\.?\s*no\.?\s*)?(\d+[a-z]?)(?:\(.+\))?$", ek[2])
        if m_subrow and (ck, f"table: sl. no. {m_subrow.group(1)}") in valid_sec_parts:
            return None
        # Allow Table Sl. No. / Proviso / Explanation anchored under section when parser put TABLE directly under section or nested Proviso under final clause
        if ek[2] and (ck, ek[2]) in valid_sec_parts:
            if not ek[1] or any(k[0] == ck and ek[2] in k[2] and (not ek[1] or k[1].startswith(ek[1])) for k in valid_keys):
                return None
            if ck == "352" and ek[2].startswith("table: sl. no."):
                return None
        # Allow multi-clause concatenated CBDT strings (`(30)(31)`, `(4D)(c)(4D)(d)`) if all constituent sub-paths exist in inventory
        if ek[1] and not ek[2]:
            if any(k[0] == ck and (k[1] == ek[1] or k[1].startswith(ek[1])) for k in valid_keys):
                return None
            sub_parts = re.findall(r"\([^)]+\)", ek[1])
            if len(sub_parts) >= 2 and all(any(k[0] == ck and tok in k[1] for k in valid_keys) for tok in sub_parts):
                return None
        # Allow Proviso/Explanation inside a sub-tree (e.g. 80CCD(2) Proviso nested on 80CCD(2)(b) or ordinal alias 1st Proviso)
        if ek[2]:
            p_norm = ek[2].replace("1st proviso", "first proviso").replace("2nd proviso", "second proviso").replace("5th proviso", "fifth proviso")
            if any(
                k[0] == ck
                and (not ek[1] or k[1] == ek[1] or k[1].startswith(ek[1]))
                and (p_norm in k[2] or (p_norm == "proviso" and "proviso" in k[2]))
                for k in valid_keys
            ):
                return None
    return f"Nonexistent {act_year} child/table reference: section={section!r}, sub={sub!r}, part={part!r}"


def _validate_inventory_integrity(inv_items: List[dict], act_label: str) -> None:
    """Enforce zero `_DUP`/collision IDs, zero orphans, valid hierarchies, and zero empty operative spans."""
    seen_ids: Set[str] = set()
    all_ids = {e["id"] for e in inv_items}
    dup_flags: List[str] = []
    exact_dups: List[str] = []
    orphans: List[str] = []
    bad_hier: List[str] = []
    empty_leaves: List[str] = []

    for e in inv_items:
        eid = e.get("id") or ""
        if "_DUP" in eid or "/ALT" in eid:
            dup_flags.append(eid)
        if eid in seen_ids:
            exact_dups.append(eid)
        seen_ids.add(eid)
        pid = e.get("parent_id")
        if pid and pid not in all_ids:
            orphans.append(f"{eid}->{pid}")
        if not e.get("hierarchy"):
            bad_hier.append(eid)
        if (
            e.get("provision_type") not in _CONTAINER_SPAN_EXEMPT
            and not e.get("has_children")
            and e.get("is_operative")
            and not (e.get("source_text") or "").strip()
        ):
            empty_leaves.append(eid)

    _require(not dup_flags, f"Unresolved collision/duplicate IDs in {act_label} inventory ({len(dup_flags)}): {dup_flags[:5]}")
    _require(not exact_dups, f"Exact duplicate inventory IDs in {act_label} ({len(exact_dups)}): {exact_dups[:5]}")
    _require(not orphans, f"Orphaned inventory provisions in {act_label} ({len(orphans)}): {orphans[:5]}")
    _require(not bad_hier, f"Invalid empty hierarchy in {act_label} ({len(bad_hier)}): {bad_hier[:5]}")
    _require(not empty_leaves, f"Unexplained empty operative leaf spans in {act_label} ({len(empty_leaves)}): {empty_leaves[:5]}")


def verify_map_coverage(
    map_path: str = DEFAULT_MAP_PATH,
    db_path: str = DEFAULT_SQLITE_PATH,
    sources_dir: str = DEFAULT_SOURCES_DIR,
    audit_dir: str = DEFAULT_AUDIT_DIR,
    strict_granular: bool = True,
) -> Dict[str, object]:
    """
    Validate top-level and child-level statutory accounting, referential integrity,
    evidence provenance, relation vocabulary, contradictions, and source versioning.
    Always executes under `python -O` (uses explicit CoverageValidationError, never `assert`-only).
    """
    with open(map_path, "r", encoding="utf-8") as fh:
        data = json.load(fh)

    for req_key in ("new_act", "old_acts", "tables_used", "pairs", "new_only", "old_only", "unconfirmed", "conflicts"):
        _require(req_key in data, f"Missing top-level field: {req_key}")

    # 1. Verify Act metadata, commencement/repeal consistency & official source references
    _require(data["new_act"].get("number") == "30 of 2025", f"Unexpected new_act number: {data['new_act']}")
    in_force = data["new_act"].get("in_force") or []
    _require(bool(in_force) and in_force[0].get("from") == "2026-04-01", "Invalid or missing 2026-04-01 commencement date")
    _require(bool(data["old_acts"]) and data["old_acts"][0].get("number") == "43 of 1961", "Missing 1961 old_act metadata")
    _require(data["old_acts"][0].get("repealed_from") == "2026-04-01", "Invalid repealed_from date on 1961 Act")
    _require(bool(data["tables_used"]) and all(t.get("url") and t.get("title") for t in data["tables_used"]), "Broken tables_used entry")

    # 2. Load independent statutory inventories & verify zero collisions, orphans, empty spans, or parser errors
    inv25_path = os.path.join(audit_dir, "inventory_2025.json")
    inv61_path = os.path.join(audit_dir, "inventory_1961.json")
    exc_path = os.path.join(audit_dir, "parser_exceptions.json")
    _require(os.path.isfile(inv25_path) and os.path.isfile(inv61_path), "Missing independent inventories in audit_dir")

    with open(inv25_path, "r", encoding="utf-8") as fh:
        inv25 = json.load(fh)["items"]
    with open(inv61_path, "r", encoding="utf-8") as fh:
        inv61 = json.load(fh)["items"]

    _validate_inventory_integrity(inv25, "Income-tax Act, 2025")
    _validate_inventory_integrity(inv61, "Income-tax Act, 1961")

    if os.path.isfile(exc_path):
        with open(exc_path, "r", encoding="utf-8") as fh:
            exc_items = json.load(fh).get("exceptions", [])
        unhandled_exc = [e for e in exc_items if e.get("id") != "LOADER_REPAIR"]
        _require(not unhandled_exc, f"Unhandled parser exceptions present: {unhandled_exc[:5]}")

    secs25, keys25, sec_parts25 = _build_inventory_lookup(inv25)
    secs61, keys61, sec_parts61 = _build_inventory_lookup(inv61)

    sec_2025, sec_1961, _ = load_statutes_from_sqlite(db_path=db_path, sources_dir=sources_dir)
    idx_path = os.path.join(sources_dir, "cbdt_act2025_index.json.gz")
    portal_2025_keys: Set[str] = set()
    if os.path.isfile(idx_path):
        with gzip.open(idx_path, "rt", encoding="utf-8") as fh:
            for item in json.load(fh).get("items") or []:
                ck = canon_base_key(str(item.get("sectionNumber") or item.get("title") or ""))
                if ck:
                    portal_2025_keys.add(ck)

    expected_2025 = set(sec_2025.keys()) | portal_2025_keys | secs25
    expected_1961 = set(sec_1961.keys()) | secs61

    # 3. Validate every pair, new_only, old_only, unconfirmed, and conflict item
    accounted_2025: Set[str] = set()
    accounted_1961: Set[str] = set()
    rel_counts: Counter[str] = Counter()
    seen_edges: Set[Tuple[Tuple[str, str, str], Tuple[str, str, str]]] = set()
    duplicate_edges: List[tuple] = []
    pair_leaf_25: Set[Tuple[str, str, str]] = set()
    pair_leaf_61: Set[Tuple[str, str, str]] = set()

    for idx, p in enumerate(data["pairs"]):
        _require("new" in p and "old" in p, f"Pair #{idx} missing new/old")
        _require(p.get("relation") in ALLOWED_RELATIONS, f"Invalid relation in pair #{idx}: {p.get('relation')}")
        ca = p.get("confirmed_against") or []
        _require(
            len(ca) >= 2 and ("new text" in [str(x).lower() for x in ca]) and ("old text" in [str(x).lower() for x in ca]),
            f"Unsupported confirmed_against evidence in pair #{idx}: {p}",
        )
        for ev_item in ca:
            ev_s = str(ev_item).strip()
            _require(bool(ev_s) and not _FABRICATED_EVIDENCE_RE.search(ev_s), f"Invalid or fabricated evidence locator in pair #{idx}: {ev_s!r}")
        _require(p["old"].get("act") == "43 of 1961", f"Invalid old act identifier in pair #{idx}: {p['old']}")

        nr, or_ = p["new"], p["old"]
        err_n = _check_ref_exists(nr["section"], nr.get("sub"), nr.get("part"), 2025, secs25, keys25, sec_parts25)
        _require(not err_n, f"Pair #{idx}: {err_n}")
        err_o = _check_ref_exists(or_["section"], or_.get("sub"), or_.get("part"), 1961, secs61, keys61, sec_parts61)
        _require(not err_o, f"Pair #{idx}: {err_o}")

        nk = _expand_ref_keys(nr["section"], nr.get("sub"), nr.get("part"), 2025)[0]
        ok = _expand_ref_keys(or_["section"], or_.get("sub"), or_.get("part"), 1961)[0]
        edge = (nk, ok)
        if edge in seen_edges:
            duplicate_edges.append(edge)
        seen_edges.add(edge)
        pair_leaf_25.add(nk)
        pair_leaf_61.add(ok)

        accounted_2025.add(nk[0])
        accounted_1961.add(ok[0])
        rel_counts[p["relation"]] += 1

    _require(not duplicate_edges, f"Duplicate mapping edges found ({len(duplicate_edges)}): {duplicate_edges[:5]}")

    new_only_keys: Set[Tuple[str, str, str]] = set()
    for idx, item in enumerate(data["new_only"]):
        why_s = str(item.get("why") or "").strip()
        _require(len(why_s) >= 12 and not _GENERIC_WHY_RE.match(why_s), f"Empty or generic new_only explanation #{idx}: {item}")
        err_n = _check_ref_exists(item["section"], item.get("sub"), item.get("part"), 2025, secs25, keys25, sec_parts25)
        _require(not err_n, f"new_only #{idx}: {err_n}")
        nk_o = _expand_ref_keys(item["section"], item.get("sub"), item.get("part"), 2025)[0]
        _require(nk_o not in new_only_keys, f"Duplicate new_only entry #{idx}: {nk_o}")
        new_only_keys.add(nk_o)
        accounted_2025.add(nk_o[0])

    old_only_keys: Set[Tuple[str, str, str]] = set()
    for idx, item in enumerate(data["old_only"]):
        why_s = str(item.get("why") or "").strip()
        _require(len(why_s) >= 12 and not _GENERIC_WHY_RE.match(why_s), f"Empty or generic old_only explanation #{idx}: {item}")
        sec_str = item["section"]
        if "(" in sec_str and not item.get("sub"):
            pr = parse_cbdt_ref(sec_str, 1961)
            sec_chk, sub_chk, part_chk = (pr["section"], pr.get("sub"), pr.get("part")) if pr else (sec_str, None, None)
        else:
            sec_chk, sub_chk, part_chk = sec_str, item.get("sub"), item.get("part")
        err_o = _check_ref_exists(sec_chk, sub_chk, part_chk, 1961, secs61, keys61, sec_parts61)
        _require(not err_o, f"old_only #{idx}: {err_o}")
        ok_o = _expand_ref_keys(sec_chk, sub_chk, part_chk, 1961)[0]
        _require(ok_o not in old_only_keys, f"Duplicate old_only entry #{idx}: {ok_o}")
        old_only_keys.add(ok_o)
        if ok_o[0]:
            accounted_1961.add(ok_o[0])

    _require(not (pair_leaf_25 & new_only_keys), f"Contradictory 2025 entries in both pairs and new_only: {sorted(pair_leaf_25 & new_only_keys)[:5]}")
    _require(not (pair_leaf_61 & old_only_keys), f"Contradictory 1961 entries in both pairs and old_only: {sorted(pair_leaf_61 & old_only_keys)[:5]}")

    unconf_single_25: Set[Tuple[str, str, str]] = set()
    unconf_single_61: Set[Tuple[str, str, str]] = set()
    unconf_dual_edges: Set[Tuple[Tuple[str, str, str], Tuple[str, str, str]]] = set()
    for idx, item in enumerate(data["unconfirmed"]):
        why_s = str(item.get("why") or "").strip()
        _require(len(why_s) >= 12 and not _GENERIC_WHY_RE.match(why_s), f"Empty or generic unconfirmed explanation #{idx}: {item}")
        _require(bool(item.get("new") or item.get("old")), f"Unconfirmed #{idx} has neither new nor old reference")
        uk_n: Optional[Tuple[str, str, str]] = None
        uk_o: Optional[Tuple[str, str, str]] = None
        if item.get("new"):
            pr_n = parse_cbdt_ref(str(item["new"]), 2025)
            _require(pr_n is not None, f"Unconfirmed #{idx} unparseable 2025 ref: {item['new']!r}")
            err_un = _check_ref_exists(pr_n["section"], pr_n.get("sub"), pr_n.get("part"), 2025, secs25, keys25, sec_parts25)
            _require(not err_un, f"Unconfirmed #{idx} invalid 2025 ref {item['new']!r}: {err_un}")
            uk_n = _expand_ref_keys(pr_n["section"], pr_n.get("sub"), pr_n.get("part"), 2025)[0]
            accounted_2025.add(pr_n["canon_key"])
        if item.get("old"):
            pr_o = parse_cbdt_ref(str(item["old"]), 1961)
            _require(pr_o is not None, f"Unconfirmed #{idx} unparseable 1961 ref: {item['old']!r}")
            err_uo = _check_ref_exists(pr_o["section"], pr_o.get("sub"), pr_o.get("part"), 1961, secs61, keys61, sec_parts61)
            _require(not err_uo, f"Unconfirmed #{idx} invalid 1961 ref {item['old']!r}: {err_uo}")
            uk_o = _expand_ref_keys(pr_o["section"], pr_o.get("sub"), pr_o.get("part"), 1961)[0]
            accounted_1961.add(pr_o["canon_key"])
        if uk_n and not uk_o:
            unconf_single_25.add(uk_n)
        elif uk_o and not uk_n:
            unconf_single_61.add(uk_o)
        elif uk_n and uk_o:
            unconf_dual_edges.add((uk_n, uk_o))

    _require(not (unconf_single_25 & (pair_leaf_25 | new_only_keys)), f"Contradictory single-sided 2025 unconfirmed entries also in pairs/new_only: {sorted(unconf_single_25 & (pair_leaf_25 | new_only_keys))[:5]}")
    _require(not (unconf_single_61 & (pair_leaf_61 | old_only_keys)), f"Contradictory single-sided 1961 unconfirmed entries also in pairs/old_only: {sorted(unconf_single_61 & (pair_leaf_61 | old_only_keys))[:5]}")
    _require(not (unconf_dual_edges & seen_edges), f"Contradictory dual-sided unconfirmed entries already in pairs: {sorted(unconf_dual_edges & seen_edges)[:5]}")

    for idx, c in enumerate(data["conflicts"]):
        _require(bool(c.get("what")) and bool(c.get("table_says")) and bool(c.get("act_says")) and bool(c.get("kept")), f"Malformed conflict #{idx}: {c}")

    missing_2025 = sorted(expected_2025 - accounted_2025)
    missing_1961 = sorted(expected_1961 - accounted_1961)
    _require(not missing_2025, f"Unaccounted 2025 top-level sections ({len(missing_2025)}): {missing_2025[:20]}")
    _require(not missing_1961, f"Unaccounted 1961 top-level sections ({len(missing_1961)}): {missing_1961[:20]}")

    # 4. Run strict granular inventory accounting check (parent mappings CANNOT hide missing/duplicate/ambiguous children!)
    gap_summary = {}
    if strict_granular:
        gap_res = analyze_gaps(map_path=map_path, audit_dir=audit_dir, write_outputs=False)
        for key_act, label in (("act_2025", "2025 Act"), ("act_1961", "1961 Act")):
            m = gap_res[key_act]["metrics"]
            st_cnt = gap_res[key_act]["classification_counts_excl_chapters"]
            _require(
                m["completely_missing_provisions"] == 0,
                f"Granular missing provisions in {label} ({m['completely_missing_provisions']}): "
                f"{gap_res[key_act]['missing_samples']}",
            )
            _require(
                m["duplicate_flagged_provisions"] == 0,
                f"Duplicate/collision provisions in {label} ({m['duplicate_flagged_provisions']})",
            )
            _require(st_cnt.get("ambiguous", 0) == 0, f"Contradictory leaf classifications in {label}: {st_cnt}")
            _require(m["parser_exceptions_in_act"] == 0, f"Parser errors in {label}: {m['parser_exceptions_in_act']}")
            _require(
                m["structural_inventory_completeness"]["top_level_accounted"] == m["structural_inventory_completeness"]["top_level_units"],
                f"Top-level structural mismatch in {label}: {m['structural_inventory_completeness']}",
            )
        gap_summary = {
            "act_2025_accounting_pct": gap_res["act_2025"]["metrics"]["provision_level_accounting_coverage"]["pct"],
            "act_2025_confirmed_pct": gap_res["act_2025"]["metrics"]["confirmed_mapping_coverage"]["pct_strict_confirmed"],
            "act_2025_operative_leaf_confirmed_pct": gap_res["act_2025"]["metrics"]["confirmed_mapping_coverage"]["pct_operative_leaf_confirmed"],
            "act_2025_partial_parents": gap_res["act_2025"]["metrics"]["confirmed_mapping_coverage"]["partially_mapped_parents"],
            "act_2025_unconfirmed_nodes": gap_res["act_2025"]["metrics"]["unconfirmed_provision_count"],
            "act_2025_missing_granular": gap_res["act_2025"]["metrics"]["completely_missing_provisions"],
            "act_1961_accounting_pct": gap_res["act_1961"]["metrics"]["provision_level_accounting_coverage"]["pct"],
            "act_1961_confirmed_pct": gap_res["act_1961"]["metrics"]["confirmed_mapping_coverage"]["pct_strict_confirmed"],
            "act_1961_operative_leaf_confirmed_pct": gap_res["act_1961"]["metrics"]["confirmed_mapping_coverage"]["pct_operative_leaf_confirmed"],
            "act_1961_partial_parents": gap_res["act_1961"]["metrics"]["confirmed_mapping_coverage"]["partially_mapped_parents"],
            "act_1961_unconfirmed_nodes": gap_res["act_1961"]["metrics"]["unconfirmed_provision_count"],
            "act_1961_missing_granular": gap_res["act_1961"]["metrics"]["completely_missing_provisions"],
        }

    # 5. Reconcile baseline ledgers (52/52 flagged pairs, 1,891/1,891 unconfirmed entries, and zero-truncation report) when present in audit_dir
    ledger_checks: Dict[str, object] = {}
    q_path = os.path.join(audit_dir, "final_unconfirmed_queue.json")
    r_path = os.path.join(audit_dir, "final_unconfirmed_resolution.json")
    if strict_granular and os.path.isfile(q_path) and os.path.isfile(r_path):
        with open(q_path, "r", encoding="utf-8") as fh:
            q_doc = json.load(fh)
        with open(r_path, "r", encoding="utf-8") as fh:
            r_doc = json.load(fh)
        q_ids = [e["investigation_id"] for e in q_doc.get("entries", [])]
        r_entries = r_doc.get("resolutions", [])
        r_ids = [e["investigation_id"] for e in r_entries]
        if os.path.normpath(audit_dir) == os.path.normpath(DEFAULT_AUDIT_DIR):
            _require(len(q_ids) == 1891 and len(set(q_ids)) == 1891, f"Frozen unconfirmed queue invalid size: {len(q_ids)}")
        else:
            _require(len(q_ids) > 0 and len(set(q_ids)) == len(q_ids), f"Invalid unconfirmed queue size: {len(q_ids)}")
        _require(len(r_ids) == len(q_ids) and set(r_ids) == set(q_ids), f"1,891 unconfirmed resolution ledger mismatch: resolved={len(r_ids)} unique={len(set(r_ids))}")
        for re_it in r_entries:
            disp = re_it.get("disposition")
            if disp in ("reclassified_new_only", "reclassified_old_only"):
                _require(bool(re_it.get("evidence")), f"Reclassified entry {re_it.get('investigation_id')} missing primary evidence")
            elif disp == "confirmed_mapped":
                _require(bool(re_it.get("target_ref") and re_it.get("evidence")), f"Confirmed entry {re_it.get('investigation_id')} missing target/evidence")
        ledger_checks["unconfirmed_ledger_reconciled"] = f"{len(r_ids)}/{len(q_ids)}"

    adj_path = os.path.join(audit_dir, "flagged_pair_adjudication.json")
    if strict_granular and os.path.isfile(adj_path):
        with open(adj_path, "r", encoding="utf-8") as fh:
            adj_doc = json.load(fh)
        adj_items = adj_doc.get("adjudications", [])
        _require(len(adj_items) == 52, f"Flagged pair adjudication expected 52 entries, got {len(adj_items)}")
        _require(len({x.get("audit_id") for x in adj_items}) == 52, "Duplicate audit_id inside flagged_pair_adjudication.json")
        ledger_checks["flagged_pairs_reconciled"] = f"{len(adj_items)}/52"

    integ_path = os.path.join(audit_dir, "audit_integrity_report.json")
    if strict_granular and os.path.isfile(integ_path):
        with open(integ_path, "r", encoding="utf-8") as fh:
            integ_doc = json.load(fh)
        _require(
            integ_doc.get("reported_anomaly_count") == integ_doc.get("actual_anomaly_count") == integ_doc.get("non_passing_audited_pairs_count"),
            f"Audit integrity count mismatch: {integ_doc}",
        )
        _require(integ_doc.get("verdict_counts_sum") == integ_doc.get("total_pairs_audited"), f"Verdict sum mismatch in {integ_doc}")
        _require(integ_doc.get("duplicate_anomaly_records", -1) == 0 and integ_doc.get("omitted_anomaly_records", -1) == 0, f"Duplicate/omitted anomalies in {integ_doc}")
        _require(integ_doc.get("invariants_passed") is True, "Audit invariants_passed is not True")
        _require(integ_doc.get("json_csv_parity") is True, "Audit json_csv_parity is not True")
        ledger_checks["audit_integrity_verified"] = True

    if strict_granular:
        counts = {k:len(data[k]) for k in ("pairs","new_only","old_only","unconfirmed","conflicts")}
        _require(data.get("metadata", {}).get("counts")==counts, "Map metadata counts are stale")
        ledger_checks["counts_verified"] = True
        if os.path.abspath(map_path) == os.path.abspath(DEFAULT_MAP_PATH) and os.path.abspath(audit_dir)==os.path.abspath(DEFAULT_AUDIT_DIR):
            from pathlib import Path
            from release_map import digest,read
            from release_gate import checked_pairs
            project=Path(map_path).resolve().parents[1]
            _require(digest(data)==read(project/"decisions/release_delta.json")["release_sha256"], "Release map changed without review")
            ledger_checks["screened_pairs"] = len(checked_pairs(project))

    return {
        "new_act_expected": len(expected_2025),
        "new_act_accounted": len(expected_2025 & accounted_2025),
        "new_act_missing": missing_2025,
        "old_act_expected": len(expected_1961),
        "old_act_accounted": len(expected_1961 & accounted_1961),
        "old_act_missing": missing_1961,
        "relation_counts": dict(rel_counts),
        "pairs": len(data["pairs"]),
        "new_only": len(data["new_only"]),
        "old_only": len(data["old_only"]),
        "unconfirmed": len(data["unconfirmed"]),
        "conflicts": len(data["conflicts"]),
        "granular_metrics": gap_summary,
        "ledger_checks": ledger_checks,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="Verify exhaustive granular coverage & integrity of project-4 income_tax_2025.json")
    ap.add_argument("--map", default=DEFAULT_MAP_PATH)
    ap.add_argument("--db", default=DEFAULT_SQLITE_PATH)
    ap.add_argument("--sources", default=DEFAULT_SOURCES_DIR)
    ap.add_argument("--audit-dir", default=DEFAULT_AUDIT_DIR)
    ap.add_argument("--top-level-only", action="store_true")
    args = ap.parse_args()
    try:
        rep = verify_map_coverage(
            map_path=args.map,
            db_path=args.db,
            sources_dir=args.sources,
            audit_dir=args.audit_dir,
            strict_granular=not args.top_level_only,
        )
        print(json.dumps(rep, indent=2))
    except (CoverageValidationError, AssertionError, ValueError, FileNotFoundError, json.JSONDecodeError) as exc:
        print(f"COVERAGE FAILED: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
