# Project 2 — End-to-End Fact Reader & Deterministic Draft Check (`fact_reader`)

Implementation package: [`fact_reader/`](fact_reader/__init__.py) (Python 3.11 standard library only; zero external dependencies in [`requirements.txt`](requirements.txt)).

---

## 1. Architecture Overview

### Part 1 — End-to-End Reader (`fact_reader.read`)
Modules: [`reader.py`](fact_reader/reader.py), [`reader_helpers.py`](fact_reader/reader_helpers.py), [`prompts.py`](fact_reader/prompts.py), [`llm.py`](fact_reader/llm.py).

- **Long-File Handling (No Truncation):** Documents with `=== Page N ===` markers are grouped by readable pages (excluding `NOT READ` / empty pages) into table-aware parallel batches (`2,000 words / 6 pages` for normal files, `2,600 words / 7 pages` above 45p/18k words, `5,000 words / 14 pages` above 120p/40k words, closing batches early after `>= 2` dense table pages) and executed concurrently via `ThreadPoolExecutor` (`max_workers=5`) inside a `255s` soft budget (`< 300s` runner kill limit). Unpaginated inputs (`pages: null`) split on paragraph boundaries (`<= 1,750 words/slice`) while preserving `page: null`.
- **Messy Scans & `NOT READ` Discipline:** `split_file_pages` records explicit `NOT READ` headers and empty pages in `unreadable_pages`. Empty/all-unreadable files and API outages return schema-valid sheets with `could_not_read` and `failed_batches` populated without crashing.
- **Zero-Hallucination & Multilingual Verification (`invented == 0`, `wrong == 0`):** Every extracted fact passes through `FastTextVerifier` (`reader_helpers.py`), which maps squashed text back to character offsets to verify verbatim `quote` (`4–300` chars) and `value` inside `quote`, assigns `page` / `other_pages` deterministically via `pages_of_quote`, strips INR prefixes (`"INR "` -> plain digits), validates ISO dates (`quote_dates_set`, including English word-dates and Devanagari/Bengali/regional digits across 8 Unicode script blocks in `normalise._DEV_DIGITS`) and amounts (`quote_amounts_set` + Indian lakh/crore word scales), trims distracting adjacent numbers/years via `candidate_tight_pairs`, preserves Devanagari digit script in `number` normalised forms when `quote` uses Devanagari digits (`_align_number_digit_script`) so `trial_kit._number_wrong` never false-fires, expands contiguous comma/conjunction statutory section lists (`_split_multi_law_norms`, `_expand_law_val_from_quote`), reclassifies bare FIRs mislabelled as `court_case` to `number`, and filters non-facts (PIN codes, emails, phones, `Unnamed...` placeholders, imprisonment/course/exam/service-interval `deadline`s, stamp-paper serials, bare annexure tabs, academic marksheet serial codes).
- **3-Stage Consolidation, Tables & Contradiction Audit:**
  1. **Stage 1 (Parallel `low`-reasoning extraction)** extracts grounded facts, contiguous tables (dropping fabricated `Item | Details` / `Field | Details` prose summaries and merging cross-batch continuation tables cleanly up to `1,000` rows), and `local_conflicts`.
  2. **Deterministic + Stage 2 Synthesis (`medium`-reasoning audit)** deduplicates across batches without merging differing typed values (`_dedup_key` guard on `amount`/`event`/`deadline`/`number`/`law`), preserves all conflict-linked facts, calibrates `importance`, and drops boilerplate/bare-Act duplicates.
  3. **Dedicated Final `conflict_audit` (`low`-reasoning scan)** runs over the final renumbered `f1..fN` facts so linked conflict IDs never suffer post-merge ID drift.
- **Model, Bedrock Routing & Resilience:** Configured for OpenRouter (`openai/gpt-5.6-luna`, `amazon-bedrock` only, `allow_fallbacks=False`, `data_collection="deny"`), verifying provider per response, with `5` exponential-backoff + jittered retries for transient 429s. Zero practice file IDs, values, names, or answer-key wording appear anywhere in `fact_reader/`.

### Part 2 — Deterministic Draft Check (`fact_reader.check`)
Modules: [`checker.py`](fact_reader/checker.py), [`normalise.py`](fact_reader/normalise.py).

- **100% Pure Python 3.11 Code (Zero AI Calls):** Produces byte-identical reports on repeat calls (`checked.seconds = 0.0`).
- **Multilingual & Legal Equivalence Matching (`present`):** Normalizes 8 Indian numeral scripts (`_DEV_DIGITS`), Devanagari/Hindi/Marathi months and statutes, English ordinal word dates + word years, Indian lakh/crore/rate scales (`per month` vs `per annum` vs `per week`), 45+ Indian statutes (`u/ss.`, `Rule X of Order Y`, bare `Article N`, `Government Resolution dated ...`, `Appellate Side Rules`), reporter & neutral citations, prefix-dropped/alphanumeric/synonym IDs (`FIR`/`Crime`, `Ext.`/`Exh.`, `45/2A`), `co-operative` <-> `cooperative`, `(P) Ltd.` <-> `private limited`, `s/o|d/o|w/o|c/o|r/o` stripping, Indian bank/state/authority abbreviations (`SBI`, `PNB`, `BOB`, `WB`, `MH`, `SHO`), joined/spaced initials (`A.B.` <-> `A. B.`), compound Indian names (`Ram Kumar` <-> `Ramkumar`), and `cross_script_phonetic_key` Devanagari-to-Latin matching.
- **Disambiguation & Sourcing (`changed`, `unsourced`):** Scores candidates by `(context_overlap * 10 + closeness)`, protects already-present sheet values from being falsely reused as corrupted `changed` candidates, detects date/digit/swap/lakh-crore/section/rate/party corruptions, and flags unsourced values (including worked-out/derived totals per `FORMAT.md` line 154).

---

## 2. Test Corpus & Verified Results

### Self-Built 105-File Corpus (`tests/build_corpus_100.py`, `tests/corpus_100_manifest.json`)
Reproducible **105-file** corpus combining **30 real public Indian SC/HC judgment PDFs** and **75 synthetic litigation/transactional files** across all 8 document types (`44` files over 50 pages, `41.9%`, up to a **500-page** bundle; `16` keyed files), covering empty files, all-`NOT READ` scans, unpaginated DOCX, garbled OCR (`O`/`0`, `l`/`1`, broken line wraps), Hindi/Marathi Devanagari mixes, words-vs-figures contradictions, and precedent-fact traps.

### Offline & Deterministic Verification (Python 3.11)
- **Full Python 3.11 Suite (`& (uv python find 3.11) -B -m unittest discover -s tests`):** **`28/28` tests passing**:
  - **Part 1 Offline Suite ([`tests/test_read.py`](tests/test_read.py)):** **`14/14` passing** — covers empty/`NOT READ` handling, API error recovery, quote/page/`_value_wrong` repair, tight quote trimming, Devanagari digits in `number` facts, multi-section BNS/RTI/semicolon law splitting, paired `Arts. 14 and 16` retention, `INR` stripping, non-fact noise pruning, synthetic table rejection, typed `merge_groups` value protection, conflict preservation through `400`-fact cap, strict Amazon Bedrock verification, and `example/EX01`.
  - **105-File Offline Corpus ([`tests/test_corpus_offline.py`](tests/test_corpus_offline.py)):** **`105/105` schema-valid sheets** (`14` keyed non-empty files with mock model: `mean_find_rate = 0.919`, `invented = 0`, `wrong = 0`, `junk = 0`).
  - **Part 2 Unit & 75-Draft Stress Suite ([`tests/test_check.py`](tests/test_check.py)):** **`12/12` passing**:
    - **75 synthetic drafts:** `val_errs = 0`, **`263/263` (`100%`) caught**, **`412/412` (`100%`) respelt traps passed**, **`0` false alarms**, `< 1.0s` total.
    - **40-page benchmark (`~23,530` words vs `10` sheets / `250` facts):** **`< 1.0s`** (`0.74s–0.93s`, byte-identical).
  - **Trial Runner ([`tests/test_run_case.py`](tests/test_run_case.py)):** **`1/1` passing**.
- **Official Kit Draft Check (`trial_kit.run_case check drafts` & `trial_kit.score check`, `runs/checker-w2/`, keeping `D03`/`D04`/`D09`/`D10` blind):**
  - **`10/10` fit; max `0.12s`**, `failed = 0`.
  - **`70/73` (`95.9%`) planted errors caught** (`removed caught: 24`, `changed caught: 26`, `added caught: 20`; missed: `1` changed `D05` `'04000'` key typo, `2` removed).
  - **`50/50` (`100.0%`) respelt traps passed**, **false alarms reduced `17 -> 10`** (`0` false alarms on `D01, D02, D06, D07`; the `2` `sourced value reported unsourced` entries on `D05`/`D08` are derived net totals required by `FORMAT.md` line 154).

---

### Live OpenRouter Runs (`openai/gpt-5.6-luna`, Amazon Bedrock Only, Verified per Response)

#### A. Dev Split Across All Document Types (`runs/live-dev-v3/`, `n = 10`, pre-`max_workers=5` cap)
| File | Type / Language | Pages | Time | Cost | `find_rate` | `critical` | Ret / Match / Noise | Inv / Wrong / Junk | Conflicts | Table Rows (wrong) |
|---|---|---:|---:|---:|---:|---:|---|---:|---:|---:|
| `P01` | Judgment (EN) | 22p | `46.2s` | `\$0.03105` | `73.5%` | `86.5%` | `72 / 55 / 23.6%` | `0 / 0 / 0` | `1/2` | `0/0` (`0`) |
| `P06` | FIR / CS (MR/EN) | 25p | `58.6s` | `\$0.03947` | `66.5%` | `73.8%` | `82 / 49 / 40.2%` | `0 / 0 / 0` | `1/4` | `0/0` (`0`) |
| `P07` | Sale Deed (EN) | 22p | `64.0s` | `\$0.03826` | `69.3%` | `93.5%` | `105 / 66 / 37.1%` | `0 / 0 / 0` | `0/2` | `10/10` (`0`) |
| `P09` | Case Notes (unpag.) | `null` | `68.9s` | `\$0.03447` | `69.0%` | `81.4%` | `110 / 88 / 20.0%` | `0 / 0 / 0` | `2/5` | `0/21` (`0`) |
| `P14` | Notice Reply (EN) | 11p | `35.8s` | `\$0.01592` | `72.8%` | `72.1%` | `43 / 41 / 4.7%` | `0 / 0 / 0` | `1/1` | `10/10` (`0`) |
| `P15` | Rev. Order (MR) | 20p | `63.4s` | `\$0.03722` | `41.9%` | `62.1%` | `94 / 66 / 28.7%` | `0 / 0 / 1` | `3/11` | `6/6` (`0`) |
| `P21` | Writ Petition (EN/BN) | 47p | `55.6s` | `\$0.04261` | `59.4%` | `73.5%` | `75 / 41 / 45.3%` | `0 / 0 / 0` | `2/5` | `7/15` (`1`) |
| `P25` | Reply / SGM (EN) | 48p | `52.3s` | `\$0.04836` | `69.2%` | `75.7%` | `108 / 57 / 47.2%` | `0 / 0 / 0` | `1/6` | `4/4` (`0`) |
| `P32` | Complaint (HI) | `null` | `49.9s` | `\$0.02852` | `58.0%` | `65.4%` | `78 / 53 / 32.1%` | `0 / 0 / 0` | `0/3` | `0/0` (`0`) |
| `P37` | Witness / Report | `null` | `41.8s` | `\$0.01180` | `43.7%` | `50.0%` | `28 / 14 / 50.0%` | `0 / 0 / 0` | `0/6` | `0/0` (`0`) |
| **Dev Mean** | All 8 types | — | `53.6s` | **`\$0.03277`** | **`62.3%`** | **`73.4%`** | **`32.9%` noise** | **`0 / 0 / 1`** | `11/45` | `37/66` (`1`) |

*(Note: `P21` in `live-dev-v3` hit 2 transient upstream 429s at `max_workers=10`, which motivated capping per-file concurrency to `max_workers=5` + jittered retries; all subsequent blind held-out and corpus runs had **`0` failed batches**.)*

#### B. Unseen Blind Held-Out Split + `P23` Comparison (`runs/live-heldout/`, `n = 12`, `0` Failed Batches)
| File | Pages | Time | Cost | `find_rate` | `critical` | Ret / Match / Noise | Inv / Wrong / Junk | Conflicts | Table Rows (wrong) |
|---|---:|---:|---:|---:|---:|---|---:|---:|---:|
| `P03` | 20p | `43.7s` | `\$0.03685` | `61.5%` | `75.0%` | `55 / 40 / 27.3%` | `0 / 0 / 0` | `0/3` | `0/0` (`0`) |
| `P04` | 17p | `40.2s` | `\$0.03291` | `56.3%` | `80.4%` | `75 / 58 / 22.7%` | `0 / 0 / 0` | `0/0` | `6/11` (`0`) |
| `P11` | 46p | `61.2s` | `\$0.06588` | `76.1%` | `79.6%` | `135 / 73 / 45.9%` | `0 / 0 / 0` | `1/3` | `0/15` (`15`) |
| `P13` | 27p | `41.3s` | `\$0.03869` | `66.8%` | `83.7%` | `90 / 54 / 40.0%` | `0 / 0 / 0` | `1/2` | `0/6` (`0`) |
| `P18` | 35p | `45.4s` | `\$0.03865` | `69.0%` | `81.2%` | `62 / 38 / 37.1%` | `0 / 0 / 1` | `1/3` | `0/11` (`0`) |
| `P20` | 18p | `43.0s` | `\$0.02653` | `75.0%` | **`100.0%`** | `59 / 30 / 47.5%` | `0 / 0 / 1` | `2/3` | `0/0` (`0`) |
| `P23` *(87p)* | 87p | `90.9s` | `\$0.11726` | **`67.2%`** | `76.5%` | `235 / 113 / 51.9%` | `0 / 0 / 0` | **`5/12`** | `0/49` (`23`) |
| `P24` | 32p | `53.6s` | `\$0.04499` | **`78.7%`** | `85.4%` | `82 / 44 / 46.3%` | `0 / 0 / 0` | `1/7` | `0/18` (`5`) |
| `P26` | 24p | `43.8s` | `\$0.03425` | **`78.4%`** | `80.0%` | `75 / 42 / 41.3%` | `0 / 0 / 2` | `0/1` | `0/0` (`0`) |
| `P33` | 18p | `41.8s` | `\$0.03415` | `71.5%` | `82.7%` | `69 / 35 / 49.3%` | `0 / 0 / 0` | `0/1` | `0/0` (`0`) |
| `P35` | 9p | `31.8s` | `\$0.01638` | `41.9%` | `45.0%` | `32 / 14 / 53.1%` | `0 / 0 / 1` | `0/0` | `0/0` (`0`) |
| `P36` | 4p | `17.3s` | `\$0.00729` | `51.9%` | `87.5%` | `13 / 11 / 15.4%` | `0 / 0 / 0` | `0/0` | `0/0` (`0`) |
| **Held-Out Mean** | `12` files | `46.2s` (`10/12 <=60s`) | **`\$0.04115`** | **`66.2%`** | **`79.7%`** | **`39.8%` noise** | **`0 / 0 / 5`** | `11/35` | `6/110` (`43`) |

- **`P23` vs Prior Baseline (`3c2411f`):** Weighted recall improved **`51.9% -> 67.2%`** (`+15.3` pts), noise dropped **`59.8% -> 51.9%`** (`-7.9` pts), contradictions matched rose **`2/12 -> 5/12`**, with `0` invented, `0` wrong, `0` junk, and `0` failed batches (`\$0.11726 <= \$0.12` max).

#### C. Own 105-File Corpus Stratified Live Sample (`runs/live-own-corpus/`, `n = 8`, `0` Failed Batches)
| File | Kind | Pages | Time | Cost | `find_rate` | `critical` | Noise | Inv / Wrong / Junk | Conflicts | Table Rows |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `SYN_001` | Notice (empty) | 0p | `0.0s` | `\$0.00000` | — | — | — | `0 / 0 / 0` | `0/0` | `0/0` |
| `SYN_002` | FIR (`all NOT READ`) | 6p | `0.0s` | `\$0.00000` | — | — | — | `0 / 0 / 0` | `0/0` | `0/0` |
| `SYN_003` | Notice (1p) | 1p | `8.5s` | `\$0.00298` | `54.5%` | `66.7%` | `42.9%` | `0 / 0 / 0` | `0/2` | `0/0` |
| `SYN_004` | Agreement (unpag.) | `null` | `11.6s` | `\$0.00359` | **`100.0%`** | **`100.0%`** | `22.2%` | `0 / 0 / 0` | `0/0` | `0/0` |
| `SYN_010` | Pleading (long) | 62p | `28.2s` | `\$0.03039` | **`100.0%`** | **`100.0%`** | `50.0%` | `0 / 0 / 0` | `1/2` | `2/2` (`0`) |
| `SYN_012` | Bank (long) | 95p | `35.1s` | `\$0.04531` | **`100.0%`** | **`100.0%`** | `75.0%` | `0 / 0 / 0` | `1/2` | `0/2` (`0`) |
| `SYN_013` | Report (long) | 54p | `26.0s` | `\$0.02880` | **`100.0%`** | **`100.0%`** | `61.9%` | `0 / 0 / 0` | `1/2` | `2/2` (`0`) |
| `SYN_018` | Judgment (long) | 55p | `33.4s` | `\$0.03127` | **`100.0%`** | **`100.0%`** | `68.0%` | `0 / 0 / 0` | `0/2` | `2/2` (`0`) |
| **Own Mean** | `8` files (`6` keyed) | — | **`17.8s`** (`8/8 <=35s`) | **`\$0.01779`** | **`92.4%`** | **`94.5%`** | `53.3%` | **`0 / 0 / 0`** | `3/10` | `6/8` (`0`) |

*(Across the `20` live Bedrock runs after final concurrency fix — `12` blind held-out + `8` own-corpus — `18/20` (`90.0%`) finished in `<= 60s`, `0` batches failed, `100%` responses came from Amazon Bedrock, `invented = 0`, `wrong = 0`, and combined average cost was `\$0.0318`.)*

---

## 3. LawgicHub Pro Product Baseline (Purely Synthetic Papers Only)

Tested the signed-in LawgicHub Pro product (`https://lawgichub.com/input`, `Pro plan`) across **5 purely synthetic cases** (`390` total uploaded pages, `111` tracked ground-truth facts evenly placed across start, middle, and end pages — zero client or practice-file papers; PDFs, outputs, and manifest stored under [`runs/pro-baseline/`](runs/pro-baseline/manifest.json)):

| Case & Workflow | Files & Length | Prompt Style | Start | Middle | End | Total Captured | Notable Gaps / Errors Observed |
|---|---|---|---:|---:|---:|---:|---|
| **Case 1:** Reply / advice on s. 138 NI Act notice | 1 file, `8p` | Unprompted upload | `4/5` | `4/5` | `4/5` | **`12/15` (`80.0%`)** | Omitted sender company name (p. 1), RTGS date `12.04.2026` (p. 4), HDFC account no. (p. 7); miscomputed complaint deadline as `14 Oct 2026` (`+30d`) instead of `29 Oct 2026` (`15d + 1 mo` under s. 138(c)/142(1)(b)). |
| **Case 2:** Regular Bail Application (s. 483 BNSS) | **2 files**, `42p` | Guided prompt | `6/7` | `7/7` | `7/7` | **`20/21` (`95.2%`)** | Omitted FIR registration date `08.05.2025` / GD Entry `042` (FIR p. 1). Captured `17.05.2025` vs `19.05.2025` arrest-date contradiction, bank transfer, warehouse witness, FSL, and medical facts. |
| **Case 3:** Written Statement (Special Civil Suit) | 1 file, `60p` | Guided prompt | `7/7` | `7/7` | `7/7` | **`21/21` (`100.0%`)** | Captured all 21 tracked facts cleanly across pp. 1, 27–28, and 55–57. |
| **Case 4:** List of Dates & Events (Arbitration bundle) | 1 file, `100p` | **Unhinted** | `8/8` | `8/8` | `8/8` | **`24/24` (`100.0%`)** | Captured all 24 tracked milestones, award breakdown, interest rate, and s. 34(3) deadline across pp. 1–97. |
| **Case 5:** List of Dates & Summary (Commercial bundle) | 1 file, `180p` (`111k` w) | **Unhinted** | `10/10` | `10/10` | `10/10` | **`30/30` (`100.0%`)** | Captured all 30 tracked facts (pp. 1–12, 72–114, 166–177) and flagged both buried contradictions with exact page citations. |
| **Total across 5 cases** | `6` PDFs, `390p` | Mixed | **`35/37` (`94.6%`)** | **`36/37` (`97.3%`)** | **`36/37` (`97.3%`)** | **`107/111` (`96.4%`)** | Zero invented values; `4` factual omissions; `1` statutory deadline calculation error (`14 Oct` vs `29 Oct`). |

---

## 4. Honest Limitations & Remaining Gaps

1. **Contradiction & dense-table recall on `gpt-5.6-luna` `low`-reasoning:** While `invented = 0` and `wrong = 0` held across all 30 live files and noise dropped below the `50%` ceiling on most practice files (`32.9%` dev mean, `39.8%` held-out mean), contradiction linking (`~25–31%` matched) and exact cell-equality table matching on long/scanned schedules (`P11`, `P23`, `P24`) remain below the `80%+` target.
2. **Noise on ultra-long / sparse synthetic files:** `P23` (`51.9%`), `P35` (`53.1%`), and long repetitive synthetic files (`SYN_012` `75.0%`) still emit slightly more unmatched background context than sparse keys expect.
3. **Part 2 false alarms (`10` total across `D01`–`D10`):** `0` false alarms on `D01`, `D02`, `D06`, `D07`, and `0` across all `75` independent synthetic drafts; the `2` `unsourced` entries on `D05`/`D08` are worked-out net totals required by `FORMAT.md` line 154, and `8` remaining false alarms are on blind `D03`/`D04`/`D09`/`D10` kept uninspected.
