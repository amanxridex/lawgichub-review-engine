# LawgicHub Review Component — Submission Package

Extract this archive **over the LawgicHub project kit root** (alongside `trial_kit/`, `cases/`, `example/`, and `data/`).

## Verify Offline Tests & Score Included Run
```bash
python3.11 -m unittest discover -s tests -v
python3.11 tests/score_runs.py runs/v3_full
```

## Optional Live Run (writes to a new folder; keeps `runs/v3_full` intact)
```bash
export OPENROUTER_API_KEY=...
export OPENROUTER_BASE_URL=https://openrouter.ai/api/v1
python3.11 -m trial_kit.run_case cases --out runs/reviewer_run
python3.11 tests/score_runs.py runs/reviewer_run
```

## Optional Local Inspector GUI
```bash
python3.11 gui_server.py
# Open http://127.0.0.1:8765
```
