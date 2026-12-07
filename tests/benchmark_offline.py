"""100% offline V3 replay & schema check on the 20 Dev cases ONLY (zero holdout access, zero API calls)."""
from __future__ import annotations

import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from review_component import run_deterministic_pipeline
from tests.grade_v3 import DEV_IDS, score_existing_dir
from trial_kit.lookups import Lookups
from trial_kit.validate import validate


def main() -> int:
    cases_dir = os.path.join(ROOT, "cases")
    if not os.path.isdir(cases_dir):
        print("cases/ directory not present; cannot run offline benchmark.")
        return 0

    lookups = Lookups()
    out_dir = os.path.join(ROOT, "runs", "v3_offline_dev")
    os.makedirs(out_dir, exist_ok=True)
    valid_n = 0
    for cid in DEV_IDS:
        with open(os.path.join(cases_dir, cid, "case.json"), encoding="utf-8") as fh:
            case = json.load(fh)
        res = run_deterministic_pipeline(case, lookups)
        out = res["output"]
        if not validate(case, out, set(res["handles_seen"])):
            valid_n += 1
        with open(os.path.join(out_dir, f"{cid}.json"), "w", encoding="utf-8") as fh:
            json.dump(out, fh, ensure_ascii=False, indent=2)

    print(f"V3 offline parsed_only baseline (20 Dev cases): validate_pass={valid_n}/{len(DEV_IDS)}, 0 Python-emitted findings, $0.00 cost")
    v3_hist = os.path.join(ROOT, "runs", "v3_full")
    if os.path.isdir(v3_hist):
        print("Historical runs/v3_full Dev-20 scorecard:")
        score_existing_dir(DEV_IDS, v3_hist, quiet_per_case=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
