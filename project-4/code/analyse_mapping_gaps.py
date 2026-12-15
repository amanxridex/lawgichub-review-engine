"""Perform honest, non-inflating granular gap analysis of project-4 crosswalk vs hierarchical inventories."""

from __future__ import annotations

import argparse
import json
import os
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Dict, List, Optional, Set, Tuple

from build_provision_inventory import DEFAULT_AUDIT_DIR
from common import canon_base_key, parse_cbdt_ref
from sources_io import REPO_ROOT

DEFAULT_MAP_PATH = os.path.join(REPO_ROOT, "project-4", "maps", "income_tax_2025.json")


def _norm_sub(sub: Optional[str]) -> str:
    return re.sub(r"\s+", "", sub or "").lower()


def _norm_part(part: Optional[str]) -> str:
    s = re.sub(r"\s+", " ", (part or "")).strip().lower()
    s = re.sub(r"^table:\s*s\.?\s*no\.?\s*", "table: sl. no. ", s)
    return s


def _expand_ref_keys(section: str, sub: Optional[str], part: Optional[str], act_year: int) -> List[Tuple[str, str, str]]:
    """Return canonical `(canon_sec, sub_norm, part_norm)` keys matched by a map entry."""
    ck = canon_base_key(section)
    if not ck:
        return []
    sn = _norm_sub(sub)
    pn = _norm_part(part)
    # Handle explicit compound Ordinance/Schedule note references like 'Table: Sl. Nos. 13D, 13E, Note 4'
    if ck.startswith("SCH_") and pn.startswith("table: sl. nos."):
        out: List[Tuple[str, str, str]] = []
        tail = pn.split("table: sl. nos.", 1)[1]
        for tok in re.split(r"\s*,\s*|\s+and\s+", tail):
            t = tok.strip()
            if not t:
                continue
            if t.startswith("note "):
                out.append((ck, "", t))
            else:
                out.append((ck, "", f"table: sl. no. {t}"))
        return out or [(ck, sn, pn)]
    # Allow semicolon-joined parts like 'Part A; Table: Sl. No. 4' or 'First Proviso; Explanation 1'
    if ";" in pn:
        last_part = pn.split(";")[-1].strip()
        return [(ck, sn, pn), (ck, sn, last_part)]
    return [(ck, sn, pn)]


def _parse_string_ref_to_keys(raw_ref: str, act_year: int) -> List[Tuple[str, str, str]]:
    if not raw_ref:
        return []
    parsed = parse_cbdt_ref(raw_ref, act_year)
    if not parsed:
        ck = canon_base_key(raw_ref)
        return [(ck, "", "")] if ck else []
    keys = _expand_ref_keys(parsed["section"], parsed.get("sub"), parsed.get("part"), act_year)
    # Schedule paragraph references formatted as 'Fourth Schedule(15)' map cleanly to both rule sub '(15)' and Table Sl. No. 15
    m_sp = re.match(r"^(?:[A-Za-z]+\s+Schedule|Schedule\s+[IVX0-9]+)\s*\((\d+[A-Z]*)\)\s*$", raw_ref.strip(), re.I)
    if m_sp and parsed["canon_key"].startswith("SCH_"):
        keys.append((parsed["canon_key"], f"({m_sp.group(1).lower()})", ""))
    return keys


def analyze_gaps(
    map_path: str = DEFAULT_MAP_PATH,
    audit_dir: str = DEFAULT_AUDIT_DIR,
    write_outputs: bool = True,
) -> dict:
    """Compare every node in `inventory_1961.json` and `inventory_2025.json` strictly against `map_path`."""
    inv25_path = os.path.join(audit_dir, "inventory_2025.json")
    inv61_path = os.path.join(audit_dir, "inventory_1961.json")
    exc_path = os.path.join(audit_dir, "parser_exceptions.json")

    with open(inv25_path, "r", encoding="utf-8") as fh:
        inv25 = json.load(fh)["items"]
    with open(inv61_path, "r", encoding="utf-8") as fh:
        inv61 = json.load(fh)["items"]
    with open(exc_path, "r", encoding="utf-8") as fh:
        exc_data = json.load(fh)
    exc_ids = {e["id"] for e in exc_data.get("exceptions", []) if e.get("id") and e["id"] != "LOADER_REPAIR"}

    with open(map_path, "r", encoding="utf-8") as fh:
        mdata = json.load(fh)

    # Index explicit map coordinates cleanly WITHOUT letting parent keys auto-satisfy children
    pair_new_keys: Set[Tuple[str, str, str]] = set()
    pair_old_keys: Set[Tuple[str, str, str]] = set()
    pair_new_verified: Set[Tuple[str, str, str]] = set()
    pair_old_verified: Set[Tuple[str, str, str]] = set()
    pair_new_rel: Dict[Tuple[str, str, str], Set[str]] = defaultdict(set)
    pair_old_rel: Dict[Tuple[str, str, str], Set[str]] = defaultdict(set)

    top_pairs_all_new: Set[str] = set()
    top_pairs_fine_new: Set[str] = set()
    top_pairs_all_old: Set[str] = set()
    top_pairs_fine_old: Set[str] = set()

    for p in mdata.get("pairs", []):
        nr = p["new"]
        or_ = p["old"]
        rel = str(p.get("relation") or "")
        ca = [str(x).lower() for x in (p.get("confirmed_against") or [])]
        has_both_texts = ("new text" in ca) and ("old text" in ca)
        nkeys = _expand_ref_keys(nr["section"], nr.get("sub"), nr.get("part"), 2025)
        okeys = _expand_ref_keys(or_["section"], or_.get("sub"), or_.get("part"), 1961)
        top_pairs_all_new.add(canon_base_key(nr["section"]))
        top_pairs_all_old.add(canon_base_key(or_["section"]))
        if nr.get("sub") or nr.get("part"):
            top_pairs_fine_new.add(canon_base_key(nr["section"]))
        if or_.get("sub") or or_.get("part"):
            top_pairs_fine_old.add(canon_base_key(or_["section"]))
        for k in nkeys:
            pair_new_keys.add(k)
            pair_new_rel[k].add(rel)
            if has_both_texts:
                pair_new_verified.add(k)
        for k in okeys:
            pair_old_keys.add(k)
            pair_old_rel[k].add(rel)
            if has_both_texts:
                pair_old_verified.add(k)

    new_only_keys: Set[Tuple[str, str, str]] = set()
    for item in mdata.get("new_only", []):
        for k in _expand_ref_keys(item["section"], item.get("sub"), item.get("part"), 2025):
            new_only_keys.add(k)

    old_only_keys: Set[Tuple[str, str, str]] = set()
    for item in mdata.get("old_only", []):
        keys = _expand_ref_keys(item["section"], item.get("sub"), item.get("part"), 1961)
        if not keys or ("(" in item["section"] and not item.get("sub")):
            keys = _parse_string_ref_to_keys(item["section"], 1961) or keys
        for k in keys:
            old_only_keys.add(k)

    unconf_new_keys: Set[Tuple[str, str, str]] = set()
    unconf_old_keys: Set[Tuple[str, str, str]] = set()
    for item in mdata.get("unconfirmed", []):
        for k in _parse_string_ref_to_keys(str(item.get("new") or ""), 2025):
            unconf_new_keys.add(k)
        for k in _parse_string_ref_to_keys(str(item.get("old") or ""), 1961):
            unconf_old_keys.add(k)

    def _classify_act(
        items: List[dict],
        pair_keys: Set[Tuple[str, str, str]],
        verified_keys: Set[Tuple[str, str, str]],
        pair_rels: Dict[Tuple[str, str, str], Set[str]],
        only_keys: Set[Tuple[str, str, str]],
        unconf_keys: Set[Tuple[str, str, str]],
        only_bucket_name: str,
        act_label: str,
    ) -> dict:
        # Build parent->children map so container nodes are downgraded to partially_mapped if any operative child is missing
        children_by_parent: Dict[str, List[dict]] = defaultdict(list)
        for it in items:
            if it.get("parent_id"):
                children_by_parent[it["parent_id"]].append(it)

        def _node_key(it: dict) -> Tuple[str, str, str]:
            return (it["canon_section"], _norm_sub(it.get("sub")), _norm_part(it.get("part")))

        def _match_set(it: dict, kset: Set[Tuple[str, str, str]]) -> bool:
            k = _node_key(it)
            if k in kset:
                return True
            # Handle Proviso <-> First Proviso alias cleanly
            if k[2] == "first proviso" and (k[0], k[1], "proviso") in kset:
                return True
            if k[2] == "proviso" and (k[0], k[1], "first proviso") in kset:
                return True
            # Handle Explanation <-> Explanation 1 alias symmetrically
            if k[2] == "explanation 1" and (k[0], k[1], "explanation") in kset:
                return True
            if k[2] == "explanation" and (k[0], k[1], "explanation 1") in kset:
                return True
            return False

        # Pass 1: initial classification of every provision
        raw_status: Dict[str, str] = {}
        missing_by_type: Counter[str] = Counter()
        by_type_breakdown: Dict[str, Counter[str]] = defaultdict(Counter)
        counts: Counter[str] = Counter()
        missing_samples: Dict[str, List[dict]] = defaultdict(list)
        all_missing_ids: List[str] = []
        all_missing_ids_by_type: Dict[str, List[str]] = defaultdict(list)

        for it in items:
            iid = it["id"]
            pt = it["provision_type"]
            if iid in exc_ids:
                st = "parser_error"
            elif "_DUP" in iid:
                st = "duplicate"
            elif pt == "chapter":
                # Structural navigation node — check if omitted or if its section/child units exist in map
                ch_kids = children_by_parent.get(iid, [])
                if it.get("is_omitted") and not ch_kids:
                    st = only_bucket_name
                elif ch_kids and all(_match_set(c, pair_keys) or _match_set(c, only_keys) or _match_set(c, unconf_keys) for c in ch_kids):
                    st = "confirmed_mapped"
                elif any(_match_set(c, pair_keys) or _match_set(c, only_keys) for c in ch_kids):
                    st = "partially_mapped"
                else:
                    st = "missing"
            elif pt == "table" or (pt == "table_column" and it.get("has_children")):
                t_kids = children_by_parent.get(iid, [])
                if _match_set(it, pair_keys):
                    st = "confirmed_mapped"
                elif not t_kids:
                    # Childless TABLE wrapper inside an already-accounted parent inherits parent accounting status
                    parent_node = next((x for x in items if x["id"] == it.get("parent_id")), None)
                    if parent_node and (_match_set(parent_node, pair_keys) or _match_set(parent_node, only_keys) or _match_set(parent_node, unconf_keys)):
                        st = "confirmed_mapped"
                    else:
                        st = "missing"
                elif t_kids and all(_match_set(c, pair_keys) or _match_set(c, only_keys) or _match_set(c, unconf_keys) for c in t_kids):
                    st = "confirmed_mapped"
                elif t_kids and any(_match_set(c, pair_keys) or _match_set(c, only_keys) or _match_set(c, unconf_keys) for c in t_kids):
                    st = "partially_mapped"
                else:
                    st = "missing"
            else:
                in_pair = _match_set(it, pair_keys)
                in_only = _match_set(it, only_keys)
                in_unconf = _match_set(it, unconf_keys)
                hits = int(in_pair) + int(in_only) + int(in_unconf)
                if hits > 1 and not it["has_children"]:
                    # Check if e.g. both pair and only cover same leaf contradictorily
                    if in_pair and in_only and not in_unconf:
                        st = "ambiguous"
                    elif in_pair:
                        st = "confirmed_mapped"
                    else:
                        st = only_bucket_name
                elif in_pair:
                    st = "confirmed_mapped"
                elif in_only:
                    st = only_bucket_name
                elif in_unconf:
                    st = "unconfirmed"
                else:
                    st = "missing"
            raw_status[iid] = st

        # Pass 2: Enforce hierarchical rule strictly! A mapped parent container CANNOT be `confirmed_mapped`
        # if ANY operative descendant is `missing` or `duplicate`! Downgrade that parent to `partially_mapped`.
        descendant_cache: Dict[str, List[dict]] = {}

        def _get_descendants(nid: str) -> List[dict]:
            if nid in descendant_cache:
                return descendant_cache[nid]
            res: List[dict] = []
            for ch in children_by_parent.get(nid, []):
                res.append(ch)
                res.extend(_get_descendants(ch["id"]))
            descendant_cache[nid] = res
            return res

        final_status: Dict[str, str] = {}
        source_verified_cnt = 0
        for it in items:
            iid = it["id"]
            pt = it["provision_type"]
            st = raw_status[iid]
            descs = [d for d in _get_descendants(iid) if d["provision_type"] != "table"] if it["has_children"] else []
            if st == "confirmed_mapped" and pt != "chapter" and descs:
                unaccounted_desc = [
                    d for d in descs
                    if raw_status[d["id"]] in ("missing", "duplicate", "parser_error", "ambiguous", "unconfirmed")
                ]
                if unaccounted_desc:
                    st = "partially_mapped"
            if st == "confirmed_mapped" and (_match_set(it, verified_keys) or pt in ("chapter", "table")):
                source_verified_cnt += 1
            elif st in ("confirmed_mapped", "partially_mapped") and _match_set(it, verified_keys):
                source_verified_cnt += 1

            final_status[iid] = st
            counts[st] += 1
            by_type_breakdown[pt][st] += 1
            if st == "missing":
                missing_by_type[pt] += 1
                all_missing_ids.append(iid)
                all_missing_ids_by_type[pt].append(iid)
                missing_samples[pt].append({
                    "id": iid,
                    "section": it["section"],
                    "sub": it.get("sub"),
                    "part": it.get("part"),
                    "snippet": (it["source_text"] or "")[:110],
                })

        # Compute separated metrics for all non-chapter provisions AND all entries
        non_chap = [it for it in items if it["provision_type"] != "chapter"]
        n_total = len(non_chap)
        nc_counts = Counter(final_status[it["id"]] for it in non_chap)
        nc_accounted = sum(
            nc_counts[k] for k in ("confirmed_mapped", "partially_mapped", "new_only", "old_only", "unconfirmed")
        )
        top_secs = [it for it in non_chap if "/" not in it["id"].split("/", 1)[1]]
        top_acc = sum(1 for it in top_secs if final_status[it["id"]] != "missing")
        operative_leafs = [it for it in non_chap if not it["has_children"] and not it["is_omitted"]]
        confirmed_leaf = sum(1 for it in operative_leafs if final_status[it["id"]] == "confirmed_mapped")

        non_empty_extracted = sum(
            1 for it in non_chap
            if (it.get("source_text") or "").strip() or it["has_children"] or it["provision_type"] in ("table", "table_column", "table_row", "schedule_part")
        )
        no_cp_cnt = nc_counts.get(only_bucket_name, 0)
        partial_cnt = nc_counts.get("partially_mapped", 0)
        unconf_cnt = nc_counts.get("unconfirmed", 0)

        return {
            "act": act_label,
            "total_inventory_with_chapters": len(items),
            "total_statutory_provisions_excl_chapters": n_total,
            "top_level_units": len(top_secs),
            "top_level_accounted": top_acc,
            "leaf_operative_provisions": len(operative_leafs),
            "leaf_operative_confirmed": confirmed_leaf,
            "classification_counts_all": dict(counts),
            "classification_counts_excl_chapters": dict(nc_counts),
            "by_provision_type": {pt: dict(c) for pt, c in sorted(by_type_breakdown.items())},
            "missing_by_type": dict(sorted(missing_by_type.items())),
            "missing_samples": dict(missing_samples),
            "all_missing_ids": all_missing_ids,
            "all_missing_ids_by_type": dict(sorted(all_missing_ids_by_type.items())),
            "metrics": {
                "structural_inventory_completeness": {
                    "top_level_units": len(top_secs),
                    "top_level_accounted": top_acc,
                    "top_level_pct": round(100.0 * top_acc / max(1, len(top_secs)), 2),
                },
                "source_extraction_completeness": {
                    "extracted_or_container": non_empty_extracted,
                    "total_excl_chapters": n_total,
                    "pct": round(100.0 * non_empty_extracted / max(1, n_total), 2),
                },
                "provision_level_accounting_coverage": {
                    "accounted": nc_accounted,
                    "total_excl_chapters": n_total,
                    "pct": round(100.0 * nc_accounted / max(1, n_total), 2),
                },
                "confirmed_mapping_coverage": {
                    "confirmed_mapped_provisions": nc_counts.get("confirmed_mapped", 0),
                    "partially_mapped_parents": partial_cnt,
                    "total_excl_chapters": n_total,
                    "pct_strict_confirmed": round(100.0 * nc_counts.get("confirmed_mapped", 0) / max(1, n_total), 2),
                    "operative_leaf_confirmed": confirmed_leaf,
                    "operative_leaf_total": len(operative_leafs),
                    "pct_operative_leaf_confirmed": round(100.0 * confirmed_leaf / max(1, len(operative_leafs)), 2),
                },
                "confirmed_no_counterpart_coverage": {
                    "count": no_cp_cnt,
                    "bucket": only_bucket_name,
                    "total_excl_chapters": n_total,
                    "pct": round(100.0 * no_cp_cnt / max(1, n_total), 2),
                },
                "partial_mapping_coverage": {
                    "count": partial_cnt,
                    "total_excl_chapters": n_total,
                    "pct": round(100.0 * partial_cnt / max(1, n_total), 2),
                },
                "unconfirmed_coverage": {
                    "count": unconf_cnt,
                    "total_excl_chapters": n_total,
                    "pct": round(100.0 * unconf_cnt / max(1, n_total), 2),
                },
                "source_verification_coverage": {
                    "verified_count": source_verified_cnt,
                    "total_excl_chapters": n_total,
                    "pct": round(100.0 * source_verified_cnt / max(1, n_total), 2),
                },
                "unconfirmed_provision_count": unconf_cnt,
                "completely_missing_provisions": nc_counts.get("missing", 0),
                "ambiguous_provisions": nc_counts.get("ambiguous", 0),
                "duplicate_flagged_provisions": nc_counts.get("duplicate", 0),
                "parser_exceptions_in_act": nc_counts.get("parser_error", 0),
                "source_verified_items_count": source_verified_cnt,
            },
        }

    res25 = _classify_act(inv25, pair_new_keys, pair_new_verified, pair_new_rel, new_only_keys, unconf_new_keys, "new_only", "Income-tax Act, 2025")
    res61 = _classify_act(inv61, pair_old_keys, pair_old_verified, pair_old_rel, old_only_keys, unconf_old_keys, "old_only", "Income-tax Act, 1961")

    report = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "map_path": map_path,
        "top_level_vs_granular_audit": {
            "new_act_sections_in_pairs": len(top_pairs_all_new),
            "new_act_sections_with_fine_mappings": len(top_pairs_fine_new),
            "new_act_sections_top_level_only": len(top_pairs_all_new - top_pairs_fine_new),
            "old_act_sections_in_pairs": len(top_pairs_all_old),
            "old_act_sections_with_fine_mappings": len(top_pairs_fine_old),
            "old_act_sections_top_level_only": len(top_pairs_all_old - top_pairs_fine_old),
        },
        "total_map_pairs": len(mdata.get("pairs", [])),
        "total_new_only": len(mdata.get("new_only", [])),
        "total_old_only": len(mdata.get("old_only", [])),
        "total_unconfirmed": len(mdata.get("unconfirmed", [])),
        "total_conflicts": len(mdata.get("conflicts", [])),
        "parser_exceptions_total": len(exc_data.get("exceptions", [])),
        "act_2025": res25,
        "act_1961": res61,
    }

    if write_outputs:
        os.makedirs(audit_dir, exist_ok=True)
        with open(os.path.join(audit_dir, "coverage_gaps.json"), "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=2, ensure_ascii=False)

        md_lines = _render_gap_markdown(report)
        with open(os.path.join(audit_dir, "coverage_report.md"), "w", encoding="utf-8") as fh:
            fh.write("\n".join(md_lines) + "\n")

    return report


def _render_gap_markdown(rep: dict) -> List[str]:
    tg = rep["top_level_vs_granular_audit"]
    a25 = rep["act_2025"]
    a61 = rep["act_1961"]
    m25 = a25["metrics"]
    m61 = a61["metrics"]

    lines = [
        "# Project 4 Part 1 — Granular Coverage & Gap Analysis Report",
        "",
        f"Generated: `{rep['generated_at']}` | Total pairs in map: `{rep['total_map_pairs']}` | Unconfirmed: `{rep['total_unconfirmed']}` | Conflicts: `{rep['total_conflicts']}`",
        "",
        "## 1. Independent Verification of Top-Level vs Finer-Level Mapping",
        "",
        f"- **2025 Act sections/Schedules in `pairs`**: `{tg['new_act_sections_in_pairs']}` total -> `{tg['new_act_sections_with_fine_mappings']}` with explicit subsection/clause/part/table mappings vs **`{tg['new_act_sections_top_level_only']}` mapped only at top level**.",
        f"- **1961 Act sections/Schedules in `pairs`**: `{tg['old_act_sections_in_pairs']}` total -> `{tg['old_act_sections_with_fine_mappings']}` with explicit subsection/clause/part mappings vs **`{tg['old_act_sections_top_level_only']}` mapped only at top level**.",
        "",
        "## 2. Separated Metrics (Non-Combined)",
        "",
        "| Metric | Income-tax Act, 2025 | Income-tax Act, 1961 |",
        "|---|---:|---:|",
        f"| 1. Structural inventory completeness (top-level units) | `{m25['structural_inventory_completeness']['top_level_accounted']} / {m25['structural_inventory_completeness']['top_level_units']} ({m25['structural_inventory_completeness']['top_level_pct']}%)` | `{m61['structural_inventory_completeness']['top_level_accounted']} / {m61['structural_inventory_completeness']['top_level_units']} ({m61['structural_inventory_completeness']['top_level_pct']}%)` |",
        f"| 2. Source extraction completeness | `{m25['source_extraction_completeness']['extracted_or_container']} / {m25['source_extraction_completeness']['total_excl_chapters']} ({m25['source_extraction_completeness']['pct']}%)` | `{m61['source_extraction_completeness']['extracted_or_container']} / {m61['source_extraction_completeness']['total_excl_chapters']} ({m61['source_extraction_completeness']['pct']}%)` |",
        f"| 3. Provision-level accounting coverage (excl. chapters) | `{m25['provision_level_accounting_coverage']['accounted']} / {m25['provision_level_accounting_coverage']['total_excl_chapters']} ({m25['provision_level_accounting_coverage']['pct']}%)` | `{m61['provision_level_accounting_coverage']['accounted']} / {m61['provision_level_accounting_coverage']['total_excl_chapters']} ({m61['provision_level_accounting_coverage']['pct']}%)` |",
        f"| 4a. Strict confirmed provisions (subtree-complete) | `{m25['confirmed_mapping_coverage']['confirmed_mapped_provisions']} / {m25['confirmed_mapping_coverage']['total_excl_chapters']} ({m25['confirmed_mapping_coverage']['pct_strict_confirmed']}%)` | `{m61['confirmed_mapping_coverage']['confirmed_mapped_provisions']} / {m61['confirmed_mapping_coverage']['total_excl_chapters']} ({m61['confirmed_mapping_coverage']['pct_strict_confirmed']}%)` |",
        f"| 4b. Confirmed operative leaf provisions | `{m25['confirmed_mapping_coverage']['operative_leaf_confirmed']} / {m25['confirmed_mapping_coverage']['operative_leaf_total']} ({m25['confirmed_mapping_coverage']['pct_operative_leaf_confirmed']}%)` | `{m61['confirmed_mapping_coverage']['operative_leaf_confirmed']} / {m61['confirmed_mapping_coverage']['operative_leaf_total']} ({m61['confirmed_mapping_coverage']['pct_operative_leaf_confirmed']}%)` |",
        f"| 4c. Confirmed no-counterpart (`new_only` / `old_only`) | `{m25['confirmed_no_counterpart_coverage']['count']} / {m25['confirmed_no_counterpart_coverage']['total_excl_chapters']} ({m25['confirmed_no_counterpart_coverage']['pct']}%)` | `{m61['confirmed_no_counterpart_coverage']['count']} / {m61['confirmed_no_counterpart_coverage']['total_excl_chapters']} ({m61['confirmed_no_counterpart_coverage']['pct']}%)` |",
        f"| 4d. Partial mapping container parents | `{m25['partial_mapping_coverage']['count']} / {m25['partial_mapping_coverage']['total_excl_chapters']} ({m25['partial_mapping_coverage']['pct']}%)` | `{m61['partial_mapping_coverage']['count']} / {m61['partial_mapping_coverage']['total_excl_chapters']} ({m61['partial_mapping_coverage']['pct']}%)` |",
        f"| 5. Unconfirmed provisions | `{m25['unconfirmed_coverage']['count']} / {m25['unconfirmed_coverage']['total_excl_chapters']} ({m25['unconfirmed_coverage']['pct']}%)` | `{m61['unconfirmed_coverage']['count']} / {m61['unconfirmed_coverage']['total_excl_chapters']} ({m61['unconfirmed_coverage']['pct']}%)` |",
        f"| 6. Completely missing / ambiguous provisions | `{m25['completely_missing_provisions']}` miss / `{m25['ambiguous_provisions']}` amb | `{m61['completely_missing_provisions']}` miss / `{m61['ambiguous_provisions']}` amb |",
        f"| 7. Parser exceptions / duplicate IDs | `{m25['parser_exceptions_in_act']}` err / `{m25['duplicate_flagged_provisions']}` dup | `{m61['parser_exceptions_in_act']}` err / `{m61['duplicate_flagged_provisions']}` dup |",
        f"| 8. Source-verified mapped items (`new text`+`old text`) | `{m25['source_verification_coverage']['verified_count']} / {m25['source_verification_coverage']['total_excl_chapters']} ({m25['source_verification_coverage']['pct']}%)` | `{m61['source_verification_coverage']['verified_count']} / {m61['source_verification_coverage']['total_excl_chapters']} ({m61['source_verification_coverage']['pct']}%)` |",
        "",
        "## 3. Breakdown by Provision Type (Income-tax Act, 2025)",
        "",
        "| Provision Type | Confirmed | Partial Parent | New-Only | Unconfirmed | Missing | Duplicate |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for pt, c in a25["by_provision_type"].items():
        lines.append(
            f"| `{pt}` | {c.get('confirmed_mapped',0)} | {c.get('partially_mapped',0)} | {c.get('new_only',0)} | {c.get('unconfirmed',0)} | {c.get('missing',0)} | {c.get('duplicate',0)} |"
        )

    lines.extend([
        "",
        "## 4. Breakdown by Provision Type (Income-tax Act, 1961)",
        "",
        "| Provision Type | Confirmed | Partial Parent | Old-Only | Unconfirmed | Missing | Duplicate |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ])
    for pt, c in a61["by_provision_type"].items():
        lines.append(
            f"| `{pt}` | {c.get('confirmed_mapped',0)} | {c.get('partially_mapped',0)} | {c.get('old_only',0)} | {c.get('unconfirmed',0)} | {c.get('missing',0)} | {c.get('duplicate',0)} |"
        )
    return lines


def main() -> None:
    ap = argparse.ArgumentParser(description="Analyze granular mapping gaps against hierarchical inventories")
    ap.add_argument("--map", default=DEFAULT_MAP_PATH)
    ap.add_argument("--audit-dir", default=DEFAULT_AUDIT_DIR)
    args = ap.parse_args()
    rep = analyze_gaps(map_path=args.map, audit_dir=args.audit_dir, write_outputs=True)
    # Print concise separated summary
    print(json.dumps({
        "top_level_vs_granular_audit": rep["top_level_vs_granular_audit"],
        "act_2025_metrics": rep["act_2025"]["metrics"],
        "act_1961_metrics": rep["act_1961"]["metrics"],
    }, indent=2))


if __name__ == "__main__":
    main()
