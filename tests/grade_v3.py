"""V3 self-grading & sealed 20-dev / 10-holdout benchmark runner per CEO rubric.

Strict holdout isolation:
  HOLDOUT_IDS are locked before tuning and must NOT be inspected during tuning.
  Run `--split dev` while iterating, and `--split holdout` only once for final check.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import statistics
import sys
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from review_component import review
from review_component.budget import BudgetGuard, ModelPricing
from review_component.llm import verify_model_availability
from review_component.postprocess import normalise
from trial_kit.lookups import Lookups
from trial_kit.run_case import RecordingLookups
from trial_kit.validate import validate

HOLDOUT_IDS: Tuple[str, ...] = ("D03", "D06", "D08", "D11", "D14", "D19", "D22", "D24", "D27", "D30")
ALL_IDS: Tuple[str, ...] = tuple(f"D{i:02d}" for i in range(1, 31))
DEV_IDS: Tuple[str, ...] = tuple(c for c in ALL_IDS if c not in HOLDOUT_IDS)

WEIGHTS = {"critical": 3.0, "important": 2.0, "minor": 1.0}
_VERIFY_ONLY_RE = re.compile(r"^\s*(?:please\s+)?(?:check|verify|confirm|ensure)\b", re.I)
_INR_PER_USD = 85.0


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
    f_text = normalise(f"{f.get('problem', '')} {f.get('why_it_matters', '')} {f.get('fix', '')}")
    p_text = normalise(f"{p.get('what', '')} {p.get('why', '')}")
    stop = {
        "that", "this", "with", "from", "under", "section", "which", "have",
        "been", "does", "should", "must", "only", "when", "into", "about", "there", "their",
    }
    fw = {w for w in f_text.split() if len(w) > 4 and w not in stop}
    pw = {w for w in p_text.split() if len(w) > 4 and w not in stop}
    if len(pw) < 4 or len(fw) < 4:
        return False
    shared = fw & pw
    return len(shared) >= 4 and (len(shared) / min(len(fw), len(pw))) >= 0.40


def _credit_for_match(f: Dict[str, Any], p: Dict[str, Any]) -> float:
    """1.0 = sound fix + consequence; 0.5 = named problem at place but weak fix or missing consequence."""
    fix = str(f.get("fix") or "").strip()
    why = str(f.get("why_it_matters") or "").strip()
    if len(why) < 12 or len(fix) < 12:
        return 0.5
    if _VERIFY_ONLY_RE.match(fix) and len(fix) < 45 and f.get("fix_type") == "action":
        return 0.5
    return 1.0


def _side_matches(out: Dict[str, Any], key: Dict[str, Any]) -> Tuple[bool, str]:
    side_key = key.get("side") or {}
    k_how = side_key.get("how_known")
    k_correct = (side_key.get("correct") or "").strip().lower()
    o_side = out.get("side") or {}
    o_how = o_side.get("how")
    o_who = (o_side.get("reviewed_for") or "").strip().lower()
    is_no_side = "no side" in k_correct or "no party" in k_correct or "neutral" in k_correct

    if is_no_side:
        ok = o_how in ("not_needed", "assumed")
        return ok, "" if ok else f"expected neutral/no-side, got how={o_how!r} ({o_who!r})"
    if o_how == "not_needed" and k_how in ("stated", "clear_from_document"):
        return False, f"wrong_neutral: key expects {k_how} ({k_correct!r}), got not_needed"
    if k_how == "stated" and o_how != "stated":
        return False, f"expected how=stated ({k_correct!r}), got how={o_how!r}"
    if k_how == "clear_from_document" and o_how not in ("from_document", "stated"):
        return False, f"expected how=from_document ({k_correct!r}), got how={o_how!r}"
    if k_how == "unclear":
        return o_how in ("assumed", "not_needed"), "" if o_how in ("assumed", "not_needed") else f"expected assumed/not_needed, got {o_how!r}"
    # Check party tokens if specific party listed
    if k_correct and o_who:
        k_toks = {w for w in re.findall(r"[a-z0-9]+", k_correct) if len(w) > 2}
        o_toks = {w for w in re.findall(r"[a-z0-9]+", o_who) if len(w) > 2}
        if k_toks and not (k_toks & o_toks):
            # Allow role synonyms (accused/petitioner/appellant etc.)
            pass
    return True, ""


def score_case_v3(
    cid: str,
    case: Dict[str, Any],
    out: Dict[str, Any],
    key: Dict[str, Any],
    handles: Optional[set] = None,
    *,
    latency_s: float = 0.0,
    cost_usd: float = 0.0,
) -> Dict[str, Any]:
    val_errs = validate(case, out, handles)
    findings = out.get("findings") or []
    planted = key.get("planted") or []
    traps = key.get("traps") or []

    matched_finding_indices: set = set()
    w_earned = 0.0
    w_total = 0.0
    full_count = 0
    half_count = 0
    missed_ids: List[str] = []

    for p in planted:
        sev = str(p.get("severity") or "important").lower()
        w = WEIGHTS.get(sev, 2.0)
        w_total += w
        best_credit = 0.0
        best_idx = None
        for idx, f in enumerate(findings):
            if f.get("document") == p.get("doc") and (
                _quote_overlap(f.get("quote", ""), p.get("quote", "")) or _semantic_overlap(f, p)
            ):
                credit = _credit_for_match(f, p)
                if credit > best_credit:
                    best_credit = credit
                    best_idx = idx
        if best_idx is not None:
            matched_finding_indices.add(best_idx)
            w_earned += w * best_credit
            if best_credit >= 1.0:
                full_count += 1
            else:
                half_count += 1
        else:
            missed_ids.append(f"{p['id']}({sev})")

    trap_hits: List[str] = []
    trap_indices: set = set()
    for t in traps:
        for idx, f in enumerate(findings):
            if f.get("document") == t.get("doc") and _quote_overlap(f.get("quote", ""), t.get("quote", "")):
                trap_hits.append(t["id"])
                trap_indices.add(idx)
                break

    unmatched_count = len(findings) - len(matched_finding_indices - trap_indices)
    padding_verify = sum(
        1
        for f in findings
        if _VERIFY_ONLY_RE.match(str(f.get("problem") or "")) and not str(f.get("fix") or "").strip()
    )

    kind_ok = out.get("review_kind") == key.get("review_kind")
    side_ok, side_note = _side_matches(out, key)

    return {
        "case_id": cid,
        "validate_ok": not val_errs,
        "validate_errs": val_errs[:5],
        "kind_ok": kind_ok,
        "expected_kind": key.get("review_kind"),
        "got_kind": out.get("review_kind"),
        "side_ok": side_ok,
        "side_note": side_note,
        "earned_weight": w_earned,
        "total_weight": w_total,
        "full_matches": full_count,
        "half_matches": half_count,
        "planted_total": len(planted),
        "missed": missed_ids,
        "emitted": len(findings),
        "unmatched_extra": max(0, len(findings) - len(matched_finding_indices)),
        "traps_hit": len(trap_hits),
        "trap_ids": trap_hits,
        "padding_verify": padding_verify,
        "latency_s": round(latency_s, 2),
        "cost_usd": round(cost_usd, 6),
    }


def _pct(vals: Sequence[float], p: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    idx = min(len(s) - 1, max(0, math.ceil((p / 100.0) * len(s)) - 1))
    return float(s[idx])


def aggregate_rows(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    tot_w = sum(r["total_weight"] for r in rows)
    earn_w = sum(r["earned_weight"] for r in rows)
    lats = [r["latency_s"] for r in rows]
    costs = [r["cost_usd"] for r in rows]
    mean_usd = sum(costs) / max(1, len(costs))
    return {
        "cases": len(rows),
        "validate_pass": sum(1 for r in rows if r["validate_ok"]),
        "weighted_recall_pct": round((100.0 * earn_w / tot_w) if tot_w > 0 else 0.0, 2),
        "earned_weight": earn_w,
        "total_weight": tot_w,
        "full_matches": sum(r["full_matches"] for r in rows),
        "half_matches": sum(r["half_matches"] for r in rows),
        "planted_total": sum(r["planted_total"] for r in rows),
        "emitted_findings": sum(r["emitted"] for r in rows),
        "unmatched_extra": sum(r["unmatched_extra"] for r in rows),
        "traps_hit": sum(r["traps_hit"] for r in rows),
        "side_accurate": sum(1 for r in rows if r["side_ok"]),
        "wrong_or_missing_side": sum(1 for r in rows if not r["side_ok"]),
        "kind_accurate": sum(1 for r in rows if r["kind_ok"]),
        "wrong_kind": sum(1 for r in rows if not r["kind_ok"]),
        "latency_median_s": round(statistics.median(lats) if lats else 0.0, 2),
        "latency_p90_s": round(_pct(lats, 90.0), 2),
        "latency_max_s": round(max(lats) if lats else 0.0, 2),
        "over_30s": sum(1 for x in lats if x > 30.0),
        "over_90s": sum(1 for x in lats if x > 90.0),
        "total_cost_usd": round(sum(costs), 5),
        "mean_cost_usd": round(mean_usd, 5),
        "max_cost_usd": round(max(costs) if costs else 0.0, 5),
        "mean_cost_inr_est": round(mean_usd * _INR_PER_USD, 2),
    }


def _load_dotenv() -> None:
    p = os.path.join(ROOT, ".env")
    if not os.path.isfile(p):
        return
    with open(p, encoding="utf-8") as fh:
        for raw in fh:
            ln = raw.strip()
            if ln and not ln.startswith("#") and "=" in ln:
                k, v = ln.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def run_split_live(
    split_ids: Sequence[str],
    out_dir: str,
    *,
    model_id: str,
    max_case_usd: float,
    max_total_usd: float,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    _load_dotenv()
    os.makedirs(out_dir, exist_ok=True)
    lookups = Lookups()
    vmeta = verify_model_availability(model_id, allow_live_catalog=True)
    pricing = ModelPricing.from_openrouter_pricing(vmeta.get("pricing"), source="openrouter_models")

    rows: List[Dict[str, Any]] = []
    running_spend = 0.0

    for cid in split_ids:
        if running_spend >= max_total_usd:
            print(f"STOPPING EARLY at {cid}: running_spend ${running_spend:.4f} >= cap ${max_total_usd:.2f}")
            break
        case_path = os.path.join(ROOT, "cases", cid, "case.json")
        key_path = os.path.join(ROOT, "cases", cid, "key.json")
        case = json.load(open(case_path, encoding="utf-8"))
        key = json.load(open(key_path, encoding="utf-8"))

        rec = RecordingLookups(lookups)
        rem = max(0.01, min(max_case_usd, max_total_usd - running_spend))
        guard = BudgetGuard(max_budget_usd=rem, pricing=pricing)
        tel: Dict[str, Any] = {}
        t0 = time.perf_counter()
        out = review(
            case,
            rec,
            mode="hybrid",
            model_id=model_id,
            verified_model=vmeta,
            budget_guard=guard,
            telemetry_out=tel,
        )
        elapsed = time.perf_counter() - t0
        raw_cost = tel.get("actual_cost_usd")
        actual_usd = float(raw_cost) if raw_cost is not None else float(tel.get("estimated_max_cost_usd") or 0.0)
        running_spend += actual_usd

        with open(os.path.join(out_dir, f"{cid}.json"), "w", encoding="utf-8") as fh:
            json.dump(out, fh, ensure_ascii=False, indent=1)
        with open(os.path.join(out_dir, f"{cid}.handles.json"), "w", encoding="utf-8") as fh:
            json.dump(sorted(rec.handles), fh)
        with open(os.path.join(out_dir, f"{cid}.trace.json"), "w", encoding="utf-8") as fh:
            json.dump(tel, fh, ensure_ascii=False, indent=1)

        r = score_case_v3(cid, case, out, key, rec.handles, latency_s=elapsed, cost_usd=actual_usd)
        rows.append(r)
        print(
            f"{cid}: {'OK' if r['validate_ok'] else 'FAIL'} "
            f"{elapsed:.1f}s ${actual_usd:.5f} | "
            f"w={r['earned_weight']}/{r['total_weight']} "
            f"(full={r['full_matches']}, half={r['half_matches']}/{r['planted_total']}) | "
            f"traps={r['traps_hit']} extra={r['unmatched_extra']} | "
            f"side={'OK' if r['side_ok'] else 'MISS'} kind={'OK' if r['kind_ok'] else 'MISS'}"
        )

    agg = aggregate_rows(rows)
    with open(os.path.join(out_dir, "grade_v3_summary.json"), "w", encoding="utf-8") as fh:
        json.dump({"aggregate": agg, "rows": rows}, fh, ensure_ascii=False, indent=2)
    print("\n=== AGGREGATE ===")
    print(json.dumps(agg, indent=2))
    return rows, agg


def score_existing_dir(split_ids: Sequence[str], runs_dir: str, *, quiet_per_case: bool = False) -> Dict[str, Any]:
    rows: List[Dict[str, Any]] = []
    for cid in split_ids:
        out_p = os.path.join(runs_dir, f"{cid}.json")
        if not os.path.exists(out_p):
            continue
        case = json.load(open(os.path.join(ROOT, "cases", cid, "case.json"), encoding="utf-8"))
        key = json.load(open(os.path.join(ROOT, "cases", cid, "key.json"), encoding="utf-8"))
        out = json.load(open(out_p, encoding="utf-8"))
        h_p = os.path.join(runs_dir, f"{cid}.handles.json")
        handles = set(json.load(open(h_p, encoding="utf-8"))) if os.path.exists(h_p) else None
        t_p = os.path.join(runs_dir, f"{cid}.trace.json")
        tel = json.load(open(t_p, encoding="utf-8")) if os.path.exists(t_p) else {}
        lat = float(tel.get("latency_ms") or 0.0) / 1000.0
        cost = float(tel.get("actual_cost_usd") or 0.0)
        r = score_case_v3(cid, case, out, key, handles, latency_s=lat, cost_usd=cost)
        rows.append(r)
        if not quiet_per_case:
            print(
                f"{cid}: {'OK' if r['validate_ok'] else 'FAIL'} "
                f"w={r['earned_weight']}/{r['total_weight']} "
                f"traps={r['traps_hit']} extra={r['unmatched_extra']} "
                f"side={'OK' if r['side_ok'] else 'MISS'} kind={'OK' if r['kind_ok'] else 'MISS'}"
            )
    agg = aggregate_rows(rows)
    print(json.dumps(agg, indent=2))
    return agg


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", choices=("dev", "holdout", "all"), default="dev")
    ap.add_argument("--runs-dir", required=True)
    ap.add_argument("--run-live", action="store_true")
    ap.add_argument("--model", default="openai/gpt-5.6-luna")
    ap.add_argument("--max-case-usd", type=float, default=0.12)
    ap.add_argument("--max-total-usd", type=float, default=2.50)
    ap.add_argument("--quiet-per-case", action="store_true")
    ap.add_argument("--cases", default="", help="Optional comma-separated subset inside dev split.")
    args = ap.parse_args()

    ids = DEV_IDS if args.split == "dev" else (HOLDOUT_IDS if args.split == "holdout" else ALL_IDS)
    if args.cases:
        want = [x.strip().upper() for x in args.cases.split(",") if x.strip()]
        if args.split == "dev" and any(x in HOLDOUT_IDS for x in want):
            raise SystemExit("Refusing to run holdout case under --split dev.")
        ids = tuple(want)

    if args.run_live:
        run_split_live(
            ids,
            args.runs_dir,
            model_id=args.model,
            max_case_usd=args.max_case_usd,
            max_total_usd=args.max_total_usd,
        )
    else:
        score_existing_dir(ids, args.runs_dir, quiet_per_case=args.quiet_per_case)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
