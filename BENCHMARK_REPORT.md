# Benchmark Report — Round 3 Hardening (`runs/v4_offline`) & Historical Baseline (`runs/v3_full`)

**Branch:** `feature/deterministic-legal-review-v2` (Round 3 Statutory Authority & Version Hardening)  
**Dataset:** `cases/D01` – `cases/D30` (`30` cases, `235` planted defects, `109` trap clauses)

> **Reporting Integrity Note (Strict Metric Separation):**
> - **Fresh Deterministic Only (`runs/v4_offline`):** Freshly executed on Round 2 code with `NullAIProvider` (`0` LLM calls, `$0.00` spend).
> - **Fresh AI-Only & Fresh Merged Hybrid (End-to-End):** **NOT RUN** in Round 2 (no OpenRouter API calls permitted during offline hardening; hybrid merge & AI-failure preservation are verified offline via `MockAIProvider` in unit tests).
> - **Offline Replay Using Historical `runs/v3_full` AI Findings:** Historical pre-refactor OpenRouter AI outputs (`runs/v3_full` on `main`, left untouched) re-evaluated offline through the Round 2 deterministic merger, deduplicator, side resolver, and severity calibrator. This is historical AI replay, **not** fresh AI generation.

---

## 1. Benchmark Comparison by Execution Mode

| Metric (Numerator / Denominator) | Historical Live `runs/v3_full` (Pre-Refactor Baseline) | **Fresh Deterministic Only (`runs/v4_offline`, `0` LLM Calls)** | **Historical `v3_full` Offline Replay (+ Round 2 Merger/Calibrator)** |
|---|---|---|---|
| **Evidence/Quote & Schema Validation (`trial_kit.validate`)** | `30/30` (`100%`) | **`30/30` (`100%`)** | **`30/30` (`100%`)** |
| **`review_kind` / `handoff` accuracy** | `30/30` / `30/30` | **`30/30` / `29/30`** | `30/30` / `30/30` |
| **Side posture accuracy (vs. `key.json`)** | — (`~14/30` rough) | **`28/30` (`93.3%`)** | **`27/30` (`90.0%`)** |
| **CEO 6-Case Named Regression** | `4/6` (`D02` s.275 & `D12` Art. 116 missed) | **`6/6` (`100%`, `3x` repeatable)** | **`6/6` (`100%`)** |
| **Emitted Findings / Provenance** | `~237` (AI only) | **`16` (`16` `deterministic`)** | **`240` (`8` `both`, `8` `deterministic`, `224` `ai`)** |
| **Recall vs. Planted (`matched / total_planted`)** | `123/235` (`52.3%`) | **`15/235` (`6.4%`, deterministic core)** | **`126/235` (`53.6%`, `+3` fatal bars recovered)** |
| **Precision vs. Planted (`matched / emitted`)** | `123/~237` | **`15/16` (`93.8%`)** | **`126/240` (`52.5%`)** |
| **False-Positive Trap Rate (`traps_hit / total_traps`)** | `15/109` (`13.8%`) | **`0/109` (`0.00%`)** | `15/109` (`13.8%`, historical un-rerun AI) |
| **Authority Handle Validity (`valid / emitted_refs`)** | `100%` | **`18/18` (`100.0%`)** | **`225/225` (`100.0%`)** |
| **Severity Exact Match (`exact / matched`)** | `68/123` (`55.3%`; `47` promo / `27`->crit; `8` demo / `6` crit->imp) | **`15/15` (`100.0%`; `0` promo / `0` demo)** | **`90/126` (`71.4%`; `30` promo / `12`->crit; `6` demo / `4` crit->imp)** |
| **Runtime (Mean / Max)** | `46.4s` / `87.4s` | **`526.69 ms` (`0.53s`) / `3,520.25 ms` (`3.52s`)** | `N/A` (offline post-process) |
| **AI Spend / DB Lookups** | `$0.4235` recorded | **`$0.00` / `115` SQLite lookups** | `N/A` |

---

## 2. CEO 6-Case Named Regression & `3x` Stability (`tests/benchmark_offline.py`)

| Case | Target Defect Category | Statutory / Rule Basis | Historical `v3_full` | **Fresh `v4_offline` (`3/3` Runs)** | Traps (`3` Runs) | Exact Severity |
|---|---|---|---|---|---|---|
| `D01` | Sworn bail declaration contradiction | Internal consistency | Found (`P1`) | **Found (`P1`, `3/3` identical)** | `0` | `critical` (`exact`) |
| `D02` | Unpleaded penalty limitation bar | `Income-tax Act, 1961 s.275(1)(a)` (`s.536(2)`) | **Missed** | **Found (`P2`, `3/3` identical)** | `0` | `critical` (`exact`) |
| `D09` | Contract/agency worker threshold error | `Social Security Code s.2(26)` & Schedule I | Found (`P7`) | **Found (`P7`, `3/3` identical)** | `0` | `critical` (`exact`) |
| `D12` | Appeal limitation + copy exclusion | `Limitation Act Art. 116(b)` + `s.12` + `s.5` | **Missed** | **Found (`P1`, `3/3` identical)** | `0` | `critical` (`exact`) |
| `D16` | Unanswered substantive paragraphs | `CPC Order VIII Rules 3 & 5` | Found (`P1`) | **Found (`P1`, `3/3` identical)** | `0` | `critical` (`exact`) |
| `D23` | Mandatory child-offence reporting | `POCSO Act, 2012 s.19` & `s.21` | Found (`P1`) | **Found (`P1`, `3/3` identical)** | `0` | `critical` (`exact`) |

---

## 3. Limitation Rule Capability Registry (`review_component/limitation.py`)

| Rule ID | Statutory Source | Capability Status |
|---|---|---|
| `IT_275_1_A` | `Income-tax Act, 1961 s.275(1)(a)` (unappealed assessment) | `implemented_and_tested` |
| `IT_275_1_C` | `Income-tax Act, 1961 s.275(1)(c)` (appealed assessment; appellate order receipt) | `implemented_and_tested` |
| `IT_249_2_B` | `Income-tax Act, 1961 s.249(2)(b)` & `s.249(3)` | `implemented_and_tested` |
| `LIM_ART_116_B` | `Limitation Act, 1963 Art. 116(b)` + `s.12` + `s.5` (Non-HC appeal) | `implemented_and_tested` |
| `LIM_ART_116_A` | `Limitation Act, 1963 Art. 116(a)` + `s.12` + `s.5` (High Court appeal) | `implemented_and_tested` |
| `BNSS_262_1` | `BNSS s.262(1)` (60d discharge from s.230 copy supply) | `implemented_and_tested` |
| `NI_138_142` | `NI Act s.138 proviso (b)` (30d notice from dishonour) | `implemented_and_tested` |
| `ARB_34_3` | `Arbitration Act s.34(3)` (3m + 30d outer extension cap) | `implemented_and_tested` |
| `CPA_69` | `Consumer Protection Act, 2019 s.69` | `metadata_only` |
| `CGST_107` | `CGST Act, 2017 s.107(1)/(4)` | `metadata_only` |
| `CPC_O8_R1` | `CPC Order VIII Rule 1` | `metadata_only` |

---

## 4. Per-Case Fresh Deterministic Results (`runs/v4_offline`)

| Case | Valid | `review_kind` | `handoff` | Side (`how`) | Lookups | Emitted | Planted Matched | Traps |
|---|---|---|---|---|---|---|---|---|
| `D01` | `fits` | OK | OK | `from_document` | 5 | 1 | `1/11` (P1) | 0 |
| `D02` | `fits` | OK | OK | `from_document` | 5 | 2 | `2/11` (P2,P3) | 0 |
| `D03` | `fits` | OK | OK | `stated` | 5 | 0 | `0/9` | 0 |
| `D04` | `fits` | OK | OK | `stated` | 5 | 1 | `1/11` (P1) | 0 |
| `D05` | `fits` | OK | OK | `from_document` | 5 | 1 | `0/8` | 0 |
| `D06` | `fits` | OK | OK | `stated` | 5 | 0 | `0/10` | 0 |
| `D07` | `fits` | OK | OK | `from_document` | 1 | 0 | `0/6` | 0 |
| `D08` | `fits` | OK | OK | `from_document` | 5 | 0 | `0/10` | 0 |
| `D09` | `fits` | OK | OK | `from_document` | 6 | 1 | `1/10` (P7) | 0 |
| `D10` | `fits` | OK | OK | `from_document` | 4 | 0 | `0/5` | 0 |
| `D11` | `fits` | OK | OK | `from_document` | 1 | 0 | `0/4` | 0 |
| `D12` | `fits` | OK | OK | `stated` | 5 | 1 | `1/12` (P1) | 0 |
| `D13` | `fits` | OK | OK | `from_document` | 5 | 0 | `0/9` | 0 |
| `D14` | `fits` | OK | OK | `assumed` | 1 | 0 | `0/2` | 0 |
| `D15` | `fits` | OK | OK | `from_document` | 0 | 0 | `0/5` | 0 |
| `D16` | `fits` | OK | OK | `from_document` | 6 | 1 | `1/8` (P1) | 0 |
| `D17` | `fits` | OK | OK | `not_needed` | 1 | 0 | `0/5` | 0 |
| `D18` | `fits` | OK | OK | `from_document` | 5 | 1 | `1/11` (P1) | 0 |
| `D19` | `fits` | OK | OK | `from_document` | 5 | 0 | `0/8` | 0 |
| `D20` | `fits` | OK | OK | `from_document` | 4 | 1 | `1/6` (P1) | 0 |
| `D21` | `fits` | OK | OK | `not_needed` | 6 | 1 | `1/8` (P1) | 0 |
| `D22` | `fits` | OK | OK | `stated` | 2 | 0 | `0/7` | 0 |
| `D23` | `fits` | OK | OK | `from_document` | 4 | 1 | `1/7` (P1) | 0 |
| `D24` | `fits` | OK | OK | `from_document` | 5 | 0 | `0/8` | 0 |
| `D25` | `fits` | OK | OK | `from_document` | 5 | 2 | `2/10` (P1,P7) | 0 |
| `D26` | `fits` | OK | OK | `from_document` | 5 | 0 | `0/8` | 0 |
| `D27` | `fits` | OK | OK | `stated` | 4 | 0 | `0/8` | 0 |
| `D28` | `fits` | OK | MISS | `from_document` | 5 | 1 | `1/8` (P4) | 0 |
| `D29` | `fits` | OK | OK | `not_needed` | 6 | 1 | `1/7` (P2) | 0 |
| `D30` | `fits` | OK | OK | `not_needed` | 1 | 0 | `0/3` | 0 |
