# Project DRE V3 — Engineering Write-Up (`v3.5`)

## 1. Architectural Reset: Model-Led Meaning, Verified Tools, Code-Only Checks

Based on V2 benchmark feedback across unseen papers, V3 removed all pattern-matching legal rules and calculators that attempted to infer legal meaning in Python. V3 replaces them with a lean **model-led, tool-verified** pipeline governed by two strict rules:

1. **Rule 1 — No Word Matching in Code to Decide Meaning:**
   - Removed all 7 V2 regex/rule modules (`authority.py`, `extractors.py`, `limitation.py`, `prechecks.py`, `prefetch.py`, `rule_engine.py`, `statute_rules.py`) and the 5 legacy rule-engine test suites (`test_limitation_engine.py`, `test_round3_authority.py`, `test_round3_1_transitions.py`, `test_round3_2_cross_path.py`, `test_rules_and_calibration.py`).
   - `review_component/side.py` resolves party posture strictly from `context.case_file.acting_for`, explicit request statements (`stated`), or AI-returned posture (`from_document` / `assumed`), with zero regex classification.
   - `review_component/severity.py` preserves model-assigned severity ordering (`critical`, `important`, `minor`) with zero keyword overrides.

2. **Rule 2 — Code Only Checks, Calculates Tools, and Enforces Format/Cost/Time:**
   - **General Model-Invoked Tools (`review_component/tools.py`):**
     - `run_date_deadline_tool` (`calculate_date_deadline`): calendar-exact deadline arithmetic (variable month lengths, leap years, and exclusion days) over dates and statutory periods identified by the model.
     - `run_number_tool` (`calculate_numbers`): exact decimal/integer calculation over numbers extracted by the model.
     - 4 SQLite database lookup tools (`lookup_statute`, `search_statutes`, `lookup_case`, `search_cases`) backed by `data/extract.sqlite`, using `_get_section_with_subsection` to prevent long definition sections (such as `Companies Act, 2013 s.2(85)`) from being truncated and `handle_meta` to record verified authority provenance.
   - **Two-Pass Model Flow (`review_component/prompts.py`, `review_component/__init__.py`):**
     - **Pass-1 (`PROMPT_VERSION = "v3.5"`):** Identifies document kind, party posture, and legal/drafting defects while calling verified tools (`_choose_reasoning_effort` = `"low"`).
     - **Pass-2 Localized Verifier (`hybrid` mode):** Receives candidate findings paired with localized ±source context windows built by `preverify_candidates` (`review_component/postprocess.py`), filtering template-blank false alarms and unsupported claims via `_apply_check_actions`.
   - **Deterministic Post-Processing (`review_component/postprocess.py`, `review_component/status.py`):**
     - Resolves composite document IDs (`_resolve_doc_id`), repairs exact verbatim quotes and PDF page numbers without defaulting unlocated quotes to page `1`, removes no-action `"This is correct, but..."` padding via `_is_no_action_fix`, tags unverified authority handles as `[unverified: ...]` via `_match_verified_handle`, and reports `parsed_only` in offline `deterministic_only` mode (`0` Python-invented findings).

3. **Real-World PDF Stream Extraction Fix (`review_component/ingestion.py`):**
   - Testing V3 against 20 real High Court judgment PDFs surfaced a container bug where 11 of 20 PDFs failed `/FlateDecode` (`Error -3 invalid stored block lengths`).
   - Root cause: `_read_pdf_obj` ignored explicit integer `/Length` metadata and called `.rstrip(b"\r\n")` unconditionally, truncating compressed zlib payloads whose Adler-32 trailer ended in `0x0a` (`\n`) or `0x0d` (`\r`), and `_decode_pdf_stream` masked incomplete zlib streams behind a raw-deflate retry error.
   - Fix: `_read_pdf_obj` now honors integer `/Length` directly when `endstream` follows at the declared offset and avoids newline stripping on `/FlateDecode` streams, while `_decode_pdf_stream` tries standard `zlib.decompressobj().decompress(data)` before `-MAX_WBITS`. Re-ingesting all 20 PDFs (`784` total pages, including a `119`-page judgment) succeeded with `0` unread pages and `0` parser warnings.

---

## 2. Verification Summary

- **Offline Unit & Architecture Verification (`$0.00` spend):**
  - Verified full `tests/` suite (including `tests/test_v3_architecture.py` enforcing Rules 1 & 2, localized Pass-2 checks, composite `doc_id` resolution, and subsection lookup slicing, plus `tests/test_round4_2_gui.py` covering `test_02b_pdf_flatedecode_trailing_newline_regression`).
  - `tests/benchmark_offline.py` confirmed V3 `parsed_only` baseline (`20/20` `validate_pass`, `0` Python-emitted findings, `$0.00`).
  - `tests/generate_r4_offline_samples.py` regenerated tracked synthetic 3-mode verification artifacts under `runs/r4_offline_sample/` (`NullAIProvider`/`MockAIProvider`, `$0.00`).
- **20-Case Dev (`runs/v3_dev_v5`) & Single 10-Case Blind Holdout (`runs/v3_holdout_final`) on `openai/gpt-5.6-luna` (Amazon Bedrock, `"low"` reasoning):**
  - **Schema & Evidence Validity (`trial_kit.validate`):** `20/20` (Dev) and `10/10` (Holdout).
  - **Side Accuracy (`vs. key`):** `19/20` (Dev) and `9/10` (Holdout — `28/30` combined, up from `14/20` Dev on V1 `runs/v3_full`; the single Holdout mismatch `D03` still named the right client party via `from_document` vs `stated`).
  - **Weighted Planted Recall:** `44.66%` (`138.0/309.0`, `70/166` full) on Dev-20; **`56.59%`** (`73.0/129.0`, `38/69` full) on Blind Holdout-10.
  - **Latency & Cost:** Median **`20.80s`** (`p90 33.58s`, `max 53.05s`, `3 >30s`, `0 >90s`) and `$0.01157` (`₹0.98`) mean cost on Dev-20; median **`23.52s`** (`p90 31.35s`, `max 34.29s`, `2 >30s`, `0 >90s`) and `$0.01052` (`₹0.89`) mean cost on Blind Holdout-10.

---

## 3. Known Failure Modes Audited on Unseen High Court Judgments (`FOR-TEST`)

Running `v3.5` against 20 unseen real High Court judgment PDFs (`..\FOR-TEST`, `20/20` parsed, `20/20 validate_pass=True`, `$0.2968` total spend, `20.78s` median latency) identified five concrete areas for V3.6 improvement:

1. **False "Missing Pages / Incomplete Judgment" on Reflowed Portal PDFs (`6/20` judgments):** Indian Kanoon reflowed court orders onto fewer PDF pages (`.../31`, `.../119`, etc.) while leaving original `"Page X of 213"` court footer text in the body. Even though all 6 PDFs contained the full signed operative orders, V3 flagged dozens of "missing pages" (including one `not_fit` CRITICAL finding on `FT05`).
2. **Factual Hallucinations / Contradicted Readings Passing Both Passes (`4` cases verified):** e.g., claiming a paragraph cites *"Section 162 of the Evidence Act"* when the verbatim judgment text at para 33 literally says *"Section 162(1) CrPC"* (`FT12`), inventing two nonexistent filing dates (`FT03`), flagging distinct FIR arrest dates despite the quote explicitly naming the other FIR (`FT19`), and misreading an executive clemency reference (`FT17`).
3. **PDF Portal Type1 Font-Encoding Artifacts (`3` cases):** Unmapped `\200` glyphs rendered as `€` instead of `₹`/punctuation (`FT04`, `FT09`, `FT16`) were treated as substantive Euro-currency drafting defects (including one CRITICAL `not_fit` finding on `FT16`).
4. **Over-Strict Verdict & Judgment-Rewrite Tone (`0/20` `fit_to_use`):** `18` `fit_with_changes` and `2` `not_fit` verdicts were emitted across decided High Court judgments, often advising substantive edits to pronounced court orders rather than separating portal/typo artefacts from actionable appeal/compliance issues.
5. **Isolated Side-Posture Drift (`1/20`):** One judgment (`FT10`) returned `how="assumed"` on a decided order under the same neutral prompt where the remaining `19/20` returned `how="not_needed"`.
