"""End-to-end resumable Project 3 tribunal pipeline (Python 3.11 stdlib + optional pyarrow/pymupdf)."""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import os
import re
import sys
import time
import zipfile
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
from typing import Dict, Iterable, List, Optional, Tuple

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
_P3_DIR = os.path.dirname(_THIS_DIR)
if _P3_DIR not in sys.path:
    sys.path.insert(0, _P3_DIR)
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

import helpers  # noqa: E402
from clean import canonical_text_hash, clean_decision_text, split_pre_and_p_tag  # noqa: E402
from classify import classify_decision  # noqa: E402
from dedup import deduplicate_kept_records  # noqa: E402
from extract import (  # noqa: E402
    build_h2_2,
    check_and_anonymise_victim,
    extract_bench_and_author,
    extract_case_numbers,
    extract_citations,
    extract_outcome,
    extract_parties,
    extract_pronounced_date,
)

COURT_NAMES = {
    "ATFP": "Appellate Tribunal under SAFEMA",
    "CCI": "Competition Commission of India",
    "MAHARERA": "Maharashtra Real Estate Regulatory Authority",
    "SEBI": "Securities and Exchange Board of India",
    "SAT": "Securities Appellate Tribunal",
    "TDSAT": "Telecom Disputes Settlement and Appellate Tribunal",
}

H2_1_HEADERS = {
    "ATFP": "Appellate Tribunal under SAFEMA, New Delhi",
    "CCI": "Competition Commission of India, New Delhi",
    "MAHARERA": "Maharashtra Real Estate Regulatory Authority, Mumbai",
    "SEBI": "Securities and Exchange Board of India, Mumbai",
    "SAT": "Securities Appellate Tribunal, Mumbai",
    "TDSAT": "Telecom Disputes Settlement & Appellate Tribunal, New Delhi",
}


def extract_source_id_and_original_id(folder_code: str, rel_path: str, pdf_sha256: str = "") -> Tuple[str, str]:
    """Derive deterministic unique source-id (for `tribunal://...`) and portal original_id."""
    stem = os.path.splitext(os.path.basename(rel_path))[0]
    fc = (folder_code or "").lower()
    if fc == "tdsat":
        m = re.search(r"_(\d+)$", stem)
        oid = m.group(1) if m else stem
        return oid, oid
    if fc in ("sat", "sebi"):
        m = re.search(r"(?:ao|chair)-([A-Za-z0-9_\-]+)$", stem, re.I)
        oid = m.group(1) if m else stem
        return stem, oid
    if fc == "cci":
        m = re.search(r"(?:antitrust|combination)-(.+)$", stem, re.I)
        oid = m.group(1) if m else stem
        return stem, oid
    if fc == "rera":
        return stem, stem
    if fc == "atfp":
        # Format: order-Order_<CODE>_<TS> or Judgement_<CODE>_<TS>
        parts = stem.split("_")
        if len(parts) >= 2:
            oid = parts[1]
            # Use full stem as source-id so rare duplicate codes stay 1:1 with source file
            return stem, oid
        return stem, stem
    return stem, (pdf_sha256[:12] if pdf_sha256 else stem)


def parse_rel_path(rel_path: str) -> Tuple[str, str, str]:
    """Extract (folder_tribunal, bench_code, dir_year) from Drive rel_path."""
    parts = rel_path.replace("\\", "/").split("/")
    tb = parts[0].lower() if parts else "unknown"
    bench = parts[2].lower() if len(parts) >= 3 else "default"
    yr = parts[3] if len(parts) >= 4 else "unknown"
    return tb, bench, yr


def extract_pdf_text_pymupdf(pdf_path: str) -> Tuple[str, int, str]:
    """Extract text & sha256 from raw PDF using PyMuPDF if installed."""
    import fitz  # type: ignore

    with open(pdf_path, "rb") as f:
        data = f.read()
    sha = hashlib.sha256(data).hexdigest()
    doc = fitz.open(stream=data, filetype="pdf")
    pages = len(doc)
    texts = [page.get_text("text") for page in doc]
    return "\n".join(texts), pages, sha


def process_single_document(
    rel_path: str,
    raw_text: str,
    pages: int = 0,
    pdf_sha256: str = "",
    ocr_pages: int = 0,
) -> Tuple[Optional[dict], dict]:
    """Process one tribunal document into a `(FORMAT.md row | None, manifest_entry)` pair."""
    folder_tb, bench_code, dir_year = parse_rel_path(rel_path)
    cleaned, hints = clean_decision_text(raw_text, tribunal=folder_tb)
    clf = classify_decision(folder_tb, rel_path, raw_text, cleaned)

    actual_body = clf.actual_body
    # Canonical tribunal directory code for outputs: keep 'sebi' distinct when misfiled under sat/
    out_tribunal = "sebi" if (folder_tb == "sat" and actual_body == "SEBI") else folder_tb
    out_bench = "mumbai" if (out_tribunal == "sebi" and bench_code == "sebi") else bench_code

    iso_date, date_ev, date_problems = extract_pronounced_date(actual_body, folder_tb, cleaned, raw_text, hints)
    part_year = iso_date[:4] if iso_date else (dir_year if re.match(r"^(?:199\d|20[0-2]\d)$", dir_year) else "unknown")

    source_id, orig_id = extract_source_id_and_original_id(folder_tb, rel_path, pdf_sha256)
    url = f"tribunal://{out_tribunal}/{out_bench}/{source_id}"

    problems = list(date_problems)
    if folder_tb == "sat" and actual_body == "SEBI":
        problems.append("misfiled_sebi_in_sat_folder")
    if iso_date and re.match(r"^\d{4}$", dir_year) and iso_date[:4] != dir_year:
        problems.append(f"dir_year_mismatch:{dir_year}!=order:{iso_date[:4]}")
    if hints.get("browser_print"):
        problems.append("stripped_browser_print_header")
    if ocr_pages and ocr_pages > 0:
        problems.append(f"ocr_pages:{ocr_pages}")

    if not clf.should_load:
        manifest_row = {
            "pdf": rel_path,
            "tribunal": folder_tb,
            "actual_body": actual_body,
            "bench": out_bench,
            "year": part_year,
            "status": f"dropped:{clf.skip_reason}",
            "reason": clf.reason,
            "text_hash": canonical_text_hash(cleaned),
            "url": "",
            "date": iso_date,
        }
        return None, manifest_row

    case_numbers = extract_case_numbers(folder_tb, cleaned, rel_path)
    appellants, respondents = extract_parties(folder_tb, actual_body, cleaned)

    safe_text, safe_apps, safe_resps, victim_meta = check_and_anonymise_victim(cleaned, appellants, respondents)
    h2_2 = build_h2_2(safe_apps, safe_resps, iso_date)
    if not h2_2:
        # FORMAT.md: "Never empty: a decision with no title is held."
        manifest_row = {
            "pdf": rel_path,
            "tribunal": folder_tb,
            "actual_body": actual_body,
            "bench": out_bench,
            "year": part_year,
            "status": "held:no_title",
            "reason": "Unable to extract party/case title cleanly; held per FORMAT.md.",
            "text_hash": canonical_text_hash(safe_text),
            "url": "",
            "date": iso_date,
        }
        return None, manifest_row

    bench_list, author = extract_bench_and_author(folder_tb, actual_body, safe_text, hints)
    outcome = extract_outcome(folder_tb, clf.order_type, safe_text)
    citations = extract_citations(safe_text)
    pre_tag, p_tag = split_pre_and_p_tag(safe_text, tribunal=folder_tb)
    text_hash = canonical_text_hash(safe_text)

    row = {
        "url": url,
        "h2_1": H2_1_HEADERS.get(actual_body, actual_body),
        "h2_2": h2_2,
        "doc_citations": citations,
        "doc_author": author,
        "doc_bench": bench_list,
        "pre_tag": pre_tag,
        "p_tag": p_tag,
        "date": iso_date,
        "court_name": COURT_NAMES.get(actual_body, actual_body),
        "source_database": "tribunal_ocr",
        "original_id": orig_id,
        "_meta": {
            "pdf": rel_path,
            "pdf_sha256": pdf_sha256,
            "text_hash": text_hash,
            "folder_tribunal": folder_tb,
            "out_tribunal": out_tribunal,
            "bench_code": out_bench,
            "partition_year": part_year,
            "actual_body": actual_body,
            "order_type": clf.order_type,
            "sort_confidence": clf.confidence,
            "sort_reason": clf.reason,
            "case_numbers": case_numbers,
            "appellants": safe_apps,
            "respondents": safe_resps,
            "outcome": outcome,
            "date_evidence": date_ev,
            "victim_check": victim_meta,
            "pages": pages,
            "ocr_pages": ocr_pages,
            "problems": problems,
        },
    }
    # Verify every helpers.COLS key resolves cleanly
    for col in helpers.COLS:
        _ = helpers.insert_value(row, col)

    manifest_row = {
        "pdf": rel_path,
        "tribunal": folder_tb,
        "actual_body": actual_body,
        "bench": out_bench,
        "year": part_year,
        "status": "candidate",
        "reason": clf.reason,
        "text_hash": text_hash,
        "url": url,
        "date": iso_date,
    }
    return row, manifest_row


def iter_json_documents(
    zips_dir: Optional[str] = None,
    json_dir: Optional[str] = None,
    pdf_dir: Optional[str] = None,
    pdf_meta_json: Optional[str] = None,
    only_list: Optional[set] = None,
) -> Iterable[dict]:
    """Yield standardized input dicts `{pdf, text, pages, ocr_pages, pdf_sha256}`."""
    seen: set = set()

    # 1. Explicit JSON files (recursively supports nested tribunal/bench/year JSON trees)
    if json_dir and os.path.isdir(json_dir):
        all_j = []
        for root, _, files in os.walk(json_dir):
            for fn in files:
                if fn.endswith(".json"):
                    all_j.append(os.path.join(root, fn))
        for jpath in sorted(all_j):
            with open(jpath, "r", encoding="utf-8") as f:
                rec = json.load(f)
            rp = rec.get("pdf", "")
            if only_list is not None and rp not in only_list:
                continue
            if rp in seen:
                continue
            seen.add(rp)
            yield rec

    # 2. Zip JSON archives (`json_*.zip`)
    if zips_dir and os.path.isdir(zips_dir):
        for zname in sorted(os.listdir(zips_dir)):
            if not zname.endswith(".zip"):
                continue
            with zipfile.ZipFile(os.path.join(zips_dir, zname)) as zf:
                for zi in zf.infolist():
                    if not zi.filename.endswith(".json"):
                        continue
                    rec = json.loads(zf.read(zi.filename))
                    rp = rec.get("pdf", "")
                    if only_list is not None and rp not in only_list:
                        continue
                    if rp in seen:
                        continue
                    seen.add(rp)
                    yield rec

    # 3. Raw PDF fallback via PyMuPDF for docs missing cached OCR JSON (e.g. indices 1..25000)
    if pdf_dir and os.path.isdir(pdf_dir):
        meta_by_pdf: Dict[str, dict] = {}
        if pdf_meta_json and os.path.exists(pdf_meta_json):
            with open(pdf_meta_json, "r", encoding="utf-8") as f:
                meta_raw = json.load(f)
            if isinstance(meta_raw, dict):
                meta_by_pdf = meta_raw
            elif isinstance(meta_raw, list):
                meta_by_pdf = {(r.get("pdf") or r.get("rel") or r.get("rel_path")): r for r in meta_raw if (r.get("pdf") or r.get("rel") or r.get("rel_path"))}

        targets = sorted(only_list) if only_list is not None else []
        if not targets:
            for root, _, files in os.walk(pdf_dir):
                for fn in files:
                    if fn.lower().endswith(".pdf"):
                        rel = os.path.relpath(os.path.join(root, fn), pdf_dir).replace("\\", "/")
                        targets.append(rel)
        for rp in targets:
            if rp in seen:
                continue
            fpath = os.path.join(pdf_dir, rp.replace("/", os.sep))
            if not os.path.exists(fpath):
                continue
            txt, pgs, sha = extract_pdf_text_pymupdf(fpath)
            seen.add(rp)
            yield {
                "pdf": rp,
                "text": txt,
                "pages": pgs,
                "ocr_pages": 0,
                "pdf_sha256": meta_by_pdf.get(rp, {}).get("pdf_sha256", sha),
            }


def write_outputs(
    kept_rows: List[dict],
    dropped_manifest: List[dict],
    out_dir: str,
    stats: dict,
) -> dict:
    """Deduplicate kept rows, write gzipped JSONL partitions, manifest.parquet/CSV, and run status."""
    os.makedirs(out_dir, exist_ok=True)
    run_dir = os.path.join(out_dir, "run")
    os.makedirs(run_dir, exist_ok=True)

    canonical_rows, dedup_manifest = deduplicate_kept_records(kept_rows)
    all_manifest = dedup_manifest + dropped_manifest

    # Group canonical rows into <tribunal>/rows/<bench>/<year>.jsonl.gz
    grouped: Dict[Tuple[str, str, str], List[dict]] = defaultdict(list)
    for r in canonical_rows:
        m = r["_meta"]
        grouped[(m["out_tribunal"], m["bench_code"], m["partition_year"])].append(r)

    files_written = 0
    for (tb, bench, yr), batch in sorted(grouped.items()):
        part_dir = os.path.join(out_dir, tb, "rows", bench)
        os.makedirs(part_dir, exist_ok=True)
        out_gz = os.path.join(part_dir, f"{yr}.jsonl.gz")
        with gzip.open(out_gz, "wt", encoding="utf-8") as f:
            for row in batch:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        files_written += 1

    # Write manifest.parquet (via pyarrow if available) + manifest.csv.gz
    manifest_cols = ["pdf", "tribunal", "actual_body", "bench", "year", "status", "reason", "text_hash", "url", "date"]
    csv_path = os.path.join(out_dir, "manifest.csv.gz")
    with gzip.open(csv_path, "wt", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=manifest_cols)
        w.writeheader()
        for mr in all_manifest:
            w.writerow({c: mr.get(c, "") for c in manifest_cols})

    parquet_written = False
    try:
        import pyarrow as pa  # type: ignore
        import pyarrow.parquet as pq  # type: ignore

        table = pa.Table.from_pylist([{c: mr.get(c, "") for c in manifest_cols} for mr in all_manifest])
        pq.write_table(table, os.path.join(out_dir, "manifest.parquet"), compression="zstd")
        parquet_written = True
    except ImportError:
        parquet_written = False

    status_counts = Counter(m["status"] for m in all_manifest)
    dup_count = sum(1 for m in all_manifest if str(m["status"]).startswith("duplicate of "))
    summary = {
        "completed_at": datetime.now(timezone.utc).isoformat(),
        "total_processed": len(all_manifest),
        "kept_loaded": len(canonical_rows),
        "duplicates_collapsed": dup_count,
        "dropped_total": len(all_manifest) - len(canonical_rows) - dup_count,
        "partition_files": files_written,
        "manifest_parquet_written": parquet_written,
        "manifest_csv_gz": "manifest.csv.gz",
        "status_breakdown": dict(status_counts.most_common()),
        "body_counts_loaded": dict(Counter(r["_meta"]["actual_body"] for r in canonical_rows)),
        "order_type_counts": dict(Counter(r["_meta"]["order_type"] for r in canonical_rows)),
        "elapsed_seconds": round(stats.get("elapsed_seconds", 0.0), 2),
    }
    with open(os.path.join(run_dir, "status.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2, ensure_ascii=False)
    return summary


def _process_doc_batch(items: List[Tuple[str, str, int, str, int]]) -> List[Tuple[Optional[dict], dict]]:
    """Worker helper for ProcessPoolExecutor batching."""
    return [
        process_single_document(rel_path=rp, raw_text=txt, pages=pgs, pdf_sha256=sha, ocr_pages=ocr)
        for rp, txt, pgs, sha, ocr in items
    ]


def run_pipeline(
    out_dir: str,
    zips_dir: Optional[str] = None,
    json_dir: Optional[str] = None,
    pdf_dir: Optional[str] = None,
    pdf_meta_json: Optional[str] = None,
    only_file: Optional[str] = None,
    status_interval: int = 2000,
    workers: int = 1,
) -> dict:
    """Run extraction, classification, normalization, and deduplication across target files."""
    t0 = time.time()
    only_list: Optional[set] = None
    if only_file:
        with open(only_file, "r", encoding="utf-8") as f:
            only_list = {ln.strip() for ln in f if ln.strip()}

    pdf_sha_map: Dict[str, str] = {}
    if pdf_meta_json and os.path.exists(pdf_meta_json):
        with open(pdf_meta_json, "r", encoding="utf-8") as f:
            mraw = json.load(f)
        if isinstance(mraw, dict):
            pdf_sha_map = {k: v.get("pdf_sha256", "") for k, v in mraw.items()}
        elif isinstance(mraw, list):
            pdf_sha_map = {(r.get("pdf") or r.get("rel") or r.get("rel_path")): r.get("pdf_sha256", "") for r in mraw if (r.get("pdf") or r.get("rel") or r.get("rel_path"))}

    os.makedirs(os.path.join(out_dir, "run"), exist_ok=True)
    kept_rows: List[dict] = []
    dropped_manifest: List[dict] = []
    processed = 0

    def _emit_status():
        live = {
            "state": "running",
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "processed": processed,
            "kept_candidates": len(kept_rows),
            "dropped": len(dropped_manifest),
            "elapsed_seconds": round(time.time() - t0, 1),
        }
        with open(os.path.join(out_dir, "run", "status.json"), "w", encoding="utf-8") as sf:
            json.dump(live, sf, indent=2)

    doc_iter = iter_json_documents(
        zips_dir=zips_dir,
        json_dir=json_dir,
        pdf_dir=pdf_dir,
        pdf_meta_json=pdf_meta_json,
        only_list=only_list,
    )

    if workers <= 1:
        for doc in doc_iter:
            rp = doc["pdf"]
            sha = doc.get("pdf_sha256") or pdf_sha_map.get(rp, "")
            row, mrow = process_single_document(
                rel_path=rp,
                raw_text=doc.get("text", ""),
                pages=int(doc.get("pages", 0) or 0),
                pdf_sha256=sha,
                ocr_pages=int(doc.get("ocr_pages", 0) or 0),
            )
            if row is not None:
                kept_rows.append(row)
            else:
                dropped_manifest.append(mrow)
            processed += 1
            if status_interval and processed % status_interval == 0:
                _emit_status()
    else:
        def _chunked():
            buf = []
            for doc in doc_iter:
                rp = doc["pdf"]
                sha = doc.get("pdf_sha256") or pdf_sha_map.get(rp, "")
                buf.append((
                    rp,
                    doc.get("text", ""),
                    int(doc.get("pages", 0) or 0),
                    sha,
                    int(doc.get("ocr_pages", 0) or 0),
                ))
                if len(buf) >= 250:
                    yield buf
                    buf = []
            if buf:
                yield buf

        next_status_at = status_interval or 10**12
        with ProcessPoolExecutor(max_workers=workers) as ex:
            for batch_res in ex.map(_process_doc_batch, _chunked(), chunksize=1):
                for row, mrow in batch_res:
                    if row is not None:
                        kept_rows.append(row)
                    else:
                        dropped_manifest.append(mrow)
                processed += len(batch_res)
                if processed >= next_status_at:
                    _emit_status()
                    next_status_at = ((processed // status_interval) + 1) * status_interval

    elapsed = time.time() - t0
    return write_outputs(kept_rows, dropped_manifest, out_dir, {"elapsed_seconds": elapsed})


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Project 3 Indian Tribunals Pipeline")
    ap.add_argument("--out-dir", required=True, help="Output directory root")
    ap.add_argument("--zips-dir", default=None, help="Directory with json_*.zip archives")
    ap.add_argument("--json-dir", default=None, help="Directory with pre-extracted *.json files")
    ap.add_argument("--pdf-dir", default=None, help="Root directory with raw PDFs for fallback extraction")
    ap.add_argument("--pdf-meta", default=None, help="Optional JSON mapping pdf rel_path -> pdf_sha256")
    ap.add_argument("--only-file", default=None, help="Text file listing exact rel_paths to process (e.g. SAMPLE.txt)")
    ap.add_argument("--status-interval", type=int, default=2000, help="Write status.json every N documents")
    ap.add_argument("--workers", type=int, default=1, help="Number of worker processes (1 = single process)")
    args = ap.parse_args(argv)

    summary = run_pipeline(
        out_dir=args.out_dir,
        zips_dir=args.zips_dir,
        json_dir=args.json_dir,
        pdf_dir=args.pdf_dir,
        pdf_meta_json=args.pdf_meta,
        only_file=args.only_file,
        status_interval=args.status_interval,
        workers=args.workers,
    )
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
