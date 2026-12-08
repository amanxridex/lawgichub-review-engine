"""Exact-text and multi-case-number deduplication (Python 3.11)."""

from __future__ import annotations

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


def deduplicate_kept_records(
    records: List[dict],
) -> Tuple[List[dict], List[dict]]:
    """Deduplicate kept decision rows sharing the exact canonical `_meta.text_hash`.

    Consolidates all `case_numbers`, `appellants`, `respondents`, and source PDF paths
    onto the canonical (first-seen or best-populated) row and produces manifest
    entries with `status = "duplicate of <canonical_url>"` for duplicates.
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
            pdf = r["_meta"]["pdf"].lower()
            cns = [c.lower() for c in r["_meta"].get("case_numbers", [])]
            stem = pdf.rsplit("/", 1)[-1].split(".")[0]
            matches_primary = 0 if any(stem in c or c in stem for c in cns) else 1
            return (matches_primary, r["original_id"], pdf)

        group_sorted = sorted(group, key=_rank)
        keeper = group_sorted[0]
        all_cns = list(keeper["_meta"].get("case_numbers", []))
        all_apps = list(keeper["_meta"].get("appellants", []))
        all_resps = list(keeper["_meta"].get("respondents", []))
        dup_pdfs: List[str] = []

        for dup in group_sorted[1:]:
            all_cns = _merge_unique(all_cns, dup["_meta"].get("case_numbers", []))
            all_apps = _merge_unique(all_apps, dup["_meta"].get("appellants", []))
            all_resps = _merge_unique(all_resps, dup["_meta"].get("respondents", []))
            dup_pdfs.append(dup["_meta"]["pdf"])
            manifest_updates.append({
                "pdf": dup["_meta"]["pdf"],
                "tribunal": dup["_meta"]["folder_tribunal"],
                "actual_body": dup["_meta"]["actual_body"],
                "bench": dup["_meta"]["bench_code"],
                "year": dup["_meta"]["partition_year"],
                "status": f"duplicate of {keeper['url']}",
                "reason": "Exact cleaned text match (_meta.text_hash)",
                "text_hash": h,
                "url": dup["url"],
                "date": dup["date"],
            })

        keeper["_meta"]["case_numbers"] = all_cns
        keeper["_meta"]["appellants"] = all_apps
        keeper["_meta"]["respondents"] = all_resps
        if dup_pdfs:
            keeper["_meta"]["duplicate_pdfs"] = dup_pdfs
            # Keep consolidated list reflected in doc_citations/metadata if helpful
        canonical_rows.append(keeper)
        manifest_updates.append({
            "pdf": keeper["_meta"]["pdf"],
            "tribunal": keeper["_meta"]["folder_tribunal"],
            "actual_body": keeper["_meta"]["actual_body"],
            "bench": keeper["_meta"]["bench_code"],
            "year": keeper["_meta"]["partition_year"],
            "status": "loaded",
            "reason": keeper["_meta"]["sort_reason"],
            "text_hash": h,
            "url": keeper["url"],
            "date": keeper["date"],
        })

    return canonical_rows, manifest_updates
