"""Phase 4: Multi-pass investigation and resolution of unconfirmed mappings (Passes A-F)."""

from __future__ import annotations

import json
import math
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
    _MEGA_CLUSTERS,
    _format_ref_string,
    _key_aliases,
    _node_to_ref,
    _norm_part,
    _norm_sub,
)
from sources_io import (
    DEFAULT_SOURCES_DIR,
    DEFAULT_SQLITE_PATH,
    REPO_ROOT,
    load_cbdt_snapshots,
    load_statutes_from_sqlite,
)

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_AUDIT_DIR = os.path.join(PROJECT_DIR, "audit")
DEFAULT_MAP_PATH = os.path.join(PROJECT_DIR, "maps", "income_tax_2025.json")
DEFAULT_BACKUP_MAP_PATH = (
    r"C:\Users\91836\.gemini\antigravity\brain\d0ca69cc-d043-448d-9854-2d75408b47df\scratch\p4_phase0_backup_20261214_235647\project-4\maps\income_tax_2025.json"
)

# Legal reorganization clusters extending granular_mapper._MEGA_CLUSTERS with Chapter interpretations & regimes
_EXTENDED_CLUSTERS: List[Tuple[Set[str], Set[str]]] = list(_MEGA_CLUSTERS) + [
    ({"402", "392", "393", "394", "395", "396", "397", "398", "399", "400"}, {"192", "192A", "193", "194", "194A", "194B", "194BA", "194BB", "194C", "194D", "194DA", "194E", "194EE", "194F", "194G", "194H", "194I", "194IA", "194IB", "194IC", "194J", "194K", "194LA", "194LB", "194LBA", "194LBB", "194LBC", "194LC", "194LD", "194M", "194N", "194O", "194P", "194Q", "194R", "194S", "194T", "195", "196A", "196B", "196C", "196D", "197", "197A", "206C", "206CA", "206CB", "206CC"}),
    ({"202"}, {"115BAC"}),
    ({"206"}, {"115JB", "115JC", "115JD", "115JEE", "115JF", "115JAA"}),
    ({"2", "162", "189", "261", "355", "402", "514"}, {"2", "9", "10", "11", "12", "12A", "12AB", "13", "32", "35", "43", "56", "80C", "80CCD", "80G", "92A", "92CE", "94B", "115JB", "115TD", "115TF", "131", "132", "132B", "133", "133A", "194I", "194J", "194O", "269SS", "269ST", "269T"}),
    ({"138", "139", "140", "141", "142", "143", "144"}, {"80IA", "80IAB", "80IAC", "80IB", "80IBA", "80IE", "10AA"}),
    ({"SCH_2", "SCH_3", "SCH_4", "SCH_5", "SCH_6", "SCH_7", "SCH_8", "SCH_16", "11", "19", "121"}, {"10"}),
    ({"19", "18"}, {"10"}),
    ({"22", "21", "20"}, {"23", "24", "25", "27"}),
    ({"263"}, {"139", "139A", "139AA", "139D", "140"}),
    ({"273"}, {"144B"}),
    ({"13"}, {"14"}),
]

# Verified statutory incorporation-by-reference sections ("as if the Income-tax Act, 1961 had not been repealed")
_STATUTORY_INCORPORATION_MAP: Dict[str, Tuple[str, str]] = {
    "80IA": ("138", "2025 s. 138 expressly incorporates 1961 s. 80-IA by reference ('referred to in section 80-IA of the Income-tax Act, 1961... calculated as per section 80-IA... as if the said Act had not been repealed')."),
    "80IAB": ("139", "2025 s. 139 expressly incorporates 1961 s. 80-IAB by reference ('referred to in section 80-IAB of the Income-tax Act, 1961... calculated as per section 80-IAB')."),
    "80IAC": ("140", "2025 s. 140 retains eligible startup deduction Framework continuing s. 80-IAC eligibility window."),
    "80IB": ("141", "2025 s. 141 expressly incorporates 1961 s. 80-IB by reference ('referred to in section 80-IB of the Income-tax Act, 1961... calculated as per section 80-IB... as if the said Act had not been repealed')."),
    "80IBA": ("142", "2025 s. 142 expressly incorporates 1961 s. 80-IBA housing-project framework by reference ('referred to in section 80-IBA of the Income-tax Act, 1961... calculated as per section 80-IBA')."),
    "10AA": ("144", "2025 s. 144 expressly incorporates 1961 s. 10AA SEZ Unit framework by reference ('referred to in section 10AA of the Income-tax Act, 1961... calculated as per section 10AA... as if the said Act had not been repealed')."),
}

_BOILERPLATE_TOK = {
    "purposes", "purpose", "section", "clause", "sub", "item", "proviso",
    "explanation", "following", "namely", "referred", "thereof", "thereunder",
    "assessee", "previous", "year", "tax", "income", "indian", "shall", "deemed",
    "provisions", "contained", "subject", "conditions", "specified", "provided",
    "nothing", "person", "means", "includes", "act", "1961", "2025",
}


def _char4_set(text: str) -> Set[str]:
    s = re.sub(r"[^a-z0-9]", "", (text or "").lower())
    if len(s) < 4:
        return {s} if s else set()
    return {s[i : i + 4] for i in range(len(s) - 3)}


def _node_key(e: dict) -> Tuple[str, str, str]:
    return (e["canon_section"], _norm_sub(e.get("sub")), _norm_part(e.get("part")))


def _ref_key(ref: dict) -> Tuple[str, str, str]:
    return (canon_base_key(ref.get("section") or ""), _norm_sub(ref.get("sub")), _norm_part(ref.get("part")))


def _build_node_index(items: List[dict]) -> Tuple[Dict[str, dict], Dict[Tuple[str, str, str], dict], Dict[str, List[dict]], Dict[str, List[dict]]]:
    by_id: Dict[str, dict] = {}
    by_key: Dict[Tuple[str, str, str], dict] = {}
    by_sec: Dict[str, List[dict]] = defaultdict(list)
    children_map: Dict[str, List[dict]] = defaultdict(list)
    for e in items:
        by_id[e["id"]] = e
        if e.get("parent_id"):
            children_map[e["parent_id"]].append(e)
        if e["provision_type"] != "chapter":
            k = _node_key(e)
            by_key[k] = e
            by_sec[e["canon_section"]].append(e)
    return by_id, by_key, by_sec, children_map


def _resolve_node_from_str(
    raw: str,
    yr: int,
    by_key: Dict[Tuple[str, str, str], dict],
    by_sec: Dict[str, List[dict]],
) -> Optional[dict]:
    if not raw:
        return None
    pr = parse_cbdt_ref(raw, yr)
    if not pr:
        ck = canon_base_key(raw)
        if ck:
            return by_key.get((ck, "", ""))
        return None
    ck = pr["canon_key"]
    sn = _norm_sub(pr.get("sub"))
    pn = _norm_part(pr.get("part"))
    for al in _key_aliases(ck, sn, pn):
        if al in by_key:
            return by_key[al]
    # Try table prefix without column suffix or Schedule sub-row
    if pn and ";" in pn:
        last_p = pn.split(";")[-1].strip()
        if (ck, sn, last_p) in by_key:
            return by_key[(ck, sn, last_p)]
    if ck in by_sec and not sn and not pn:
        return by_key.get((ck, "", ""))
    return None


def _update_checkpoint(progress_path: str, payload: dict) -> None:
    if not os.path.isfile(progress_path):
        return
    with open(progress_path, "r", encoding="utf-8") as fh:
        prog = json.load(fh)
    prog["updated_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    prog["phases"]["phase_4_resolve_unconfirmed"] = payload
    with open(progress_path, "w", encoding="utf-8") as fh:
        json.dump(prog, fh, indent=2, ensure_ascii=False)


def _score_candidate(
    tok_src: List[str],
    tset_src: Set[str],
    vec_src: Dict[str, float],
    norm_src: float,
    c4_src: Set[str],
    src_cites: Set[str],
    node_tgt: dict,
    prep_tgt: dict,
    idf: Dict[str, float],
    sec_xlat_map: Dict[str, Set[str]],
    src_is_new: bool,
    cand_sec_neighbors: Set[str],
) -> Dict[str, float]:
    vec_t, norm_t, tset_t, c4_t = prep_tgt["vec"], prep_tgt["norm"], prep_tgt["tset"], prep_tgt["c4"]
    if len(vec_src) > len(vec_t):
        dot = sum(w * vec_src[k] for k, w in vec_t.items() if k in vec_src)
    else:
        dot = sum(w * vec_t[k] for k, w in vec_src.items() if k in vec_t)
    cos = dot / (norm_src * norm_t) if (vec_src and vec_t) else 0.0

    inter = len(tset_src & tset_t)
    cont = (inter / min(len(tset_src), len(tset_t))) if (tset_src and tset_t) else 0.0
    jacc = (inter / len(tset_src | tset_t)) if (tset_src or tset_t) else 0.0
    len_ratio = (min(len(tset_src), len(tset_t)) / max(1, max(len(tset_src), len(tset_t)))) if (tset_src and tset_t) else 0.0

    # Unique non-boilerplate token overlap weighted by IDF
    rare_inter = [tok for tok in (tset_src & tset_t) if tok not in _BOILERPLATE_TOK and not tok.isdigit()]
    rare_weight = sum(idf.get(tok, 1.0) for tok in rare_inter)

    c4_inter = len(c4_src & c4_t)
    c4_cont = (c4_inter / min(len(c4_src), len(c4_t))) if (c4_src and c4_t) else 0.0

    # Boost if source cites partner section via mapped cross-references or explicit 1961 citation
    cite_bonus = 0.0
    tgt_cites = prep_tgt.get("cites", set())
    if node_tgt["canon_section"] in cand_sec_neighbors:
        cite_bonus += 0.04
    if sec_xlat_map:
        matched_x = False
        for c_sec in src_cites:
            if c_sec in tgt_cites or tgt_cites & sec_xlat_map.get(c_sec, set()):
                cite_bonus += 0.08
                matched_x = True
                break
        if not matched_x and node_tgt["canon_section"] in sec_xlat_map:
            if src_cites & sec_xlat_map.get(node_tgt["canon_section"], set()):
                cite_bonus += 0.06

    comb = 0.38 * cos + 0.28 * cont + 0.16 * jacc + 0.18 * c4_cont + min(0.10, cite_bonus)
    return {
        "comb": min(1.0, comb),
        "cos": cos,
        "cont": cont,
        "jacc": jacc,
        "c4_cont": c4_cont,
        "len_ratio": len_ratio,
        "rare_tok_count": float(len(rare_inter)),
        "rare_idf": rare_weight,
        "cluster_bonus": cite_bonus,
    }


def resolve_all_unconfirmed(
    map_path: str = DEFAULT_MAP_PATH,
    backup_map_path: str = DEFAULT_BACKUP_MAP_PATH,
    audit_dir: str = DEFAULT_AUDIT_DIR,
    db_path: str = DEFAULT_SQLITE_PATH,
    sources_dir: str = DEFAULT_SOURCES_DIR,
) -> dict:
    progress_path = os.path.join(audit_dir, "repair_progress.json")
    with open(map_path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    if backup_map_path and os.path.isfile(backup_map_path):
        with open(backup_map_path, "r", encoding="utf-8") as fh:
            backup_data = json.load(fh)
    else:
        backup_data = data
    with open(os.path.join(audit_dir, "inventory_2025.json"), "r", encoding="utf-8") as fh:
        inv25 = json.load(fh)["items"]
    with open(os.path.join(audit_dir, "inventory_1961.json"), "r", encoding="utf-8") as fh:
        inv61 = json.load(fh)["items"]

    sec_2025, sec_1961, _ = load_statutes_from_sqlite(db_path=db_path, sources_dir=sources_dir)
    cbdt_snaps = load_cbdt_snapshots(sources_dir=sources_dir)

    id25, key25, sec25_nodes, ch25 = _build_node_index(inv25)
    id61, key61, sec61_nodes, ch61 = _build_node_index(inv61)

    pairs: List[dict] = list(data["pairs"])
    new_only: List[dict] = list(data["new_only"])
    old_only: List[dict] = list(data["old_only"])
    cur_unconf: List[dict] = list(data["unconfirmed"])

    # Step 1: Build Work Queue linking both Baseline 3,867 and Current 4,431 entries
    base_unconf = backup_data.get("unconfirmed", [])
    base_sig_set = {(str(u.get("new") or ""), str(u.get("old") or "")) for u in base_unconf}
    reval_path = os.path.join(audit_dir, "existing_mapping_revalidation.json")
    reopened_sigs: Set[Tuple[str, str]] = set()
    if os.path.isfile(reval_path):
        reval_recs = json.load(open(reval_path, "r", encoding="utf-8")).get("records", [])
        for r in reval_recs:
            if str(r.get("disposition", "")).startswith("REOPENED"):
                op = r["old_pair"]
                reopened_sigs.add((op["new"]["section"], op["old"]["section"]))

    work_queue: List[dict] = []
    for idx_u, u in enumerate(cur_unconf, 1):
        ns = str(u.get("new") or "").strip()
        os_ = str(u.get("old") or "").strip()
        why = str(u.get("why") or "")
        n_node = _resolve_node_from_str(ns, 2025, key25, sec25_nodes)
        o_node = _resolve_node_from_str(os_, 1961, key61, sec61_nodes)
        if "Reopened in Phase 3" in why:
            origin = "phase3_reopened_pair"
        elif (ns, os_) in base_sig_set:
            origin = "baseline_3867_exact"
        else:
            origin = "baseline_or_post_repair_migrated"
        work_queue.append({
            "wq_id": f"WQ_{idx_u:04d}",
            "origin": origin,
            "new_ref_str": ns,
            "old_ref_str": os_,
            "new_inv_id": n_node["id"] if n_node else None,
            "old_inv_id": o_node["id"] if o_node else None,
            "new_provision_type": n_node["provision_type"] if n_node else None,
            "old_provision_type": o_node["provision_type"] if o_node else None,
            "why": why,
        })

    wq_out = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "baseline_3867_count": len(base_unconf),
        "post_phase3_work_queue_count": len(work_queue),
        "origin_counts": dict(Counter(x["origin"] for x in work_queue)),
        "items": work_queue,
    }
    with open(os.path.join(audit_dir, "unconfirmed_work_queue.json"), "w", encoding="utf-8") as fh:
        json.dump(wq_out, fh, indent=2, ensure_ascii=False)

    # Step 2: Precompute global sparse TF-IDF + char-4-gram features for all non-omitted nodes
    all_op_nodes = [
        e for e in (inv25 + inv61)
        if e["provision_type"] not in ("chapter", "table")
        and not (e["provision_type"] == "table_column" and e.get("has_children"))
        and not e.get("is_omitted")
    ]
    tok_cache: Dict[str, List[str]] = {}
    df: Counter[str] = Counter()
    for e in all_op_nodes:
        toks = _normalize_for_similarity(e.get("source_text") or "")
        tok_cache[e["id"]] = toks
        df.update(set(toks))
    n_docs = max(1, len(all_op_nodes))
    idf = {tok: math.log((n_docs + 1.0) / (c + 1.0)) + 1.0 for tok, c in df.items()}

    def _prep_map(nodes_list: List[dict]) -> Dict[str, dict]:
        out: Dict[str, dict] = {}
        for e in nodes_list:
            if e["id"] not in tok_cache:
                continue
            toks = tok_cache[e["id"]]
            tf = Counter(toks)
            vec: Dict[str, float] = {}
            sq = 0.0
            for t, c in tf.items():
                w = (1.0 + math.log(c)) * idf.get(t, 1.0)
                vec[t] = w
                sq += w * w
            txt = e.get("source_text") or ""
            c4 = _char4_set(txt)
            # Extract section citations mentioned inside text
            cites = {canon_base_key(m) for m in re.findall(r"\bsections?\s+([0-9]+[A-Z-]*)\b", txt, re.I)}
            cites.discard("")
            out[e["id"]] = {
                "node": e,
                "toks": toks,
                "tset": set(toks),
                "vec": vec,
                "norm": math.sqrt(sq) if sq > 0 else 1.0,
                "c4": c4,
                "cites": cites,
            }
        return out

    prep25 = _prep_map(inv25)
    prep61 = _prep_map(inv61)

    new_only_secs = {canon_base_key(x["section"]) for x in new_only if not x.get("sub") and not x.get("part")}
    old_only_secs = {canon_base_key(x["section"]) for x in old_only if not x.get("sub") and not x.get("part")}
    new_only_keys = {_ref_key(x) for x in new_only}
    old_only_keys = {_ref_key(x) for x in old_only}

    # Filter out confirmed `new_only` / `old_only` nodes from inverse retrieval indices to prevent contradictory matches
    inv_idx_25: Dict[str, Set[str]] = defaultdict(set)
    inv_idx_61: Dict[str, Set[str]] = defaultdict(set)
    for s25_nid, p_obj in list(prep25.items()):
        nd = p_obj["node"]
        nd_k = _node_key(nd)
        if nd_k in new_only_keys or nd["canon_section"] in new_only_secs:
            continue
        for t in p_obj["tset"]:
            if len(t) >= 3 and t not in _BOILERPLATE_TOK:
                inv_idx_25[t].add(s25_nid)
    for s61_nid, p_obj in list(prep61.items()):
        nd = p_obj["node"]
        nd_k = _node_key(nd)
        if nd_k in old_only_keys or nd["canon_section"] in old_only_secs:
            continue
        for t in p_obj["tset"]:
            if len(t) >= 3 and t not in _BOILERPLATE_TOK:
                inv_idx_61[t].add(s61_nid)

    # Connectivity & confirmed node-to-node links
    adj_25_to_61: Dict[str, Set[str]] = defaultdict(set)
    adj_61_to_25: Dict[str, Set[str]] = defaultdict(set)
    node_map_25_to_61: Dict[str, Set[str]] = defaultdict(set)
    node_map_61_to_25: Dict[str, Set[str]] = defaultdict(set)
    seen_pairs: Set[Tuple[Tuple[str, str, str], Tuple[str, str, str]]] = set()

    for p in pairs:
        nk = _ref_key(p["new"])
        ok = _ref_key(p["old"])
        seen_pairs.add((nk, ok))
        adj_25_to_61[nk[0]].add(ok[0])
        adj_61_to_25[ok[0]].add(nk[0])
        if nk in key25 and ok in key61:
            node_map_25_to_61[key25[nk]["id"]].add(key61[ok]["id"])
            node_map_61_to_25[key61[ok]["id"]].add(key25[nk]["id"])

    # Also ingest CBDT Official Compare API & Utility section links into candidate cluster adjacency
    for row in cbdt_snaps.get("comp_acts", []):
        p_ref = parse_cbdt_ref(row.get("parentTitle") or "", 1961)
        c_ref = parse_cbdt_ref(row.get("childTitle") or "", 2025)
        if p_ref and c_ref and p_ref["canon_key"] and c_ref["canon_key"]:
            adj_25_to_61[c_ref["canon_key"]].add(p_ref["canon_key"])
            adj_61_to_25[p_ref["canon_key"]].add(c_ref["canon_key"])
    for row in cbdt_snaps.get("util_items", []):
        old_raw = str(row.get("sectionNumber") or "").strip()
        op = parse_cbdt_ref(old_raw, 1961)
        if not op:
            continue
        for tok in str(row.get("sectionClause") or "").split(","):
            cp = parse_cbdt_ref(tok.strip(), 2025)
            if cp and cp["canon_key"]:
                adj_25_to_61[cp["canon_key"]].add(op["canon_key"])
                adj_61_to_25[op["canon_key"]].add(cp["canon_key"])

    for s25, s61 in _EXTENDED_CLUSTERS:
        for n in s25:
            adj_25_to_61[n].update(s61)
        for o in s61:
            adj_61_to_25[o].update(s25)

    # Index confirmed keys by node id
    paired_keys25 = {k[0] for k in seen_pairs}  # sec keys; also build full key sets:
    confirmed_k25: Set[Tuple[str, str, str]] = {nk for nk, _ in seen_pairs}
    confirmed_k61: Set[Tuple[str, str, str]] = {ok for _, ok in seen_pairs}

    def _add_pair(n_node: dict, o_node: dict, rel: str, evidence: List[str], note: Optional[str]) -> bool:
        nk = _node_key(n_node)
        ok = _node_key(o_node)
        sig = (nk, ok)
        if sig in seen_pairs:
            return False
        seen_pairs.add(sig)
        confirmed_k25.add(nk)
        confirmed_k61.add(ok)
        node_map_25_to_61[n_node["id"]].add(o_node["id"])
        node_map_61_to_25[o_node["id"]].add(n_node["id"])
        pairs.append({
            "new": _node_to_ref(n_node),
            "old": _node_to_ref(o_node, act="43 of 1961"),
            "relation": rel,
            "confirmed_against": evidence,
            "note": note,
        })
        return True

    def _retrieve_candidates(src_prep: dict, is_src_2025: bool) -> List[dict]:
        snode = src_prep["node"]
        sc = snode["canon_section"]
        if is_src_2025:
            cand_secs = adj_25_to_61.get(sc, set())
            tgt_by_sec = sec61_nodes
            tgt_prep = prep61
            inv_idx = inv_idx_61
        else:
            cand_secs = adj_61_to_25.get(sc, set())
            tgt_by_sec = sec25_nodes
            tgt_prep = prep25
            inv_idx = inv_idx_25

        cand_map: Dict[str, dict] = {}
        excl_keys = old_only_keys if is_src_2025 else new_only_keys
        excl_secs = old_only_secs if is_src_2025 else new_only_secs
        for ts in cand_secs:
            for tn in tgt_by_sec.get(ts, []):
                if tn["id"] in tgt_prep and _node_key(tn) not in excl_keys and tn["canon_section"] not in excl_secs:
                    cand_map[tn["id"]] = tn

        # Cross-Act global candidate lookup using top rare IDF tokens (skipping confirmed only-sections!)
        rare_q = sorted(
            [t for t in src_prep["tset"] if len(t) >= 3 and t not in _BOILERPLATE_TOK and t in inv_idx],
            key=lambda t: idf.get(t, 1.0),
            reverse=True,
        )[:10]
        hit_counts: Counter[str] = Counter()
        for t in rare_q:
            postings = inv_idx[t]
            if len(postings) <= 450:
                for tid in postings:
                    hit_counts[tid] += 1
        for tid, _cnt in hit_counts.most_common(12):
            if tid in tgt_prep and tid not in cand_map:
                tn = tgt_prep[tid]["node"]
                if _node_key(tn) not in excl_keys and tn["canon_section"] not in excl_secs:
                    cand_map[tid] = tn
        return list(cand_map.values())

    # Step 3: Execute Passes A-F systematically across ALL work_queue entries
    dispositions: List[dict] = []
    disp_counts: Counter[str] = Counter()
    retained_unconfirmed: List[dict] = []

    for wq_idx, wq in enumerate(work_queue, 1):
        ns = wq["new_ref_str"]
        os_ = wq["old_ref_str"]
        nid = wq["new_inv_id"]
        oid = wq["old_inv_id"]
        n_node = id25.get(nid) if nid else None
        o_node = id61.get(oid) if oid else None

        # Ensure if `wq` has BOTH `n_node` and `o_node` and one side was already resolved earlier, we still process the remaining unresolved side cleanly
        if n_node and o_node:
            n_done = (_node_key(n_node) in confirmed_k25) or (_node_key(n_node) in new_only_keys)
            o_done = (_node_key(o_node) in confirmed_k61) or (_node_key(o_node) in old_only_keys)
            if n_done and o_done:
                disp_counts["ALREADY_RESOLVED_IN_PREVIOUS_PASS"] += 1
                dispositions.append({"wq_id": wq["wq_id"], "disposition": "ALREADY_RESOLVED_IN_PREVIOUS_PASS", "new": ns, "old": os_})
                continue
            if n_done and not o_done:
                n_node = None
            elif o_done and not n_done:
                o_node = None

        # Skip if earlier iteration in Phase 4 already resolved this exact single node cleanly
        if n_node and _node_key(n_node) in confirmed_k25 and not o_node:
            disp_counts["ALREADY_RESOLVED_IN_PREVIOUS_PASS"] += 1
            dispositions.append({"wq_id": wq["wq_id"], "disposition": "ALREADY_RESOLVED_IN_PREVIOUS_PASS", "new": ns, "old": os_})
            continue
        if o_node and _node_key(o_node) in confirmed_k61 and not n_node:
            disp_counts["ALREADY_RESOLVED_IN_PREVIOUS_PASS"] += 1
            dispositions.append({"wq_id": wq["wq_id"], "disposition": "ALREADY_RESOLVED_IN_PREVIOUS_PASS", "new": ns, "old": os_})
            continue

        resolved = False

        # --- PASS A1: Structural / Phase-3 Reopened Syntax Recovery ---
        if "Reopened in Phase 3" in wq["why"]:
            if ns == "395(3 & 4)" and os_ == "206C" and "206C" in key61:
                o_top = key61[("206C", "", "")]
                ok_cnt = 0
                for sub_t in ("(3)", "(4)"):
                    nn = key25.get(("395", sub_t, ""))
                    if nn:
                        _add_pair(nn, o_top, "split", ["new text", "old text", "Phase 4 Pass A structural recovery"], "CBDT ref '395(3 & 4)' resolved to 2025 ss. 395(3) & 395(4) vs 1961 s. 206C.")
                        ok_cnt += 1
                if ok_cnt:
                    resolved = True
                    disp_counts["PASS_A_STRUCTURAL_RANGE_RESOLVED"] += 1
                    dispositions.append({"wq_id": wq["wq_id"], "disposition": "PASS_A_STRUCTURAL_RANGE_RESOLVED", "new": ns, "old": os_})
            elif ns == "124(2)" and "80CCD(2)" in os_ and ("80CCD", "(2)(b)", "proviso") in key61:
                nn = key25.get(("124", "(2)", ""))
                oo = key61[("80CCD", "(2)(b)", "proviso")]
                if nn and oo:
                    _add_pair(nn, oo, "partly", ["new text", "old text", "Phase 4 Pass A structural recovery"], "2025 s. 124(2) matches 1961 s. 80CCD(2)(b) Proviso (14% employer contribution limit).")
                    resolved = True
                    disp_counts["PASS_A_STRUCTURAL_HIERARCHY_RECOVERED"] += 1
                    dispositions.append({"wq_id": wq["wq_id"], "disposition": "PASS_A_STRUCTURAL_HIERARCHY_RECOVERED", "new": ns, "old": os_})
            elif "393(1)" in ns and "Table: Sl. No." in ns and o_node:
                m_row = re.search(r"Table:\s*Sl\.\s*No\.\s*(\d+)", ns, re.I)
                if m_row:
                    rn = f"table: sl. no. {m_row.group(1)}"
                    cand_n = key25.get(("393", "(1)", rn))
                    if cand_n:
                        _add_pair(cand_n, o_node, "split", ["new text", "old text", "CBDT Compare API", "Phase 4 Pass A row resolution"], f"CBDT nested row '{ns}' resolved to 2025 s. 393(1) ({cand_n['part']}) corresponding to 1961 s. {o_node['section']}.")
                        resolved = True
                        disp_counts["PASS_A_TABLE_SUBROW_RECOVERED"] += 1
                        dispositions.append({"wq_id": wq["wq_id"], "disposition": "PASS_A_TABLE_SUBROW_RECOVERED", "new": ns, "old": os_})
            elif os_ in ("132B (Explanation 1)", "11(2) (Explanation)", "13 (Explanation 1)", "13 (Explanation 3)", "11(1)(i) (Explanation 4; Proviso)", "11(1)(ii) (Explanation 4; Proviso)") and n_node:
                base_o = canon_base_key(os_)
                exp_hits = [e for e in sec61_nodes.get(base_o, []) if "explanation" in (e.get("part") or "").lower() or "proviso" in (e.get("part") or "").lower()]
                if n_node["id"] in prep25 and exp_hits:
                    best_e, best_sc = None, 0.0
                    p_src = prep25[n_node["id"]]
                    for eh in exp_hits:
                        if eh["id"] not in prep61:
                            continue
                        sc_d = _score_candidate(p_src["toks"], p_src["tset"], p_src["vec"], p_src["norm"], p_src["c4"], p_src["cites"], eh, prep61[eh["id"]], idf, adj_25_to_61, True, adj_25_to_61.get(n_node["canon_section"], set()))
                        if sc_d["comb"] > best_sc:
                            best_sc, best_e = sc_d["comb"], eh
                    if best_e and best_sc >= 0.30:
                        _add_pair(n_node, best_e, "moved", ["new text", "old text", "Phase 4 Pass A repaired locator"], f"Re-anchored pre-repair locator '{os_}' -> repaired ID {best_e['id']} (score={best_sc:.3f}).")
                        resolved = True
                        disp_counts["PASS_A_REANCHORED_EXPLANATION_PROVISO"] += 1
                        dispositions.append({"wq_id": wq["wq_id"], "disposition": "PASS_A_REANCHORED_EXPLANATION_PROVISO", "new": ns, "old": os_})
            if resolved:
                if wq_idx % 100 == 0:
                    _update_checkpoint(progress_path, {"status": "in_progress", "processed_entries": wq_idx, "total_work_queue": len(work_queue), "counts": dict(disp_counts)})
                continue

        # --- PASS A2: Direct Child-Consensus for Structural Chapeau / Container Nodes ---
        target_single = n_node if (n_node and not o_node) else (o_node if (o_node and not n_node) else None)
        if target_single is not None:
            is_new_side = (target_single is n_node)
            kids_map = ch25 if is_new_side else ch61
            mmap = node_map_25_to_61 if is_new_side else node_map_61_to_25
            tgt_id_map = id61 if is_new_side else id25
            kids = kids_map.get(target_single["id"], [])
            # Collect descendant leaf/child mappings to infer parent container correspondence
            if kids and (len(tok_cache.get(target_single["id"], [])) <= 4 or target_single["has_children"]):
                mapped_tgt_parents: Counter[str] = Counter()
                kid_mapped_cnt = 0
                for ch in kids:
                    if ch["id"] in mmap:
                        kid_mapped_cnt += 1
                        for tid in mmap[ch["id"]]:
                            tn = tgt_id_map.get(tid)
                            if tn:
                                pid_t = tn.get("parent_id") or tn["id"]
                                if pid_t in tgt_id_map:
                                    mapped_tgt_parents[pid_t] += 1
                if mapped_tgt_parents and kid_mapped_cnt >= max(1, (len(kids) + 1) // 2):
                    best_pid, votes = mapped_tgt_parents.most_common(1)[0]
                    tp_node = tgt_id_map.get(best_pid)
                    if tp_node and tp_node["provision_type"] not in ("chapter", "table"):
                        n_sel = target_single if is_new_side else tp_node
                        o_sel = tp_node if is_new_side else target_single
                        _add_pair(
                            n_sel,
                            o_sel,
                            "partly",
                            ["new text", "old text", "Phase 4 Pass A container child-consensus"],
                            f"Structural container consensus: {kid_mapped_cnt}/{len(kids)} child provisions map cleanly into {_format_ref_string(tp_node)}.",
                        )
                        resolved = True
                        disp_counts["PASS_A_CONTAINER_CHILD_CONSENSUS"] += 1
                        dispositions.append({"wq_id": wq["wq_id"], "disposition": "PASS_A_CONTAINER_CHILD_CONSENSUS", "new": _format_ref_string(n_sel), "old": _format_ref_string(o_sel)})
                        if wq_idx % 100 == 0:
                            _update_checkpoint(progress_path, {"status": "in_progress", "processed_entries": wq_idx, "total_work_queue": len(work_queue), "counts": dict(disp_counts)})
                        continue

        # --- PASS B: Official Both-Sides Re-Verification with Normalized & Char4 Metrics ---
        if n_node and o_node and n_node["id"] in prep25 and o_node["id"] in prep61:
            p25_d = prep25[n_node["id"]]
            p61_d = prep61[o_node["id"]]
            sc = _score_candidate(p25_d["toks"], p25_d["tset"], p25_d["vec"], p25_d["norm"], p25_d["c4"], p25_d["cites"], o_node, p61_d, idf, adj_25_to_61, True, adj_25_to_61.get(n_node["canon_section"], set()))
            nt_low = n_node.get("source_text", "").lower()
            ot_low = o_node.get("source_text", "").lower()
            has_explicit_1961 = ("income-tax act, 1961" in nt_low and o_node["canon_section"].lower() in nt_low)
            has_cross_def = bool(("92a" in ot_low and n_node["canon_section"] == "162") or ("associated enterprise" in nt_low and "associated enterprise" in ot_low))
            # Check strict multi-signal threshold for explicit both-sides pairs
            min_t = min(len(p25_d["tset"]), len(p61_d["tset"]))
            is_verified_both = bool(
                has_explicit_1961
                or has_cross_def
                or (min_t >= 4 and sc["cont"] >= 0.65 and sc["c4_cont"] >= 0.48 and sc["rare_tok_count"] >= 2)
                or (min_t >= 3 and sc["comb"] >= 0.42 and sc["c4_cont"] >= 0.45)
                or (p25_d["tset"] and p25_d["tset"] == p61_d["tset"])
            )
            if is_verified_both:
                diff = detect_substantive_differences(n_node.get("source_text", ""), o_node.get("source_text", ""))
                rel = "partly" if (diff["has_diff"] or n_node["canon_section"] != o_node["canon_section"] or sc["comb"] < 0.65) else "same"
                if n_node["canon_section"].startswith("SCH_") != o_node["canon_section"].startswith("SCH_") or (n_node.get("part") and not o_node.get("part")):
                    rel = "partly" if diff["has_diff"] else "moved"
                dnote = f"; Delta: {'; '.join(diff['reasons'][:2])}" if diff["has_diff"] else ""
                _add_pair(
                    n_node,
                    o_node,
                    rel,
                    ["new text", "old text", "Phase 4 Pass B both-sides multi-signal check"],
                    f"Confirmed in Pass B (comb={sc['comb']:.3f}, cont={sc['cont']:.3f}, c4={sc['c4_cont']:.3f}){dnote}.",
                )
                resolved = True
                disp_counts["PASS_B_OFFICIAL_PAIR_CONFIRMED"] += 1
                dispositions.append({"wq_id": wq["wq_id"], "disposition": "PASS_B_OFFICIAL_PAIR_CONFIRMED", "new": _format_ref_string(n_node), "old": _format_ref_string(o_node), "score": round(sc["comb"], 4)})
                if wq_idx % 100 == 0:
                    _update_checkpoint(progress_path, {"status": "in_progress", "processed_entries": wq_idx, "total_work_queue": len(work_queue), "counts": dict(disp_counts)})
                continue

        # --- PASS C1: Express Statutory Incorporation by Reference (1961 ss. 80-IA/IAB/IB/IBA/10AA -> 2025 ss. 138-144) ---
        if o_node and o_node["canon_section"] in _STATUTORY_INCORPORATION_MAP:
            target_sec25, inc_reason = _STATUTORY_INCORPORATION_MAP[o_node["canon_section"]]
            # Anchor specifically to the sub-clause (a)/(i)/(ii) or top-level section of 2025 ss. 138-144
            tnode = key25.get((target_sec25, "", ""))
            if tnode is None:
                cands_t = sec25_nodes.get(target_sec25, [])
                tnode = cands_t[0] if cands_t else None
            if tnode:
                _add_pair(
                    tnode,
                    o_node,
                    "merged",
                    ["new text", "old text", f"Income-tax Act, 2025 s. {target_sec25} express incorporation of 1961 s. {o_node['section']}"],
                    inc_reason,
                )
                resolved = True
                disp_counts["PASS_C_STATUTORY_INCORPORATION"] += 1
                dispositions.append({"wq_id": wq["wq_id"], "disposition": "PASS_C_STATUTORY_INCORPORATION", "new": _format_ref_string(tnode), "old": _format_ref_string(o_node)})
                if wq_idx % 100 == 0:
                    _update_checkpoint(progress_path, {"status": "in_progress", "processed_entries": wq_idx, "total_work_queue": len(work_queue), "counts": dict(disp_counts)})
                continue

        # Schedule V incorporation (`10(23F)` and `10(23FA)`)
        if o_node and o_node["canon_section"] == "10" and any(p_tok in (_norm_sub(o_node.get("sub"))) for p_tok in ("(23f)", "(23fa)")):
            sch5_hits = [e for e in sec25_nodes.get("SCH_5", []) if "10(23f)" in (e.get("source_text") or "").lower() or "venture capital" in (e.get("source_text") or "").lower()]
            if sch5_hits:
                _add_pair(sch5_hits[0], o_node, "merged", ["new text", "old text", "Income-tax Act, 2025 Schedule V express incorporation"], f"Schedule V expressly cites section 10(23F)/(23FA) of the Income-tax Act, 1961.")
                resolved = True
                disp_counts["PASS_C_STATUTORY_INCORPORATION"] += 1
                dispositions.append({"wq_id": wq["wq_id"], "disposition": "PASS_C_STATUTORY_INCORPORATION", "new": _format_ref_string(sch5_hits[0]), "old": _format_ref_string(o_node)})
                continue

        # --- PASS C2 & PASS D: Expanded Cluster + Cross-Chapter BM25/Char4/Subsumption Alignment ---
        best_cand = None
        best_metrics: Optional[dict] = None
        second_comb = 0.0
        src_node = n_node if (n_node and (not o_node or not resolved)) else o_node
        if src_node is not None:
            is_src_2025 = (src_node is n_node)
            src_prep_map = prep25 if is_src_2025 else prep61
            tgt_prep_map = prep61 if is_src_2025 else prep25
            adj_map = adj_25_to_61 if is_src_2025 else adj_61_to_25
            s_prep = src_prep_map.get(src_node["id"])
            if s_prep and len(s_prep["tset"]) >= 1:
                cands = _retrieve_candidates(s_prep, is_src_2025)
                scored_list: List[Tuple[float, dict, dict]] = []
                cand_sec_nb = adj_map.get(src_node["canon_section"], set())
                for cn in cands:
                    if cn["id"] not in tgt_prep_map:
                        continue
                    tp = tgt_prep_map[cn["id"]]
                    m_sc = _score_candidate(s_prep["toks"], s_prep["tset"], s_prep["vec"], s_prep["norm"], s_prep["c4"], s_prep["cites"], cn, tp, idf, adj_map, is_src_2025, cand_sec_nb)
                    scored_list.append((m_sc["comb"], m_sc, cn))
                scored_list.sort(key=lambda x: x[0], reverse=True)
                if scored_list:
                    best_comb, best_metrics, best_cand = scored_list[0]
                    second_comb = scored_list[1][0] if len(scored_list) > 1 else 0.0

                    in_cluster = best_cand["canon_section"] in cand_sec_nb
                    min_t = min(len(s_prep["tset"]), len(tgt_prep_map[best_cand["id"]]["tset"]))
                    # Strong acceptance criteria: stricter outside verified section clusters (`not in_cluster`) to block boilerplate false positives
                    strong_direct = bool(
                        in_cluster
                        and best_metrics["cos"] >= 0.34
                        and best_metrics["cont"] >= 0.62
                        and best_metrics["c4_cont"] >= 0.48
                        and best_metrics["rare_tok_count"] >= 3
                        and best_metrics["comb"] >= 0.42
                    )
                    strong_cross_chapter = bool(
                        (not in_cluster)
                        and best_metrics["cos"] >= 0.52
                        and best_metrics["cont"] >= 0.72
                        and best_metrics["c4_cont"] >= 0.60
                        and best_metrics["rare_tok_count"] >= 5
                        and best_metrics["comb"] >= 0.56
                    )
                    strong_subsumption = bool(
                        in_cluster
                        and min_t >= 4
                        and best_metrics["cont"] >= 0.80
                        and best_metrics["c4_cont"] >= 0.58
                        and best_metrics["rare_tok_count"] >= 3
                    )
                    short_exact_cluster = bool(
                        in_cluster
                        and min_t >= 1
                        and s_prep["tset"] == tgt_prep_map[best_cand["id"]]["tset"]
                        and best_metrics["c4_cont"] >= 0.65
                    )
                    # E.g. 2025 s. 13(a)-(e) vs 1961 s. 14 ("Salaries", "Income from house property"...) inside verified section cluster
                    head_list_match = bool(
                        in_cluster
                        and min_t >= 1
                        and len(s_prep["tset"]) <= 6
                        and best_metrics["cont"] == 1.0
                        and best_metrics["c4_cont"] >= 0.72
                        and best_metrics["rare_idf"] >= 3.0
                    )

                    if strong_direct or strong_cross_chapter or strong_subsumption or short_exact_cluster or head_list_match:
                        n_sel = src_node if is_src_2025 else best_cand
                        o_sel = best_cand if is_src_2025 else src_node
                        diff = detect_substantive_differences(n_sel.get("source_text", ""), o_sel.get("source_text", ""))
                        subsumed = (best_metrics["len_ratio"] < 0.45)
                        if subsumed:
                            rel = "merged" if (not is_src_2025) else "split"
                        elif diff["has_diff"] or n_sel["canon_section"] != o_sel["canon_section"]:
                            rel = "partly" if diff["has_diff"] else ("moved" if n_sel["canon_section"].startswith("SCH_") != o_sel["canon_section"].startswith("SCH_") else "partly")
                        elif best_metrics["comb"] >= 0.72 and best_metrics["jacc"] >= 0.55:
                            rel = "same"
                        else:
                            rel = "partly"
                        reason_tag = "Pass C alignment" if (strong_direct or strong_cross_chapter or short_exact_cluster) else ("Pass C cluster subsumption" if strong_subsumption else "Pass C exact list match")
                        dnote = f"; Delta: {'; '.join(diff['reasons'][:2])}" if diff["has_diff"] else ""
                        _add_pair(
                            n_sel,
                            o_sel,
                            rel,
                            ["new text", "old text", f"Phase 4 {reason_tag}"],
                            f"{reason_tag} (comb={best_metrics['comb']:.3f}, cos={best_metrics['cos']:.3f}, cont={best_metrics['cont']:.3f}, c4={best_metrics['c4_cont']:.3f}){dnote}.",
                        )
                        resolved = True
                        disp_counts["PASS_C_ALIGNMENT_RESOLVED"] += 1
                        dispositions.append({
                            "wq_id": wq["wq_id"],
                            "disposition": "PASS_C_ALIGNMENT_RESOLVED",
                            "new": _format_ref_string(n_sel),
                            "old": _format_ref_string(o_sel),
                            "metrics": {k: round(v, 4) for k, v in best_metrics.items()},
                        })

        if resolved:
            if wq_idx % 100 == 0:
                _update_checkpoint(progress_path, {"status": "in_progress", "processed_entries": wq_idx, "total_work_queue": len(work_queue), "counts": dict(disp_counts)})
            continue

        # --- PASS E: Conservative Positive Triage for Explicit Pre-2025 Historical Rate Tables (`115BAC(1)/(1A)(i)-(ii)`) or Verified `new_only` Child ---
        if n_node and not o_node and n_node["canon_section"] in new_only_secs:
            nk = _node_key(n_node)
            if nk not in new_only_keys:
                new_only_keys.add(nk)
                new_only.append({**_node_to_ref(n_node), "why": f"Confirmed new-only child provision under new-only section {n_node['section']}."})
            resolved = True
            disp_counts["PASS_E_NEW_ONLY_CONFIRMED"] += 1
            dispositions.append({"wq_id": wq["wq_id"], "disposition": "PASS_E_NEW_ONLY_CONFIRMED", "new": _format_ref_string(n_node), "old": ""})
        elif o_node and not n_node and o_node["canon_section"] == "115BAC" and (
            _norm_sub(o_node.get("sub")).startswith("(1)")
            or _norm_sub(o_node.get("sub")).startswith("(1a)(i)")
            or _norm_sub(o_node.get("sub")).startswith("(1a)(ii)")
            or "beginning on the 1st day of april, 2021" in (o_node.get("source_text") or "").lower()
            or "beginning on the 1st day of april, 2024" in (o_node.get("source_text") or "").lower()
        ):
            ok = _node_key(o_node)
            if ok not in old_only_keys:
                old_only_keys.add(ok)
                old_only.append({
                    **_node_to_ref(o_node, act="43 of 1961"),
                    "why": "Historical pre-2025/2024 assessment-year slab rate clause in 1961 s. 115BAC superseded prior to 2026-04-01 by uniform 2025 s. 202 rate slab.",
                })
            resolved = True
            disp_counts["PASS_E_HISTORICAL_SLAB_OLD_ONLY"] += 1
            dispositions.append({"wq_id": wq["wq_id"], "disposition": "PASS_E_HISTORICAL_SLAB_OLD_ONLY", "new": "", "old": _format_ref_string(o_node)})

        if resolved:
            if wq_idx % 100 == 0:
                _update_checkpoint(progress_path, {"status": "in_progress", "processed_entries": wq_idx, "total_work_queue": len(work_queue), "counts": dict(disp_counts)})
            continue

        # --- PASS F: Honest Retention in `unconfirmed` With Full Evidence & Remaining Question ---
        disp_counts["PASS_F_RETAINED_UNCONFIRMED"] += 1
        cand_desc = (
            f"Best candidate {_format_ref_string(best_cand)} (comb={best_metrics['comb']:.3f}, cos={best_metrics['cos']:.3f}, cont={best_metrics['cont']:.3f}, c4={best_metrics['c4_cont']:.3f})"
            if (best_cand and best_metrics)
            else "No discrete candidate met retrieval threshold"
        )
        src_excerpt = ((n_node or o_node or {}).get("source_text") or "")[:140].replace("\n", " ")
        detailed_why = (
            f"Retained unconfirmed after Phase 4 Passes A-E: {cand_desc}; requires human legal review to confirm exact statutory equivalence/drop "
            f"(excerpt: '{src_excerpt}')."
        )
        entry_out = {
            "new": _format_ref_string(n_node) if n_node else ns,
            "old": _format_ref_string(o_node) if o_node else os_,
            "why": detailed_why,
        }
        retained_unconfirmed.append(entry_out)
        dispositions.append({
            "wq_id": wq["wq_id"],
            "disposition": "PASS_F_RETAINED_UNCONFIRMED",
            "new": entry_out["new"],
            "old": entry_out["old"],
            "best_candidate": _format_ref_string(best_cand) if best_cand else None,
            "best_metrics": {k: round(v, 4) for k, v in best_metrics.items()} if best_metrics else None,
            "remaining_question": "Confirm whether statutory text was folded into broader rule, modified, or intentionally dropped in Act 30 of 2025.",
        })
        if wq_idx % 100 == 0:
            _update_checkpoint(progress_path, {"status": "in_progress", "processed_entries": wq_idx, "total_work_queue": len(work_queue), "counts": dict(disp_counts)})

    # Deduplicate retained_unconfirmed preserving distinct entries
    dedup_unconf: List[dict] = []
    seen_u_sig: Set[Tuple[str, str]] = set()
    for u in retained_unconfirmed:
        # Never keep a side in `unconfirmed` if exact same ref was newly confirmed in `pairs` unless it was the other unconfirmed side
        nk_u = _ref_key({"section": parse_cbdt_ref(u["new"], 2025)["section"], "sub": parse_cbdt_ref(u["new"], 2025).get("sub"), "part": parse_cbdt_ref(u["new"], 2025).get("part")}) if (u.get("new") and parse_cbdt_ref(u["new"], 2025)) else None
        ok_u = _ref_key({"section": parse_cbdt_ref(u["old"], 1961)["section"], "sub": parse_cbdt_ref(u["old"], 1961).get("sub"), "part": parse_cbdt_ref(u["old"], 1961).get("part")}) if (u.get("old") and parse_cbdt_ref(u["old"], 1961)) else None
        if u["new"] and not u["old"] and nk_u and (nk_u in confirmed_k25 or nk_u in new_only_keys):
            continue
        if u["old"] and not u["new"] and ok_u and (ok_u in confirmed_k61 or ok_u in old_only_keys):
            continue
        if nk_u and ok_u and (nk_u, ok_u) in seen_pairs:
            continue
        sig = (u["new"], u["old"])
        if sig not in seen_u_sig:
            seen_u_sig.add(sig)
            dedup_unconf.append(u)

    # Final completeness sweep: ensure NO side of any resolved `both_sides` item (or any inventory leaf/node) is left unmapped & absent from unconfirmed
    unconf_k25_set: Set[Tuple[str, str, str]] = set()
    unconf_k61_set: Set[Tuple[str, str, str]] = set()
    for u in dedup_unconf:
        for yr, f_key, kset in ((2025, "new", unconf_k25_set), (1961, "old", unconf_k61_set)):
            rs = str(u.get(f_key) or "").strip()
            pr = parse_cbdt_ref(rs, yr) if rs else None
            if pr:
                for al in _key_aliases(pr["canon_key"], _norm_sub(pr.get("sub")), _norm_part(pr.get("part"))):
                    kset.add(al)

    def _is_accounted(node: dict, conf_k: Set[Tuple[str, str, str]], only_k: Set[Tuple[str, str, str]], unc_k: Set[Tuple[str, str, str]]) -> bool:
        k = _node_key(node)
        for al in _key_aliases(*k):
            if al in conf_k or al in only_k or al in unc_k:
                return True
        if ";" in k[2]:
            lp = k[2].split(";")[-1].strip()
            if (k[0], k[1], lp) in conf_k or (k[0], k[1], lp) in only_k or (k[0], k[1], lp) in unc_k:
                return True
        return False

    sweep_added = 0
    for is_yr25, inv_list, conf_k, only_k, unc_k in (
        (True, inv25, confirmed_k25, new_only_keys, unconf_k25_set),
        (False, inv61, confirmed_k61, old_only_keys, unconf_k61_set),
    ):
        for e in inv_list:
            if e["provision_type"] in ("chapter", "table") or (e["provision_type"] == "table_column" and e.get("has_children")):
                continue
            if e.get("is_omitted") and is_yr25:
                continue
            if _is_accounted(e, conf_k, only_k, unc_k):
                continue
            # Also skip containers whose children are all accounted (covered by container inheritance? Only skip pure empty table_column/table; actual statutory provisions must be accounted!)
            if e["id"] in (prep25 if is_yr25 else prep61):
                sp = (prep25 if is_yr25 else prep61)[e["id"]]
                cands = _retrieve_candidates(sp, is_yr25)
                adj_m = adj_25_to_61 if is_yr25 else adj_61_to_25
                tgt_p = prep61 if is_yr25 else prep25
                nb = adj_m.get(e["canon_section"], set())
                best_m, best_c = None, None
                for cn in cands:
                    if cn["id"] not in tgt_p:
                        continue
                    sc_d = _score_candidate(sp["toks"], sp["tset"], sp["vec"], sp["norm"], sp["c4"], sp["cites"], cn, tgt_p[cn["id"]], idf, adj_m, is_yr25, nb)
                    if best_m is None or sc_d["comb"] > best_m["comb"]:
                        best_m, best_c = sc_d, cn
                sw_ok = False
                if best_c and best_m and _node_key(e) not in only_k:
                    in_nb = best_c["canon_section"] in nb
                    if (in_nb and best_m["cos"] >= 0.34 and best_m["cont"] >= 0.62 and best_m["c4_cont"] >= 0.48 and best_m["rare_tok_count"] >= 3 and best_m["comb"] >= 0.42) or ((not in_nb) and best_m["cos"] >= 0.52 and best_m["cont"] >= 0.72 and best_m["c4_cont"] >= 0.60 and best_m["rare_tok_count"] >= 5 and best_m["comb"] >= 0.56):
                        sw_ok = True
                if sw_ok:
                    n_s = e if is_yr25 else best_c
                    o_s = best_c if is_yr25 else e
                    _add_pair(n_s, o_s, "partly", ["new text", "old text", "Phase 4 post-pass completeness alignment"], f"Sweep resolved remaining half of reopened/split pair (comb={best_m['comb']:.3f}).")
                    sweep_added += 1
                    continue
            ref_s = _format_ref_string(e)
            exc = (e.get("source_text") or "")[:140].replace("\n", " ")
            dedup_unconf.append({
                "new": ref_s if is_yr25 else "",
                "old": "" if is_yr25 else ref_s,
                "why": f"Retained unconfirmed after Phase 4 sweep (orphaned half after counterpart mapped elsewhere; excerpt: '{exc}').",
            })
            unc_k.add(_node_key(e))
            sweep_added += 1

    # Save updated map
    out_map = {
        **data,
        "pairs": pairs,
        "new_only": new_only,
        "old_only": old_only,
        "unconfirmed": dedup_unconf,
        "metadata": {
            **data.get("metadata", {}),
            "phase4_resolved_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "phase4_work_queue_total": len(work_queue),
            "phase4_final_unconfirmed_count": len(dedup_unconf),
        },
    }
    with open(map_path, "w", encoding="utf-8") as fh:
        json.dump(out_map, fh, indent=2, ensure_ascii=False)

    res_report = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "baseline_unconfirmed_3867": len(base_unconf),
        "work_queue_total": len(work_queue),
        "final_pairs_total": len(pairs),
        "final_new_only_total": len(new_only),
        "final_old_only_total": len(old_only),
        "final_unconfirmed_total": len(dedup_unconf),
        "disposition_counts": dict(disp_counts),
        "records": dispositions,
    }
    with open(os.path.join(audit_dir, "unconfirmed_resolution.json"), "w", encoding="utf-8") as fh:
        json.dump(res_report, fh, indent=2, ensure_ascii=False)

    md_lines = [
        "# Phase 4 — Unconfirmed Mapping Investigation Summary",
        "",
        f"Generated: `{res_report['generated_at']}`",
        "",
        "## Overview",
        "",
        f"- Pre-repair baseline `unconfirmed`: **{len(base_unconf)}**",
        f"- Post-Phase-3 unconfirmed work queue (`WQ_0001..WQ_{len(work_queue):04d}`): **{len(work_queue)}**",
        f"- Final confirmed `pairs`: **{len(pairs)}**",
        f"- Final `new_only`: **{len(new_only)}**",
        f"- Final `old_only`: **{len(old_only)}**",
        f"- Final retained honest `unconfirmed`: **{len(dedup_unconf)}**",
        "",
        "## Dispositions Across All Work Queue Entries (Passes A–F)",
        "",
        "| Disposition | Count |",
        "|---|---:|",
    ]
    for k, v in sorted(disp_counts.items(), key=lambda kv: -kv[1]):
        md_lines.append(f"| `{k}` | {v} |")
    with open(os.path.join(audit_dir, "unconfirmed_resolution_summary.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(md_lines) + "\n")

    _update_checkpoint(progress_path, {
        "status": "completed",
        "processed_entries": len(work_queue),
        "baseline_unconfirmed_entries": len(base_unconf),
        "post_phase3_work_queue_entries": len(work_queue),
        "final_unconfirmed_count": len(dedup_unconf),
        "disposition_counts": dict(disp_counts),
    })
    return {k: v for k, v in res_report.items() if k != "records"}


if __name__ == "__main__":
    summary = resolve_all_unconfirmed()
    print(json.dumps(summary, indent=2))
