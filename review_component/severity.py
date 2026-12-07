"""Pure schema normalisation and critical-first ranking (NO keyword severity overrides)."""
from __future__ import annotations

from typing import Any, Dict, List

_SEVERITY_ORDER = {"critical": 0, "important": 1, "minor": 2}


def calibrate_severity(finding: Dict[str, Any]) -> str:
    """Validate severity string without keyword/regex overrides."""
    raw = str(finding.get("severity") or "important").strip().lower()
    return raw if raw in _SEVERITY_ORDER else "important"


def rank_and_sort_findings(findings: List[Dict[str, Any]], max_findings: int = 25) -> List[Dict[str, Any]]:
    """Sort model-verified findings strictly `critical -> important -> minor` cleanly."""
    calibrated: List[Dict[str, Any]] = []
    for f in findings:
        item = dict(f)
        item["severity"] = calibrate_severity(item)
        calibrated.append(item)

    calibrated.sort(
        key=lambda f: (
            _SEVERITY_ORDER.get(f["severity"], 1),
            str(f.get("document") or ""),
            f.get("page") if isinstance(f.get("page"), int) else 0,
        )
    )

    out = calibrated[:max_findings]
    for idx, f in enumerate(out, 1):
        f["rank"] = idx
    return out
