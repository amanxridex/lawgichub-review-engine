# Project DRE — Model-Led Legal Document Review Engine (V3 — `v3.12`)

**Project DRE** is an Indian legal document review engine with a browser GUI (`gui_server.py`) and a V3 model-led, tool-verified review pipeline (`review_component/`).

Place or extract these files at the project root alongside `trial_kit/`, `cases/`, `example/`, and `data/`.

---

## 1. What Project DRE Does

Project DRE V3 obeys two core design rules:
- **Rule 1 (Model Decides Meaning):** Code never uses keyword matching or regex heuristics to infer document kind, client side, legal applicability, or defect meaning.
- **Rule 2 (Code Only Verifies & Calculates):** Python verifies quotes, PDF page numbers, SQLite authority handles, output schema, execution time, and USD cost, while giving the model general deterministic tools for date arithmetic, number arithmetic, and statutory/case lookups without adding or overriding findings.

**INGESTION → PASS-1 MODEL + TOOLS → LOCALIZED PASS-2 VERIFIER → CODE VERIFICATION**

### Core Engine Capabilities (`review_component/`)
- **Document Ingestion & PDF Page Preservation (`review_component/ingestion.py`):**
  - Parses digital `.pdf` files into explicit 1-based `=== Page N ===` page markers (handling cross-reference streams, `/ObjStm`, `/FlateDecode` streams preserving exact integer `/Length` bytes across trailing `\n`/`\r` boundaries and trying standard zlib before raw `-MAX_WBITS`, `ASCIIHexDecode`/`ASCII85Decode`, `ToUnicode` CMap plus custom Type1 `/Encoding` `/Differences` Adobe Glyph List decoding that avoids decoding unmapped `0x80` glyphs as `€`, nested `/Form` XObjects, and scanned `/Image` XObject detection), plus `.docx` (OOXML paragraphs and tables), `.txt`, and `.md`.
  - **Honest OCR Disclosure:** Local execution does not bundle Tesseract/Poppler OCR. Scanned image-only PDFs or unreadable pages are explicitly flagged (`=== Page N: NOT READ (...) ===`, `ocr_failures`) and surfaced in coverage telemetry rather than skipped silently.
- **Side Posture & Severity Ranking (`review_component/side.py`, `review_component/severity.py`):**
  - Resolves client side posture structurally from `context.case_file.acting_for`, explicit user request instructions (`stated`), or AI-identified document posture (`from_document` / `assumed`), with zero Python regex/keyword overrides.
  - Ranks severity (`critical`, `important`, `minor`) directly from model assignments without Python keyword overrides.
- **Model-Invoked Verified Tools (`review_component/tools.py`):**
  - **`lookup_statute`, `search_statutes`, `lookup_case`, `search_cases`:** Backed by local `data/extract.sqlite` (`_get_section_with_subsection` prevents truncation on long statutory definitions) with `handle_meta` tracking every verified authority handle.
  - **`calculate_date_deadline` (`run_date_deadline_tool`):** Calendar-exact deadline arithmetic across varying month lengths, leap years, and exclusion periods using model-identified dates and statutory limits.
  - **`calculate_numbers` (`run_number_tool`):** Exact arithmetic on figures extracted by the model.
- **Two-Pass Model Review & Localized Verifier (`review_component/prompts.py`, `review_component/__init__.py`):**
  - **Pass-1 (`PROMPT_VERSION = "v3.12"`):** Reviews the document(s), invokes date/number/authority tools as needed (verifying exact `TITLE=` matches on lookup handles, excluding historical archived compliance dates on neutrally reviewed court orders, summarizing intentional procedural disposals without treating unannexed cited G.O.s as order defects, and attaching optional `compare_quote` passages on cross-paragraph/cross-doc conflicts), and produces structured `findings[]` paired with verbatim quotes, page references, statutory/case handles, `why_it_matters`, actionable fixes, and structured `section_analysis`.
  - **Pass-2 Localized Verifier (`hybrid` mode):** Evaluates candidate findings against extracted ±750-char localized document context windows (`preverify_candidates`), resolved `compare_context` second-passage excerpts (`_extract_compare_context`), `doc_heads` (`pages`, `unread_pages`, `tail`), and `TITLE=`-labeled tool evidence; drops hallucinations, expired historical order deadlines, portal-reflow false alarms, encoding glitches, and template blanks while preserving cross-paragraph contradictions; revises `fix_type`/`authorities`/paragraph labels; and re-syncs `side`/`review_kind`/`verdict`/`summary` via `_apply_check_actions`.
- **Post-Processing & Truthful Status (`review_component/postprocess.py`, `review_component/status.py`, `review_component/models.py`, `trial_kit/validate.py`):**
  - Repairs quotes to exact source substrings, verifies PDF page numbers via `_resolve_pdf_page` (without defaulting unfound quotes to page `1`), resolves composite document IDs (`_resolve_doc_id`), strips no-action `"This is correct, but..."` findings (`_is_no_action_fix`), converts unverified handles via `_match_verified_handle` into `[unverified: ...]`, and gates verdicts truthfully (`parsed_only`, `partially_reviewed`, `review_incomplete`, `unsupported_document_type`).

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
   - To pass custom instructions, party perspective, review mode (`deterministic_only` offline `parsed_only` baseline, `hybrid` Pass-1 + Pass-2 verifier, `ai_only` Pass-1 only), or reply language, click the chat composer toggle.
4. Inspect the structured output:
   - **Final Summary and Recommendation** (operative outcome, side posture, scope notices)
   - Collapsible legal sections paired with expandable verbatim quotes & page citations.
5. Click **Backend Reasoning** to inspect:
   - Classification, Side Posture & Truthful Review Scope
   - Verified Tool Invocations & Legal Authority Handles Checked
   - Raw Pass-1 vs. Pass-2 vs. Merged Findings audit
   - Page-by-Page Text Coverage and Execution Telemetry (model, tokens, latency, USD cost)
6. Click **Export JSON** to download the full structured review payload.

---

## 3. OpenRouter API Key Configuration (Never Committed to Git)

External OpenRouter calls are **disabled by default** (`deterministic_only` offline `parsed_only` mode, `$0.00` cost). **Never commit API keys or `.env` files to Git.** `.gitignore` explicitly blocks `.env`, `.env.*`, `*.key`, and `*.pem`.

### Option A — `.env` File at Project Root (Recommended for GUI)
Create a local git-ignored `.env` file alongside `gui_server.py`:

```dotenv
OPENROUTER_API_KEY=<your-openrouter-api-key>
```

When `gui_server.py` starts via `main()`, `_load_dotenv_if_present()` automatically loads `.env` values into `os.environ` using `os.environ.setdefault(...)`. When `OPENROUTER_API_KEY` is detected on `/api/health`, the GUI arms **Hybrid mode** (`openai/gpt-5.6-luna` via Amazon Bedrock, `"low"` reasoning effort) in the background without exposing the key to the browser.

### Option B — Shell Environment Variable
Set the key in your terminal session before starting `gui_server.py` or running CLI benchmarks:

**Windows (PowerShell):**
```powershell
$env:OPENROUTER_API_KEY = "<your-openrouter-api-key>"
.\.venv\Scripts\python.exe gui_server.py
```

**Linux / macOS:**
```bash
export OPENROUTER_API_KEY="<your-openrouter-api-key>"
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
   - `_choose_reasoning_effort()`: returns `"low"` to keep review latency and cost tight.
4. **`review_component/budget.py`:**
   - `BudgetGuard` & `ModelPricing`: validates verified `/models` pricing and blocks requests exceeding the configured USD cap (`max_budget_usd`).
5. **`gui_static/index.html`:**
   - `loadHealth()` checks `/api/health` (`data.api_key_configured`) and arms `#modeSelect` (`"hybrid"`), `#modelIdInput` (`openai/gpt-5.6-luna`), and `liveConfirmCheckbox` when a server key is configured; `#budgetCapInput` defaults to `0.50` USD.

---

## 4. Offline Verification & Benchmark Suites (`$0.00` External Spend)

### Run Full Unit & Integration Tests
```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

### Run V3 Offline Baseline, Synthetic Multi-Mode Sample & Scorer
Requires local `data/extract.sqlite` (and local `cases/` for kit scoring; writes to git-ignored output directories or updates synthetic sample fixtures):
```powershell
.\.venv\Scripts\python.exe tests/benchmark_offline.py
.\.venv\Scripts\python.exe tests/generate_r4_offline_samples.py
.\.venv\Scripts\python.exe tests/grade_v3.py
```

### Run Offline `benchmark_r4` Check (`$0.00`)
```powershell
.\.venv\Scripts\python.exe -m review_component.benchmark_r4 --cases-dir cases --mode deterministic_only --out runs --run-id r4_det_check
```

---

## 5. Latest Release Benchmark Summary (`v3.12`)

- **Offline Unit & Architecture Tests (`unittest discover -s tests`):** **`84/84` passing** (`0` live API calls, `$0.00`).
- **Dev-20 Calibration (`runs/v3_12_dev/`, `openai/gpt-5.6-luna`, `hybrid`):** `20/20` schema valid, **`20/20` `review_kind`**, **`19/20` `side`**, **`47.57%`** weighted planted recall (`74/166` full matches; up from `44.66%` in `v3.5`), `10` traps hit, **`25.77s` median** (`35.13s` max, `0 >90s`), **`$0.01235` (`~₹1.05`) mean cost**.
- **Blind Holdout-10 Verification (`runs/v3_12_holdout/`, executed once after freezing `v3.12`):** `10/10` schema valid, `8/10` `review_kind`, `8/10` `side` (`27/30` combined), **`61.24%`** weighted planted recall (`41/69` full matches; up from `56.59%` / `38/69` in `v3.5`), `9` traps hit, **`25.69s` median** (`61.0s` max, `0 >90s`), **`$0.01161` (`~₹0.99`) mean cost** (`115/235` = `48.94%` combined full matches across all 30 cases, up from `108/235` on V2 & `v3.5`).
- See [BENCHMARK_REPORT.md](BENCHMARK_REPORT.md) and [WRITEUP.md](WRITEUP.md) for the complete `v3.5`–`v3.12` progression and real High Court judgment audits (`FOR-TEST`, `test10`, `test8`, `test9`).
