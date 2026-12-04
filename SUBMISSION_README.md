# Project DRE — Deterministic & Hybrid Legal Document Review Engine

**Project DRE** is a code-first, AI-second Indian legal document review engine with a browser GUI (`gui_server.py`) and a structured verification pipeline (`review_component/`).

Place or extract these files at the project root alongside `trial_kit/`, `cases/`, `example/`, and `data/`.

---

## 1. What Project DRE Does

Project DRE follows a strict four-stage architecture:

**CODE FIRST → AI SECOND → LEGAL LOOKUPS → INDEPENDENT VERIFIER**

### Core Engine Capabilities (`review_component/`)
- **Document Ingestion & PDF Page Preservation (`review_component/ingestion.py`):**
  - Parses digital `.pdf` files into explicit 1-based `=== Page N ===` page markers (plus incremental PDF revision & text positioning recovery), `.docx` files (OOXML paragraphs and tables), `.txt`, and `.md`.
  - **Honest OCR Disclosure:** Local execution does not bundle Tesseract/Poppler OCR. Scanned image-only PDFs or unreadable pages are explicitly flagged (`=== Page N: NOT READ (...) ===`) and surfaced in **Text Coverage** rather than skipped silently.
- **Document Classification & Side Posture (`review_component/extractors.py`, `review_component/side.py`):**
  - Distinguishes court judgments and decided orders from client pleadings, contracts, writ petitions, and notices.
  - Infers client side posture when stated or structurally indicated, and defaults decided judgments/orders to neutral (`how="not_needed"`) unless a reviewing side is requested.
- **Deterministic Forensics & Limitation Engine (`review_component/prechecks.py`, `review_component/limitation.py`, `review_component/rule_engine.py`):**
  - Computes statutory limitation dates and timelines (e.g., Limitation Act articles, CrPC/BNSS cutoffs, Income-tax Act timelines), internal date contradictions, duration/sum arithmetic mismatches, repeated sentences, and unanswered paragraphs in Python before any LLM call runs.
- **Local Authority Lookup (`review_component/prefetch.py`, `review_component/authority.py`):**
  - Verifies referenced statutory sections and case handles against `data/extract.sqlite`. Unverified legal references are marked `[unverified: ...]` rather than fabricated or treated as verified.
- **Hybrid / AI Legal Reasoning + Quality Critic (`review_component/prompts.py`, `review_component/__init__.py`):**
  - Extracts structured `findings[]` (`critical`, `important`, `minor`) paired with verbatim source quotes, verified PDF page numbers, legal significance (`why_it_matters`), and actionable fixes.
  - Populates structured `section_analysis` (jurisdiction & maintainability, chronology/delay/limitation, procedural compliance, constitutional & statutory provisions, legal ratio decidendi, and precedential risk assessment).
  - Runs a Pass-2 Critic (`CRITIC_SYSTEM_PROMPT`) to prune false alarms, preserve statutory/constitutional doctrines, and calibrate severities.
- **Post-Processing & Truthful Verdict Gating (`review_component/postprocess.py`, `review_component/status.py`, `trial_kit/validate.py`):**
  - Repairs quotes to exact source substrings, verifies PDF page numbers via `_find_pdf_page`, reconciles free-text summary page mentions via `_reconcile_summary_page_refs`, deduplicates and ranks findings, and tracks 9 scope dimensions (`ingestion`, `text_extraction`, `ocr`, `classification`, `calculations`, `deterministic_rules`, `ai_review`, `authority_verification`, `verdict_gating`).
  - Never reports `fit_to_use` or false clearance when pages are unreadable, document types are unsupported (`unsupported_document_type`), or substantive review did not complete (`parsed_only`, `partially_reviewed`, `review_incomplete`).

---

## 2. How to Run the GUI Interface

### Prerequisites
- Python **3.11+** (or the project `.venv` environment on Windows).
- Local `data/extract.sqlite` present at the repository root.

### Start the Local GUI Server
Run from the repository root directory:

**Windows (PowerShell):**
```powershell
.\.venv\Scripts\python.exe gui_server.py
```

**Linux / macOS:**
```bash
python3.11 gui_server.py
```

By default, the server starts on:
- **Main Review UI:** `http://127.0.0.1:8765/`
- **Benchmark Inspector:** `http://127.0.0.1:8765/inspector`
- **Custom Port:** Set `PORT` before launch (e.g., `$env:PORT = "9000"`).

### Using the GUI Workflow
1. Open `http://127.0.0.1:8765/` in your browser.
2. Select a review focus (`Full review`, `Legal accuracy`, `Drafting & clarity`, or `Client-side risks`).
3. Click **Attach the document** (`.pdf`, `.docx`, `.txt`, `.md`) — picking a file starts the review automatically.
   - To pass custom instructions, party perspective (`Auto`, `Neutral / Court Order`, or specific party name), review mode (`deterministic_only`, `hybrid`, `ai_only`), or reply language, click *"Or type its details using the chat input below."* to toggle the input composer.
4. Inspect the user-facing structured output:
   - **Final Summary and Recommendation** (operative outcome, side posture, scope notices)
   - 7 collapsible legal sections (**Jurisdiction & Maintainability**, **Limitation**, **Procedural Compliance**, **Statutory Provisions**, **Legal Review and Compliance**, **Risk Assessment**, **Grammar and Language Review**) with expandable verbatim quotes & page citations.
5. Click **Backend Reasoning** at the top right to open the inspection modal showing:
   - Engine Classification, Side Posture & **9-Dimension Truthful Review Scope**
   - **Deterministic Calculations & Python Pre-Checks**
   - **Raw Deterministic vs. AI vs. Merged Findings** (with suppression/duplication audit)
   - **Legal Authority Verification & Handles Checked**
   - **Page-by-Page Text Coverage** and **Execution Telemetry** (model, tokens, latency, USD cost)
6. Click **Export JSON** to download the full structured review payload. Reloading the tab preserves the active review result via `?review_id=...` / `sessionStorage`.

---

## 3. OpenRouter API Key Configuration (Never Committed to Git)

External OpenRouter calls are **disabled by default** (`deterministic_only` mode, `$0.00` cost). **Never commit API keys or `.env` files to Git.** `.gitignore` explicitly blocks `.env`, `.env.*`, `*.key`, and `*.pem`.

### Option A — `.env` File at Project Root (Recommended for GUI)
Create a local git-ignored `.env` file alongside `gui_server.py`:

```dotenv
OPENROUTER_API_KEY=sk-or-v1-your-actual-openrouter-key-here
```

When `gui_server.py` starts via `main()`, `_load_dotenv_if_present()` automatically loads `.env` values into `os.environ` using `os.environ.setdefault(...)`. When `OPENROUTER_API_KEY` is detected on `/api/health`, the GUI automatically runs reviews in **Hybrid mode** (`openai/gpt-5.6-luna` via Amazon Bedrock, low/adaptive reasoning effort) in the background without exposing the key in the browser.

### Option B — Shell Environment Variable
Set the key in your terminal session before starting `gui_server.py` or running CLI benchmarks:

**Windows (PowerShell):**
```powershell
$env:OPENROUTER_API_KEY = "sk-or-v1-your-actual-openrouter-key-here"
.\.venv\Scripts\python.exe gui_server.py
```

**Linux / macOS:**
```bash
export OPENROUTER_API_KEY="sk-or-v1-your-actual-openrouter-key-here"
python3.11 gui_server.py
```

### Exact Code Locations Controlling Key, Model, Provider & Budget
1. **`gui_server.py`:**
   - `_load_dotenv_if_present()` & `main()`: loads git-ignored `.env` into `os.environ` on server startup.
   - `create_handler()` (`/api/health`): reports `api_key_configured` (`bool(os.environ.get("OPENROUTER_API_KEY", ""))`), `default_model_id` (`"openai/gpt-5.6-luna"`), `default_provider` (`"amazon-bedrock"`), and `default_reasoning_effort` (`"low"`).
   - `_execute_review_request()`: enforces `live_confirmed`, `OPENROUTER_API_KEY`, positive `max_budget_usd`, `validate_model_id`, and `resolve_verified_model` before invoking any external model.
2. **`review_component/llm.py`:**
   - `DEFAULT_MODEL = "openai/gpt-5.6-luna"` and `DEFAULT_BASE_URL = "https://openrouter.ai/api/v1"`.
   - `chat_completion()`: reads `os.environ.get("OPENROUTER_API_KEY")` (and optional `OPENROUTER_BASE_URL`), sends `"reasoning": {"effort": reasoning_effort}` and `"provider": {"order": ["amazon-bedrock"], "allow_fallbacks": True, "data_collection": "deny"}`, and redacts keys from any error output.
3. **`review_component/__init__.py`:**
   - `_choose_reasoning_effort()`: uses `"low"` effort for standard inputs and automatically scales to `"medium"` for multi-document or >25,000-char bundles.
4. **`review_component/budget.py`:**
   - `BudgetGuard` & `ModelPricing`: validates verified `/models` pricing and blocks requests exceeding the configured USD cap (`max_budget_usd`).
5. **`gui_static/index.html`:**
   - `loadHealth()` checks `/api/health` (`data.api_key_configured`) and switches `#modeSelect` to `"hybrid"`, pre-fills `#modelIdInput` (`openai/gpt-5.6-luna`), and arms `liveConfirmCheckbox` when a server key is configured; `#budgetCapInput` defaults to `0.50` USD.

---

## 4. Offline Verification & Benchmark Suites (`$0.00` External Spend)

### Run Full Unit & Integration Tests
```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

### Run Offline Code-First Benchmark & Round 4 Harness Checks
Requires local `cases/` and `data/extract.sqlite` (writes to git-ignored output directories without modifying historical baselines):
```powershell
.\.venv\Scripts\python.exe tests/benchmark_offline.py
.\.venv\Scripts\python.exe tests/score_runs.py runs/v4_offline
.\.venv\Scripts\python.exe -m review_component.benchmark_r4 --cases-dir cases --mode deterministic_only --out runs --run-id r4_det_check
```

### Approved Live OpenRouter CLI Run (Optional)
```powershell
$env:OPENROUTER_API_KEY = "sk-or-v1-..."
.\.venv\Scripts\python.exe -m review_component.benchmark_r4 --cases-dir cases --mode hybrid --model openai/gpt-5.6-luna --max-budget-usd 0.50 --live-approved --out runs
.\.venv\Scripts\python.exe tests/score_runs.py runs/<run_id>/hybrid/repeat_1
```
