"""Phase 3: Migrate and revalidate all pre-repair mapping entries onto collision-free inventories."""

from __future__ import annotations

import json
import os
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Dict, List, Optional, Set, Tuple

from common import (
    _normalize_for_similarity,
    canon_base_key,
    detect_substantive_differences,
    extract_slice,
    parse_cbdt_ref,
)
from granular_mapper import (
    _format_ref_string,
    _key_aliases,
    _norm_part,
    _norm_sub,
    _node_to_ref,
    expand_granular_mappings,
)
from sources_io import DEFAULT_SOURCES_DIR, DEFAULT_SQLITE_PATH, load_statutes_from_sqlite

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_AUDIT_DIR = os.path.join(REPO_DIR, "audit")
DEFAULT_BACKUP_MAP = (
    r"C:\Users\91836\.gemini\antigravity\brain\d0ca69cc-d043-448d-9854-2d75408b47df\scratch\p4_phase0_backup_20261214_235647\project-4"
)


def _node_key(e: dict) -> Tuple[str, str, str]:
    return (e["canon_section"], _norm_sub(e.get("sub")), _norm_part(e.get("part")))


def _ref_key(ref: dict) -> Tuple[str, str, str]:
    return (canon_base_key(ref.get("section") or ""), _norm_sub(ref.get("sub")), _norm_part(ref.get("part")))


def _index_inv(items: List[dict]) -> Tuple[Dict[str, dict], Dict[Tuple[str, str, str], List[dict]], Dict[str, List[dict]]]:
    by_id: Dict[str, dict] = {}
    by_key: Dict[Tuple[str, str, str], List[dict]] = defaultdict(list)
    by_sec: Dict[str, List[dict]] = defaultdict(list)
    for e in items:
        by_id[e["id"]] = e
        if e["provision_type"] != "chapter":
            by_key[_node_key(e)].append(e)
            by_sec[e["canon_section"]].append(e)
    return by_id, by_key, by_sec


def _expand_range_keys(ck: str, sub: Optional[str], part: Optional[str], post_by_sec: Dict[str, List[dict]]) -> List[dict]:
    """Resolve compound/range refs like `(2) to (6)` or `(7) & (8)` or `Table: Sl. Nos. 13D, 13E` against post-repair inventory."""
    sec_nodes = post_by_sec.get(ck, [])
    if not sec_nodes:
        return []
    sn = (sub or "").strip()
    pn = _norm_part(part)
    hits: List[dict] = []

    if " to " in sn.lower():
        m = re.match(r"^\(?(\d+)\)?\s+to\s+\(?(\d+)\)?$", sn, re.I)
        if m:
            lo, hi = int(m.group(1)), int(m.group(2))
            for n in sec_nodes:
                ns = _norm_sub(n.get("sub"))
                if any(ns.startswith(f"({i})") for i in range(lo, hi + 1)) and not n.get("part"):
                    hits.append(n)
            return hits

    if "&" in sn or "," in sn:
        nums = re.findall(r"\((\d+[a-z]*)\)", sn, re.I)
        for num in nums:
            for n in sec_nodes:
                if _norm_sub(n.get("sub")) == f"({num.lower()})":
                    hits.append(n)
        if hits:
            return hits

    if ck.startswith("SCH_") and pn.startswith("table: sl. nos."):
        tail = pn.split("table: sl. nos.", 1)[1]
        for tok in re.split(r"\s*,\s*|\s+and\s+", tail):
            t = tok.strip()
            for n in sec_nodes:
                np = _norm_part(n.get("part"))
                if t.startswith("note ") and np == t:
                    hits.append(n)
                elif not t.startswith("note ") and np == f"table: sl. no. {t}":
                    hits.append(n)
        if hits:
            return hits

    if "sl. no" in pn and ("&" in pn or "," in pn):
        row_toks = re.findall(r"(\d+[a-z]?)", pn.split("sl. no", 1)[-1], re.I)
        for rt in row_toks:
            for n in sec_nodes:
                np = _norm_part(n.get("part"))
                if np == f"table: sl. no. {rt.lower()}":
                    hits.append(n)
        if hits:
            return hits

    return hits


def _resolve_ref_to_post_nodes(
    ref: dict,
    act_year: int,
    pre_by_key: Dict[Tuple[str, str, str], List[dict]],
    post_by_id: Dict[str, dict],
    post_by_key: Dict[Tuple[str, str, str], List[dict]],
    post_by_sec: Dict[str, List[dict]],
    mig_by_old_id: Dict[str, dict],
) -> Tuple[List[dict], str, List[str]]:
    """
    Resolve a pre-repair `{section, sub, part}` ref onto post-repair inventory node(s)
    with full migration provenance.
    Returns `(post_nodes, resolution_mode, flags)`.
    """
    k = _ref_key(ref)
    ck, sn, pn = k
    flags: List[str] = []

    if not ck:
        return [], "INVALID_EMPTY_SECTION", ["empty_canon_key"]

    # 1. Exact compound/range ref check first
    if "," in (ref.get("sub") or "") or " to " in (ref.get("sub") or "").lower() or "&" in (ref.get("sub") or "") or "&" in pn or "sl. nos." in pn or "," in pn:
        rng = _expand_range_keys(ck, ref.get("sub"), ref.get("part"), post_by_sec)
        if rng:
            return rng, "COMPOUND_RANGE_RESOLVED", flags

    # 2. Check exact match in pre-repair inventory -> walk canonical_id_migration.json
    pre_matches = pre_by_key.get(k, [])
    if not pre_matches and k[2] in ("1st proviso", "2nd proviso", "3rd proviso"):
        ord_map = {"1st proviso": "first proviso", "2nd proviso": "second proviso", "3rd proviso": "third proviso"}
        pre_matches = pre_by_key.get((ck, sn, ord_map[k[2]]), [])
        if not pre_matches:
            post_ord = post_by_key.get((ck, sn, ord_map[k[2]]), [])
            if post_ord:
                return post_ord, "NORMALIZED_ORDINAL_PROVISO", ["ordinal_label_normalized"]

    if len(pre_matches) > 1:
        flags.append(f"pre_repair_key_collided_dup({len(pre_matches)})")
        migrated_cands: List[dict] = []
        for pm in pre_matches:
            mrec = mig_by_old_id.get(pm["id"], {})
            nid = mrec.get("new_id")
            if mrec.get("status") == "REMOVED_AMENDMENT_FOOTNOTE_ARTIFACT":
                flags.append(f"removed_footnote_candidate:{pm['id']}")
                continue
            if nid and nid in post_by_id:
                cand = dict(post_by_id[nid])
                cand["_mig_old_id"] = pm["id"]
                cand["_mig_status"] = mrec.get("status", "UNKNOWN")
                migrated_cands.append(cand)
        return migrated_cands, "COLLIDED_DUP_CANDIDATES", flags

    if len(pre_matches) == 1:
        pm = pre_matches[0]
        mrec = mig_by_old_id.get(pm["id"], {})
        mst = mrec.get("status", "UNKNOWN")
        nid = mrec.get("new_id")
        if mst in ("REMOVED_AMENDMENT_FOOTNOTE_ARTIFACT", "REMOVED_PROSE_CHAPTER_ARTIFACT"):
            return [], mst, flags + [f"artifact_removed:{pm['id']}"]
        if nid and nid in post_by_id:
            pnode = post_by_id[nid]
            mode = "UNCHANGED_EXACT" if _node_key(pnode) == k and mst == "UNCHANGED_CANONICAL_ID" else f"MIGRATED_{mst}"
            if pm.get("text_hash") != pnode.get("text_hash"):
                flags.append("source_text_slice_changed")
            return [pnode], mode, flags
        # Fallback to direct post-repair alias lookup
        for al in _key_aliases(*k):
            if al in post_by_key:
                return post_by_key[al], "ALIAS_POST_MATCH", flags + ["migration_fallback_alias"]
        return [], "MIGRATION_TARGET_MISSING", flags + [f"missing_target:{pm['id']}->{nid}"]

    # 3. Pre-repair key absent (e.g. parser earlier omitted it, CBDT Table:33 typo, Part A on Schedule XI/XII, 194 without (1), Schedule XV(1))
    # Direct normalized aliases on post-repair inventory
    for al in _key_aliases(*k):
        if al in post_by_key:
            return post_by_key[al], "RECOVERED_DIRECT_IN_REPAIRED_INV", flags + ["absent_in_pre_inv_now_present"]

    # Handle CBDT `194 (Table: Sl. No. 1)` -> `194(1) (Table: Sl. No. 1)` or `393(1) (Table: Sl. No. 1(i))`
    if not sn and pn.startswith("table:"):
        m_row_sub = re.match(r"^table:\s*(?:sl\.\s*no\.\s*)?(\d+)", pn)
        if m_row_sub:
            rn = m_row_sub.group(1)
            row_hits = [
                n for n in post_by_sec.get(ck, [])
                if _norm_part(n.get("part")) == f"table: sl. no. {rn}" and n["provision_type"] == "table_row"
            ]
            if row_hits:
                return row_hits, "MATCHED_TABLE_ROW_VIA_SECTION", flags + ["sub_inferred_from_table_row"]

    # Handle Schedule XV/XI/XII Part refs or CBDT compound clauses
    if ck.startswith("SCH_") and pn.startswith("part ") and sn == pn.replace(" ", ""):
        hits = [n for n in post_by_sec.get(ck, []) if n["provision_type"] == "schedule_part" and _norm_part(n.get("part")) == pn]
        if hits:
            return hits, "MATCHED_SCHEDULE_PART", flags

    # Check if 1961 s. 2(24) / s. 10 / s. 11 / s. 13 sub-ref differs only by `Explanation`/`Proviso` qualifier omitted in CBDT title
    if not pn and sn:
        cand_same_sub = [n for n in post_by_sec.get(ck, []) if _norm_sub(n.get("sub")) == sn]
        if len(cand_same_sub) == 1:
            return cand_same_sub, "MATCHED_WITH_REPAIRED_PART", flags + [f"repaired_part:{cand_same_sub[0].get('part')}"]
        # Multiple candidates differing only by Explanation/Proviso? Filter to direct or return candidates for scoring
        if len(cand_same_sub) > 1:
            return cand_same_sub, "MULTI_PART_CANDIDATES", flags + ["part_disambiguation_needed"]

    # Check section-level fallback if exact key only exists as sub-node mismatch e.g. `Explanation` inside `clause`
    if pn and not sn:
        pn_hits = [n for n in post_by_sec.get(ck, []) if pn in _norm_part(n.get("part"))]
        if len(pn_hits) == 1:
            return pn_hits, "MATCHED_PART_DIRECTLY", flags

    # Fallback: parent section exists in post_by_sec -> check sub prefix or top-level section
    if not sn and not pn and ck in post_by_sec:
        sec_only = [n for n in post_by_sec[ck] if n["provision_type"] in ("section", "schedule", "omitted_provision", "repealed_provision")]
        if sec_only:
            return sec_only, "TOP_LEVEL_SECTION_MATCH", flags

    return [], "UNRESOLVED_REFERENCE", flags + [f"not_found:{k}"]


def _text_similarity(a: str, b: str, note: Optional[str] = None) -> Tuple[float, float, float, bool]:
    t1 = set(_normalize_for_similarity(a))
    t2 = set(_normalize_for_similarity(b))
    if not t1 or not t2:
        return 0.0, 0.0, 0.0, False
    inter = len(t1 & t2)
    cont = inter / min(len(t1), len(t2))
    jacc = inter / len(t1 | t2)
    ns = 0.0
    if note:
        nt = set(_normalize_for_similarity(note))
        if nt:
            ns = len(nt & t1) / max(1, len(nt))
    comb = 0.50 * cont + 0.35 * jacc + 0.15 * ns
    return comb, cont, jacc, False


def _choose_best_pair(
    c25: List[dict],
    c61: List[dict],
    raw_pair: dict,
    sec_2025: dict,
    sec_1961: dict,
) -> Tuple[Optional[dict], Optional[dict], str, float, List[str]]:
    """
    When either side returned multiple candidates (from `_DUP` collision resolution or `part` disambiguation),
    pick the genuine matching pair or flag `AMBIGUOUS` for reopening into `unconfirmed`.
    """
    if len(c25) == 1 and len(c61) == 1:
        n, o = c25[0], c61[0]
        sc, cont, jacc, _ = _text_similarity(
            n.get("source_text") or (sec_2025.get(n["canon_section"], {}).get("clean_body", "") if not n.get("sub") else ""),
            o.get("source_text") or (sec_1961.get(o["canon_section"], {}).get("clean_body", "") if not o.get("sub") else ""),
            raw_pair.get("note"),
        )
        return n, o, "EXACT_SINGLE", sc, []

    scored: List[Tuple[float, float, float, dict, dict]] = []
    for n in c25:
        nt = n.get("source_text") or ""
        for o in c61:
            ot = o.get("source_text") or ""
            sc, cont, jacc, _ = _text_similarity(nt, ot, raw_pair.get("note"))
            # Explicit 1961 citation check inside 2025 text
            if "income-tax act, 1961" in nt.lower() and o["canon_section"].lower() in nt.lower():
                sc = max(sc, 0.65)
            scored.append((sc, cont, jacc, n, o))
    scored.sort(key=lambda x: x[0], reverse=True)
    if not scored:
        return None, None, "NO_CANDIDATES", 0.0, ["empty_candidate_cross_product"]

    best_sc, best_cont, best_jacc, best_n, best_o = scored[0]
    second_sc = scored[1][0] if len(scored) > 1 else 0.0
    if best_sc >= 0.24 and (len(scored) == 1 or best_sc - second_sc >= 0.07 or best_cont >= 0.45):
        return best_n, best_o, "DISAMBIGUATED_BEST_MATCH", best_sc, [f"best={best_sc:.3f},second={second_sc:.3f}"]
    return best_n, best_o, "AMBIGUOUS_MULTI_CANDIDATE", best_sc, [f"ambiguous_tie(best={best_sc:.3f},second={second_sc:.3f},cands={len(scored)})"]


def run_phase3_migration_and_revalidation(
    backup_project_dir: str = DEFAULT_BACKUP_MAP,
    audit_dir: str = DEFAULT_AUDIT_DIR,
    out_map_path: Optional[str] = None,
    db_path: str = DEFAULT_SQLITE_PATH,
    sources_dir: str = DEFAULT_SOURCES_DIR,
) -> dict:
    old_map_path = os.path.join(backup_project_dir, "maps", "income_tax_2025.json")
    old_inv25_path = os.path.join(backup_project_dir, "audit", "inventory_2025.json")
    old_inv61_path = os.path.join(backup_project_dir, "audit", "inventory_1961.json")
    new_inv25_path = os.path.join(audit_dir, "inventory_2025.json")
    new_inv61_path = os.path.join(audit_dir, "inventory_1961.json")
    mig_path = os.path.join(audit_dir, "canonical_id_migration.json")

    if out_map_path is None:
        out_map_path = os.path.join(REPO_DIR, "maps", "income_tax_2025.json")

    with open(old_map_path, "r", encoding="utf-8") as fh:
        old_map = json.load(fh)
    with open(old_inv25_path, "r", encoding="utf-8") as fh:
        pre_items25 = json.load(fh)["items"]
    with open(old_inv61_path, "r", encoding="utf-8") as fh:
        pre_items61 = json.load(fh)["items"]
    with open(new_inv25_path, "r", encoding="utf-8") as fh:
        post_items25 = json.load(fh)["items"]
    with open(new_inv61_path, "r", encoding="utf-8") as fh:
        post_items61 = json.load(fh)["items"]
    with open(mig_path, "r", encoding="utf-8") as fh:
        mig_by_old_id = json.load(fh)["migration_by_old_id"]

    sec_2025, sec_1961, _ = load_statutes_from_sqlite(db_path=db_path, sources_dir=sources_dir)

    _, pre_key25, _ = _index_inv(pre_items25)
    _, pre_key61, _ = _index_inv(pre_items61)
    post_id25, post_key25, post_sec25 = _index_inv(post_items25)
    post_id61, post_key61, post_sec61 = _index_inv(post_items61)

    old_pairs = old_map.get("pairs", [])
    reval_records: List[dict] = []
    status_counts: Counter[str] = Counter()
    defect_counts: Counter[str] = Counter()

    # Pass 1: Resolve all 8,634 existing pairs individually
    resolved_rows: List[dict] = []
    reopened_unconfirmed: List[dict] = []
    new_only_extra: List[dict] = []
    old_only_extra: List[dict] = []

    for idx_p, p in enumerate(old_pairs):
        nr = p["new"]
        or_ = p["old"]
        rel_orig = p["relation"]
        conf_against = list(p.get("confirmed_against") or [])
        note_orig = p.get("note")

        c25, m25, fl25 = _resolve_ref_to_post_nodes(nr, 2025, pre_key25, post_id25, post_key25, post_sec25, mig_by_old_id)
        c61, m61, fl61 = _resolve_ref_to_post_nodes(or_, 1961, pre_key61, post_id61, post_key61, post_sec61, mig_by_old_id)

        all_flags = list(fl25) + list(fl61)
        is_structural_bridge = any("536" in str(x) or "297" in str(x) or "115BBE" in str(x) or "incometaxactcompares" in str(x) or "Navigator" in str(x) or "Finance Act, 2026" in str(x) for x in conf_against)
        is_cbdt_official = any("incometaxactcompares" in str(x) or "utilityincometaxacts" in str(x) or "Navigator" in str(x) for x in conf_against)

        if not c25 or not c61:
            disp = "REOPENED_BROKEN_OR_ARTIFACT_REF"
            for f in all_flags:
                defect_counts[f.split(":")[0]] += 1
            status_counts[disp] += 1
            # Salvage any surviving side ONLY into existing unconfirmed queue for Phase 4 verification
            n_str = _format_ref_string(c25[0]) if c25 else f"{nr['section']}{nr.get('sub') or ''}" + (f" ({nr['part']})" if nr.get("part") else "")
            o_str = _format_ref_string(c61[0]) if c61 else f"{or_['section']}{or_.get('sub') or ''}" + (f" ({or_['part']})" if or_.get("part") else "")
            reopened_unconfirmed.append({
                "new": n_str,
                "old": o_str,
                "why": f"Reopened in Phase 3 revalidation ({m25} / {m61}): {', '.join(all_flags) or 'broken reference after parser fix'}. Original relation={rel_orig}.",
            })
            reval_records.append({
                "pre_pair_index": idx_p,
                "old_pair": p,
                "disposition": disp,
                "new_mode": m25,
                "old_mode": m61,
                "flags": all_flags,
            })
            continue

        # Range/compound pairs stay intact as validated compound correspondences when every endpoint exists in post-repair inventory
        is_compound = ("COMPOUND_RANGE_RESOLVED" in (m25, m61))
        if is_compound:
            new_ref = {"section": nr["section"]}
            if nr.get("sub") is not None:
                new_ref["sub"] = nr["sub"]
            if nr.get("part") is not None:
                new_ref["part"] = nr["part"]
            old_ref = {"act": or_.get("act", "43 of 1961"), "section": or_["section"]}
            if or_.get("sub") is not None:
                old_ref["sub"] = or_["sub"]
            if or_.get("part") is not None:
                old_ref["part"] = or_["part"]
            resolved_rows.append({
                "pre_pair_index": idx_p,
                "n_id": f"RANGE:{_node_key(c25[0])}",
                "o_id": f"RANGE:{_node_key(c61[0])}",
                "new_ref": new_ref,
                "old_ref": old_ref,
                "relation": rel_orig,
                "confirmed_against": conf_against,
                "note": note_orig,
                "score": 0.70,
                "disposition": "VALIDATED_COMPOUND_RANGE",
                "flags": all_flags,
            })
            status_counts["VALIDATED_COMPOUND_RANGE"] += 1
            reval_records.append({
                "pre_pair_index": idx_p,
                "old_pair": p,
                "disposition": "VALIDATED_COMPOUND_RANGE",
                "new_ids": [x["id"] for x in c25],
                "old_ids": [x["id"] for x in c61],
                "flags": all_flags,
            })
            continue

        n_post, o_post, pick_mode, sc, pick_flags = _choose_best_pair(c25, c61, p, sec_2025, sec_1961)
        all_flags.extend(pick_flags)

        if n_post is None or o_post is None or pick_mode == "AMBIGUOUS_MULTI_CANDIDATE":
            disp = "REOPENED_COLLISION_AMBIGUOUS"
            status_counts[disp] += 1
            defect_counts["collision_ambiguous"] += 1
            n_str = _format_ref_string(n_post) if n_post else f"{nr['section']}{nr.get('sub') or ''}"
            o_str = _format_ref_string(o_post) if o_post else f"{or_['section']}{or_.get('sub') or ''}"
            reopened_unconfirmed.append({
                "new": n_str,
                "old": o_str,
                "why": f"Reopened in Phase 3: prior collided key could not disambiguate uniquely ({'; '.join(all_flags)}).",
            })
            reval_records.append({
                "pre_pair_index": idx_p,
                "old_pair": p,
                "disposition": disp,
                "flags": all_flags,
            })
            continue

        # Check omission state (an omitted 1961 provision cannot remain confirmed as an active counterpart unless structural override like 443/447? Actually FA2026 moved 443/447 to new_only)
        if o_post.get("is_omitted") and not is_structural_bridge:
            disp = "REOPENED_OMITTED_COUNTERPART"
            status_counts[disp] += 1
            defect_counts["omitted_in_pairs"] += 1
            old_only_extra.append({
                **_node_to_ref(o_post, act="43 of 1961"),
                "why": f"Reclassified from pair to old_only during Phase 3: post-repair inventory marks {o_post['id']} as omitted ({o_post['source_text'][:100]}).",
            })
            reopened_unconfirmed.append({
                "new": _format_ref_string(n_post),
                "old": _format_ref_string(o_post),
                "why": f"Reopened in Phase 3: paired 1961 provision {o_post['id']} is omitted/repealed in source text; verify actual active source if any.",
            })
            reval_records.append({"pre_pair_index": idx_p, "old_pair": p, "disposition": disp, "flags": all_flags})
            continue

        # Revalidate text similarity & substantive differences on migrated slices
        n_txt = n_post.get("source_text") or sec_2025.get(n_post["canon_section"], {}).get("clean_body", "")
        o_txt = o_post.get("source_text") or sec_1961.get(o_post["canon_section"], {}).get("clean_body", "")
        _, cont, jacc, _ = _text_similarity(n_txt, o_txt, note_orig)
        explicit_cite = ("income-tax act, 1961" in n_txt.lower() and o_post["canon_section"].lower() in n_txt.lower())

        # Weak granular false-positive check (preserve verified top-level CBDT & manual statutory bridges!)
        is_top_level = (not n_post.get("sub") and not n_post.get("part") and not o_post.get("sub") and not o_post.get("part"))
        has_valid_text = bool(
            sc >= 0.22
            or cont >= 0.28
            or explicit_cite
            or is_structural_bridge
            or (is_top_level and is_cbdt_official and cont >= 0.14)
        )
        # Re-run `verify_text_overlap` for section/top-level refs whose node slice is short intro header
        if not has_valid_text and n_post["canon_section"] in sec_2025 and o_post["canon_section"] in sec_1961:
            n_slice = extract_slice(sec_2025[n_post["canon_section"]]["text"], sub=n_post.get("sub"), part=n_post.get("part"))
            o_slice = extract_slice(sec_1961[o_post["canon_section"]]["text"], sub=o_post.get("sub"), part=o_post.get("part"))
            sc2, cont2, jacc2, _ = _text_similarity(n_slice, o_slice, note_orig)
            if sc2 >= 0.24 or cont2 >= 0.30:
                has_valid_text = True
                sc, cont, jacc = max(sc, sc2), max(cont, cont2), max(jacc, jacc2)

        if not has_valid_text:
            disp = "REOPENED_LOW_TEXT_SUPPORT"
            status_counts[disp] += 1
            defect_counts["low_text_support"] += 1
            reopened_unconfirmed.append({
                "new": _format_ref_string(n_post),
                "old": _format_ref_string(o_post),
                "why": f"Reopened in Phase 3: insufficient textual overlap on repaired slices (comb={sc:.3f}, cont={cont:.3f}, jacc={jacc:.3f}; orig_relation={rel_orig}).",
            })
            reval_records.append({
                "pre_pair_index": idx_p,
                "old_pair": p,
                "new_id": n_post["id"],
                "old_id": o_post["id"],
                "disposition": disp,
                "score": round(sc, 4),
                "flags": all_flags,
            })
            continue

        # Check relation integrity (`same` with substantive deltas -> downgrade to `partly`)
        new_rel = rel_orig
        new_note = note_orig
        if rel_orig == "same":
            diff = detect_substantive_differences(n_txt, o_txt)
            if diff.get("has_diff"):
                new_rel = "partly"
                dnote = "Phase 3 substantive delta check: " + "; ".join(diff["reasons"][:3])
                new_note = f"{new_note}; {dnote}" if new_note else dnote
                all_flags.append("same_downgraded_substantive_diff")
                defect_counts["same_downgraded_substantive_diff"] += 1

        new_ref = _node_to_ref(n_post)
        old_ref = _node_to_ref(o_post, act=or_.get("act", "43 of 1961"))
        migrated_changed = (_node_key(n_post) != _ref_key(nr)) or (_node_key(o_post) != _ref_key(or_))
        if pick_mode == "DISAMBIGUATED_BEST_MATCH":
            disp = "MIGRATED_DISAMBIGUATED_COLLISION"
        elif migrated_changed:
            disp = "MIGRATED_CANONICAL_PATH_UPDATED"
        elif new_rel != rel_orig:
            disp = "REVALIDATED_RELATION_DOWNGRADED"
        else:
            disp = "REVALIDATED_UNCHANGED"
        status_counts[disp] += 1
        for f in all_flags:
            if "source_text_slice_changed" in f or "collided" in f:
                defect_counts[f.split("(")[0]] += 1

        resolved_rows.append({
            "pre_pair_index": idx_p,
            "n_id": n_post["id"],
            "o_id": o_post["id"],
            "new_ref": new_ref,
            "old_ref": old_ref,
            "relation": new_rel,
            "confirmed_against": conf_against,
            "note": new_note,
            "score": sc,
            "disposition": disp,
            "flags": all_flags,
        })
        reval_records.append({
            "pre_pair_index": idx_p,
            "old_pair": p,
            "new_id": n_post["id"],
            "old_id": o_post["id"],
            "new_relation": new_rel,
            "disposition": disp,
            "score": round(sc, 4),
            "flags": all_flags,
        })

    # Pass 2: Many-to-many cluster & duplicate check across migrated pairs
    cnt25_by_id = Counter(r["n_id"] for r in resolved_rows)
    cnt61_by_id = Counter(r["o_id"] for r in resolved_rows)
    dedup_seen: Dict[Tuple[Tuple[str, str, str], Tuple[str, str, str]], dict] = {}

    for r in resolved_rows:
        # Reject weak members inside bloated >3 x >3 many-to-many clusters so no Cartesian artifacts survive
        is_struct_pair = any("Navigator" in s or "incometaxactcompares" in s or "536" in s for s in r["confirmed_against"])
        if cnt25_by_id[r["n_id"]] > 3 and cnt61_by_id[r["o_id"]] > 3 and r["score"] < 0.35 and not is_struct_pair:
            status_counts["REOPENED_M2M_CARTESIAN_PRUNED"] += 1
            defect_counts["m2m_cartesian_pruned"] += 1
            reopened_unconfirmed.append({
                "new": _format_ref_string({"section": r["new_ref"]["section"], "sub": r["new_ref"].get("sub"), "part": r["new_ref"].get("part")}),
                "old": _format_ref_string({"section": r["old_ref"]["section"], "sub": r["old_ref"].get("sub"), "part": r["old_ref"].get("part")}),
                "why": f"Reopened in Phase 3: pruned weak link inside many-to-many cluster (deg_new={cnt25_by_id[r['n_id']]}, deg_old={cnt61_by_id[r['o_id']]}, score={r['score']:.3f}).",
            })
            continue

        sig = (_ref_key(r["new_ref"]), _ref_key(r["old_ref"]))
        if sig in dedup_seen:
            status_counts["DEDUPLICATED_POST_MIGRATION"] += 1
            defect_counts["duplicate_pair_merged"] += 1
            prev = dedup_seen[sig]
            for src in r["confirmed_against"]:
                if src not in prev["confirmed_against"]:
                    prev["confirmed_against"].append(src)
            if r["note"] and r["note"] not in (prev.get("note") or ""):
                prev["note"] = f"{prev['note']}; {r['note']}" if prev.get("note") else r["note"]
            continue

        pair_obj = {
            "new": r["new_ref"],
            "old": r["old_ref"],
            "relation": r["relation"],
            "confirmed_against": r["confirmed_against"],
            "note": r["note"],
        }
        dedup_seen[sig] = pair_obj

    migrated_pairs = list(dedup_seen.values())

    # Pass 3: Migrate `new_only`, `old_only`, and `unconfirmed` cleanly onto repaired references
    def _migrate_single_entry(entry: dict, act_year: int) -> Optional[dict]:
        is_new = (act_year == 2025)
        pre_k = pre_key25 if is_new else pre_key61
        post_i = post_id25 if is_new else post_id61
        post_k = post_key25 if is_new else post_key61
        post_s = post_sec25 if is_new else post_sec61
        cands, mode, _ = _resolve_ref_to_post_nodes(entry, act_year, pre_k, post_i, post_k, post_s, mig_by_old_id)
        if mode in ("REMOVED_AMENDMENT_FOOTNOTE_ARTIFACT", "REMOVED_PROSE_CHAPTER_ARTIFACT"):
            return None
        if len(cands) == 1:
            out = _node_to_ref(cands[0], act=entry.get("act") if not is_new else None)
            out["why"] = entry["why"]
            return out
        return entry

    migrated_new_only: List[dict] = []
    seen_no: Set[Tuple[str, str, str]] = set()
    for it in old_map.get("new_only", []) + new_only_extra:
        mi = _migrate_single_entry(it, 2025)
        if mi is None:
            continue
        k = _ref_key(mi)
        if k not in seen_no:
            seen_no.add(k)
            migrated_new_only.append(mi)

    migrated_old_only: List[dict] = []
    seen_oo: Set[Tuple[str, str, str]] = set()
    for it in old_map.get("old_only", []) + old_only_extra:
        mi = _migrate_single_entry(it, 1961)
        if mi is None:
            continue
        k = _ref_key(mi)
        if k not in seen_oo:
            seen_oo.add(k)
            migrated_old_only.append(mi)

    def _migrate_unconf_str(raw: str, act_year: int) -> str:
        raw_s = (raw or "").strip()
        if not raw_s:
            return ""
        pr = parse_cbdt_ref(raw_s, act_year)
        if not pr:
            return raw_s
        pre_k = pre_key25 if act_year == 2025 else pre_key61
        post_i = post_id25 if act_year == 2025 else post_id61
        post_k = post_key25 if act_year == 2025 else post_key61
        post_s = post_sec25 if act_year == 2025 else post_sec61
        cands, mode, _ = _resolve_ref_to_post_nodes(pr, act_year, pre_k, post_i, post_k, post_s, mig_by_old_id)
        if mode in ("REMOVED_AMENDMENT_FOOTNOTE_ARTIFACT", "REMOVED_PROSE_CHAPTER_ARTIFACT"):
            return ""
        if len(cands) == 1:
            return _format_ref_string(cands[0])
        return raw_s

    migrated_unconfirmed: List[dict] = []
    seen_unconf: Set[Tuple[str, str]] = set()
    unconf_migrated_count = 0
    unconf_dropped_artifact = 0
    for u in old_map.get("unconfirmed", []) + reopened_unconfirmed:
        n_new = _migrate_unconf_str(str(u.get("new") or ""), 2025)
        o_new = _migrate_unconf_str(str(u.get("old") or ""), 1961)
        if (u.get("new") and not n_new) or (u.get("old") and not o_new):
            unconf_dropped_artifact += 1
            continue
        if n_new != str(u.get("new") or "") or o_new != str(u.get("old") or ""):
            unconf_migrated_count += 1
        sig = (n_new, o_new)
        if sig not in seen_unconf:
            seen_unconf.add(sig)
            migrated_unconfirmed.append({"new": n_new, "old": o_new, "why": u["why"]})

    # Pass 4: Account for any remaining newly separated post-repair nodes (`expand_granular_mappings`)
    # Note: items reopened in Phase 3 stay in `migrated_unconfirmed` (so acc25/acc61 marks them accounted -> Phase 4 resolves them!)
    final_pairs, final_new_only, final_old_only, final_unconfirmed = expand_granular_mappings(
        pairs_raw=migrated_pairs,
        new_only=migrated_new_only,
        old_only=migrated_old_only,
        unconfirmed=migrated_unconfirmed,
        sec_2025=sec_2025,
        sec_1961=sec_1961,
        audit_dir=audit_dir,
    )

    out_map = {
        "new_act": old_map["new_act"],
        "old_acts": old_map["old_acts"],
        "tables_used": old_map["tables_used"],
        "pairs": final_pairs,
        "new_only": final_new_only,
        "old_only": final_old_only,
        "unconfirmed": final_unconfirmed,
        "conflicts": old_map.get("conflicts", []),
        "metadata": {
            **old_map.get("metadata", {}),
            "phase3_migrated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "pre_repair_pair_count": len(old_pairs),
            "post_migration_pair_count": len(final_pairs),
            "reopened_to_unconfirmed": len(reopened_unconfirmed),
        },
    }
    with open(out_map_path, "w", encoding="utf-8") as fh:
        json.dump(out_map, fh, indent=2, ensure_ascii=False)

    reval_summary = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "pre_repair_pairs_audited": len(old_pairs),
        "post_migration_pairs_before_expansion": len(migrated_pairs),
        "post_expansion_pairs_total": len(final_pairs),
        "post_expansion_new_only_total": len(final_new_only),
        "post_expansion_old_only_total": len(final_old_only),
        "post_expansion_unconfirmed_total": len(final_unconfirmed),
        "unconfirmed_migrated_paths": unconf_migrated_count,
        "unconfirmed_artifact_dropped": unconf_dropped_artifact,
        "disposition_breakdown": dict(status_counts),
        "defect_breakdown": dict(defect_counts),
        "records": reval_records,
    }
    reval_path = os.path.join(audit_dir, "existing_mapping_revalidation.json")
    with open(reval_path, "w", encoding="utf-8") as fh:
        json.dump(reval_summary, fh, indent=2, ensure_ascii=False)

    md_lines = [
        "# Phase 3 — Existing Mapping Migration & Revalidation Report",
        "",
        f"Generated: `{reval_summary['generated_at']}`",
        "",
        "## Summary Counts",
        "",
        f"- Pre-repair pairs audited: **{len(old_pairs)}**",
        f"- Post-migration pairs (before new-node expansion): **{len(migrated_pairs)}**",
        f"- Post-expansion pairs total: **{len(final_pairs)}**",
        f"- Post-expansion `new_only`: **{len(final_new_only)}**",
        f"- Post-expansion `old_only`: **{len(final_old_only)}**",
        f"- Post-expansion `unconfirmed` (work queue for Phase 4): **{len(final_unconfirmed)}**",
        f"- Existing `unconfirmed` path strings migrated: **{unconf_migrated_count}** (artifact-removed dropped: **{unconf_dropped_artifact}**)",
        "",
        "## Pair Dispositions (8,634 Audited Pairs)",
        "",
        "| Disposition | Count |",
        "|---|---:|",
    ]
    for k, v in sorted(status_counts.items(), key=lambda kv: -kv[1]):
        md_lines.append(f"| `{k}` | {v} |")
    md_lines.extend(["", "## Defects & Adjustments Detected", "", "| Defect / Check | Count |", "|---|---:|"])
    for k, v in sorted(defect_counts.items(), key=lambda kv: -kv[1]):
        md_lines.append(f"| `{k}` | {v} |")

    md_path = os.path.join(audit_dir, "mapping_migration_report.md")
    with open(md_path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(md_lines) + "\n")

    return {k: v for k, v in reval_summary.items() if k != "records"}


if __name__ == "__main__":
    summary = run_phase3_migration_and_revalidation()
    print(json.dumps(summary, indent=2))
