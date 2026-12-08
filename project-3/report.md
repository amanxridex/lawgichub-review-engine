# Project 3 — Pipeline Validation & Full Collection Run Report

**Pipeline Code:** [`code/`](code/) (`Python 3.11+` stdlib core; `8`-worker `ProcessPoolExecutor` execution)  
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
| **Pronounced `date` (`YYYY-MM-DD`)** | `>= 98.0%` | **`99.4%`** (`164/165`) | `100%` on kept docs (`103/103`); `1` dropped New Year typo (`atfp_19`); **`0` fabricated dates** (`tdsat_12/13/19`, `rera_13`, `cci_17` left `""`) |
| **`case_numbers` Recall** | `>= 95.0%` | **`97.3%`** | `atfp_u`: `100%`, `cci`: `100%`, `rera`: `97.8%`, `tdsat`: `97.2%`, `atfp_s`: `96.1%`, `sat`: `92.2%` |
| **`parties` (`appellants`/`respondents`)** | `>= 90.0%` | **`93.3%`** (`154/165`) | `atfp_s`: `15/15`, `atfp_u`: `30/30`, `tdsat`: `29/30`, `rera`: `28/30`, `cci`: `26/30`, `sat`: `26/30` |
| **`doc_bench` (Coram)** | `>= 92.0%` | **`97.0%`** (`160/165`) | `atfp`: `45/45`, `rera`: `29/30`, `sat`: `29/30`, `tdsat`: `29/30`, `cci`: `28/30` |
| **`victim_check` (PoSH / Sexual Offences)** | `100.0%` | **`100.0%`** (`165/165`) | `0` false-positive redactions |
| **`actual_body` Disambiguation** | `100.0%` | **`100.0%`** (`165/165`) | Correctly separates `SEBI` (misfiled under `sat/pdf/sebi`) vs `SAT` |

---

## 2. Full Collection Execution (`114,495` Cached + Sample Docs)

Processed all `7` `json_*.zip` archives (`114,488` docs covering manifest indices `25,001..139,679`) plus `7` raw ATFP native PDFs from `1..25,000` in `SAMPLE.txt` in **`212.44 seconds` (`~539` docs/sec on 8 workers)**:
- **Output Volume (for Google Drive Upload):** `122.10 MB` across `92` partitioned `<tribunal>/rows/<bench>/<year>.jsonl.gz` files + `manifest.parquet` + `manifest.csv.gz` (held locally in `p3_data/collection_output/` outside git per `BRIEF.md`).

| Folder Prefix | Docs Processed | Loaded Canonical | Duplicates Collapsed | Dropped Total | Top Drop / Hold Reasons | Blank `date` (Loaded) |
|---|---|---|---|---|---|---|
| `atfp` | `96,391` | **`2,312`** | `713` | `93,366` | `procedural_order`: `69,282`, `adjournment`: `23,329`, `unreasoned_order`: `408`, `withdrawn`: `326`, `held:no_title`: `20`, `non_english`: `1` | `8 / 2,312` (`0.35%`) |
| `cci` | `2,716` | **`2,018`** | `18` | `680` | `routine_approval`: `313`, `held:no_title`: `197`, `procedural_order` (`Sec 26(1)`): `169`, `corrigendum`: `1` | `195 / 2,018` (`9.66%`) |
| `rera` | `9,119` | **`3,627`** | **`3,010`** | `2,482` | `settled`: `1,239`, `withdrawn`: `992`, `dismissed_for_default`: `217`, `held:no_title`: `34` | `223 / 3,627` (`6.15%`) |
| `sat` | `4,724` | **`3,960`** (`3,959 SEBI` + `1 SAT`) | `28` | `736` | `held:no_title`: `328`, `infructuous`: `317`, `corrigendum`: `90`, `empty_or_illegible`: `1` | `26 / 3,960` (`0.66%`) |
| `tdsat` | `1,545` | **`1,252`** | `262` | `31` | `withdrawn`: `18`, `held:no_title`: `12`, `dismissed_for_default`: `1` | `93 / 1,252` (`7.43%`) |
| **TOTAL** | **`114,495`** | **`13,169`** | **`4,031`** | **`97,295`** | `procedural_order`: `69,451`, `adjournment`: `23,329`, `withdrawn`: `1,336`, `settled`: `1,239`, `held:no_title`: `591` | **`545 / 13,169` (`4.14%`)** |

- **Loaded Breakdown by `order_type`:** `final`: `12,632`, `interim`: `471`, `review`: `66`.
- **Top Deduplication Clusters Collapsed (`4,031` total clones):** Single consolidated MahaRERA orders frequently repeated identically across dozens of complaint files (`CC006000000193695`: `77` duplicates; `CC006000000395489`: `58`; `CC006000000591007`: `55`), alongside ATFP (`Judgement_073HXSRJWL_...`: `28` duplicates) and TDSAT (`tdsat/delhi/569`: `19` duplicates).

---

## 3. Failures, Incomplete Upstream Scope & Open Issues

1. **Remaining `25,184` Raw PDFs (`manifest` indices `1..25,000`):** The upstream Drive `tribunal_ocr` folder omitted `json_1-25000.zip` while logging `checkpoint_1-25000.json: ok=25000`. Sampling the 7 `1..25,000` files in `SAMPLE.txt` confirmed all `7` are clean native-text ATFP PDFs inside `ocr-section-2.zip` (`13.20 GB`). [`code/pipeline.py`](code/pipeline.py) already supports `--pdf-dir` via PyMuPDF fallback (`~20 min` incremental extraction once extracted from `ocr-section-2.zip`).
2. **Legacy Pre-2013 Caption Formats (`591` `held:no_title`, `0.52%`):** `328` SEBI and `197` CCI orders (predominantly 2006–2012 legacy formats where Noticees appear inside Paragraph 1 prose rather than a caption heading) lacked extractable title headers and were safely held per `FORMAT.md` (`0` empty titles loaded).
3. **`sat/pdf/sebi` Misfiling:** Across `3,960` loaded decisions in `sat/pdf/sebi`, **`3,959` (`99.97%`) are SEBI AO/WTM regulatory orders** and only **`1` (`0.03%`)** is an actual SAT appellate decision.
4. **Hard Errors & Script Failures:** `0` uncaught exceptions across all `114,495` documents (`1` `empty_or_illegible` SEBI file, `1` `non_english` ATFP file cleanly isolated).
5. **Minor Field Cleanups Queued (Non-Blocking):** Stacked `1. Complaint No. CC...` prefix leaking into the first appellant slot on stacked RERA captions (`CC006000000192842`), and legacy MRTP `UTPE-`/`RTPE-` case codes on 2009–2011 CCI orders.
6. **Google Drive Upload Blocker:** No Google Drive OAuth plugin/credentials are connected locally; the complete `122.10 MB` Drive output (`92` `.jsonl.gz` partitions + `manifest.parquet`) is staged locally outside git at `p3_data/collection_output/`.
