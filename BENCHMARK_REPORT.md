# Benchmark Report — Project DRE V3 (`v3.12`)

**Model (Live Runs):** `openai/gpt-5.6-luna` via OpenRouter (`amazon-bedrock`, `"low"` reasoning effort)  
**Latest Release (`v3.12`) Runs:** Offline Unit & Synthetic Suite (`84/84` `$0.00`), 20-Case Dev (`runs/v3_12_dev`), Single 10-Case Blind Holdout (`runs/v3_12_holdout`), Historical `v3.5` Reference (`runs/v3_dev_v5`, `runs/v3_holdout_final`), Historical V1 (`runs/v3_full`), and Real Judgment PDF Audits (`runs/for_test_v3`, `runs/test10_v36`, `runs/test8_v37`, `runs/test9_v38`)

> **Methodology Integrity Note:**
> - **Blind Holdout Discipline:** `HOLDOUT_IDS` (10 cases) remained untouched during `v3.6`–`v3.12` iterations and were executed **once** on frozen `PROMPT_VERSION = "v3.12"` (`runs/v3_12_holdout`).
> - **Offline vs. Live Separation:** `deterministic_only` (`parsed_only` in V3) and `runs/r4_offline_sample/` use `NullAIProvider`/`MockAIProvider` (`$0.00`) strictly to verify pipeline contracts and mode isolation, and are never counted as live AI accuracy.

---

## 1. Latest `v3.12` vs. `v3.5` vs. Historical V1 Reference

| Metric | Historical V1 (`runs/v3_full`, Dev-20) | `v3.5` Dev-20 / Holdout-10 | **`v3.12` Dev-20 (`runs/v3_12_dev`)** | **`v3.12` Blind Holdout-10 (`runs/v3_12_holdout`)** |
|---|---|---|---|---|
| **Schema & Quote Validation (`trial_kit.validate`)** | `20/20` (`100%`) | `20/20` / `10/10` | **`20/20` (`100%`)** | **`10/10` (`100%`)** |
| **`review_kind` Accuracy** | `20/20` (`100%`) | `20/20` / `10/10` | **`20/20` (`100%`)** | **`8/10`** (`D08`, `D27`) |
| **Client `side` Accuracy** | `14/20` (`70.0%`) | `19/20` / `9/10` | **`19/20` (`95.0%`)** (`D29`) | **`8/10`** (`27/30` combined; `D03`, `D22`) |
| **Weighted Planted Recall** | `52.43%` (`162.0 / 309.0`, `83/166`) | `44.66%` / `56.59%` (`70/166` + `38/69`) | **`47.57%` (`147.0 / 309.0`, `74/166` full)** | **`61.24%` (`79.0 / 129.0`, `41/69` full)** |
| **Traps Hit (False Positives)** | `9` across `20` | `7` / `8` | **`10`** (`103` extras) | **`9`** (`60` extras) |
| **Latency (Median / p90 / Max)** | — | `20.80s` / `23.52s` median | **`25.77s` / `30.31s` / `35.13s`** (`4` >30s, `0` >90s) | **`25.69s` / `48.66s` / `61.00s`** (`3` >30s, `0` >90s) |
| **Live Cost (Total / Mean USD / Est. INR)** | — | `$0.23149` / `$0.10516` | **`$0.24702` / `$0.01235` (`₹1.05`)** | **`$0.11614` / `$0.01161` (`₹0.99`)** |

*Combined 30-case (`D01`–`D30`) `v3.12` totals: **`30/30` valid**, **`115/235` (`48.94%`) full planted matches (`51.60%` weighted)** vs **`108/235` (`45.96%`, `48.17%` weighted)** in `v3.5` (and `108/235` in V2), **`$0.36316` total (`$0.01211` / `₹1.03` mean)**, `0 >90s`.*

---

## 2. Offline Verification (`$0.00` Live Spend)

- **Automated Unit & Architecture Suite (`unittest discover -s tests -v`):**
  - Verifies Rules 1 & 2 compliance (`test_v3_architecture.py`), strict model/budget guards (`test_round4_1_guards.py`), offline harness isolation (`test_round4_harness.py`), fail-closed AI error handling & tool arithmetic (`test_round2_hardening.py`), PDF/DOCX/TXT ingestion + GUI routes + `FlateDecode` trailing-`0x0a`/`0x0d` `/Length` regression (`test_round4_2_gui.py`), and core postprocessing/tool integration (`test_review_component.py`).
- **Offline Baseline (`tests/benchmark_offline.py`):**
  - V3 `parsed_only` (`deterministic_only`) across 20 Dev cases: `20/20` `validate_pass`, `0` Python-emitted findings, `$0.00` cost.
- **Tracked Synthetic Multi-Mode Verification (`runs/r4_offline_sample/` via `tests/generate_r4_offline_samples.py`):**
  - `deterministic_only` (`NullAIProvider`): `2/2` valid, `0` emitted findings, `0/4` planted, `0/1` traps, `0` requests, `$0.00`.
  - `ai_only` (`MockAIProvider`): `2/2` valid, `2` `ai` findings, `2/4` planted, `0/1` traps, `4` logical/HTTP requests, `880` input / `440` output tokens, `$0.076821` max est / `$0.00176` mock actual.
  - `hybrid` (`MockAIProvider`): `2/2` valid, `3` `ai` findings, `3/4` planted, `0/1` traps, `2` suppressed false positives, `4` logical/HTTP requests, `$0.07704` max est / `$0.00176` mock actual.

---

## 3. Unseen Real-World Stress Audit (`FOR-TEST`: 20 High Court Judgment PDFs, `runs/for_test_v3/`)

### Ingestion & Runtime Reliability
- **Before `ingestion.py` fix:** `11/20` real High Court PDFs (`FT01, FT02, FT03, FT05, FT07, FT08, FT10, FT11, FT14, FT16, FT17`) failed `FlateDecode` (`Error -3 invalid stored block lengths`) due to `.rstrip(b"\r\n")` trimming the last compressed byte when streams ended in `\n` or `\r`.
- **After `ingestion.py` fix:** **`20/20` (`100%`)** `parsing_status = "parsed"`, **`0` unread pages**, **`0` warnings** across **`784` total PDF pages** (including the 119-page *Daiichi Sankyo* PDF).
- **Live V3 Execution (`mode="hybrid"`, neutral judgment review prompt):**
  - **`validate_pass`:** **`20/20`** (`0` errors/crashes; `0` `[unverified: ...]` handles across `93` emitted findings).
  - **Latency:** **`20.78s` median** (119-page *Daiichi Sankyo* completed in `29.8s`, `$0.03261`).
  - **Total / Mean Cost:** **`$0.2968` total** (`$0.01484` average per real judgment).

### Honest Audit Findings (Verified Against Raw PDFs)
- **Side & Verdict Distribution:** `19/20` `how="not_needed"`, `1/20` `how="assumed"` (`FT10`); `0/20` `fit_to_use`, `18/20` `fit_with_changes`, `2/20` `not_fit` (`FT05`, `FT16`).
- **Genuine Real Catches Observed:**
  - Arithmetic / date consistency checks (`FT03` INR `18,50,000` vs `17,50,000` & `Rs. 1,3^,50,000/-`; `FT10` 180-day `17.11.2025 -> 16.05.2026` statutory charge-sheet timeliness check; `FT18` USD `714,760.74` / `714,960.74` / `714,975.74`; `FT13` `13` vs `10` furloughs).
  - Misdated / mixed statutory and paragraph references (`FT02`, `FT06`, `FT07`, `FT08` `24.06.20210` & `Section 2(61)` heading vs `2(52)` text, `FT09` `Income Tax Act 1969`, `FT11` `PMLA, 2022` & `14th` vs `20th July 2025`, `FT12` `PW3`/`PW13` & `PW1`/`PW11`, `FT16` `31 Aug` vs `1 Sep`, `FT17` `304-II` vs `302/364`, `FT19`).
- **Verified Engine Failures Requiring V3.6 Fixes:**
  1. **Fake "Missing Pages" (`6/20`: `FT01, FT04, FT05 [CRITICAL not_fit], FT11, FT15, FT17`):** Confused original court `"Page X of Y"` footers inside reflowed Indian Kanoon PDFs (`.../31`, `.../119`, etc.) with truncated uploads despite complete signed operative orders.
  2. **Hallucinated / Self-Contradicted Findings (`4` cases):** `FT12 [0]` asserted para 33 cites `"Section 162 of the Evidence Act"` where the source literally reads `"Section 162(1) CrPC"` / `"Section 162 Cr.P.C."` (missed by Pass-2 despite being inside its context window); `FT03 [0]` cited nonexistent dates (`09.04.2012`, `20.04.2012`); `FT19 [1]` called an arrest date contradictory while quoting `"albeit, in another FIR i.e. 191/2023"`; `FT17 [2]` misread Delhi Prison Rules `"Article 72 or Article 161"`.
  3. **Portal Font-Encoding Artifacts (`3` cases: `FT04 [0]`, `FT09 [0,2,3]`, `FT16 [1] CRITICAL not_fit`):** Indian Kanoon Type1 `/F8` byte `\200` extracted as `€` instead of Rupee `₹`, causing fake currency-mismatch findings.
  4. **Over-Severe Verdicts & Rewrite Posture (`0/20` `fit_to_use`):** Valid signed HC judgments were labeled `fit_with_changes` or `not_fit` with `fix_type="replace"` instructions to rewrite judicial holdings (`FT02`, `FT13`, `FT16`, `FT20`).
  5. **Isolated Side Drift (`FT10`):** Emitted `how="assumed"` under an identical neutral prompt where `19/20` returned `not_needed`.

---

## 4. `test10` Live Audit (`v3.6`, 10 Allahabad HC Judgments, `runs/test10_v36/`) & `v3.7` Status

- **Ingestion & Execution (`v3.6`):** `10/10` PDFs parsed (`0` unread pages, `0` warnings, `0` `€`, `0` `\ufffd`); **`10/10` `validate_pass=True`**; **`10/10` `side="not_needed"`**; **`16.98s` median** (`10.61s`–`19.64s`); **`$0.08489` total** (`$0.00849` avg/judgment); `0` fake missing-page findings; `1 fit_to_use`, `8 fit_with_changes`, `1 not_fit` (`T02`); Pass-2 dropped `6` false candidates across `4` cases (`T04, T06, T07, T08, T09`).
- **Remaining Errors Exposed on `test10` & Fixed Offline in `v3.7` (No Live Re-Run):**
  - `T08 [2], T09 [2], T10 [0]`: Flagged archived September 2023 compliance windows as `1,155+` days overdue (`important`).
  - `T09 [0]`: Misread father-in-law's daughter (`Applicant 4`) and cited nonexistent NOIDA facts on page 3; `T04`/`T09` summaries retained dropped/transition chatter.
  - `T03 [1]`: Attached *National Seeds Corp* (`J-48ea852ada`) to *Paramjeet Singh Patheja* via footnote match; `8/29` decided-judgment findings still used `fix_type="replace"` because Pass-2 lacked `"fix_type"`/`"authorities"` in `revise`.
  - **V3.7 Fixes Built & Offline-Verified (`$0.00` live spend):** Updated `prompts.py`, `tools.py`, and `__init__.py` with `TITLE=` snippet labeling, `fix_type`/`authorities` in Pass-2 `revise`, historical-order deadline guards, caption/family tracing, and Pass-2 `summary`/`verdict` sync.

---

## 5. `test8` Live Audit (`v3.7`, 8 Allahabad HC Judgments, `runs/test8_v37/`) & `v3.8` Status

- **Ingestion & Execution (`v3.7`):** `8/8` PDFs parsed (`0` unread pages, `0` warnings, `0` `€`, `0` `\ufffd`); **`8/8` `validate_pass=True`**; **`8/8` `side="not_needed"`**; **`8.43s` median** (`5.40s`–`11.19s`); **`$0.02765` total** (`$0.00346` avg/judgment); **`7/8` `fit_to_use` (`E02`–`E08`)**, **`1/8` `fit_with_changes` (`E01`)**, `0` `not_fit`; `0` fake missing pages, `0` overdue 2023 compliance alerts, `0` misbound handles, `0` `fix_type="replace"` edits; Pass-2 cleanly dropped 2 trivial citation/spacing nitpicks on `E03` and recalibrated it to `fit_to_use`.
- **Single False Alarm Fixed Offline in `v3.8` (`$0.00` live spend, no live re-run):** `E01` (*C/M Smt. Shivkali Devi...*) converted an intentional procedural disposal (permitting G.O. dated `26.09.2023` applications, 5-month decision direction, policy challenge left open, G.O. not annexed) into `3` non-defect `action` findings (`fit_with_changes`). Added Pass-1 + Pass-2 procedural-disposal / unannexed-policy guard in `prompts.py` (`PROMPT_VERSION = "v3.8"`).

---

## 6. `test9` Live Audit (`v3.8`, 9 Mixed SC & HC Judgments, `runs/test9_v38/`) & `v3.9`–`v3.12` Evolution

- **Ingestion & Execution (`v3.8` on `..\test9`):** `9/9` PDFs parsed (`0` unread pages, `0` warnings, `0` `€`, `0` `\ufffd`); **`9/9` `validate_pass=True`**; **`9/9` `side="not_needed"`**; **`8/9` `fit_to_use` (`N02`–`N09`)** and `1/9` `fit_with_changes` (`N01` — caught real `30.1.2026` incident year error, header `29.8.2023 / 4.9.2023`, and para `63/64` date conflict); **`5.86s` median** (`3.66s`–`18.54s`, 68p *Celir LLP* in `16.90s`); **`$0.05068` total (`$0.00563` / ~`₹0.48` mean)**. Honest minor flaws surfaced: `N02` mislabeled `paragraph 90(g)` on page `61` as `"paragraph 61(f)"`, and `N01` attached an adjacent-paragraph quote on rank 2 plus a discretionary `"good conduct"` concurrency critique on rank 3.
- **`v3.9` (`runs/v3_9_dev/`) & `v3.10` (`runs/v3_10_dev/`) Dev-20 Diagnostic Runs:**
  - `v3.9` expanded audit lenses (POCSO mandatory duty, O.8 R.5 reply completeness, Companies Act `s.2(85)` / `s.29(1A)`, finality blanks, `page` vs `paragraph` precision), raising Dev-20 recall **`44.66% -> 52.75%`** (`84/166` full, `$0.24357`, `22.98s` median), but increased speculative/placeholder traps (`7 -> 14`) and dropped `D25` `kind` (`19/20`).
  - `v3.10` tightened trap rules and fixed `D25` (`law_only`), slashing traps back **`14 -> 7` (`3` genuine)** (`$0.23786`, `23.07s` median), but negative Pass-1 prohibitions and Pass-2 single-window context drops (`Clause 9.5 vs Article 15`, `para 4 vs para 15`) lowered Dev-20 recall to `45.95%` (`73/166`).
- **`v3.12` Structural Architecture Upgrade & Blind Validation (`runs/v3_12_dev/`, `runs/v3_12_holdout/`):**
  - Added `compare_quote` -> `compare_context` dual-passage resolution (`_extract_compare_context` in `postprocess.py`), extracted shared `_resolve_pdf_page`, and eliminated self-contradictory negative prohibitions in Pass-1 (`SYSTEM_PROMPT` streamlined from `13,741` -> `11,322` chars; Pass-2 retains trap/speculation pruning with explicit cross-paragraph protection).
  - **Dev-20 (`runs/v3_12_dev/`):** `20/20` valid, **`20/20` `review_kind`**, **`19/20` `side`**, `47.57%` weighted recall (`74/166` full), `10` traps, **`25.77s` median (`35.13s` max)**, `$0.24702` total (`$0.01235` / `₹1.05`).
  - **Blind Holdout-10 (`runs/v3_12_holdout/`):** `10/10` valid, `8/10` `review_kind`, `8/10` `side`, **`61.24%` weighted recall (`41/69` full)**, `9` traps, **`25.69s` median (`61.00s` max)**, `$0.11614` total (`$0.01161` / `₹0.99`). Combined `D01`–`D30` `v3.12`: **`115/235` (`48.94%`) full planted matches (`51.60%` weighted)**, up from `108/235` in V2 & `v3.5`.
