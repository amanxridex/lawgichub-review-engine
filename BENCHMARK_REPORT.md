# Benchmark Report — Project DRE V3 (`v3.5`)

**Model (Live Runs):** `openai/gpt-5.6-luna` via OpenRouter (`amazon-bedrock`, `"low"` reasoning effort)  
**Evaluation Modes Tracked:** Offline Unit & Synthetic Suite (`$0.00`), 20-Case Dev Calibration (`runs/v3_dev_v5`), Single 10-Case Sealed Blind Holdout (`runs/v3_holdout_final`), Historical V1 Reference (`runs/v3_full`), and 20 Unseen Real High Court Judgment PDFs (`runs/for_test_v3`)

> **Methodology Integrity Note:**
> - **Blind Holdout Discipline:** `HOLDOUT_IDS` (10 cases) remained unopened during V3 prompt/architecture iterations on the 20 Dev cases and were executed **once** after freezing `PROMPT_VERSION = "v3.5"`.
> - **Offline vs. Live Separation:** `deterministic_only` (`parsed_only` in V3) and `runs/r4_offline_sample/` use `NullAIProvider`/`MockAIProvider` (`$0.00`) strictly to verify pipeline contracts and mode isolation, and are never counted as live AI accuracy.

---

## 1. Dev-20 vs. Sealed Blind Holdout-10 vs. Historical V1 Reference

| Metric | Historical V1 (`runs/v3_full`, Dev-20 slice) | **V3 `v3.5` Dev-20 (`runs/v3_dev_v5`)** | **V3 `v3.5` Blind Holdout-10 (`runs/v3_holdout_final`)** |
|---|---|---|---|
| **Schema & Quote Validation (`trial_kit.validate`)** | `20/20` (`100%`) | **`20/20` (`100%`)** | **`10/10` (`100%`)** |
| **Document `kind` Accuracy** | `20/20` (`100%`) | **`20/20` (`100%`)** | **`10/10` (`100%`)** |
| **Client `side` Accuracy** | `14/20` (`70.0%`) | **`19/20` (`95.0%`)** | **`9/10` (`90.0%`, `28/30` combined)** |
| **Weighted Planted Recall** | `52.43%` (`162.0 / 309.0`, `83/166` full) | **`44.66%` (`138.0 / 309.0`, `70/166` full)** | **`56.59%` (`73.0 / 129.0`, `38/69` full)** |
| **Traps Hit (False Positives)** | `9` across `20` cases | **`7` across `20` cases (`14/20` zero-trap)** | **`8` across `10` cases** |
| **Unmatched Extra Findings** | `85` | **`83`** | **`46`** |
| **Emitted Findings** | `162` | — | — |
| **Latency (Median / p90 / Max)** | — | **`20.80s` / `33.58s` / `53.05s`** (`3` >30s, `0` >90s) | **`23.52s` / `31.35s` / `34.29s`** (`2` >30s, `0` >90s) |
| **Live Cost (Total / Mean USD / Est. INR)** | — | **`$0.23149` / `$0.01157` (`₹0.98`)** | **`$0.10516` / `$0.01052` (`₹0.89`)** |

*Note on Holdout-10 `side` (`9/10`): On `D03`, the engine identified the exact client party (`Complainant`) with `how="from_document"`, whereas the scoring key expected `how="stated"`.*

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
