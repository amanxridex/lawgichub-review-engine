# Project 3 — Pipeline Validation & Full Collection Run Report

**Pipeline Code:** [`code/`](code/) (`Python 3.11+` stdlib core; `8`-worker `ProcessPoolExecutor` execution; `--delivery-date 20261210`)  
**HTTP Range Archive Streamer:** [`code/stream_atfp_zip.py`](code/stream_atfp_zip.py) (streams uncached `1..25,000` PDFs directly from Google Drive ZIP64 over Range requests in RAM)  
**Validation Benchmark:** [`labelled_validation_set.json`](labelled_validation_set.json) (`165` hand-labelled docs; zero overlap with [`SAMPLE.txt`](SAMPLE.txt))  
**200-Doc Sample Deliverable:** [`sample_200/`](sample_200/) ([sample report](sample_200/report.md))  
**Run Status File:** [`run/status.json`](run/status.json)

---

## 1. Accuracy vs Targets on Hand-Labelled Validation Set (`165` Docs)

| Metric | Committed SLA Target | Measured (`N=165`) | Per-Body Breakdown |
|---|---|---|---|
| **Load / Drop Accuracy** | `>= 96.0%` | **`100.0%`** (`165/165`) | `atfp_u`: `30/30`, `atfp_s`: `15/15`, `cci`: `30/30`, `rera`: `30/30`, `sat`: `30/30`, `tdsat`: `30/30` |
| **Load Precision / Recall** | `>= 95% / >= 95%` | **`100.0% / 100.0%`** | `TP=103, FP=0, TN=62, FN=0` across uniform + stratified recall splits |
| **`order_type` (`final`/`interim`/`review`)** | `>= 95.0%` | **`100.0%`** (`103/103`) | Zero `interim`/`review`/`final` confusions |
| **Pronounced `date` (`YYYY-MM-DD`)** | `>= 98.0%` | **`99.4%`** (`164/165`) | `100%` on kept docs (`103/103`); `1` dropped New Year typo (`atfp_19`); **`0` fabricated dates** |
| **`case_numbers` Recall** | `>= 95.0%` | **`97.6%`** | `atfp_u`: `100%`, `cci`: `100%`, `atfp_s`: `98.7%`, `rera`: `97.8%`, `tdsat`: `97.2%`, `sat`: `92.2%` |
| **`parties` (`appellants`/`respondents`)** | `>= 90.0%` | **`94.5%`** (`156/165`) | `atfp_s`: `15/15`, `atfp_u`: `30/30`, `sat`: `29/30`, `tdsat`: `29/30`, `rera`: `27/30`, `cci`: `26/30` |
| **`doc_bench` (Coram)** | `>= 92.0%` | **`97.0%`** (`160/165`) | `atfp`: `45/45`, `rera`: `29/30`, `sat`: `29/30`, `tdsat`: `29/30`, `cci`: `28/30` |
| **`victim_check` (PoSH / Sexual Offences)** | `100.0%` | **`100.0%`** (`165/165`) | `0` false-positive redactions |
| **`actual_body` Disambiguation** | `100.0%` | **`100.0%`** (`165/165`) | `100%` `SEBI` vs `SAT` detection (including `SEBI` orders citing `SAT` on page 1) |

---

## 2. Full Collection Counts (`115,973` Cached + Streamed `1..25k` Judgements + Sample Docs)

Processed all `7` upstream `json_*.zip` archives (`114,488` docs covering indices `25,001..139,679`), all **`1,478` uncached ATFP `Judgement_*.pdf` files from `1..25,000`** streamed directly from `ocr-section-2.zip` (`545.0 MB` compressed PDFs -> `22.33 MB` `json_atfp_1-25000_judgements.zip`, **`0` errors, `0` scanned**), plus `7` raw ATFP `1..25k` `SAMPLE.txt` PDFs in **`489.29 seconds`**:
- **Output Volume (staged for Google Drive upload):** **`135.32 MB`** across `99` partitioned `<tribunal>/rows/<bench>/<year>.jsonl.gz` files + `manifest.parquet` + `manifest.csv.gz` (held locally outside git at `p3_data/collection_output/` per [`BRIEF.md`](BRIEF.md)).

| Tribunal / Folder | Docs Processed | Loaded (`loaded`) | Duplicates (`duplicate of ...`) | Not Loaded (`not loaded: ...`) | Held (`held: no title`) | Blank `date` (Loaded) |
|---|---|---|---|---|---|---|
| **`atfp`** (`atfp/delhi`) | `97,869` | **`3,029`** (`+711` streamed) | `1,466` (`+750`) | `93,363` (`procedural order`: 69,282, `adjournment`: 23,329, `unreasoned order`: 424, `withdrawn`: 327, `non english`: 1) | `11` | `18` (`0.59%`) |
| **`cci`** (`cci/cci`) | `2,716` | **`2,070`** | `21` | `483` (`routine approval`: 313, `procedural order`: 169, `corrigendum`: 1) | `142` | `217` (`10.48%`) |
| **`rera`** (`rera/maharashtra`) | `9,119` | **`3,631`** | **`3,013`** | `2,448` (`settled`: 1,239, `withdrawn`: 992, `dismissed for default`: 217) | `27` | `223` (`6.14%`) |
| **`sebi`** (from `sat/pdf/sebi`) | `4,723` | **`4,226`** | `29` | `407` (`infructuous`: 317, `corrigendum`: 90) | `61` | `30` (`0.71%`) |
| **`sat`** (remaining `sat/pdf/sebi`) | `1` | **`0`** | `0` | `1` (`empty or illegible`: 1) | `0` | `—` |
| **`tdsat`** (`tdsat/delhi`) | `1,545` | **`1,263`** | `262` | `19` (`withdrawn`: 18, `dismissed for default`: 1) | `1` | `95` (`7.52%`) |
| **TOTAL** | **`115,973`** | **`14,219`** | **`4,791`** | **`96,721`** | **`242`** (`0.21%`) | **`583 / 14,219` (`4.10%`)** |

- **Loaded Breakdown by `order_type`:** `final`: `13,669` (`96.1%`), `interim`: `475` (`3.3%`), `review`: `75` (`0.5%`).
- **Loaded Breakdown by `outcome`:** `allowed`: `4,973`, `dismissed`: `2,113`, `partly allowed`: `1,047`, `remanded`: `194`, `""` (unspecified/open): `5,892`.
- **Loaded Breakdown by `language`:** `en`: `14,214`, `mixed` (English + Devanagari blocks): `5`, `hi`-only: `0`.
- **Top Deduplication Clusters (`4,791` total clones):** Single consolidated MahaRERA orders repeated across dozens of buyer files (`CC006000000193695`: `77` duplicates; `CC006000000395489`: `58`; `CC006000000591007`: `55`), alongside ATFP (`Judgement_11UCTIEAP2_...`: `36` duplicates, `Judgement_073HXSRJWL_...`: `28` duplicates, `Judgement_00EGBLA2YR_...`: `27` duplicates) and TDSAT (`tdsat/delhi/569`: `19`).

---

## 3. Completeness by Tribunal, Bench & Year

### By Tribunal & Bench (`115,973` total)

| `tribunal/bench` | Loaded | Duplicate | Held (`no title`) | Not Loaded |
|---|---|---|---|---|
| `atfp/delhi` | `3,029` | `1,466` | `11` | `93,363` |
| `cci/cci` | `2,070` | `21` | `142` | `483` |
| `rera/maharashtra` | `3,631` | `3,013` | `27` | `2,448` |
| `sebi/mumbai` | `4,226` | `29` | `61` | `407` |
| `sat/sebi` | `0` | `0` | `0` | `1` |
| `tdsat/delhi` | `1,263` | `262` | `1` | `19` |

### By Decision Year (`manifest.parquet` `year`)

| Year Span | Loaded Decisions | Duplicates Collapsed | Held (`no title`) | Not Loaded | Dominant Drivers |
|---|---|---|---|---|---|
| `2000–2008` | `199` | `30` | `3` | `19` | Early SEBI (`2000–08`), TDSAT (`2001–08`), and early ATFP SAFEMA judgments (`2001–06`) |
| `2009–2013` | `1,021` | `169` | `92` | `129` | Early CCI (`UTPE`/`RTPE`/Sec 26), SEBI AO/WTM, ATFP & TDSAT |
| `2014–2018` | `1,445` | `399` | `50` | `237` | CCI `Combination` + enforcement, SEBI, TDSAT, ATFP `1..25k` & early `2017–18` MahaRERA |
| `2019–2021` | `1,605` | `475` | `14` | `28,989` | ATFP daily/COVID adjournments (`96%+` drop rate) + ATFP `Judgement_*` + MahaRERA surge |
| `2022–2026` | `9,726` | `3,459` | `72` | `67,156` | Bulk ATFP `order-*` (`67k` dropped), consolidated MahaRERA clones, recent SEBI/CCI/TDSAT/ATFP |
| `unknown` | `223` | `259` | `11` | `191` | Blank/garbled header dates left empty `""` per zero-fabrication policy |

---

## 4. Strict `FORMAT.md` Schema Compliance Check

Automated schema verification over both [`sample_200/`](sample_200/) (`137` loaded / `200` manifest rows) and `p3_data/collection_output/` (`14,219` loaded / `115,973` manifest rows) completed with **`0` schema errors**:
- All 12 `helpers.COLS` fields exist and pass `helpers.insert_value(row, col)` without UTF-8 NUL bytes.
- `h2_1 == court_name` on `100%` of rows (e.g. `"Appellate Tribunal under SAFEMA"`, no city suffix).
- `doc_citations` and `doc_bench` are plain-text strings (`str`), never arrays.
- `original_id` is strictly numeric or `""` (alphanumeric portal stems stored in `url` & `_meta.source_id`).
- `source_database` uses exact `tribunal_<code>_20261210` format (`atfp`, `cci`, `rera`, `sebi`, `tdsat`).
- Every row includes all `24` documented `_meta` keys (`tribunal`, `bench`, `source_id`, `case_numbers`, `case_type`, `case_year`, `parties`, `order_type`, `outcome`, `sort`, `date_evidence`, `text_hash`, `victim_check`, `language`, `hindi_share`, `pdf_url`, `source_page_url`, `fetched_at`, `pdf_sha256`, `pages`, `chars`, `ocr`, `ocr_engine`, `problems`).
- `manifest.parquet` uses exact `FORMAT.md` columns and statuses (`loaded`, `duplicate of <url>`, `held: no title`, `not loaded: <kind>`) with verified partition `file_path` 1:1 parity across `99` `.jsonl.gz` files.

---

## 5. 50-Decision Original-vs-Output Audit & Mistakes Fixed

We drew a stratified random sample of **50 loaded decisions** (`10` each from `ATFP`, `CCI`, `MAHARERA`, `SEBI`, and `TDSAT`) and inspected extracted `h2_2`, `date`, `case_numbers`, `doc_bench`, `outcome`, and `p_tag` against the raw source JSON/PDF headers and tails (including fresh validation after adding the `1,478` streamed `1..25k` ATFP judgments):

| Audit Pass | Sample | `date` Verified | `parties`/`h2_2` Clean | `doc_bench` Clean | `p_tag` Untruncated | Concrete Mistakes Found & Fixed |
|---|---|---|---|---|---|---|
| **Initial pre-fix baseline + Pass 1** | `49` loaded (`+1` false `SAT`) | `49/49` exact raw match (`1` curly-quote date missed) | `7` caption noise leaks caught across raw inspection | `2` Coram leaks caught (`"Fair Competition..."`, `"Hon'Blemr."`) | `49/49` | Fixed **`10` real bugs** detailed below, reducing `held:no_title` **`591 -> 242`** (`+349` decisions recovered) |
| **Post-fix final verification (`14,219` build)** | **`50/50`** (`10` per active body) | **`50 / 50`** | **`50 / 50`** | **`50 / 50`** | **`50 / 50`** | **Zero errors on schema + all 50 sampled decisions verified against raw originals** |

### Specific Bugs Caught in the 50-Decision Audit & Fixed

1. **False `SAT` Body on SEBI WTM Order (`sat/pdf/sebi/2024/chair-86671.pdf`):** Page 1 cited SAT directions (`PASSED BY HON'BLE \n SECURITIES APPELLATE TRIBUNAL`), causing `detect_actual_body()` to label a `WTM/` SEBI order as `SAT` and scan body text for `Versus`. Fixed priority in [`code/classify.py`](code/classify.py).
2. **SEBI Table Headers & Semicolon Delimiter (`ao-39133.pdf`, `ao-66554.pdf`, `ao-97896.pdf`, `ao-58618.pdf`):** `IN RESPECT OF;` (semicolon), blank `In respect of\n` (no colon), and table headers (`Sr. No. | Name of the Entities and PAN No. | Part - B`) produced `"In re No."` / `"In re Name of the Noticee"` / `"In re Name of the Entities"`. Fixed in [`code/extract.py`](code/extract.py).
3. **TDSAT `With M.A.` & `Hon'Blemr.` (`070110001032024_1589.pdf`, `070110006122012_1234.pdf`, `070110001552014_291.pdf`):** Consolidated MA headers leaked into `appellants[0]`, and spaceless `"HON'BLEMR."` survived `\bHon'ble\b` due to word-boundary mismatch on periods.
4. **TDSAT `BEFORE:` Word-Boundary Trap & Inline `Petitioner`/`Respondent` (`070110004552013_1308.pdf`):** Fixed `BEFORE\s*:` `\b` trap, two-pass `V.`/`v.`, and role-marker split.
5. **CCI Curly-Quote Date, Chamber Address, Motto Leak & Combination Tail (`antitrust-864-0.pdf`, `antitrust-572-0.pdf`, `combination-973-0.pdf`):** Added `”“` quotes, address filters, `"Fair Competition for Greater Good"` Coram guard, and `Filed by ... Against` / `RTPE`/`UTPE` parsers.
6. **MahaRERA OCR-Corrupt `COMPLATNT NO.` & Unicode Bidi Wrappers (`CC006000000397836.pdf`, `CC006000000197600.pdf`, `CC006000000193381.pdf`):** Stripped `\u202d`/`\u202c` directional wrappers and C0 control bytes in [`code/clean.py`](code/clean.py) and handled OCR-garbled `Compl[a-z]+t No. CC0Oo...` prefixes.

---

## 6. Live Portal Access Checks, Remaining `order-*` Scope & Google Drive Status

1. **Remaining `23,706` Uncached `order-*.pdf` Files in `1..25,000` (`ocr-section-2.zip`):** All `1,478` substantive `Judgement_*.pdf` files from `1..25,000` are now extracted and loaded (`+711` loaded, `+750` deduped clones, `0` held). The remaining `23,706` daily `order-*.pdf` entries (`~2.7 GB` compressed, ~`99.5%` procedural/adjournment drops) are already indexed in `p3_data/missing_atfp_cd.json` and can be streamed anytime via [`code/stream_atfp_zip.py`](code/stream_atfp_zip.py) (`--mode orders`).
2. **Tier-1 Live Portal Probe Results (`HTTP` verified):**
   - **Reachable (`HTTP 200`, no CAPTCHA):** `NCLAT` (`/judgement-data`, `/daily-order-data`, `/display-board/orders`), `DRT` (`drt.gov.in`), `e-Jagriti` (`e-jagriti.gov.in` JS SPA), and `NCLT` landing page (`nclt.gov.in`, slow on deep routes).
   - **Gated / Unavailable:** `ITAT` (`/judicial/tribunalorders` is CAPTCHA-gated — will not bypass; use official IK API), `SAT` (`HTTP 503`), `IBBI` (`HTTP 500`).
3. **Remaining `242` `held: no title` Docs (`0.21%` of `115,973`, down from `591`):** Predominantly early 2010–2013 CCI filings (`142`), SEBI (`61`), MahaRERA (`27`), ATFP (`11`), and TDSAT (`1`). Safely withheld rather than synthesizing empty titles.
4. **Google Drive Sync Ready (`135.32 MB` Staged Locally):** Because no Google Drive plugin/OAuth credentials are configured locally, `p3_data/collection_output/` (`99` `.jsonl.gz` partitions + `manifest.parquet` + `manifest.csv.gz`) awaits user Google Drive plugin authorization before upload and link insertion into [`PLAN.md`](PLAN.md).
