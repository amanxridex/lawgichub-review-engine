"""Benchmark pipeline accuracy against the frozen 165-doc hand-labelled validation set."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import defaultdict
from typing import Dict, List

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

from clean import clean_decision_text  # noqa: E402
from classify import classify_decision  # noqa: E402
from extract import (  # noqa: E402
    build_h2_2,
    check_and_anonymise_victim,
    extract_bench_and_author,
    extract_case_numbers,
    extract_outcome,
    extract_parties,
    extract_pronounced_date,
)


def _norm_cn(s: str) -> str:
    s = re.sub(r"[^a-z0-9]", "", s.lower())
    return s


def _norm_party(s: str) -> str:
    s = re.sub(r"\b(?:m/s|shri|smt|mr|mrs|ms|dr|late|prop|ors|anr|and)\b", " ", s.lower())
    s = re.sub(r"[^a-z0-9]", "", s)
    return s


def _bench_match(pred: List[str], gold: List[str]) -> bool:
    if not pred and not gold:
        return True
    if not pred or not gold:
        return False
    ps = {_norm_party(x) for x in pred}
    gs = {_norm_party(x) for x in gold}
    if len(ps) == len(gs) and ps == gs:
        return True
    # Allow surname/prefix overlap across each gold member when initials differ (e.g. G.C. Mishra vs Gopal Chandra Mishra)
    matched = 0
    for g in gold:
        glast = g.strip().split()[-1].lower()
        glast = re.sub(r"[^a-z]", "", glast)
        if any(glast and glast in re.sub(r"[^a-z]", "", p.lower()) for p in pred):
            matched += 1
    return matched == len(gold) and len(pred) == len(gold)


def _case_numbers_recall(pred: List[str], gold: List[str]) -> float:
    if not gold:
        return 1.0
    pset = {_norm_cn(x) for x in pred}
    # Handle SEBI/SCN references gently: compare core tribunal/order IDs if SCN is non-case string
    gold_core = [g for g in gold if not g.lower().startswith("scn dated") and not g.lower().startswith("ao order") and not g.lower().startswith("supplementary scn")]
    if not gold_core:
        gold_core = gold
    hits = sum(1 for g in gold_core if any(_norm_cn(g) in p or p in _norm_cn(g) for p in pset))
    return hits / len(gold_core)


def _parties_hit(pred_a: List[str], pred_r: List[str], gold_a: List[str], gold_r: List[str]) -> bool:
    if not gold_a and not gold_r:
        return True
    # Primary side party name overlap
    def _side_ok(pred: List[str], gold: List[str]) -> bool:
        if not gold:
            return True
        if not pred:
            return False
        p_join = _norm_party(" ".join(pred))
        first_g = _norm_party(gold[0])
        if len(first_g) >= 5 and (first_g[:6] in p_join or p_join[:6] in first_g):
            return True
        # Token overlap on first gold party
        toks = [t for t in re.split(r"[^a-z0-9]+", gold[0].lower()) if len(t) >= 3 and t not in ("pvt", "ltd", "limited", "private", "india", "the", "and")]
        if not toks:
            return bool(pred)
        pred_low = " ".join(pred).lower()
        return sum(1 for t in toks[:3] if t in pred_low) >= min(2, len(toks))

    return _side_ok(pred_a, gold_a) and _side_ok(pred_r, gold_r)


def evaluate_validation(val_json_path: str, raw_val_dir: str) -> dict:
    with open(val_json_path, "r", encoding="utf-8") as f:
        val_data = json.load(f)

    mismatches = []
    by_tb = defaultdict(lambda: {
        "n": 0, "tp": 0, "fp": 0, "tn": 0, "fn": 0,
        "otype_ok": 0, "otype_tot": 0,
        "date_ok": 0, "cn_sum": 0.0, "party_ok": 0,
        "bench_ok": 0, "victim_ok": 0, "body_ok": 0, "title_nonempty_on_kept": 0,
    })

    for g in val_data["records"]:
        vid = g["val_id"]
        tb = g["tribunal"]
        split_key = f"{tb}:{g['split']}"
        with open(os.path.join(raw_val_dir, f"{vid}.json"), "r", encoding="utf-8") as f:
            raw_doc = json.load(f)

        raw_txt = raw_doc.get("text", "")
        rel_path = g["pdf"]
        cleaned, hints = clean_decision_text(raw_txt, tribunal=tb)
        clf = classify_decision(tb, rel_path, raw_txt, cleaned)
        iso_date, date_ev, date_probs = extract_pronounced_date(clf.actual_body, tb, cleaned, raw_txt, hints)
        cns = extract_case_numbers(tb, cleaned, rel_path)
        apps, resps = extract_parties(tb, clf.actual_body, cleaned)
        _, safe_apps, safe_resps, vmeta = check_and_anonymise_victim(cleaned, apps, resps)
        h2_2 = build_h2_2(safe_apps, safe_resps, iso_date)
        bench, author = extract_bench_and_author(tb, clf.actual_body, cleaned, hints)
        outcome = extract_outcome(tb, clf.order_type, cleaned)

        st = by_tb[split_key]
        st["n"] += 1
        gold_load = g["should_load"]
        pred_load = clf.should_load

        if gold_load and pred_load:
            st["tp"] += 1
        elif (not gold_load) and pred_load:
            st["fp"] += 1
            mismatches.append({"val_id": vid, "err": "FP_LOAD", "gold_skip": g["skip_reason"], "pred_reason": clf.reason, "pdf": rel_path})
        elif (not gold_load) and (not pred_load):
            st["tn"] += 1
        else:
            st["fn"] += 1
            mismatches.append({"val_id": vid, "err": "FN_DROP", "gold_ot": g["order_type"], "pred_skip": clf.skip_reason, "pred_reason": clf.reason, "pdf": rel_path})

        if gold_load and pred_load:
            st["otype_tot"] += 1
            if clf.order_type == g["order_type"]:
                st["otype_ok"] += 1
            else:
                mismatches.append({"val_id": vid, "err": "ORDER_TYPE", "gold": g["order_type"], "pred": clf.order_type})
            if h2_2:
                st["title_nonempty_on_kept"] += 1
            else:
                mismatches.append({"val_id": vid, "err": "EMPTY_H2_2", "apps": apps, "resps": resps})

        if iso_date == g["date"]:
            st["date_ok"] += 1
        else:
            mismatches.append({"val_id": vid, "err": "DATE", "gold": g["date"], "pred": iso_date, "gold_ev": g["date_evidence"][:60], "pred_ev": date_ev[:60]})

        cn_rec = _case_numbers_recall(cns, g["case_numbers"])
        st["cn_sum"] += cn_rec
        if cn_rec < 0.99:
            mismatches.append({"val_id": vid, "err": "CASE_NUMBERS", "recall": round(cn_rec, 2), "gold": g["case_numbers"][:5], "pred": cns[:5]})

        if _parties_hit(apps, resps, g["appellants"], g["respondents"]):
            st["party_ok"] += 1
        else:
            mismatches.append({"val_id": vid, "err": "PARTIES", "gold_a": g["appellants"][:2], "pred_a": apps[:2], "gold_r": g["respondents"][:2], "pred_r": resps[:2]})

        if _bench_match(bench, g["doc_bench"]):
            st["bench_ok"] += 1
        else:
            mismatches.append({"val_id": vid, "err": "BENCH", "gold": g["doc_bench"], "pred": bench})

        if bool(vmeta.get("is_sensitive")) == bool(g["victim_check"]):
            st["victim_ok"] += 1
        else:
            mismatches.append({"val_id": vid, "err": "VICTIM", "gold": g["victim_check"], "pred": vmeta})

        gold_body = "MAHARERA" if g["actual_body"] == "RERA" else g["actual_body"]
        if clf.actual_body == gold_body:
            st["body_ok"] += 1
        else:
            mismatches.append({"val_id": vid, "err": "BODY", "gold": gold_body, "pred": clf.actual_body})

    return {"by_split": dict(by_tb), "mismatches": mismatches}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--val-json", required=True)
    ap.add_argument("--raw-dir", required=True)
    ap.add_argument("--out-mismatches", default=None)
    args = ap.parse_args(argv)

    res = evaluate_validation(args.val_json, args.raw_dir)
    if args.out_mismatches:
        with open(args.out_mismatches, "w", encoding="utf-8") as f:
            json.dump(res, f, indent=2, ensure_ascii=False)

    tot_tp = tot_fp = tot_tn = tot_fn = tot_n = 0
    tot_date = tot_party = tot_bench = tot_victim = tot_body = tot_ot_ok = tot_ot_tot = 0
    tot_cn = 0.0
    for k, s in sorted(res["by_split"].items()):
        n = s["n"]
        tot_n += n
        tot_tp += s["tp"]; tot_fp += s["fp"]; tot_tn += s["tn"]; tot_fn += s["fn"]
        tot_date += s["date_ok"]; tot_party += s["party_ok"]; tot_bench += s["bench_ok"]
        tot_victim += s["victim_ok"]; tot_body += s["body_ok"]
        tot_ot_ok += s["otype_ok"]; tot_ot_tot += s["otype_tot"]
        tot_cn += s["cn_sum"]
        prec = s["tp"] / max(1, s["tp"] + s["fp"])
        rec = s["tp"] / max(1, s["tp"] + s["fn"])
        sort_acc = (s["tp"] + s["tn"]) / n
        print(
            f"{k:34s} n={n:2d} | sort_acc={sort_acc*100:5.1f}% (TP={s['tp']} FP={s['fp']} TN={s['tn']} FN={s['fn']}) "
            f"| otype={s['otype_ok']}/{s['otype_tot']} date={s['date_ok']}/{n} "
            f"cn={s['cn_sum']/n*100:5.1f}% party={s['party_ok']}/{n} bench={s['bench_ok']}/{n} victim={s['victim_ok']}/{n}"
        )

    prec = tot_tp / max(1, tot_tp + tot_fp)
    rec = tot_tp / max(1, tot_tp + tot_fn)
    print(
        f"\nOVERALL ({tot_n} docs): sort_acc={(tot_tp+tot_tn)/tot_n*100:.1f}% "
        f"precision={prec*100:.1f}% recall={rec*100:.1f}% "
        f"| otype={tot_ot_ok}/{tot_ot_tot} ({tot_ot_ok/max(1,tot_ot_tot)*100:.1f}%) "
        f"| date={tot_date}/{tot_n} ({tot_date/tot_n*100:.1f}%) "
        f"| cn_recall={tot_cn/tot_n*100:.1f}% "
        f"| party={tot_party}/{tot_n} ({tot_party/tot_n*100:.1f}%) "
        f"| bench={tot_bench}/{tot_n} ({tot_bench/tot_n*100:.1f}%) "
        f"| victim={tot_victim}/{tot_n} ({tot_victim/tot_n*100:.1f}%) "
        f"| body={tot_body}/{tot_n}"
    )
    print(f"Total mismatches logged: {len(res['mismatches'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
