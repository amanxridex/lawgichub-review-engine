# Fact reader: getting started

Read `BRIEF.md` first, then `FACTS.md`, `FORMAT.md`, `SCORING.md` and `TESTING.md`.

Work inside this folder: your package goes here, and every command below runs from here. Practice files are being
added in batches; pull to get the latest.

## What's here

| Path | What it is |
|---|---|
| `BRIEF.md` | The project: what to build, the rules, the limits, what you send back. |
| `FACTS.md` | What counts as a fact, what does not, importance and sureness. You are marked against it. |
| `FORMAT.md` | The exact inputs and outputs of `read()` and `check()`. |
| `SCORING.md` | How results are marked. |
| `TESTING.md` | What to test on beyond the practice files, and how to make test files. |
| `example/EX01/` | One complete file: `file.json` (the input), `sheet.json` (a good result) and `key.json` (its answer key). |
| `example/DX01/` | One complete draft check: `draft.json`, `sheets.json`, `report.json` (a good result) and `key.json`. |
| `files/P01` … | Practice files: `file.json` and `key.json`. |
| `drafts/D01` … | Practice drafts: `draft.json`, `sheets.json` (the answer-key sheets of the files it was written from) and `key.json` (what was planted). They are built to test the check, one fact per line in a different spelling, not as examples of good drafting. |
| `trial_kit/` | `validate.py` (the format checker), `run_case.py` (the runner), `score.py` (the scorer), and their helpers. Standard library only. |
| `FAQ.md` | Answers to questions, added as they come. |
| `requirements.txt` | Empty to start: list your package's dependencies here, pinned. |

## Set up

```bash
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
export OPENROUTER_API_KEY=...          # your OpenRouter key
export OPENROUTER_BASE_URL=https://openrouter.ai/api/v1
```

Put your package in this folder, next to `trial_kit/`, as `fact_reader/` with `read(file)` and `check(draft, sheets)`.

## Run and mark

```bash
python -m trial_kit.validate read  example/EX01/file.json example/EX01/sheet.json
python -m trial_kit.validate check example/DX01 example/DX01/report.json

python -m trial_kit.run_case read  files  --out runs/v1
python -m trial_kit.score    read  runs/v1 files

python -m trial_kit.run_case check drafts --out runs/v1
python -m trial_kit.score    check runs/v1 drafts
```

Hold some practice files aside: tune on the rest, and report the held-aside scores separately. Then test on your own
files (`TESTING.md`).
