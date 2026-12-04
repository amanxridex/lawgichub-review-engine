# Benchmark Report — `runs/v3_full` (30 Practice Cases)

**Model:** `openai/gpt-5.6-luna` (adaptive `low`/`medium` reasoning, Amazon Bedrock preferred via OpenRouter, `temperature=0.0`, 2-pass Critic + `49` verified Indian statutory rules + `14` verified Supreme Court precedent benchmarks)  
**Dataset:** `cases/D01` – `cases/D30` (30 cases)  
*(Note: `runs/v3_full` was recorded before the final post-audit code patch that removed `judgment_rules.py`, wired time-bounded `prefetch.py` + `COMPUTED EVENT TIMELINE`, added `seed: 42`, tightened severity calibration, and added 3-part & PDF-page disclosure checks.)*

---

## 1. Executive Summary (`v1` vs. `v3_full`)

| Metric | Target (`BRIEF.md`) | Historical v1 (`runs/final`, not in zip) | **`runs/v3_full` (Final, in zip)** | Status |
|---|---|---|---|---|
| **Format pass (`trial_kit.validate`)** | `30/30` | `29/30` | **`30/30` (`100%`)** | Pass |
| **`review_kind` accuracy** | — | `28/30` | **`30/30` (`100%`)** | Pass |
| **`handoff` accuracy** | — | `25/30` | **`30/30` (`100%`)** | Pass |
| **Side handling** | — | `24/30` | **`28/30` reviews name a side** (`not_needed` only on `D21`, `D30`) | Updated |
| **Planted problems matched** | — | `112/235` | **`123/235`** | Improved (+11) |
| **Traps hit** | — | `18` | **`15`** (`18/30` cases had 0 traps) | Improved (-3) |
| **Mean / Max latency** | 90% ≤ `90s`, none > `180s` | `18.8s` / `30.9s` | **`46.4s` / `87.4s` (`30/30` ≤ 90s)** | Pass |
| **Total / Avg spend (recorded)** | ≤ `$0.06` / review avg | `$0.0817` (`~$0.0027`) | **`$0.4235` recorded (`~$0.0141` avg; 7 lagged `$0.0`)** | Pass (lower bound) |

---

## 2. Per-Case Results (`runs/v3_full`)

| Case | Format | Time | Spend | Lookups | `review_kind` | `handoff` | Planted Matched | Traps Hit |
|---|---|---|---|---|---|---|---|---|
| `D01` | `fits` | 57.0s | $0.0007 | 14 | OK | OK | 5/11 (`P1,P3,P5,P8,P10`) | 3 (`T1,T2,T3`) |
| `D02` | `fits` | 51.5s | $0.0215 | 9 | OK | OK | 7/11 (`P3,P4,P5,P6,P8,P10,P11`) | 2 (`T1,T2`) |
| `D03` | `fits` | 80.6s | $0.0159 | 15 | OK | OK | 5/9 (`P2,P4,P5,P6,P9`) | 1 (`T3`) |
| `D04` | `fits` | 80.6s | $0.0343 | 10 | OK | OK | 6/11 (`P1,P2,P3,P4,P8,P11`) | 0 |
| `D05` | `fits` | 87.4s | $0.0121 | 18 | OK | OK | 6/8 (`P1,P2,P3,P5,P6,P8`) | 0 |
| `D06` | `fits` | 50.9s | $0.0056 | 11 | OK | OK | 7/10 (`P2,P3,P4,P6,P7,P8,P9`) | 1 (`T2`) |
| `D07` | `fits` | 41.6s | $0.0 | 8 | OK | OK | 3/6 (`P2,P3,P5`) | 0 |
| `D08` | `fits` | 50.9s | $0.0 | 14 | OK | OK | 6/10 (`P2,P3,P5,P6,P8,P10`) | 1 (`T4`) |
| `D09` | `fits` | 50.7s | $0.0207 | 26 | OK | OK | 6/10 (`P1,P2,P4,P6,P7,P8`) | 0 |
| `D10` | `fits` | 19.5s | $0.0311 | 4 | OK | OK | 3/5 (`P1,P2,P3`) | 0 |
| `D11` | `fits` | 18.8s | $0.0 | 5 | OK | OK | 1/4 (`P4`) | 0 |
| `D12` | `fits` | 51.7s | $0.0323 | 12 | OK | OK | 5/12 (`P3,P6,P7,P10,P11`) | 1 (`T1`) |
| `D13` | `fits` | 42.7s | $0.0076 | 16 | OK | OK | 2/9 (`P4,P8`) | 0 |
| `D14` | `fits` | 19.6s | $0.0 | 0 | OK | OK | 2/2 (`P1,P2`) | 1 (`T2`) |
| `D15` | `fits` | 31.0s | $0.014 | 4 | OK | OK | 1/5 (`P4`) | 0 |
| `D16` | `fits` | 59.9s | $0.0149 | 24 | OK | OK | 5/8 (`P1,P3,P4,P6,P8`) | 0 |
| `D17` | `fits` | 41.0s | $0.0209 | 6 | OK | OK | 2/5 (`P2,P3`) | 1 (`T1`) |
| `D18` | `fits` | 45.6s | $0.0244 | 19 | OK | OK | 5/11 (`P1,P4,P6,P8,P9`) | 0 |
| `D19` | `fits` | 48.5s | $0.017 | 17 | OK | OK | 4/8 (`P1,P5,P6,P7`) | 0 |
| `D20` | `fits` | 42.8s | $0.0205 | 12 | OK | OK | 3/6 (`P1,P3,P6`) | 0 |
| `D21` | `fits` | 39.8s | $0.0205 | 6 | OK | OK | 4/8 (`P1,P2,P3,P4`) | 0 |
| `D22` | `fits` | 43.1s | $0.0 | 9 | OK | OK | 4/7 (`P1,P2,P3,P4`) | 0 |
| `D23` | `fits` | 49.2s | $0.0183 | 8 | OK | OK | 3/7 (`P5,P6,P7`) | 1 (`T2`) |
| `D24` | `fits` | 44.9s | $0.0 | 11 | OK | OK | 7/8 (`P1,P2,P3,P4,P5,P7,P8`) | 1 (`T2`) |
| `D25` | `fits` | 56.7s | $0.0 | 39 | OK | OK | 9/10 (`P1,P2,P3,P4,P6,P7,P8,P9,P10`) | 0 |
| `D26` | `fits` | 38.3s | $0.0086 | 8 | OK | OK | 3/8 (`P1,P7,P8`) | 0 |
| `D27` | `fits` | 54.0s | $0.0348 | 17 | OK | OK | 4/8 (`P2,P6,P7,P8`) | 1 (`T2`) |
| `D28` | `fits` | 38.4s | $0.0068 | 13 | OK | OK | 2/8 (`P3,P4`) | 0 |
| `D29` | `fits` | 41.9s | $0.0146 | 14 | OK | OK | 3/7 (`P2,P3,P4`) | 1 (`T4`) |
| `D30` | `fits` | 12.6s | $0.0264 | 4 | OK | OK | 0/3 | 0 |
