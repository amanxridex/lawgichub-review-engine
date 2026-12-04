# Benchmark Report — Offline Verification (`runs/v4_offline`) & Baseline Comparison (`runs/v3_full`)

**Branch:** `feature/deterministic-legal-review-v2`  
**Engine Mode:** Code-First Deterministic Engine (`NullAIProvider`, `0` OpenRouter calls) vs. Historical Live Baseline (`runs/v3_full`, `openai/gpt-5.6-luna`)  
**Dataset:** `cases/D01` – `cases/D30` (`30` cases, `235` planted findings)

> **Reporting Integrity Note:** `runs/v3_full` reflects the historical pre-refactor live OpenRouter run. `runs/v4_offline` (stored locally in git-ignored `runs/v4_offline/`) and `Offline Replay` below were measured **100% offline** after the final code edit on `feature/deterministic-legal-review-v2` using `tests/benchmark_offline.py` and `tests/score_runs.py`. Live OpenRouter evaluation with the upgraded engine has intentionally not been executed in this phase.

---

## 1. Architectural Benchmark Summary

| Metric | Historical v1 (`runs/final`) | Historical Live `runs/v3_full` | **Code-First Offline `runs/v4_offline` (`0` LLM calls)** | **Offline Merger + Calibrator Replay over `v3_full`** |
|---|---|---|---|---|
| **Format pass (`trial_kit.validate`)** | `29/30` | `30/30` (`100%`) | **`30/30` (`100%`)** | **`30/30` (`100%`)** |
| **`review_kind` accuracy** | `28/30` | `30/30` (`100%`) | **`30/30` (`100%`)** | `30/30` (`100%`) |
| **`handoff` accuracy** | `25/30` | `30/30` (`100%`) | **`29/30` (`96.7%`)** | `30/30` (`100%`) |
| **Side posture accuracy (vs. `key.json`)** | — | `~14/30` (`assumed` / spurious side errors) | **`28/30` (`93.3%`)** | **`27/30` (`90.0%`)** |
| **CEO 6-Case Named Regression** | — | `4/6` (`D02` s.275 & `D12` Art. 116 missed) | **`6/6` (`100%`, `3x` repeatable)** | **`6/6` (`100%`)** |
| **Planted findings matched** | `112/235` | `123/235` | **`15/235` (pure Python core)** | **`126/235` (`+3` fatal bars recovered)** |
| **Traps hit (false positives)** | `18` | `15` | **`0` (`0.0`/case across `30` cases)** | `15` (un-rerun raw AI findings) |
| **Severity exact match (vs. `key.json`)** | — | `68/123` (`55.3%`; `47` promo / `27`->crit; `8` demo / `6` crit->imp) | **`15/15` (`100%`; `0` promo / `0` demo)** | **`90/126` (`71.4%`; `30` promo / `12`->crit; `6` demo / `4` crit->imp)** |
| **Mean / Max Latency** | `18.8s` / `30.9s` | `46.4s` / `87.4s` | **`0.77s` / `5.26s`** | `N/A` (offline post-process) |
| **Model Spend** | `$0.0817` | `$0.4235` (recorded) | **`$0.00`** | `N/A` |

---

## 2. CEO 6-Case Named Regression & Repeatability (`3` Runs Each Offline)

| Case | Target Defect Category | Statutory / Rule Basis | `v3_full` (Historical) | **`v4_offline` (`3/3` Runs)** | Traps (`3` Runs) | Exact Severity |
|---|---|---|---|---|---|---|
| `D01` | Sworn bail declaration contradiction | Internal consistency | Found (`P1`) | **Found (`P1`, `3/3` identical)** | `0` | `critical` (`exact`) |
| `D02` | Unpleaded penalty limitation bar | `Income-tax Act, 1961 s.275(1)(a)` (`s.536(2)`) | **Missed** | **Found (`P2`, `3/3` identical)** | `0` | `critical` (`exact`) |
| `D09` | Contract/agency worker threshold error | `Social Security Code s.2(26)` & Schedule I | Found (`P7`) | **Found (`P7`, `3/3` identical)** | `0` | `critical` (`exact`) |
| `D12` | Appeal limitation + copy exclusion | `Limitation Act Art. 116(b)` + `s.12` + `s.5` | **Missed** | **Found (`P1`, `3/3` identical)** | `0` | `critical` (`exact`) |
| `D16` | Unanswered substantive paragraphs | `CPC Order VIII Rules 3 & 5` | Found (`P1`) | **Found (`P1`, `3/3` identical)** | `0` | `critical` (`exact`) |
| `D23` | Mandatory child-offence reporting | `POCSO Act, 2012 s.19` & `s.21` | Found (`P1`) | **Found (`P1`, `3/3` identical)** | `0` | `critical` (`exact`) |

---

## 3. Per-Case Pure Offline Deterministic Summary (`runs/v4_offline`)

All `30` cases passed `trial_kit.validate` cleanly (`30/30`), hit **`0` traps**, and achieved `15/15` exact severity match on all deterministically detected defects:

| Case | Valid | `review_kind` | `handoff` | Side (`how`) | Lookups | Det. Findings | Planted Matched | Traps |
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
| `D19` | `fits` | OK | OK | `from_document` | 4 | 0 | `0/8` | 0 |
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
