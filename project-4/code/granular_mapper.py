"""Granular hierarchical child-level alignment and accounting across Income-tax Act, 2025 & 1961."""

from __future__ import annotations

import json
import math
import os
import re
from collections import Counter, defaultdict
from typing import Dict, Iterable, List, Optional, Set, Tuple

from analyse_mapping_gaps import _expand_ref_keys
from common import (
    _normalize_for_similarity,
    canon_base_key,
    detect_substantive_differences,
    format_printed_schedule,
)

# Curated cross-section clusters where 1961 mega-sections or chapters split/reorganized in 2025 Act
_MEGA_CLUSTERS: List[Tuple[Set[str], Set[str]]] = [
    ({"2", "162", "189", "261", "355", "534"}, {"2", "92A", "92B", "92CE", "94B", "115TD", "115TF", "131", "132B", "133", "133A", "269SS", "269ST", "269T"}),
    ({"SCH_2", "SCH_3", "SCH_4", "SCH_5", "SCH_6", "SCH_7", "SCH_8", "11", "19", "121"}, {"10"}),
    ({"123", "124", "SCH_15"}, {"80C", "80CCC", "80CCD", "80CCE"}),
    ({"392", "393", "394", "395", "396", "397", "398", "399", "400"}, {"192", "192A", "193", "194", "194A", "194B", "194BA", "194BB", "194C", "194D", "194DA", "194E", "194EE", "194F", "194G", "194H", "194-I", "194-IA", "194-IB", "194-IC", "194J", "194K", "194LA", "194LB", "194LBA", "194LBB", "194LBC", "194LC", "194LD", "194M", "194N", "194O", "194P", "194Q", "194R", "194S", "194T", "195", "196A", "196B", "196C", "196D", "197", "197A", "206C", "206CA"}),
    ({"332", "333", "334", "335", "336", "337", "338", "339", "340", "341", "342", "343", "344", "345", "346", "347", "348", "349", "350", "351", "352", "353", "354", "354A", "355"}, {"11", "12", "12A", "12AA", "12AB", "12AC", "13", "80G", "115TD", "115TE", "115TF"}),
    ({"428", "470"}, {"234E", "234F", "234H", "234-I", "271B", "271BA", "271DA", "271DB", "273B"}),
    ({"536"}, {"297"}),
]


def _norm_sub(sub: Optional[str]) -> str:
    return re.sub(r"\s+", "", sub or "").lower()


def _norm_part(part: Optional[str]) -> str:
    s = re.sub(r"\s+", " ", (part or "")).strip().lower()
    return re.sub(r"^table:\s*s\.?\s*no\.?\s*", "table: sl. no. ", s)


def _key_aliases(ck: str, sn: str, pn: str) -> List[Tuple[str, str, str]]:
    out = [(ck, sn, pn)]
    if ";" in pn:
        out.append((ck, sn, pn.split(";")[-1].strip()))
    if pn == "first proviso":
        out.append((ck, sn, "proviso"))
    elif pn == "proviso":
        out.append((ck, sn, "first proviso"))
    if pn == "explanation 1":
        out.append((ck, sn, "explanation"))
    elif pn == "explanation":
        out.append((ck, sn, "explanation 1"))
    return out


def _format_ref_string(node: dict) -> str:
    """Format a granular inventory node string so `parse_cbdt_ref()` recovers its exact key."""
    sec = str(node["section"])
    sub = node.get("sub") or ""
    part = node.get("part") or ""
    base = f"{sec}{sub}"
    if part:
        return f"{base} ({part})"
    return base


def _tfidf_vector(tokens: List[str], idf: Dict[str, float]) -> Tuple[Dict[str, float], float]:
    tf = Counter(tokens)
    vec: Dict[str, float] = {}
    sq = 0.0
    for tok, cnt in tf.items():
        w = (1.0 + math.log(cnt)) * idf.get(tok, 1.0)
        vec[tok] = w
        sq += w * w
    return vec, math.sqrt(sq) if sq > 0 else 1.0


def _cosine(v1: Dict[str, float], n1: float, v2: Dict[str, float], n2: float) -> float:
    if not v1 or not v2:
        return 0.0
    if len(v1) > len(v2):
        v1, v2 = v2, v1
    dot = sum(w * v2[k] for k, w in v1.items() if k in v2)
    return dot / (n1 * n2)


def _node_to_ref(node: dict, act: Optional[str] = None) -> dict:
    ref = {
        "section": node["section"],
        "sub": node.get("sub"),
        "part": node.get("part"),
    }
    if act:
        return {"act": act, **ref}
    return ref


def _has_explicit_1961_cite(text25: str, node61: dict) -> bool:
    low = (text25 or "").lower()
    if "income-tax act, 1961" not in low and "repealed income-tax act" not in low:
        return False
    compact = re.sub(r"\s+", "", low)
    sec61 = node61["canon_section"].lower()
    sub61 = _norm_sub(node61.get("sub"))
    if sub61:
        return f"section{sec61}{sub61}" in compact or (f"section{sec61}" in compact and sub61 in compact)
    return bool(re.search(rf"\bsection(?:s)?\s+(?:[0-9a-z-]+,\s*)*{re.escape(sec61)}\b", low))


def _is_pair_eligible(node: dict) -> bool:
    if node["provision_type"] in ("chapter", "table") or "_DUP" in node["id"] or node.get("is_omitted"):
        return False
    if node["provision_type"] == "table_column" and node.get("has_children"):
        return False
    return True


def _pair_score(
    n25: dict,
    n61: dict,
    p25: dict,
    p61: dict,
    same_parent_pair: bool = False,
) -> Tuple[float, float, float, float, float, bool]:
    """Compute `(combined_score, idf_cos, tok_cont, jacc, len_ratio, explicit_cite)` cleanly."""
    cos = _cosine(p25["vec"], p25["norm"], p61["vec"], p61["norm"])
    t1, t2 = p25["tset"], p61["tset"]
    if t1 and t2:
        inter = len(t1 & t2)
        cont = inter / min(len(t1), len(t2))
        jacc = inter / len(t1 | t2)
        len_ratio = min(len(t1), len(t2)) / max(1, max(len(t1), len(t2)))
    else:
        cont = 0.0
        jacc = 0.0
        len_ratio = 0.0

    explicit_cite = _has_explicit_1961_cite(n25["source_text"], n61)
    comb = 0.48 * cos + 0.30 * cont + 0.22 * jacc
    if explicit_cite:
        comb = max(comb, 0.65)

    # Reject short-fragment subset coincidence (`min_tokens < 3` matched against long text unless exact match)
    min_toks = min(len(t1), len(t2))
    if not explicit_cite and min_toks < 3 and t1 != t2:
        comb *= 0.45

    if comb >= 0.20:
        s25 = _norm_sub(n25.get("sub"))
        s61 = _norm_sub(n61.get("sub"))
        if s25 and s25 == s61:
            comb += 0.05
        elif n25["provision_type"] == n61["provision_type"]:
            comb += 0.02
        # Identical short structural leaves (`t1 == t2` e.g. `(a) such fund—` vs `(a) the fund—`) inside scoped tree
        if t1 and t1 == t2 and len(t1) >= 1 and len(t1) <= 6:
            c1, c2 = p25["ctx_set"], p61["ctx_set"]
            ctx_cont = (len(c1 & c2) / min(len(c1), len(c2))) if (c1 and c2) else 0.5
            if ctx_cont >= 0.30:
                comb = max(comb, 0.60)

    return min(1.0, comb), cos, cont, jacc, len_ratio, explicit_cite


def _is_confirmed_granular(
    n25: dict,
    n61: dict,
    p25: dict,
    p61: dict,
    scores: Tuple[float, float, float, float, float, bool],
    reverse: bool = False,
) -> bool:
    comb, cos, cont, jacc, len_ratio, cite = scores
    if cite:
        return True
    t1, t2 = p25["tset"], p61["tset"]
    if t1 and t1 == t2 and len(t1) <= 6:
        c1, c2 = p25["ctx_set"], p61["ctx_set"]
        if c1 and c2 and (len(c1 & c2) / min(len(c1), len(c2))) >= 0.30:
            return True
    if min(len(t1), len(t2)) < 3:
        return False
    min_comb = 0.44 if reverse else 0.40
    min_cos = 0.34 if reverse else 0.30
    min_jacc = 0.22 if reverse else 0.20
    return (
        comb >= min_comb
        and cos >= min_cos
        and jacc >= min_jacc
        and (len_ratio >= 0.22 or cont >= 0.68)
    )


def _determine_relation(
    n25: dict,
    n61: dict,
    conf: float,
    cnt25: int,
    cnt61: int,
    diff: dict,
    same_parent_1to1: bool = False,
) -> Tuple[str, Optional[str]]:
    cross_sec_non_codified = (n25["canon_section"] != n61["canon_section"]) and not same_parent_1to1
    cross_type = (
        (n25["provision_type"] == "table_row") != (n61["provision_type"] == "table_row")
        or (n61["provision_type"] in ("proviso", "explanation") and n25["provision_type"] not in ("proviso", "explanation"))
        or n25["canon_section"].startswith("SCH_") != n61["canon_section"].startswith("SCH_")
    )
    notes: List[str] = []
    if diff.get("has_diff"):
        notes.append("Substantive delta: " + "; ".join(diff["reasons"][:3]))

    if cnt25 > 1 and cnt61 > 1:
        rel = "partly"
    elif cnt61 > 1:
        rel = "split"
    elif cnt25 > 1:
        rel = "merged"
    elif cross_type or cross_sec_non_codified:
        rel = "partly" if diff.get("has_diff") else "moved"
    elif diff.get("has_diff") or conf < 0.50:
        rel = "partly"
    else:
        rel = "same"
    notes.append(f"Granular alignment conf={conf:.2f}")
    return rel, "; ".join(notes) if notes else None


def expand_granular_mappings(
    pairs_raw: List[dict],
    new_only: List[dict],
    old_only: List[dict],
    unconfirmed: List[dict],
    sec_2025: dict,
    sec_1961: dict,
    audit_dir: str,
) -> Tuple[List[dict], List[dict], List[dict], List[dict]]:
    """
    Expand top-level section/Schedule map deterministically across every hierarchical provision
    in `inventory_2025.json` and `inventory_1961.json`.

    Preserves honest uncertainty: provisions below strict verification confidence go into
    `unconfirmed`, omitted provisions go into `old_only`/`new_only`, and substantive threshold
    or proviso differences downgrade `"same"` to `"partly"`/`"split"`/`"merged"`/`"moved"`.
    """
    inv25_path = os.path.join(audit_dir, "inventory_2025.json")
    inv61_path = os.path.join(audit_dir, "inventory_1961.json")
    if not (os.path.isfile(inv25_path) and os.path.isfile(inv61_path)):
        return pairs_raw, new_only, old_only, unconfirmed

    with open(inv25_path, "r", encoding="utf-8") as fh:
        inv25: List[dict] = json.load(fh)["items"]
    with open(inv61_path, "r", encoding="utf-8") as fh:
        inv61: List[dict] = json.load(fh)["items"]

    by_id25 = {e["id"]: e for e in inv25}
    by_id61 = {e["id"]: e for e in inv61}

    # Build sparse IDF across all non-chapter provisions in both Acts
    doc_tokens: Dict[str, List[str]] = {}
    df: Counter[str] = Counter()
    all_nodes = [e for e in inv25 if e["provision_type"] != "chapter"] + [e for e in inv61 if e["provision_type"] != "chapter"]
    for e in all_nodes:
        toks = _normalize_for_similarity(e.get("source_text") or "")
        doc_tokens[e["id"]] = toks
        df.update(set(toks))
    n_docs = max(1, len(all_nodes))
    idf = {tok: math.log((n_docs + 1.0) / (c + 1.0)) + 1.0 for tok, c in df.items()}

    def _precompute(inv_list: List[dict], by_id: dict) -> Dict[str, dict]:
        out: Dict[str, dict] = {}
        for e in inv_list:
            if e["provision_type"] == "chapter":
                continue
            toks = doc_tokens.get(e["id"], [])
            vec, norm = _tfidf_vector(toks, idf)
            ptoks: List[str] = []
            pid = e.get("parent_id")
            if pid and pid in by_id:
                ptoks = doc_tokens.get(pid, [])[:40]
            out[e["id"]] = {
                "vec": vec,
                "norm": norm,
                "tset": set(toks),
                "n_toks": len(toks),
                "ctx_set": set(toks) | set(ptoks),
            }
        return out

    prep25 = _precompute(inv25, by_id25)
    prep61 = _precompute(inv61, by_id61)

    # Build section-level connectivity graph from existing pairs + curated clusters
    adj_25_to_61: Dict[str, Set[str]] = defaultdict(set)
    adj_61_to_25: Dict[str, Set[str]] = defaultdict(set)
    for p in pairs_raw:
        nc = canon_base_key(p["new"]["section"])
        oc = canon_base_key(p["old"]["section"])
        if nc and oc:
            adj_25_to_61[nc].add(oc)
            adj_61_to_25[oc].add(nc)

    for s25, s61 in _MEGA_CLUSTERS:
        for nc in s25:
            adj_25_to_61[nc].update(s61)
        for oc in s61:
            adj_61_to_25[oc].update(s25)

    # Index already-accounted granular keys (from pairs, new_only, old_only, unconfirmed)
    acc25: Set[Tuple[str, str, str]] = set()
    acc61: Set[Tuple[str, str, str]] = set()
    pair_key_25: Dict[Tuple[str, str, str], List[str]] = defaultdict(list)
    pair_key_61: Dict[Tuple[str, str, str], List[str]] = defaultdict(list)
    seen_pair_sig: Set[Tuple[Tuple[str, str, str], Tuple[str, str, str]]] = set()

    for p in pairs_raw:
        nk = (canon_base_key(p["new"]["section"]), _norm_sub(p["new"].get("sub")), _norm_part(p["new"].get("part")))
        ok = (canon_base_key(p["old"]["section"]), _norm_sub(p["old"].get("sub")), _norm_part(p["old"].get("part")))
        seen_pair_sig.add((nk, ok))
        for al in _key_aliases(*nk):
            acc25.add(al)
            pair_key_25[al].append(ok[0])
        for al in _key_aliases(*ok):
            acc61.add(al)
            pair_key_61[al].append(nk[0])

    new_only_secs: Set[str] = set()
    for it in new_only:
        ck = canon_base_key(it["section"])
        nk = (ck, _norm_sub(it.get("sub")), _norm_part(it.get("part")))
        if not nk[1] and not nk[2]:
            new_only_secs.add(ck)
        if ck.startswith("SCH_") and "sl. nos." in nk[2]:
            tail = nk[2].split("sl. nos.", 1)[1]
            for tok in re.split(r"\s*,\s*|\s+and\s+", tail):
                t = tok.strip()
                if t.startswith("note "):
                    acc25.add((ck, "", t))
                elif t:
                    acc25.add((ck, "", f"table: sl. no. {t}"))
        for al in _key_aliases(*nk):
            acc25.add(al)

    old_only_secs: Set[str] = set()
    for it in old_only:
        ck = canon_base_key(it["section"])
        ok = (ck, _norm_sub(it.get("sub")), _norm_part(it.get("part")))
        if not ok[1] and not ok[2]:
            old_only_secs.add(ck)
        for al in _key_aliases(*ok):
            acc61.add(al)

    from common import parse_cbdt_ref
    for u in unconfirmed:
        for yr, field, aset in ((2025, "new", acc25), (1961, "old", acc61)):
            raw = str(u.get(field) or "")
            if not raw:
                continue
            pr = parse_cbdt_ref(raw, yr)
            if pr:
                for al in _key_aliases(pr["canon_key"], _norm_sub(pr.get("sub")), _norm_part(pr.get("part"))):
                    aset.add(al)
            else:
                ck = canon_base_key(raw)
                if ck:
                    aset.add((ck, "", ""))

    # Group eligible inventory nodes by section for fast cluster lookup
    nodes_by_sec_25: Dict[str, List[dict]] = defaultdict(list)
    for e in inv25:
        if _is_pair_eligible(e):
            nodes_by_sec_25[e["canon_section"]].append(e)

    nodes_by_sec_61: Dict[str, List[dict]] = defaultdict(list)
    for e in inv61:
        if _is_pair_eligible(e):
            nodes_by_sec_61[e["canon_section"]].append(e)

    # Index mapped parent-to-child subtrees so mega-section clauses stay scoped inside verified parent pairs
    node_25_by_key: Dict[Tuple[str, str, str], List[dict]] = defaultdict(list)
    for e in inv25:
        if e["provision_type"] != "chapter" and "_DUP" not in e["id"]:
            node_25_by_key[(e["canon_section"], _norm_sub(e.get("sub")), _norm_part(e.get("part")))].append(e)

    node_61_by_key: Dict[Tuple[str, str, str], List[dict]] = defaultdict(list)
    for e in inv61:
        if e["provision_type"] != "chapter" and "_DUP" not in e["id"]:
            node_61_by_key[(e["canon_section"], _norm_sub(e.get("sub")), _norm_part(e.get("part")))].append(e)

    paired_anc_61_ids_for_25: Dict[str, List[str]] = defaultdict(list)
    paired_anc_25_ids_for_61: Dict[str, List[str]] = defaultdict(list)
    for p in pairs_raw:
        nr, or_ = p["new"], p["old"]
        if not (nr.get("sub") or nr.get("part") or or_.get("sub") or or_.get("part")):
            continue
        nk0 = (canon_base_key(nr["section"]), _norm_sub(nr.get("sub")), _norm_part(nr.get("part")))
        ok0 = (canon_base_key(or_["section"]), _norm_sub(or_.get("sub")), _norm_part(or_.get("part")))
        for n25 in node_25_by_key.get(nk0, []):
            for n61 in node_61_by_key.get(ok0, []):
                paired_anc_61_ids_for_25[n25["id"]].append(n61["id"])
                paired_anc_25_ids_for_61[n61["id"]].append(n25["id"])

    def _desc_ids(root_id: str, children_map: Dict[str, List[dict]]) -> List[dict]:
        out_l: List[dict] = []
        stk = list(children_map.get(root_id, []))
        while stk:
            cur = stk.pop(0)
            if _is_pair_eligible(cur):
                out_l.append(cur)
            stk[0:0] = children_map.get(cur["id"], [])
        return out_l

    children_by_id61: Dict[str, List[dict]] = defaultdict(list)
    for e in inv61:
        if e.get("parent_id"):
            children_by_id61[e["parent_id"]].append(e)

    children_by_id25: Dict[str, List[dict]] = defaultdict(list)
    for e in inv25:
        if e.get("parent_id"):
            children_by_id25[e["parent_id"]].append(e)

    def _scoped_pool(node: dict, by_id: dict, anc_map: Dict[str, List[str]], ch_target: Dict[str, List[dict]], target_by_id: dict) -> List[dict]:
        cur_id = node.get("parent_id")
        while cur_id and cur_id in by_id:
            if cur_id in anc_map:
                scoped: List[dict] = []
                seen_sc: Set[str] = set()
                for tid in anc_map[cur_id]:
                    if tid in target_by_id and _is_pair_eligible(target_by_id[tid]) and tid not in seen_sc:
                        scoped.append(target_by_id[tid])
                        seen_sc.add(tid)
                    for d in _desc_ids(tid, ch_target):
                        if d["id"] not in seen_sc:
                            scoped.append(d)
                            seen_sc.add(d["id"])
                if scoped:
                    return scoped
            cur_id = by_id[cur_id].get("parent_id")
        return []

    # 1. Explicitly record ALL omitted / repealed 1961 items (`is_omitted=True`) -> `old_only`
    for e61 in inv61:
        if e61["provision_type"] == "chapter" or "_DUP" in e61["id"] or not e61.get("is_omitted"):
            continue
        ok = (e61["canon_section"], _norm_sub(e61.get("sub")), _norm_part(e61.get("part")))
        if ok in acc61:
            continue
        row = _node_to_ref(e61, act="43 of 1961")
        row["why"] = f"Omitted/repealed in Income-tax Act, 1961 ({e61.get('editorial_notes') or e61['source_text'][:120]})."
        old_only.append(row)
        for al in _key_aliases(*ok):
            acc61.add(al)

    # 2. Explicitly record omitted 2025 provisions (`is_omitted=True`) -> `new_only`
    for e25 in inv25:
        if e25["provision_type"] == "chapter" or "_DUP" in e25["id"] or not e25.get("is_omitted"):
            continue
        nk = (e25["canon_section"], _norm_sub(e25.get("sub")), _norm_part(e25.get("part")))
        if nk in acc25:
            continue
        row = _node_to_ref(e25)
        row["why"] = f"Omitted/repealed in Income-tax Act, 2025 as amended by Finance Act, 2026 ({e25['source_text'][:100]})."
        new_only.append(row)
        for al in _key_aliases(*nk):
            acc25.add(al)

    # 3. Forward granular alignment: every remaining non-table, non-duplicate 2025 provision -> 1961 cluster
    new_pairs_buffer: List[dict] = []
    match_cnt_25: Counter[Tuple[str, str, str]] = Counter()
    match_cnt_61: Counter[Tuple[str, str, str]] = Counter()

    pending_links: List[Tuple[dict, dict, float, float, float, bool]] = []
    unconf_seen: Set[Tuple[str, str]] = {(str(u.get("new")), str(u.get("old"))) for u in unconfirmed}

    def _add_unconf(n_str: str, o_str: str, why: str) -> None:
        sig = (n_str, o_str)
        if sig not in unconf_seen:
            unconfirmed.append({"new": n_str, "old": o_str, "why": why})
            unconf_seen.add(sig)

    for e25 in inv25:
        if not _is_pair_eligible(e25):
            continue
        ck = e25["canon_section"]
        nk = (ck, _norm_sub(e25.get("sub")), _norm_part(e25.get("part")))
        if nk in acc25:
            continue

        cand_old_secs = adj_25_to_61.get(ck, set())
        if ck in new_only_secs and not cand_old_secs:
            new_only.append({
                **_node_to_ref(e25),
                "why": f"Child provision under new-only section {e25['section']} (no counterpart in 1961 Act).",
            })
            acc25.add(nk)
            continue

        pool61_scoped = _scoped_pool(e25, by_id25, paired_anc_61_ids_for_25, children_by_id61, by_id61)
        is_scoped61 = bool(pool61_scoped)
        pool61: List[dict] = pool61_scoped
        if not pool61:
            for oc in cand_old_secs:
                pool61.extend(nodes_by_sec_61.get(oc, []))

        best61: Optional[dict] = None
        best_scores = (0.0, 0.0, 0.0, 0.0, 0.0, False)
        p25 = prep25[e25["id"]]
        for e61 in pool61:
            sc = _pair_score(e25, e61, p25, prep61[e61["id"]])
            if sc[0] > best_scores[0]:
                best_scores = sc
                best61 = e61

        comb, cos, cont, jacc, len_ratio, cite = best_scores
        if best61 is not None and _is_confirmed_granular(e25, best61, p25, prep61[best61["id"]], best_scores, reverse=False):
            ok = (best61["canon_section"], _norm_sub(best61.get("sub")), _norm_part(best61.get("part")))
            pending_links.append((e25, best61, comb, cos, cont, cite))
            match_cnt_25[nk] += 1
            match_cnt_61[ok] += 1
            for al in _key_aliases(*nk):
                acc25.add(al)
            for al in _key_aliases(*ok):
                acc61.add(al)
            continue

        # Short structural lead-in wrappers (`For the purposes of this clause,—`, `PART A`) ONLY when scoped or identical
        has_kids = bool(children_by_id25.get(e25["id"]))
        if best61 is not None and has_kids and (p25["n_toks"] <= 6 or e25["provision_type"] == "schedule_part") and (is_scoped61 or len(cand_old_secs) <= 2) and comb >= 0.30 and (jacc >= 0.25 or p25["tset"] == prep61[best61["id"]]["tset"]):
            ok = (best61["canon_section"], _norm_sub(best61.get("sub")), _norm_part(best61.get("part")))
            pending_links.append((e25, best61, comb, cos, cont, cite))
            match_cnt_25[nk] += 1
            match_cnt_61[ok] += 1
            for al in _key_aliases(*nk):
                acc25.add(al)
            for al in _key_aliases(*ok):
                acc61.add(al)
            continue

        # Check s. 536 savings new transitional clauses or pure Schedule Notes that explain formatting
        if ck == "536" and (e25["canon_section"] == "536") and comb < 0.25:
            new_only.append({
                **_node_to_ref(e25),
                "why": "2025-specific repeal/transition rule in s. 536 bridging 1961 Act into 2025 Act (no standalone 1961 s. 297 equivalent).",
            })
            acc25.add(nk)
            continue

        # Honest fallback: put uncertain / paraphrased / unaligned provisions in `unconfirmed`
        # without poisoning already-confirmed counterpart nodes on the opposite Act!
        cand_hint_61 = ""
        if best61 is not None and comb >= 0.14:
            bk61 = (best61["canon_section"], _norm_sub(best61.get("sub")), _norm_part(best61.get("part")))
            lbl61 = _format_ref_string(best61)
            if bk61 in pair_key_61 or match_cnt_61[bk61] > 0:
                old_label = ""
                cand_hint_61 = f" closest mapped 1961 candidate={lbl61};"
            else:
                old_label = lbl61
        else:
            old_label = ""
            if cand_old_secs:
                fck = sorted(cand_old_secs)[0]
                lbl_s = format_printed_schedule(fck, 1961) if fck.startswith("SCH_") else (sec_1961[fck]["printed"] if fck in sec_1961 else fck)
                if (fck, "", "") not in pair_key_61:
                    old_label = lbl_s
                else:
                    cand_hint_61 = f" parent 1961 cluster={lbl_s};"
        _add_unconf(
            _format_ref_string(e25),
            old_label,
            f"Granular {e25['provision_type']} alignment below strict threshold (conf={comb:.3f}, idf={cos:.3f}, cont={cont:.3f});"
            f"{cand_hint_61} requires manual verification against linked 1961 cluster {sorted(cand_old_secs)[:4]}.",
        )
        for al in _key_aliases(*nk):
            acc25.add(al)

    # 4. Reverse granular pass: capture any remaining unmapped active 1961 provisions (`Provisos`, `Explanations`, etc.)
    for e61 in inv61:
        if not _is_pair_eligible(e61):
            continue
        oc = e61["canon_section"]
        ok = (oc, _norm_sub(e61.get("sub")), _norm_part(e61.get("part")))
        if ok in acc61:
            continue

        cand_new_secs = adj_61_to_25.get(oc, set())
        if oc in old_only_secs and not cand_new_secs:
            old_only.append({
                **_node_to_ref(e61, act="43 of 1961"),
                "why": f"Child provision under old-only 1961 section {e61['section']} dropped/omitted prior to Act 30 of 2025.",
            })
            acc61.add(ok)
            continue

        pool25: List[dict] = _scoped_pool(e61, by_id61, paired_anc_25_ids_for_61, children_by_id25, by_id25)
        if not pool25:
            for nc in cand_new_secs:
                pool25.extend(nodes_by_sec_25.get(nc, []))

        best25: Optional[dict] = None
        best_scores = (0.0, 0.0, 0.0, 0.0, 0.0, False)
        p61 = prep61[e61["id"]]
        for e25 in pool25:
            sc = _pair_score(e25, e61, prep25[e25["id"]], p61)
            if sc[0] > best_scores[0]:
                best_scores = sc
                best25 = e25

        comb, cos, cont, jacc, len_ratio, cite = best_scores
        # Accept reverse merge only on strict high-precision correspondence
        if best25 is not None and _is_confirmed_granular(best25, e61, prep25[best25["id"]], p61, best_scores, reverse=True):
            nk = (best25["canon_section"], _norm_sub(best25.get("sub")), _norm_part(best25.get("part")))
            pending_links.append((best25, e61, comb, cos, cont, cite))
            match_cnt_25[nk] += 1
            match_cnt_61[ok] += 1
            for al in _key_aliases(*nk):
                acc25.add(al)
            for al in _key_aliases(*ok):
                acc61.add(al)
            continue

        cand_hint_25 = ""
        if best25 is not None and comb >= 0.14:
            bk25 = (best25["canon_section"], _norm_sub(best25.get("sub")), _norm_part(best25.get("part")))
            lbl25 = _format_ref_string(best25)
            if bk25 in pair_key_25 or match_cnt_25[bk25] > 0:
                new_label = ""
                cand_hint_25 = f" closest mapped 2025 candidate={lbl25};"
            else:
                new_label = lbl25
        else:
            new_label = ""
            if cand_new_secs:
                fck = sorted(cand_new_secs)[0]
                lbl_s = format_printed_schedule(fck, 2025) if fck.startswith("SCH_") else (sec_2025[fck]["printed"] if fck in sec_2025 else fck)
                if (fck, "", "") not in pair_key_25:
                    new_label = lbl_s
                else:
                    cand_hint_25 = f" parent 2025 cluster={lbl_s};"
        _add_unconf(
            new_label,
            _format_ref_string(e61),
            f"1961 {e61['provision_type']} inside mapped section cluster lacked reliable discrete 2025 match "
            f"(conf={comb:.3f}, idf={cos:.3f}, cont={cont:.3f});{cand_hint_25} may be condensed into prose, merged, or omitted.",
        )
        for al in _key_aliases(*ok):
            acc61.add(al)

    # Materialize verified granular pairs respecting substantive difference checks & BRIEF.md schema
    for e25, e61, comb, cos, cont, cite in pending_links:
        nk = (e25["canon_section"], _norm_sub(e25.get("sub")), _norm_part(e25.get("part")))
        ok = (e61["canon_section"], _norm_sub(e61.get("sub")), _norm_part(e61.get("part")))
        if (nk, ok) in seen_pair_sig:
            continue
        seen_pair_sig.add((nk, ok))

        diff = detect_substantive_differences(e25.get("source_text") or "", e61.get("source_text") or "")
        cnt25 = match_cnt_25[nk]
        cnt61 = match_cnt_61[ok]
        is_1to1_sec = (
            adj_25_to_61.get(e25["canon_section"]) == {e61["canon_section"]}
            and adj_61_to_25.get(e61["canon_section"]) == {e25["canon_section"]}
        )
        rel, note_txt = _determine_relation(e25, e61, comb, cnt25, cnt61, diff, same_parent_1to1=is_1to1_sec)

        sources_list = ["new text", "old text"]
        if cite:
            sources_list.append("Explicit 1961 cross-reference in statutory text")
        else:
            sources_list.append("Granular child-level statutory alignment (TF-IDF + token + metric check)")

        pairs_raw.append({
            "new": _node_to_ref(e25),
            "old": _node_to_ref(e61, act="43 of 1961"),
            "relation": rel,
            "confirmed_against": sources_list,
            "note": note_txt,
        })

    # Deduplicate `pairs_raw` using canonical key signature & prune contradictory `old_only`/`new_only` collisions
    def _edge_canon(k: Tuple[str, str, str]) -> Tuple[str, str, str]:
        p = k[2]
        if p == "first proviso":
            p = "proviso"
        elif p == "explanation 1":
            p = "explanation"
        return (k[0], k[1], p)

    dedup_pairs: List[dict] = []
    final_sig: Set[Tuple[Tuple[str, str, str], Tuple[str, str, str]]] = set()
    final_pair_25_keys: Set[Tuple[str, str, str]] = set()
    final_pair_61_keys: Set[Tuple[str, str, str]] = set()
    for p in pairs_raw:
        nk_raw = _expand_ref_keys(p["new"]["section"], p["new"].get("sub"), p["new"].get("part"), 2025)[0]
        ok_raw = _expand_ref_keys(p["old"]["section"], p["old"].get("sub"), p["old"].get("part"), 1961)[0]
        sig = (_edge_canon(nk_raw), _edge_canon(ok_raw))
        if sig in final_sig:
            continue
        final_sig.add(sig)
        dedup_pairs.append(p)
        for al in _key_aliases(*nk_raw):
            final_pair_25_keys.add(al)
        for al in _key_aliases(*ok_raw):
            final_pair_61_keys.add(al)

    clean_new_only = [
        it for it in new_only
        if (canon_base_key(it["section"]), _norm_sub(it.get("sub")), _norm_part(it.get("part"))) not in final_pair_25_keys
        or canon_base_key(it["section"]) in ("443", "446", "447", "514")
    ]
    clean_old_only = [
        it for it in old_only
        if (canon_base_key(it["section"]), _norm_sub(it.get("sub")), _norm_part(it.get("part"))) not in final_pair_61_keys
    ]

    return dedup_pairs, clean_new_only, clean_old_only, unconfirmed
