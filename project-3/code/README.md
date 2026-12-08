# Project 3 — Indian Tribunals Pipeline (`code/`)

Pure Python 3.11+ pipeline that cleans, classifies, extracts structured fields, anonymises sensitive victim/PoSH disclosures, deduplicates consolidated clones, and emits `FORMAT.md`-compliant gzipped JSONL partitions plus `manifest.parquet` / `manifest.csv.gz` and `run/status.json`.

## Architecture

- [`clean.py`](clean.py): Removes TDSAT browser-print timestamps (`file:///...`, `6/7/2018`), `Page X of Y` running stamps, scanner watermarks (`OKEN` / `CamScanner`), typist tails, and repeated mid-document banners while preserving full substantive reasoning and Adobe digital-signature metadata (`extract_digital_signature_info`), then splits lossless `pre_tag` / `p_tag` blocks via `split_pre_and_p_tag` and computes canonical `canonical_text_hash`.
- [`classify.py`](classify.py): Resolves true adjudicating body (`SEBI` vs `SAT` inside `sat/pdf/sebi`), filters non-English / empty scans conservatively (`>30%` Devanagari threshold so stray Hindi OCR noise is kept), and runs per-body keep/drop rules (`final`, `review`, `interim` vs `adjournment`, `procedural_order`, `unreasoned_order`, `settled`, `withdrawn`, `dismissed_for_default`, `corrigendum`, `infructuous`, `routine_approval`).
- [`extract.py`](extract.py): Deterministic field extractors with strict zero-fabrication guards — leaves missing or OCR-corrupt dates as `""` (`garbled_header_date` / `missing_date`), extracts all consolidated `case_numbers`, clean `appellants`/`respondents` -> `h2_2` (`vs` or `In re` with or without date via `../helpers.py`), `doc_bench`, `doc_author`, `doc_citations`, conservative `outcome`, and context-aware PoSH / sexual-offence `victim_check` redaction.
- [`dedup.py`](dedup.py): Collapses exact canonical text duplicates (e.g. consolidated RERA/ATFP/TDSAT orders uploaded once per case number), merging all `case_numbers`, `appellants`, and `respondents` onto one canonical row and recording `duplicate of <url>` in the manifest.
- [`pipeline.py`](pipeline.py): Checkpointed CLI runner reading `json_*.zip`, extracted `*.json` directories, and raw `.pdf` files (via PyMuPDF fallback).
- [`evaluate.py`](evaluate.py): Reproducible validation harness scoring against [`../labelled_validation_set.json`](../labelled_validation_set.json).

## Usage (Linux & Python 3.11+)

```bash
# Install optional dependencies if processing raw PDFs or writing manifest.parquet
pip install -r code/requirements.txt

# 1. Run unit tests (Python 3.11 stdlib only)
python3.11 -m unittest discover -s code/tests -v

# 2. Score validation metrics against the frozen 165-doc hand-labelled set
python3.11 code/evaluate.py \
  --val-json labelled_validation_set.json \
  --raw-dir /path/to/blind_val_150

# 3. Run the 200-file SAMPLE.txt benchmark
python3.11 code/pipeline.py \
  --out-dir sample_200 \
  --json-dir /path/to/sample_200_json \
  --pdf-dir /path/to/sample_200_pdf \
  --pdf-meta /path/to/sample_200_pdf_meta.json \
  --only-file SAMPLE.txt

# 4. Run full incremental Drive collection build (with live run/status.json updates)
python3.11 code/pipeline.py \
  --out-dir /path/to/collection_output \
  --zips-dir /path/to/zips \
  --status-interval 2000
```
