# Project 2 — End-to-End Fact Reader & Deterministic Draft Check (`fact_reader`)

Implementation package: [`fact_reader/`](fact_reader/__init__.py) (Python 3.11 standard library only; zero external dependencies in [`requirements.txt`](requirements.txt)).

---

## 1. Architecture Overview

### Part 1 — End-to-End Reader (`fact_reader.read`)
Modules: [`reader.py`](fact_reader/reader.py), [`reader_helpers.py`](fact_reader/reader_helpers.py), [`prompts.py`](fact_reader/prompts.py), [`llm.py`](fact_reader/llm.py).

- **Long-File Handling (No Truncation):** Documents with `=== Page N ===` markers are grouped by readable pages (excluding `NOT READ` / empty pages) into parallel batches using 3-tier sizing (`2,300 words / 7 pages` for short/medium files, `4,200 words / 12 pages` above 45p/18k words, and `7,500 words / 22 pages` above 120p/40k words) and executed concurrently via `ThreadPoolExecutor` (max 8 workers) inside a `255s` soft budget (`< 300s` runner kill limit). Unpaginated inputs (`pages: null`) split on paragraph boundaries while keeping `page: null`.
- **Messy Scans & `NOT READ` Discipline:** `split_file_pages` tracks explicit `NOT READ` headers and empty scan pages into `unreadable_pages`. If an entire file is empty or unreadable, or if model calls fail cleanly (HTTP errors/timeouts), `read()` never crashes and returns a schema-valid object with `could_not_read` populated.
- **Zero-Hallucination & Digit Verification (`invented == 0`, `wrong == 0`):** Every model-returned fact passes through `FastTextVerifier` (`reader_helpers.py`), which aligns squashed text back to character offsets in the source page to verify and repair verbatim `quote` (4–300 chars) and `value` inside `quote`, assigns `page` / `other_pages` deterministically via `pages_of_quote`, validates ISO dates (`quote_dates_set`) and amounts (`quote_amounts_set`, plus Indian word-number expressions including `half`/`quarter` scales), trims distracting adjacent numbers/years via `candidate_tight_pairs` so adjacent codes or 4-digit years do not break digit/amount verification, enforces `_number_digits_wrong` digit-cluster checks matching `trial_kit/score.py`, and drops non-facts (bare PIN codes, email strings, routine form labels, non-evidence phone numbers).
- **Tables & Cross-Document Contradictions:** Schedules, computations, timelines, and ballot tallies are collected into `tables` (capped `<= 1,000` rows total). Context-aware deduplication merges repeated mentions only when `words_cover` agrees (keeping two events on the same date or conflicting values separate). A global Stage 2 synthesis pass (`SYNTHESIS_SYSTEM_PROMPT`) over the compact fact index links distant contradictions (`conflicts[].facts`), refines `what_it_is` and `critical_ids`, and preserves conflict-linked facts when enforcing the `400`-fact cap.
- **Sureness Calibration & Importance:** Model `sure` scores target the three checked buckets (`90–100 >= 90%`, `80–89 >= 75%`, `50–79 >= 45%`), and deterministic post-processing caps certainty (`<= 75`) when `[illegible]` / `???` scan markers or quote repairs occur and sets `doubt`. Prompts instruct descriptive `about` strings (`ABOUT_MIN >= 0.15`) and high signal-to-noise precision (`noise <= 0.50`).
- **Model & Privacy Configuration:** Configured via OpenRouter (`openai/gpt-5.6-luna`, `"reasoning": {"effort": "low"}`, `"provider": {"order": ["amazon-bedrock", "azure", "openai"], "allow_fallbacks": True, "data_collection": "deny"}`). Zero examples, names, numbers, or phrases from practice files appear anywhere in code or prompts.

### Part 2 — Deterministic Draft Check (`fact_reader.check`)
Modules: [`checker.py`](fact_reader/checker.py), [`normalise.py`](fact_reader/normalise.py).

- **100% Pure Python 3.11 Code (Zero AI Calls):** Produces byte-identical reports on repeat calls (`checked.seconds = 0.0`).
- **Spelling & Script Matching (`present`):** Normalizes English/Devanagari numerals (`०–९`), Hindi/Marathi transliterated months & names (`phonetic_name_key`), English/Hindi number-words (`Rs.` prefix dots & `half`/`quarter`/trailing-word handling), `YYYY/MM/DD` & ISO dates at sentence periods, `of <Month>` word dates, Indian lakh/crore/rate scales (`per month` vs `per annum` & foreign currency decimals), 45+ Indian statutes (`u/ss.`/`S.`/`Art.`/`Order Rule`, Act-first syntax, bare Constitutional `Article N`, comma-separated `Section N, Act`, hyphenated subsections like `25(1-B)`), reporter & unreported case citations, prefix-dropped and compatible synonym-prefixed case/exhibit/account numbers (`FIR`/`Crime`, `A/c`/`Account`, `CRMA 148/2020 -> 148/2020`), long policy/account/PAN numbers, and organizational abbreviations (`Pvt. Ltd.` <-> `Private Limited`), joined/spaced initials (`A.B.` <-> `A. B.`), optional middle initials, and `@`/`alias` party variants, while preventing single-letter tokens (`s` in `u/s`) from matching single-word names.
- **Disambiguation & Corruptions (`changed`):** Globally scores candidates by `(context_overlap * 10 + closeness)` so adjacent dates (e.g. dispatch vs postal receipt) attribute accurately, followed by a post-`Pass B` shared-mention cleanup (`Pass C`) when merged sentences state two same-value facts once without a corrupted sibling. Detects 1-day/multi-day slips, day-month swaps, 1-digit/digit-swap/10x-100x lakh-crore slips, interest rate changes, wrong sections of the same Act, and misspelled party names — while refusing to reuse an already-valid present sheet value as a corrupted `changed` value for a missing fact.
- **Sourcing (`unsourced`):** Absorbs `typed_by_lawyer`, all sheet facts (`value`, `about`, `quote`, `normalised`), `tables[].rows[].cells`, compatible synonym-prefixed IDs, and already-reported `changed` `draft_value`s so derived totals and unsourced additions are flagged without duplicating `changed` values or misparsing wrapped `"Ors.\n26"` headings.

---

## 2. Test Corpus & Verified Results

### Self-Built 105-File Corpus (`tests/build_corpus_100.py`, `tests/corpus_100_manifest.json`)
Built a reproducible **105-file** corpus combining **30 real public Indian SC/HC judgment PDFs** (extracted page-by-page with `PyMuPDF`) and **75 synthetic litigation/transactional files** across all 8 document types (`44` files over 50 pages, `41.9%`, scaling up to a **500-page** bundle; `16` files with answer keys), covering empty files, all-`NOT READ` scans, unpaginated DOCX, misleading filenames, garbled OCR (`O/0`, `l/1`, broken line wraps), Hindi/Marathi Devanagari mixes, words-vs-figures contradictions, and precedent-fact traps.

### Executed Verification Summary (Run After Final Code Edit)
- **Part 1 Offline Suite ([`tests/test_read.py`](tests/test_read.py)):** **`6/6` tests passing** (`3.446s`) — verifies empty & all-`NOT READ` handling, API error resilience (HTTP 401 never crashes), quote/page/`_value_wrong` repair, tight quote trimming around adjacent numbers and word-written Indian amounts, non-fact filtering, unpaginated & Hindi text, `example/EX01`, and `400`-fact conflict-preserving cap.
- **105-File Corpus Validation & Mock Benchmark ([`tests/test_corpus_offline.py`](tests/test_corpus_offline.py)):** **`105/105` schema-valid sheets** via `trial_kit.validate.validate_sheet` (`14` keyed non-empty files: `mean_find_rate = 0.909`, `invented = 0`, `wrong = 0`, `junk = 0`, `129.191s`).
- **Part 2 Unit & 50-Draft Stress Suite ([`tests/test_check.py`](tests/test_check.py)):** **`9/9` tests passing** (`3.999s`):
  - **50 synthetic drafts:** `val_errs = 0`, **`175/175` planted caught**, **`275/275` respelt passed**, **`0` false alarms**, `0.417s` total.
  - **40-page speed benchmark (`~23,530` words vs `10` sheets / `250` facts):** **`0.544s`** (`< 2.0s` budget) with exact repeat-run determinism.
- **Official Kit Draft Check (`python -m trial_kit.run_case check drafts` & `trial_kit.score check` across `D01`–`D10`, keeping `D03`, `D04`, `D09`, `D10` blind):**
  - **`10/10` fit; max `0.27s`** (`0.03s–0.27s` per draft), `failed = 0`.
  - **`70/73` (`95.9%`) planted bugs caught** (`removed caught: 24`, `changed caught: 26`, `added caught: 20`; missed: `1` changed, `2` removed).
  - **`48/50` (`96.0%`) respelt traps passed**, `17` false alarms (`respelt reported missing: 2`, `present reported missing: 10`, `present reported changed: 3`, `sourced value reported unsourced: 2`).
- **Gemini Subagent Proxy Evaluation (Non-OpenRouter; 9 Diverse Blind Dev Files):** Because `.env` `OPENROUTER_API_KEY` returns `HTTP 401: API key expired`, 9 diverse non-holdout dev files (`judgment/order`, `fir/chargesheet`, `agreement/deed`, `notice/reply`, `pleading`, `report/record`, `other`, including unpaginated and Marathi/Hindi/Kannada bundles) were read blindly by Gemini subagents without key access and executed end-to-end through `fact_reader.read()`, `trial_kit.validate.validate_sheet`, and `trial_kit.score.score_sheet`:
  - **`9/9` fit (`val_failed = 0`)**, `failed = 0`
  - **Weighted `find_rate = 0.861`** (`critical_find_rate_mean = 0.896`)
  - **`invented = 0`, `wrong = 0`, `junk = 5`, `noise = 0.365`**
  - **`sureness_honest = True`** (`90–100`: `0.993` over 594 judged facts; `80–89`: `1.000` over 12 judged facts; `50–79`: `0.500` over 2 judged facts)
  - **`conflicts = 20/30`**, **`table_rows = 34/67`** (`19` partial row matches), OpenRouter `$ USD / latency = N/A` (proxy mode).
  - *Prompt updates added after proxy run (for live `gpt-5.6-luna` runs):* sharper `court_case` / `number` / `property` definitions, bilingual translation deduplication (`drop_ids` + chunk rule), and unpadded table-cell faithfulness.

---

## 3. Remaining External Blockers (Disclosed Honestly)

1. **Live OpenRouter `read()` Benchmark Not Yet Executed:** The Round 1 `OPENROUTER_API_KEY` in the workspace `.env` (`...2db1`) returns **`HTTP 401: API key expired`** from OpenRouter (`/api/v1/auth/key` and `/api/v1/chat/completions`), blocking live OpenRouter `openai/gpt-5.6-luna` runs of `trial_kit.run_case read files` and live cost/latency measurement. Once an active key is provided in `OPENROUTER_API_KEY`, `run_case read` can run directly.
2. **LawgicHub Pro Browser Baseline Pending File Upload:** The signed-in Pro session (`Aman`, `949/1,000` credits, `816/1,000` upload pages) was inspected on `https://lawgichub.com/input`, and 4 non-confidential test PDFs (6p, 36p, 68p, 119p) were prepared, but automated attachment via `mcp_chrome_devtools_upload_file` was blocked by Antigravity's workspace-root sandbox check.
