"""Phase 10: Build & verify compact redistributable statutory snapshot under `sources/` so fresh checkouts need no `extract.sqlite`."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import os
from datetime import datetime, timezone

from sources_io import DEFAULT_SOURCES_DIR, DEFAULT_SQLITE_PATH, load_statutes_from_sqlite


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def prepare_standalone_sources(
    db_path: str = DEFAULT_SQLITE_PATH,
    sources_dir: str = DEFAULT_SOURCES_DIR,
    verify_only: bool = False,
) -> dict:
    snap_path = os.path.join(sources_dir, "income_tax_acts_snapshot.json.gz")
    if not verify_only and os.path.isfile(db_path):
        sec_2025, sec_1961, notes = load_statutes_from_sqlite(db_path=db_path, sources_dir=sources_dir)
        payload = {
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "source_sqlite": os.path.basename(db_path),
            "sec_2025_count": len(sec_2025),
            "sec_1961_count": len(sec_1961),
            "parser_notes": notes,
            "sec_2025": sec_2025,
            "sec_1961": sec_1961,
        }
        with gzip.GzipFile(snap_path, mode="wb", mtime=0) as gz:
            with io.TextIOWrapper(gz, encoding="utf-8") as fh:
                json.dump(payload, fh, ensure_ascii=False)
    elif not os.path.isfile(snap_path):
        raise FileNotFoundError(f"Neither {db_path} nor standalone snapshot {snap_path} exists.")

    with gzip.open(snap_path, "rt", encoding="utf-8") as fh:
        snap_doc = json.load(fh)

    files_manifest = {}
    for fname in sorted(os.listdir(sources_dir)):
        fpath = os.path.join(sources_dir, fname)
        if os.path.isfile(fpath):
            files_manifest[fname] = {
                "size_bytes": os.path.getsize(fpath),
                "sha256": _sha256_file(fpath),
            }

    return {
        "snapshot_path": snap_path,
        "snapshot_size_mb": round(os.path.getsize(snap_path) / (1024 * 1024), 3),
        "sec_2025_count": snap_doc["sec_2025_count"],
        "sec_1961_count": snap_doc["sec_1961_count"],
        "source_files_verified": len(files_manifest),
        "files": files_manifest,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Prepare and verify standalone sources snapshot (SQLite-free reproduction).")
    ap.add_argument("--db", default=DEFAULT_SQLITE_PATH)
    ap.add_argument("--sources", default=DEFAULT_SOURCES_DIR)
    ap.add_argument("--verify-only", action="store_true")
    args = ap.parse_args()
    res = prepare_standalone_sources(db_path=args.db, sources_dir=args.sources, verify_only=args.verify_only)
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
