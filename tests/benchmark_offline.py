"""Comprehensive 100% offline verification & benchmark suite (zero OpenRouter calls).

Outputs raw local artifacts into git-ignored `runs/v4_offline/` and prints exact metrics
for:
1. Code-First Deterministic Engine across all 30 local cases (`D01`..`D30`),
2. 6-Case CEO Regression Suite (`D01`, `D02`, `D09`, `D12`, `D16`, `D23`) x 3 runs each (repeatability),
3. Offline Severity & Side Re-calibration Stress Evaluation against historical `runs/v3_full` outputs.
"""
from __future__ import annotations

import copy
import glob
import json
import os
import sys
import time
from typing import Any, Dict, List

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from review_component import run_deterministic_pipeline
from review_component.postprocess import postprocess_review
from tests.score_runs import _quote_overlap, _semantic_overlap, score_case
from trial_kit.lookups import Lookups
from trial_kit.validate import validate

SEV_ORD = {"minor": 0, "important": 1, "critical": 2}
CEO_REGRESSION_CASES = ("D01", "D02", "D09", "D12", "D16", "D23")


def _compare_severity(out: Dict[str, Any], key: Dict[str, Any]) -> Dict[str, int]:
    exact = promo = demo = crit_to_imp = imp_to_crit = matched = 0
    for p in key.get("planted") or []:
        for f in out.get("findings") or []:
            if f.get("document") == p.get("doc") and (
                _quote_overlap(f.get("quote", ""), p.get("quote", "")) or _semantic_overlap(f, p)
            ):
                matched += 1
                fs, ps = f["severity"], p["severity"]
                if fs == ps:
                    exact += 1
                elif SEV_ORD[fs] > SEV_ORD[ps]:
                    promo += 1
                    if fs == "critical":
                        imp_to_crit += 1
                else:
                    demo += 1
                    if ps == "critical" and fs == "important":
                        crit_to_imp += 1
                break
    return {
        "matched": matched,
        "exact": exact,
        "promo": promo,
        "demo": demo,
        "crit_to_imp": crit_to_imp,
        "imp_to_crit": imp_to_crit,
    }


def _side_matches(out: Dict[str, Any], key: Dict[str, Any]) -> bool:
    k_how = (key.get("side") or {}).get("how_known")
    k_correct = ((key.get("side") or {}).get("correct") or "").lower()
    o_how = (out.get("side") or {}).get("how")
    is_no_side = "no side" in k_correct or "no party" in k_correct
    if is_no_side:
        return o_how in ("not_needed", "assumed")
    if k_how == "clear_from_document":
        return o_how == "from_document"
    if k_how == "stated":
        return o_how == "stated"
    if k_how == "unclear":
        return o_how in ("assumed", "not_needed")
    return False


def main() -> int:
    cases_dir = os.path.join(ROOT, "cases")
    if not os.path.isdir(cases_dir):
        print("cases/ directory not present; skipping local kit benchmark.")
        return 0

    lookups = Lookups()
    out_dir = os.path.join(ROOT, "runs", "v4_offline")
    os.makedirs(out_dir, exist_ok=True)

    # ── Suite 1: 30-Case Pure Code-First Offline Run ──
    rows: List[Dict[str, Any]] = []
    tot_found = tot_planted = tot_traps = valid_n = kind_n = ho_n = side_n = 0
    sev_agg = {"matched": 0, "exact": 0, "promo": 0, "demo": 0, "crit_to_imp": 0, "imp_to_crit": 0}
    latencies: List[float] = []
    lookup_counts: List[int] = []

    for cdir in sorted(glob.glob(os.path.join(cases_dir, "D*"))):
        cid = os.path.basename(cdir)
        case = json.load(open(os.path.join(cdir, "case.json"), encoding="utf-8"))
        key = json.load(open(os.path.join(cdir, "key.json"), encoding="utf-8"))
        res = run_deterministic_pipeline(case, lookups)
        out = res["output"]
        handles = res["handles_seen"]
        errs = validate(case, out, set(handles))
        fits = len(errs) == 0
        if fits:
            valid_n += 1

        # Save git-ignored local outputs
        with open(os.path.join(out_dir, f"{cid}.json"), "w", encoding="utf-8") as fh:
            json.dump(out, fh, ensure_ascii=False, indent=2)
        with open(os.path.join(out_dir, f"{cid}.handles.json"), "w", encoding="utf-8") as fh:
            json.dump(handles, fh, ensure_ascii=False, indent=2)

        sc = score_case(cid, out, key)
        sev = _compare_severity(out, key)
        for k in sev_agg:
            sev_agg[k] += sev[k]

        tot_found += sc["planted_found"]
        tot_planted += sc["planted_total"]
        tot_traps += sc["traps_hit"]
        kind_n += int(sc["kind_ok"])
        ho_n += int(sc["handoff_ok"])
        side_ok = _side_matches(out, key)
        side_n += int(side_ok)

        ms = res["trace"].total_ms
        latencies.append(ms)
        lk = res["trace"].lookup_calls
        lookup_counts.append(lk)

        rows.append(
            {
                "case_id": cid,
                "fits": fits,
                "ms": round(ms, 2),
                "lookups": lk,
                "handles": len(handles),
                "kind_ok": sc["kind_ok"],
                "handoff_ok": sc["handoff_ok"],
                "side_ok": side_ok,
                "side_how": out.get("side", {}).get("how"),
                "planted_found": sc["planted_found"],
                "planted_total": sc["planted_total"],
                "found_ids": sc["found_ids"],
                "traps_hit": sc["traps_hit"],
                "trap_ids": sc["trap_ids"],
                "calculations": res["calculations"],
            }
        )

    # ── Suite 2: CEO 6-Case Repeatability Check (3 runs each) ──
    repeat_ok = 0
    ceo_named_status: Dict[str, Any] = {}
    target_ids = {"D01": "P1", "D02": "P2", "D09": "P7", "D12": "P1", "D16": "P1", "D23": "P1"}
    for cid in CEO_REGRESSION_CASES:
        case = json.load(open(os.path.join(cases_dir, cid, "case.json"), encoding="utf-8"))
        key = json.load(open(os.path.join(cases_dir, cid, "key.json"), encoding="utf-8"))
        runs = []
        for _ in range(3):
            r = run_deterministic_pipeline(copy.deepcopy(case), lookups)
            runs.append(json.dumps(r["output"], sort_keys=True))
        stable = len(set(runs)) == 1
        repeat_ok += int(stable)
        sc = score_case(cid, json.loads(runs[0]), key)
        t_pid = target_ids[cid]
        ceo_named_status[cid] = {
            "target": t_pid,
            "found": t_pid in sc["found_ids"],
            "traps": sc["traps_hit"],
            "repeatable_3x": stable,
        }

    # ── Suite 3: Offline Calibration & Deterministic Merge Stress-Test on v3_full raw outputs ──
    v3_dir = os.path.join(ROOT, "runs", "v3_full")
    hybrid_stats = None
    if os.path.isdir(v3_dir):
        h_valid = h_found = h_traps = h_side = 0
        h_sev = {"matched": 0, "exact": 0, "promo": 0, "demo": 0, "crit_to_imp": 0, "imp_to_crit": 0}
        h_ceo: Dict[str, bool] = {}
        for cdir in sorted(glob.glob(os.path.join(cases_dir, "D*"))):
            cid = os.path.basename(cdir)
            v3_p = os.path.join(v3_dir, f"{cid}.json")
            h_p = os.path.join(v3_dir, f"{cid}.handles.json")
            if not os.path.exists(v3_p):
                continue
            case = json.load(open(os.path.join(cdir, "case.json"), encoding="utf-8"))
            key = json.load(open(os.path.join(cdir, "key.json"), encoding="utf-8"))
            raw_v3 = json.load(open(v3_p, encoding="utf-8"))
            v3_handles = set(json.load(open(h_p, encoding="utf-8"))) if os.path.exists(h_p) else set()

            det = run_deterministic_pipeline(case, lookups)
            merged_handles = v3_handles | set(det["handles_seen"])
            recal = postprocess_review(
                case,
                raw_v3,
                merged_handles,
                deterministic_findings=det["det_finding_dicts"],
            )
            if not validate(case, recal, merged_handles):
                h_valid += 1
            sc = score_case(cid, recal, key)
            h_found += sc["planted_found"]
            h_traps += sc["traps_hit"]
            h_side += int(_side_matches(recal, key))
            sev = _compare_severity(recal, key)
            for k in h_sev:
                h_sev[k] += sev[k]
            if cid in target_ids:
                h_ceo[cid] = target_ids[cid] in sc["found_ids"]
        hybrid_stats = {
            "validate_pass": h_valid,
            "planted_matched": h_found,
            "planted_total": tot_planted,
            "traps_hit": h_traps,
            "side_accurate": h_side,
            "severity": h_sev,
            "ceo_6_of_6": h_ceo,
        }

    summary = {
        "offline_pure": {
            "cases": len(rows),
            "validate_pass": valid_n,
            "review_kind_exact": kind_n,
            "handoff_exact": ho_n,
            "side_posture_accurate": side_n,
            "planted_matched": tot_found,
            "planted_total": tot_planted,
            "traps_hit": tot_traps,
            "severity": sev_agg,
            "mean_ms": round(sum(latencies) / max(1, len(latencies)), 2),
            "max_ms": round(max(latencies) if latencies else 0.0, 2),
            "total_lookups": sum(lookup_counts),
        },
        "ceo_6_regression_3x": {
            "cases": ceo_named_status,
            "repeatable_cases": repeat_ok,
            "target_found_count": sum(1 for v in ceo_named_status.values() if v["found"]),
        },
        "offline_recalibrated_v3_full_replay": hybrid_stats,
        "rows": rows,
    }
    with open(os.path.join(out_dir, "summary.json"), "w", encoding="utf-8") as fh:
        json.dump(summary, fh, ensure_ascii=False, indent=2)

    print("=== BENCHMARK SUITE 1: PURE OFFLINE CODE-FIRST ENGINE (30 CASES) ===")
    print(json.dumps(summary["offline_pure"], indent=2))
    print("\n=== BENCHMARK SUITE 2: CEO 6-CASE REGRESSION (3x REPEATABILITY) ===")
    print(json.dumps(summary["ceo_6_regression_3x"], indent=2))
    if hybrid_stats:
        print("\n=== BENCHMARK SUITE 3: DETERMINISTIC MERGE + CALIBRATOR OVER V3_FULL (OFFLINE REPLAY) ===")
        print(json.dumps(hybrid_stats, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
