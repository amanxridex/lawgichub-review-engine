"""Exact-text and multi-case-number deduplication (Python 3.11)."""

from __future__ import annotations

import re
from typing import Dict, List, Tuple


def _merge_unique(target: List[str], incoming: List[str]) -> List[str]:
    seen = {x.lower(): x for x in target}
    out = list(target)
    for item in incoming or []:
        k = item.strip().lower()
        if item.strip() and k not in seen:
            seen[k] = item.strip()
            out.append(item.strip())
    return out


def _listing_date_from_rel(rel_path: str) -> str:
    parts = (rel_path or "").replace("\\", "/").split("/")
    if len(parts) >= 4 and re.match(r"^(?:199\d|20[0-2]\d)$", parts[3]):
        return parts[3]
    return ""


def deduplicate_kept_records(
    records: List[dict],
) -> Tuple[List[dict], List[dict]]:
    """Deduplicate kept decision rows sharing the exact canonical `_meta.text_hash`.

    Consolidates all `case_numbers`, `parties` (`appellants`, `respondents`), and
    source PDF paths onto the canonical row, computes its output `file_path`, and
    produces manifest entries conforming to FORMAT.md.
    """
    by_hash: Dict[str, List[dict]] = {}
    for rec in records:
        h = rec["_meta"]["text_hash"]
        by_hash.setdefault(h, []).append(rec)

    canonical_rows: List[dict] = []
    manifest_updates: List[dict] = []

    for h, group in by_hash.items():
        # Prefer row whose filename contains one of its case numbers (primary filing), then earliest rel_path
        def _rank(r: dict) -> tuple:
            m = r["_meta"]
            pdf = m["pdf_url"].lower()
            cns = [c.lower() for c in m.get("case_numbers", [])]
            stem = pdf.rsplit("/", 1)[-1].split(".")[0]
            matches_primary = 0 if any(stem in c or c in stem for c in cns) else 1
            return (matches_primary, m.get("source_id", ""), pdf)

        group_sorted = sorted(group, key=_rank)
        keeper = group_sorted[0]
        km = keeper["_meta"]
        all_cns = list(km.get("case_numbers", []))
        all_apps = list(km["parties"].get("appellants", []))
        all_resps = list(km["parties"].get("respondents", []))
        dup_pdfs: List[str] = []

        for dup in group_sorted[1:]:
            dm = dup["_meta"]
            all_cns = _merge_unique(all_cns, dm.get("case_numbers", []))
            all_apps = _merge_unique(all_apps, dm["parties"].get("appellants", []))
            all_resps = _merge_unique(all_resps, dm["parties"].get("respondents", []))
            dup_pdfs.append(dm["pdf_url"])
            manifest_updates.append({
                "source_id": dm["source_id"],
                "tribunal": dm["tribunal"],
                "bench": dm["bench"],
                "year": dm["partition_year"],
                "listing_date": _listing_date_from_rel(dm["pdf_url"]),
                "pdf_url": dm["pdf_url"],
                "file_path": "",
                "text_hash": h,
                "status": f"duplicate of {keeper['url']}",
                "url": dup["url"],
                "actual_body": dm["actual_body"],
                "date": dup["date"],
                "reason": "Exact cleaned text match (_meta.text_hash)",
            })

        km["case_numbers"] = all_cns
        km["parties"] = {"appellants": all_apps, "respondents": all_resps}
        if dup_pdfs:
            km["duplicate_pdfs"] = dup_pdfs

        file_path = f"{km['tribunal']}/rows/{km['bench']}/{km['partition_year']}.jsonl.gz"
        canonical_rows.append(keeper)
        manifest_updates.append({
            "source_id": km["source_id"],
            "tribunal": km["tribunal"],
            "bench": km["bench"],
            "year": km["partition_year"],
            "listing_date": _listing_date_from_rel(km["pdf_url"]),
            "pdf_url": km["pdf_url"],
            "file_path": file_path,
            "text_hash": h,
            "status": "loaded",
            "url": keeper["url"],
            "actual_body": km["actual_body"],
            "date": keeper["date"],
            "reason": km["sort"]["reason"],
        })

    return canonical_rows, manifest_updates
