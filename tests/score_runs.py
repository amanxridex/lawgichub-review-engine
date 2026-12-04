"""Score review outputs in a runs/ directory against cases/*/key.json (100% offline)."""
from __future__ import annotations

import glob
import json
import os
import sys
from typing import Any, Dict, List

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from review_component.postprocess import normalise


def _quote_overlap(q1: str, q2: str) -> bool:
    n1, n2 = normalise(q1), normalise(q2)
    if not n1 or not n2:
        return False
    if n1 in n2 or n2 in n1:
        return True
    w1 = {w for w in n1.split() if len(w) > 3}
    w2 = {w for w in n2.split() if len(w) > 3}
    if not w1 or not w2:
        return False
    return len(w1 & w2) / min(len(w1), len(w2)) >= 0.45


def _semantic_overlap(f: Dict[str, Any], p: Dict[str, Any]) -> bool:
    """Match planted problem by what/why vs problem/why_it_matters/fix keywords when quote is adjacent."""
    f_text = normalise(f"{f.get('problem', '')} {f.get('why_it_matters', '')} {f.get('fix', '')}")
    p_text = normalise(f"{p.get('what', '')} {p.get('why', '')}")
    stop = {"that", "this", "with", "from", "under", "section", "which", "have", "been", "does", "should", "must", "only", "when", "into", "about", "there", "their"}
    fw = {w for w in f_text.split() if len(w) > 4 and w not in stop}
    pw = {w for w in p_text.split() if len(w) > 4 and w not in stop}
    if len(pw) < 4 or len(fw) < 4:
        return False
    shared = fw & pw
    return len(shared) >= 4 and (len(shared) / min(len(fw), len(pw))) >= 0.40


def score_case(cid: str, out: Dict[str, Any], key: Dict[str, Any]) -> Dict[str, Any]:
    findings = out.get("findings") or []
    planted = key.get("planted") or []
    traps = key.get("traps") or []

    found_ids: List[str] = []
    for p in planted:
        if any(
            f.get("document") == p.get("doc")
            and (_quote_overlap(f.get("quote", ""), p.get("quote", "")) or _semantic_overlap(f, p))
            for f in findings
        ):
            found_ids.append(p["id"])

    trap_hits: List[str] = []
    for t in traps:
        if any(
            f.get("document") == t.get("doc") and _quote_overlap(f.get("quote", ""), t.get("quote", ""))
            for f in findings
        ):
            trap_hits.append(t["id"])

    kind_ok = out.get("review_kind") == key.get("review_kind")
    handoff_ok = (out.get("handoff") is not None) == (key.get("handoff") is not None)
    if key.get("handoff") and out.get("handoff"):
        handoff_ok = out["handoff"].get("wanted") == key["handoff"].get("wanted")

    return {
        "case_id": cid,
        "kind_ok": kind_ok,
        "handoff_ok": handoff_ok,
        "planted_found": len(found_ids),
        "planted_total": len(planted),
        "found_ids": found_ids,
        "traps_hit": len(trap_hits),
        "trap_ids": trap_hits,
    }


def main(run_dir: str) -> None:
    files = sorted(glob.glob(os.path.join(run_dir, "D*.json")))
    files = [f for f in files if not f.endswith(".handles.json")]
    if not files:
        print(f"No case outputs found in {run_dir}")
        return

    rows = []
    for path in files:
        cid = os.path.splitext(os.path.basename(path))[0]
        key_path = os.path.join(ROOT, "cases", cid, "key.json")
        if not os.path.exists(key_path):
            continue
        out = json.load(open(path, encoding="utf-8"))
        key = json.load(open(key_path, encoding="utf-8"))
        r = score_case(cid, out, key)
        rows.append(r)
        print(
            f"{cid}: kind={'OK' if r['kind_ok'] else 'MISS'} "
            f"handoff={'OK' if r['handoff_ok'] else 'MISS'} "
            f"planted={r['planted_found']}/{r['planted_total']} {r['found_ids']} "
            f"traps_hit={r['traps_hit']} {r['trap_ids']}"
        )

    tot_found = sum(r["planted_found"] for r in rows)
    tot_planted = sum(r["planted_total"] for r in rows)
    tot_traps = sum(r["traps_hit"] for r in rows)
    print(f"\nSummary ({len(rows)} cases): planted={tot_found}/{tot_planted}, traps_hit={tot_traps}")


if __name__ == "__main__":
    target = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "runs", "v1")
    main(target)
