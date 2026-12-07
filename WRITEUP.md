# Project DRE V3 — Engineering Write-Up (`v3.12`)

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
     - **Pass-1 (`PROMPT_VERSION = "v3.12"`):** Streamlined high-recall legal audit (`11,322` chars) covering jurisdiction/forum/POCSO preconditions, limitation & pre/post-`01.07.2024` procedural-vs-substantive transitions (`side.how="not_needed"` & historical-order exception on decided judgments), statutory provisos (`s.2(85)` / `s.29(1A)`), quantitative checks, pleading/reply completeness, execution formalities (`finality` blanks when asked if copy-ready), and optional `compare_quote` extraction for cross-paragraph/cross-doc conflicts (`_choose_reasoning_effort` = `"low"`).
     - **Pass-2 Localized Verifier (`hybrid` mode):** Receives candidate findings paired with localized ±750-char `local_context` windows (`preverify_candidates`), optional second-passage `compare_context` (`_extract_compare_context`), `doc_heads` (`pages`, `unread_pages`, `tail`), and `TITLE=`-labeled `fetched_tool_evidence`; drops hallucinations, speculative `"lacks proof/Schedule"` traps, form placeholders, expired historical order deadlines, family/party misreads, portal-reflow missing-page claims, and encoding glitches while preserving cross-paragraph contradictions; supports `"fix_type"`/`"authorities"`/`review_kind`/`side` updates; and re-syncs `verdict`/`summary` via `_apply_check_actions`.
   - **Deterministic Post-Processing (`review_component/postprocess.py`, `review_component/status.py`):**
     - Resolves composite document IDs (`_resolve_doc_id`), repairs exact verbatim quotes and PDF page numbers via `_resolve_pdf_page` without defaulting unlocated quotes to page `1`, removes no-action `"This is correct, but..."` padding via `_is_no_action_fix`, tags unverified authority handles as `[unverified: ...]` via `_match_verified_handle`, and reports `parsed_only` in offline `deterministic_only` mode (`0` Python-invented findings).

3. **Real-World PDF Stream & Type1 Glyph Decoding Fixes (`review_component/ingestion.py`):**
   - Testing V3 against 20 real High Court judgment PDFs surfaced a container bug where 11 of 20 PDFs failed `/FlateDecode` (`Error -3 invalid stored block lengths`).
   - Root cause (`_read_pdf_obj` / `_decode_pdf_stream`): `_read_pdf_obj` ignored explicit integer `/Length` metadata and called `.rstrip(b"\r\n")` unconditionally, truncating compressed zlib payloads whose Adler-32 trailer ended in `0x0a` (`\n`) or `0x0d` (`\r`), while `_decode_pdf_stream` masked incomplete zlib streams behind a raw-deflate retry error.
   - Font Encoding Fix (`_parse_font_encoding_cmap` / `_decode_pdf_text_bytes`): Custom Type1 `/Encoding << /Differences [...] >>` fonts without `/ToUnicode` or `/WinAnsiEncoding` previously fell back to `cp1252`, decoding unmapped `0x80` glyphs (`\200`) as fake `€` Euro signs (`€2,60,000/-`, `€ 1500 crores`) and `\ufffd`. Parsing `/Encoding` + `/Differences` via the Adobe Glyph List cleanly decodes real accents/symbols (`crèche`, `vis-à-vis`, `§ 98`, `vidé`) and omits unmapped high glyphs cleanly (`20/20` PDFs parsed, `0` unread pages, `0` `€` files, `0` `\ufffd` files).

---

## 2. Verification Summary

- **Offline Unit & Architecture Verification (`$0.00` spend):**
  - Verified full `tests/` suite (`84/84` unit tests, including `tests/test_v3_architecture.py` enforcing Rules 1 & 2, localized Pass-2 checks, `compare_quote` -> `compare_context` extraction/stripping, composite `doc_id` resolution, and subsection lookup slicing, plus `tests/test_round4_2_gui.py` covering `test_02b_pdf_flatedecode_trailing_newline_regression`).
  - `tests/benchmark_offline.py` confirmed V3 `parsed_only` baseline (`20/20` `validate_pass`, `0` Python-emitted findings, `$0.00`).
  - `tests/generate_r4_offline_samples.py` regenerated tracked synthetic 3-mode verification artifacts under `runs/r4_offline_sample/` (`NullAIProvider`/`MockAIProvider`, `$0.00`).
- **20-Case Dev (`runs/v3_12_dev`) & Single 10-Case Blind Holdout (`runs/v3_12_holdout`) on `openai/gpt-5.6-luna` (Amazon Bedrock, `"low"` reasoning):**
  - **Schema & Evidence Validity (`trial_kit.validate`):** `20/20` (Dev) and `10/10` (Holdout).
  - **`review_kind` & Side Accuracy (`vs. key`):** `20/20` kind & `19/20` side on Dev-20 (`D29` `from_document` `'NPCL'` vs `not_needed`); `8/10` kind & `8/10` side on Holdout-10 (`27/30` side combined, vs `14/20` Dev on V1).
  - **Weighted Planted Recall:** `47.57%` (`147.0/309.0`, `74/166` full) on Dev-20 (up from `44.66%` in `v3.5`); **`61.24%`** (`79.0/129.0`, `41/69` full) on Blind Holdout-10 (up from `56.59%` in `v3.5`). Combined `115/235` (`48.94%` full / `51.60%` weighted).
  - **Latency & Cost:** Median **`25.77s`** (`p90 30.31s`, `max 35.13s`, `4 >30s`, `0 >90s`) and `$0.01235` (`₹1.05`) mean cost on Dev-20; median **`25.69s`** (`p90 48.66s`, `max 61.00s`, `3 >30s`, `0 >90s`) and `$0.01161` (`₹0.99`) mean cost on Blind Holdout-10 (`$0.36316` total across all 30 cases).

---

## 3. Known Failure Modes Audited on `v3.5` & Addressed in `v3.6`

Running `v3.5` against 20 unseen real High Court judgment PDFs (`..\FOR-TEST`, `20/20` parsed, `20/20 validate_pass=True`, `$0.2968` total spend, `20.78s` median latency) identified five concrete issues, each fixed in `v3.6` (verified offline across `79` unit tests and all `20` PDFs at `$0.00` live spend; live re-run intentionally deferred):

1. **False "Missing Pages / Incomplete Judgment" on Reflowed Portal PDFs (`6/20` judgments):** Indian Kanoon reflowed court orders onto fewer PDF pages (`.../31`, `.../119`, etc.) while leaving original `"Page X of 213"` court footer text in the body. Even though all 6 PDFs contained the full signed operative orders, `v3.5` flagged dozens of "missing pages" (including one `not_fit` CRITICAL finding on `FT05`). **Fix (`v3.6`):** `build_check_prompt` now includes `pages`, `unread_pages`, and `tail`, and both Pass-1 and Pass-2 explicitly reject reflow pagination false alarms when `unread_pages` is empty and the ending text is complete.
2. **Factual Hallucinations / Contradicted Readings Passing Both Passes (`4` cases verified):** Claiming a paragraph cites *"Section 162 of the Evidence Act"* when the verbatim judgment text at para 33 literally says *"Section 162(1) CrPC"* (`FT12`), inventing nonexistent filing dates (`FT03`) / sub-clauses (`FT05`), flagging distinct FIR arrest dates despite `"albeit, in another FIR"` (`FT19`), and attacking reproduced `Rule 1255` (`Article 72`) text (`FT17`). **Fix (`v3.6`):** Expanded localized context window (`±450` -> `±750` chars) and hardened Pass-1/Pass-2 text-grounding rules requiring `drop` whenever `local_context` contradicts or omits the claimed statute/date/conflict.
3. **PDF Portal Type1 Font-Encoding Artifacts (`3` cases):** Unmapped `\200` glyphs rendered as `€` instead of `₹`/punctuation (`FT04`, `FT09`, `FT16`) triggered fake Euro-currency defects (including CRITICAL `not_fit` on `FT16`). **Fix (`v3.6`):** Added PDF `/Encoding` + `/Differences` glyph decoding in `ingestion.py` (`0` `€` files and `0` `\ufffd` files across all 20 PDFs) plus prompt guards against encoding artefacts.
4. **Over-Strict Verdict & Judgment-Rewrite Tone (`0/20` `fit_to_use`):** `18` `fit_with_changes` and `2` `not_fit` verdicts were emitted across decided High Court judgments, advising `replace` edits to pronounced court holdings. **Fix (`v3.6`):** Clarified decided-judgment vs. draft review rules in Pass-1/Pass-2 (stop `replace` rewrites of judicial merits, avoid `not_fit` unless genuinely truncated/void, recalibrate `verdict`/`summary` when Pass-2 drops false criticals).
5. **Isolated Side-Posture Drift (`1/20`):** One judgment (`FT10`) returned `how="assumed"` under the neutral prompt where `19/20` returned `how="not_needed"`. **Fix (`v3.6`):** Enforced neutral `not_needed` posture on neutrally reviewed decided orders in Pass-1, ran Pass-2 on `p1_side_how in ("not_needed", "assumed")`, and instructed Pass-2 to reset `assumed`/`from_document` on neutral court orders.

---

## 4. `test10` Live Audit (`v3.6`) & Additional `v3.7` Fixes (`$0.00` Offline Verified)

Running `v3.6` live on 10 September 2023 Allahabad High Court judgments (`..\test10`, `$0.08489` total, `16.98s` median) confirmed **`10/10` clean PDF parsing** (`0` `€`/`\ufffd`), **`10/10 validate_pass=True`**, **`10/10 side="not_needed"`**, **`0` missing-page false alarms**, and `6` Pass-2 drops across `4` cases (`T04`, `T06`, `T07`, `T08`, `T09`), while catching real defects (`T02` s.376 compromise quashing conflict, `T06` s.319 overbroad quashing of co-accused trial, `T04` S.T. number & AM/PM mismatch, `T08` unspecified s.304 Part I/II). Five remaining errors exposed by `test10` were fixed in **`v3.7`** (verified offline at `$0.00` without live re-runs):

1. **False Overdue Compliance Windows (`T08 [2], T09 [2], T10 [0]`):** Historical 2023 order deadlines (`09.10.2023`, `06.10.2023`, `14.12.2023`) were flagged `[important]` as `1,155+` days overdue against `2026-12-07`. **Fix:** Scoped Pass-1 & Pass-2 explicitly against flagging historical order compliance dates as overdue defects on neutrally reviewed judgments, and banned BNSS `01.07.2024` transition chatter on valid 2023 CrPC orders (`T09 Summary`).
2. **Misbound Footnote Handle (`T03 [1]`):** `J-48ea852ada` (*National Seeds Corp*) was bound to *Paramjeet Singh Patheja* because of a footnote snippet match. **Fix:** Labeled search snippets explicitly with `TITLE=` in `LookupTracker` (`tools.py`), prohibited footnote handle borrowing in Pass-1, and enabled Pass-2 `revise` to clear `authorities`.
3. **Pass-2 Unable to Flip `fix_type="replace"` -> `"action"` (`8/29` findings):** Pass-2's `revise` schema and `_apply_check_actions` omitted `"fix_type"`. **Fix:** Added `"fix_type"` support to Pass-2 schema & `_apply_check_actions` (`__init__.py`).
4. **Cross-Page Family-Role Misread & Stale `summary` (`T09 [0]`, `T04 Summary #4`):** Misread father-in-law's daughter (`para 8`) vs sister-in-law (`Applicant 4`) and retained dropped para-36 notes in `summary`. **Fix:** Enforced caption/array role tracing, banned unverified `"page X says..."` guesses, and required Pass-2 to re-sync `summary` & `verdict` whenever candidates are dropped.
5. **Legacy ASCII Hindi Readability (`T07 [2]`):** Clarified Kruti Dev ASCII extracts as minor readability caveats rather than judicial-reasoning flaws.

---

## 5. `test8` Live Validation (`v3.7`) & `v3.8` Refinement (`$0.00` Offline Verified)

Running `v3.7` live across 8 September 2023 Allahabad High Court judgments (`..\test8`, `$0.02765` total / `$0.00346` avg, `8.43s` median latency) verified **`8/8` clean PDF parsing** (`0` `€`/`\ufffd`), **`8/8 validate_pass=True`**, **`8/8 side="not_needed"`**, **`7/8` `fit_to_use` (`E02`–`E08`)**, **`0`** fake missing pages, **`0`** stale 2023 overdue alarms, **`0`** misbound handles, and **`0`** judgment `replace` rewrites (`E03` calibrated from 2 trivial nitpicks to `fit_to_use`). The single remaining error (`E01`, treating an intentional procedural disposal permitting applications under G.O. dated 26.09.2023 and leaving challenges open as 3 non-defect findings -> `fit_with_changes`) was fixed in **`v3.8`** (`prompts.py` Pass-1 + Pass-2 procedural-disposal guard) and live-verified on 9 unseen SC/HC PDFs in `..\test9` (`9/9` valid, `8/9` `fit_to_use`, `5.86s` median, `$0.00563` mean). `v3.9`–`v3.12` then resolved cross-paragraph Pass-2 blind spots (`compare_quote` -> `compare_context`), streamlined Pass-1 (`11,322` chars) vs Pass-2 duties, and improved blind Holdout-10 weighted recall (`56.59% -> 61.24%`).
