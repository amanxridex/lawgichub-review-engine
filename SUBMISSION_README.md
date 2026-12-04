# LawgicHub Review Engine — Package & Verification Guide

Place or extract these files at the **LawgicHub project kit root** (alongside `trial_kit/`, `cases/`, `example/`, and `data/`).

## 1. Run Offline Unit & Hardening Tests (`106` tests, zero network calls)
```bash
python3.11 -m unittest discover -s tests -v
# Or run Round 3 / 3.1 / 3.2 / Round 4 suites standalone (14 + 13 + 11 + 9 tests):
python3.11 -m unittest tests.test_round3_authority tests.test_round3_1_transitions tests.test_round3_2_cross_path tests.test_round4_harness -v
```

## 2. Run Offline Code-First Benchmark & Round 4 Harness Verification (`0` LLM calls)
Requires local `cases/` and `data/extract.sqlite` (writes into git-ignored folders without overwriting historical `runs/v3_full/` or synthetic `runs/r4_offline_sample/`):
```bash
python3.11 tests/benchmark_offline.py
python3.11 tests/score_runs.py runs/v4_offline
python3.11 -m review_component.benchmark_r4 --cases-dir cases --mode deterministic_only --out runs --run-id r4_det_check
python3.11 tests/generate_r4_offline_samples.py
```

## 3. Optional Live OpenRouter Run (writes to a new folder; preserves `runs/v3_full`)
```bash
export OPENROUTER_API_KEY=...
export OPENROUTER_BASE_URL=https://openrouter.ai/api/v1
python3.11 -m trial_kit.run_case cases --out runs/reviewer_live_run
python3.11 tests/score_runs.py runs/reviewer_live_run
```

## 4. Optional Local Inspector GUI
```bash
python3.11 gui_server.py
# Open http://127.0.0.1:8765
```
