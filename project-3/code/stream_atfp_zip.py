"""Stream uncached PDFs directly from Google Drive ZIP64 archives via HTTP Range requests.

Reads only the Zip64 Central Directory (unless cached via `--cd-cache`), downloads
selected missing entries in coalesced Keep-Alive HTTP byte-range chunks in memory
(zero intermediate `.pdf` writes on low-disk machines), extracts text + page counts +
`pdf_sha256` with PyMuPDF, and writes standard JSON records into an output `.zip`
compatible with `pipeline.py --zips-dir`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import struct
import threading
import time
import zipfile
import zlib
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Dict, List, Tuple

import fitz  # type: ignore
import requests  # type: ignore
from requests.adapters import HTTPAdapter  # type: ignore
from urllib3.util.retry import Retry  # type: ignore


_THREAD_LOCAL = threading.local()


def _get_session() -> requests.Session:
    sess = getattr(_THREAD_LOCAL, "session", None)
    if sess is None:
        sess = requests.Session()
        retry = Retry(
            total=5,
            backoff_factor=0.8,
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=("GET",),
        )
        adapter = HTTPAdapter(pool_connections=16, pool_maxsize=16, max_retries=retry)
        sess.mount("https://", adapter)
        sess.headers.update({"User-Agent": "Mozilla/5.0 (compatible; LawgicHub-Project3/1.0)"})
        _THREAD_LOCAL.session = sess
    return sess


def fetch_range(url: str, start: int, end: int, timeout: int = 45) -> bytes:
    """Fetch inclusive byte range `[start, end]` with retry handling across body resets."""
    last_exc: Exception | None = None
    for attempt in range(6):
        try:
            sess = _get_session()
            resp = sess.get(url, headers={"Range": f"bytes={start}-{end}"}, timeout=timeout)
            if resp.status_code not in (200, 206):
                raise RuntimeError(f"HTTP {resp.status_code} for range {start}-{end}")
            return resp.content
        except Exception as exc:
            last_exc = exc
            # Reset thread-local session on broken Keep-Alive socket
            _THREAD_LOCAL.session = None
            time.sleep(min(8.0, 1.0 * (attempt + 1)))
    raise RuntimeError(f"Failed range {start}-{end} after retries: {last_exc}")


def build_chunks(
    items: List[Tuple[str, dict]],
    max_gap: int = 262144,
    max_chunk: int = 8 * 1024 * 1024,
) -> List[Tuple[int, int, List[Tuple[str, dict]]]]:
    """Coalesce nearby ZIP entries by `loc_off` to minimize HTTP round-trips."""
    sorted_items = sorted(items, key=lambda kv: kv[1]["loc_off"])
    chunks: List[Tuple[int, int, List[Tuple[str, dict]]]] = []
    if not sorted_items:
        return chunks

    first_k, first_v = sorted_items[0]
    # Add generous 512-byte buffer past comp_sz for variable local header filename/extra length
    cur_start = first_v["loc_off"]
    cur_end = first_v["loc_off"] + 30 + 512 + first_v["comp_sz"]
    cur_batch = [(first_k, first_v)]

    for k, v in sorted_items[1:]:
        s = v["loc_off"]
        e = v["loc_off"] + 30 + 512 + v["comp_sz"]
        if s <= cur_end + max_gap and (e - cur_start) <= max_chunk:
            cur_end = max(cur_end, e)
            cur_batch.append((k, v))
        else:
            chunks.append((cur_start, cur_end, cur_batch))
            cur_start, cur_end, cur_batch = s, e, [(k, v)]
    chunks.append((cur_start, cur_end, cur_batch))
    return chunks


def _extract_pdf_json(rel_path: str, pdf_bytes: bytes) -> dict:
    sha = hashlib.sha256(pdf_bytes).hexdigest()
    try:
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        pages = len(doc)
        text = "\n".join(page.get_text("text") for page in doc)
        doc.close()
    except Exception as exc:
        return {
            "pdf": rel_path,
            "pages": 0,
            "ocr_pages": 0,
            "ocr_engine": "",
            "languages": "",
            "chars": 0,
            "pdf_sha256": sha,
            "text": "",
            "extract_error": str(exc),
        }
    return {
        "pdf": rel_path,
        "pages": pages,
        "ocr_pages": pages if (pages > 0 and len(text.strip()) < 100) else 0,
        "ocr_engine": "",
        "languages": "en" if len(text.strip()) >= 100 else "unknown",
        "chars": len(text),
        "pdf_sha256": sha,
        "text": text,
    }


def _process_chunk(url: str, chunk: Tuple[int, int, List[Tuple[str, dict]]]) -> List[Tuple[str, dict]]:
    c_start, c_end, batch = chunk
    buf = fetch_range(url, c_start, c_end)
    results: List[Tuple[str, dict]] = []
    for rel_path, meta in batch:
        rel_off = meta["loc_off"] - c_start
        if buf[rel_off : rel_off + 4] != b"PK\x03\x04":
            # Fallback individual exact fetch if zip offsets drifted unexpectedly
            local = fetch_range(url, meta["loc_off"], meta["loc_off"] + 30 + 512 + meta["comp_sz"])
            _, _, _, _, _, _, _, _, _, fn_l, ex_l = struct.unpack_from("<IHHHHHIIIHH", local, 0)
            ds = 30 + fn_l + ex_l
            comp = local[ds : ds + meta["comp_sz"]]
        else:
            _, _, _, _, _, _, _, _, _, fn_l, ex_l = struct.unpack_from("<IHHHHHIIIHH", buf, rel_off)
            ds = rel_off + 30 + fn_l + ex_l
            comp = buf[ds : ds + meta["comp_sz"]]
        pdf_bytes = zlib.decompress(comp, -15) if meta["method"] == 8 else comp
        results.append((rel_path, _extract_pdf_json(rel_path, pdf_bytes)))
    return results


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Stream missing ATFP PDFs from Drive Zip64 into JSON zip")
    ap.add_argument("--cd-cache", required=True, help="Path to missing_atfp_cd.json")
    ap.add_argument("--out-zip", required=True, help="Output JSON archive path")
    ap.add_argument("--mode", choices=("judgements", "orders", "all"), default="judgements")
    ap.add_argument("--workers", type=int, default=10)
    ap.add_argument("--limit", type=int, default=0, help="Optional cap on entries (0 = all)")
    args = ap.parse_args(argv)

    with open(args.cd_cache, "r", encoding="utf-8") as f:
        cd_data = json.load(f)
    fid = cd_data["fid"]
    url = f"https://drive.usercontent.google.com/download?id={fid}&export=download&confirm=t"
    entries: Dict[str, dict] = cd_data["entries"]

    if args.mode == "judgements":
        target = [(k, v) for k, v in entries.items() if "Judgement_" in k]
    elif args.mode == "orders":
        target = [(k, v) for k, v in entries.items() if "Judgement_" not in k]
    else:
        target = list(entries.items())

    # Resume cleanly against existing out-zip if present
    done = set()
    os.makedirs(os.path.dirname(os.path.abspath(args.out_zip)), exist_ok=True)
    if os.path.exists(args.out_zip):
        with zipfile.ZipFile(args.out_zip, "r") as zf:
            for name in zf.namelist():
                if name.endswith(".json"):
                    rel = name[5:-5] + ".pdf" if name.startswith("json/") else name[:-5] + ".pdf"
                    done.add(rel)
    pending = [(k, v) for k, v in target if k not in done]
    if args.limit and args.limit > 0:
        pending = pending[: args.limit]

    if not pending:
        print(json.dumps({"status": "already_complete", "already_cached": len(done)}))
        return 0

    chunks = build_chunks(pending)
    total_bytes = sum(v["comp_sz"] for _, v in pending)
    chunk_bytes = sum(c[1] - c[0] for c in chunks)
    print(
        f"Streaming {len(pending)} entries ({total_bytes/1e6:.1f} MB PDFs) across "
        f"{len(chunks)} coalesced chunks ({chunk_bytes/1e6:.1f} MB wire) using {args.workers} workers...",
        flush=True,
    )

    t0 = time.time()
    written = 0
    scanned_count = 0
    error_count = 0
    zip_mode = "a" if os.path.exists(args.out_zip) else "w"
    lock = threading.Lock()

    with zipfile.ZipFile(args.out_zip, zip_mode, compression=zipfile.ZIP_DEFLATED) as zf_out:
        with ThreadPoolExecutor(max_workers=args.workers) as ex:
            futs = [ex.submit(_process_chunk, url, ch) for ch in chunks]
            for fut in as_completed(futs):
                try:
                    batch_res = fut.result()
                except Exception as exc:
                    error_count += 1
                    print(f"  WARN chunk failed: {exc}", flush=True)
                    continue
                with lock:
                    for rel_path, doc_json in batch_res:
                        jname = f"json/{rel_path[:-4]}.json"
                        zf_out.writestr(jname, json.dumps(doc_json, ensure_ascii=False))
                        written += 1
                        if doc_json.get("ocr_pages", 0) > 0:
                            scanned_count += 1
                        if "extract_error" in doc_json:
                            error_count += 1
                if written % 200 < len(batch_res) or written == len(pending):
                    elapsed = max(0.01, time.time() - t0)
                    print(f"  Progress: {written}/{len(pending)} ({elapsed:.1f}s)", flush=True)

    elapsed = round(time.time() - t0, 2)
    out_mb = round(os.path.getsize(args.out_zip) / 1e6, 2)
    summary = {
        "mode": args.mode,
        "streamed_entries": written,
        "already_present": len(done),
        "scanned_needing_ocr": scanned_count,
        "extract_errors": error_count,
        "elapsed_seconds": elapsed,
        "out_zip_mb": out_mb,
    }
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
