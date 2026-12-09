# Project 3 — 200-File `SAMPLE.txt` Execution Report

**Input list:** [`../SAMPLE.txt`](../SAMPLE.txt) (`200` files: `40` each from `atfp`, `cci`, `rera`, `sat`, `tdsat`; all `200` raw PDFs verified with `pdf_sha256`, `193` cached OCR JSONs + `7` raw ATFP `1..25,000` native PDFs extracted via PyMuPDF)  
**Pipeline build:** [`../code/pipeline.py`](../code/pipeline.py) (`--delivery-date 20261210`; `25.86s` end-to-end runtime including raw PDF fallback & Parquet serialization)  
**Manifest:** [`manifest.parquet`](manifest.parquet) (`200` rows) and [`manifest.csv.gz`](manifest.csv.gz)  
**Loaded partitions:** `49` `.jsonl.gz` files across `atfp/`, `cci/`, `rera/`, `sebi/`, `tdsat/` (`1.52 MB` total directory size)

---

## 1. Per-Body Outcomes (`200/200` Accounted For)

| Folder Prefix | Sample Size | Loaded | Duplicates Collapsed | Dropped Total | Drop Breakdown | Blank `date` on Loaded |
|---|---|---|---|---|---|---|
| `atfp` | 40 | **2** (`ATFP`) | 0 | **38** | `not loaded: procedural order`: 27, `not loaded: adjournment`: 10, `not loaded: unreasoned order`: 1 | `0 / 2` |
| `cci` | 40 | **30** (`CCI`) | 0 | **10** | `not loaded: routine approval`: 7, `not loaded: procedural order`: 3 | `5 / 30` |
| `rera` | 40 | **31** (`MAHARERA`) | 1 | **8** | `not loaded: withdrawn`: 5, `not loaded: settled`: 3 | `4 / 31` |
| `sat` | 40 | **36** (`SEBI`, 0 `SAT`) | 0 | **4** | `not loaded: infructuous`: 4 | `1 / 36` |
| `tdsat` | 40 | **38** (`TDSAT`) | 1 | **1** | `not loaded: dismissed for default`: 1 | `1 / 38` |
| **Total** | **200** | **137** | **2** | **61** | **`procedural order`: 30, `adjournment`: 10, `routine approval`: 7, `withdrawn`: 5, `infructuous`: 4, `settled`: 3, `unreasoned order`: 1, `dismissed for default`: 1** | **`11 / 137`** |

- **Order Types Loaded (`137`):** `final`: `132`, `interim`: `4`, `review`: `1`.
- **Outcomes Extracted (`137`):** `allowed`: `38`, `dismissed`: `18`, `partly allowed`: `9`, `remanded`: `1`, unspecified `""`: `71`.
- **Languages (`137`):** `en`: `137` (`0` non-English false positives).
- **PoSH / Victim Redaction (`victim_check`):** `0 / 200` triggered sexual-offence/PoSH context (`0` false positives on `"posh area"` or foreign statutes).

---

## 2. Strict `FORMAT.md` Schema & Provenance Verification

Automated verification across [`manifest.parquet`](manifest.parquet) (`200` rows) and all `49` partition `.jsonl.gz` files returned **`0` errors**:
- **`137 / 137` loaded rows** satisfy every contract in [`../FORMAT.md`](../FORMAT.md): all 12 `helpers.COLS` keys pass `helpers.insert_value(row, col)`, `h2_1 == court_name`, plain-text `doc_citations` and `doc_bench` (`str`), numeric-only `original_id` (else `""`), `source_database = tribunal_<code>_20261210`, UTF-8 NUL-free `pre_tag` and `p_tag`, non-empty `h2_2` (`0` `held: no title`), and all `24` documented `_meta` keys.
- **Manifest parity:** Every `"loaded"` manifest row maps 1:1 to an existing partition `file_path` (`<tribunal>/rows/<bench>/<year>.jsonl.gz`), and every dropped/duplicate row carries `file_path == ""` with `"not loaded: <kind>"` or `"duplicate of <canonical_url>"`.
- **Zero fabricated fields:** Missing or OCR-corrupt dates (`11 / 137`) were left empty `""` (`missing_date` / `garbled_header_date` logged in `_meta.problems`).
- **Misfiling & Clone Detection:**
  - All `36` loaded files from `sat/pdf/sebi` were correctly identified as `SEBI` Adjudicating Officer / Whole Time Member orders (routed to `sebi/rows/mumbai/` with `misfiled_sebi_in_sat_folder` logged in `_meta.problems`).
  - Both exact clones (`rera/maharashtra/CC006000000220883` and `tdsat/delhi/921`) collapsed cleanly with `duplicate of <canonical_url>`.
  - Previously flagged sample edge cases were resolved cleanly in this pass:
    1. **`rera/maharashtra/CC006000000192842`:** Stacked `1. Complaint No. CC...` prefix now strips cleanly (`h2_2 = "KuruppancherilShiju John & Ors. vs M/s. Richa Realtors Pvt Ltd on 28 February, 2021"`).
    2. **`cci/cci/antitrust-467-1`:** Legacy MRTP docket parser now captures `['Case No. UTPE-99/2009', 'RTPE-16/2009', ...]` with `case_type = "MRTP Transfer"` and `case_year = 2009`.
