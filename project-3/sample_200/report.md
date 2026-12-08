# Project 3 — 200-File `SAMPLE.txt` Execution Report

**Input list:** [`../SAMPLE.txt`](../SAMPLE.txt) (`200` files: `40` each from `atfp`, `cci`, `rera`, `sat`, `tdsat`; all `200` raw PDFs verified with `pdf_sha256`, `193` cached OCR JSONs + `7` raw ATFP `1..25,000` native PDFs extracted via PyMuPDF)  
**Pipeline build:** [`../code/pipeline.py`](../code/pipeline.py) (`19.04s` total end-to-end runtime including raw PDF fallback & Parquet serialization)  
**Manifest:** [`manifest.parquet`](manifest.parquet) (`200` rows) and [`manifest.csv.gz`](manifest.csv.gz)  
**Loaded partitions:** `49` `.jsonl.gz` files across `atfp/`, `cci/`, `rera/`, `sebi/`, `tdsat/` (`1.51 MB` total directory size)

---

## 1. Per-Body Outcomes (`200/200` Accounted For)

| Folder Prefix | Sample Size | Loaded | Duplicates Collapsed | Dropped Total | Drop Breakdown | Blank `date` on Loaded |
|---|---|---|---|---|---|---|
| `atfp` | 40 | **2** (`ATFP`) | 0 | **38** | `procedural_order`: 27, `adjournment`: 10, `unreasoned_order`: 1 | `0 / 2` |
| `cci` | 40 | **30** (`CCI`) | 0 | **10** | `routine_approval`: 7, `procedural_order`: 3 | `5 / 30` |
| `rera` | 40 | **31** (`MAHARERA`) | 1 | **8** | `withdrawn`: 5, `settled`: 3 | `4 / 31` |
| `sat` | 40 | **36** (`SEBI`, 0 `SAT`) | 0 | **4** | `infructuous`: 4 | `1 / 36` |
| `tdsat` | 40 | **38** (`TDSAT`) | 1 | **1** | `dismissed_for_default`: 1 | `1 / 38` |
| **Total** | **200** | **137** | **2** | **61** | `procedural_order`: 30, `adjournment`: 10, `routine_approval`: 7, `withdrawn`: 5, `infructuous`: 4, `settled`: 3, `unreasoned_order`: 1, `dismissed_for_default`: 1 | **`11 / 137`** |

- **Order Types Loaded (`137`):** `final`: `132`, `interim`: `4`, `review`: `1`.
- **PoSH / Victim Redaction (`victim_check`):** `0 / 200` triggered sexual-offence/PoSH context (`0` false positives on `"posh area"` or foreign statutes).

---

## 2. Schema, Provenance & Spot-Check Verification

Automated validation across [`manifest.parquet`](manifest.parquet) and all `49` partition `.jsonl.gz` files verified:
- **`137 / 137` loaded rows** contain all 12 `helpers.COLS` keys passing `helpers.insert_value(row, col)`, non-empty `h2_2`, non-empty `p_tag`, valid `original_id`, and exact raw PDF `pdf_sha256` provenance.
- **Zero fabricated fields:** Missing or OCR-corrupt dates (`11 / 137`) were recorded honestly as `""` (`missing_date` / `garbled_header_date` logged in `_meta.problems`).
- **Misfiling & Clone Detection:**
  - All `36` loaded files from `sat/pdf/sebi` were correctly identified as `SEBI` Adjudicating Officer / Whole Time Member orders (with `misfiled_sebi_in_sat_folder` logged in `_meta.problems`).
  - Both exact clones (`rera/maharashtra/CC006000000220883` and `tdsat/delhi/921`) collapsed cleanly with `duplicate of <canonical_url>` in [`manifest.parquet`](manifest.parquet).
  - All `4` `dropped:infructuous` SEBI files (`ao-57472`, `ao-71026`, `ao-71344`, `ao-71606`) were confirmed dead-Noticee abated Illiquid Stock Options disposals (`Late ...`).
  - All `14` scanned PDFs whose raw PDF layer had no embedded text recovered full text cleanly via cached Tesseract OCR JSON (`0` `empty_or_illegible` drops).

---

## 3. Open Edge Cases Observed in Spot Checks

1. **Stacked MahaRERA multi-complaint header prefix (`CC006000000192842`):** When a consolidated RERA caption stacks multiple complaints separated by `1. Complaint No. CC... \n <Complainant Name>`, `1. ` prevented `Complaint No.` from stripping cleanly on the very first appellant line (`h2_2 = "Complaint No. CC006000000192842 & Ors. vs M/s. Richa Realtors Pvt Ltd on 28 February, 2021"`). Queued for regex polish in next release.
2. **Legacy MRTP transfer docket prefix (`cci/cci/antitrust-467-1`):** `Case No. UTPE-99/2009 & RTPE-16/2009` uses pre-Competition Act `UTPE-`/`RTPE-` prefixes currently omitted from `cci` case-number regex (`cases: []` cleanly omitted rather than guessed).
