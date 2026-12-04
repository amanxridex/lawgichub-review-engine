# LawgicHub Review Component — Engineering Write-Up

## 1. Approach & Architecture

We built `review_component` as a standalone Python 3.11 package (`review_component/review(case, lookups)`) using only the Python standard library (zero third-party runtime dependencies). Rather than relying on a single unguarded LLM prompt, the pipeline wraps the model in three layers:

1. **Deterministic Pre-Checks (`review_component/prechecks.py`):**  
   Runs in ~20ms per case before any LLM call and appends factual hints to the prompt:
   - **Date & criminal-code cutoff math:** Flags documents spanning before and on/after `2024-07-01` (IPC/CrPC/IEA vs. BNS/BNSS/BSA) and computes days elapsed vs. `context.today`.
   - **Annexure/Exhibit frequency:** Surfaces singleton labels (e.g., `P-4`, `P-6`) to catch index-vs-body mismatches.
   - **Pleading verification check:** Detects pleadings missing a `VERIFICATION` block before supporting affidavits (Order VI Rule 15 CPC), while skipping court judgments.
   - **Currency & duplicate-sentence detection:** Extracts repeated monetary figures and verbatim copy-pasted sentences (≥ 75 chars).

2. **Tool-Assisted Review Loop (`review_component/__init__.py`, `tools.py`, `prompts.py`):**  
   Exposes the four `lookups` methods (`search_judgments`, `get_judgment`, `search_statutes`, `get_section`) as OpenAI-compatible function-calling tools with caching, text truncation (12k chars for judgments, 8k for sections), and handle tracking (`handles_seen`). Caps tool rounds at 7 and enforces a 155s soft deadline (within the 180s hard limit). Includes a single JSON-repair retry with `response_format={"type": "json_object"}` if the model outputs malformed JSON, and a top-level fallback that guarantees a valid `could_not_review` response without ever raising.

3. **Deterministic Post-Processing & Auto-Repair (`review_component/postprocess.py`):**  
   Mirrors `trial_kit/validate.py` rules before returning:
   - Forces `language == context.reply_language` and ensures every document in `case["documents"]` is in `coverage` (with `unread_pages` forcing `read: "partial"`).
   - Repairs quotes (strips `=== Page N ===` markers, trims >250 chars, recovers sub-windows) and drops unrecoverable quotes rather than failing validation.
   - Auto-detects the exact starting PDF `page` for each quote and forces `page = None` on non-PDF formats.
   - Strips unseen handles from `authorities`, converts unknown `[cite:...]`/`[sec:...]` tags to `[unverified: ...]`, and tags any bare case name (`X v. Y`) or reporter citation matching `validate.py`'s 160-char window.
   - Filters out deliberate-blank traps in `our_draft` (`____`, `[INSERT ...]`, `[ ]`) and praise/padding findings (`"substantively consistent"`, `"generally appropriate"`).

---

## 2. Model Choices & Why

- **Primary Model:** `openai/gpt-5.6-luna` via OpenRouter (adaptive `low`/`medium` reasoning effort + `low` reasoning Pass 2 Critic, `temperature=0.0`), requesting Amazon Bedrock first (`"provider": {"order": ["amazon-bedrock"], "allow_fallbacks": True, "data_collection": "deny"}`).
- **Why:** Matches LawgicHub's preferred production model and privacy requirements (`data_collection: deny`), handles 70KB+ multi-document bundles in a single context window, supports native tool calling reliably, and stays well under the `$1.80` 30-case spend cap and `90s` latency target.

---

## 3. Cost, Latency & Measurement

### Automated Tests (`tests/test_review_component.py`, `tests/score_runs.py`)
- **24 offline unit/mock tests** (`python3.11 -m unittest discover -s tests -v`): **24/24 passing** in `0.77s`, covering `LookupTracker` caching/handle recording, `prechecks` (including `COMPUTED EVENT TIMELINE`), `statute_rules` (49 verified rules), `prefetch`, PDF page disclosure & quote/handle repair, 3-part structural checks, blank-trap filters, `unread_pages`, Marathi/Telugu script checks, JSON-parse retry, and error-safe fallback.
- **Automated key scorer** (`tests/score_runs.py`) evaluating `review_kind`, `handoff`, quote/semantic overlap against `planted`, and `traps` hit against `cases/*/key.json`.

### 30-Case Benchmark (`runs/v3_full`, `openai/gpt-5.6-luna` Adaptive `low`/`medium` + Pass 2 Critic)
> **Note:** `runs/v3_full` was executed prior to the final post-audit code refinements (`judgment_rules.py` removal, time-bounded `prefetch.py` wiring, `COMPUTED EVENT TIMELINE`, `seed: 42`, anti-critical-inflation calibration, 3-part check, and PDF-page disclosure). On the final code, `24/24` offline unit tests pass.
- **Format pass (`trial_kit.validate`):** **`30/30` (`100%`)** strict-validated against matching `.handles.json` files. See [BENCHMARK_REPORT.md](BENCHMARK_REPORT.md) for the per-case table.
- **`review_kind` & `handoff` accuracy:** **`30/30` (`100%`)** on both.
- **Side handling:** **`28/30` reviews name a side** (`not_needed` only on `D21` and `D30`; note that `D17` and `D29` take a side where the key says no side, and several cases use `assumed` where the key says `clear_from_document`).
- **Latency:** **`46.4s` mean**, **`87.4s` max** (**30/30 ≤ 90s**, 0 timeouts).
- **Model spend (recorded):** **`$0.4235` recorded total** across 30 cases (**`~$0.0141` recorded average**; 7 cases show `$0.0` due to OpenRouter usage reporting lag, so `$0.4235` is a lower bound, still comfortably under the `$1.80` budget).
- **Quality (`runs/v3_full`):** `123/235` `planted` matched by quote/semantic overlap, `15` `traps` hit (`0.50`/case; `18/30` cases hit `0` traps).

---

## 4. What We Chose Not to Build

- **No chunked map-reduce splitting:** All practice cases (up to ~70KB in `D02`) fit comfortably in `gpt-5.6-luna`'s context window, avoiding cross-chunk context loss on multi-document consistency checks.
- **No external dependencies:** Kept runtime dependencies empty in `requirements.txt` (pure Python 3.11 stdlib) for zero-friction deployment.
- **Out-of-scope items:** Did not modify OCR/parsing, the router, the UI, document rewriting, or `data/extract.sqlite`.

---

## 5. Known Weaknesses

1. **Two of the six named misses remain absent in `v3_full` (4/6):** `v3_full` caught `D01` P1, `D09` P7, `D16` P1, and `D23` P1, but missed `D02` s.275(1) penalty time-bar (it flagged the 37-day appeal bar u/s 249(2) instead) and `D12` Art. 116 appeal limitation (which appeared in `v3` and dropped out in `v3_full`).
2. **Severity calibration over-promotes to `critical`:** Of `123` matched findings in `v3_full`, `55` differ in severity from `key.json` — **`47` promotions (`27` promoted to `critical`, i.e. critical inflation)** and `8` demotions (`6` genuine criticals marked `important`: `D04` P1, `D06` P4, `D08` P5, `D16` P1, `D22` P3, `D29` P2).
3. **Some false alarms and traps survive Pass 2:** `15` traps were hit across 30 cases, including genuine false alarms (e.g. `D01` T1–T3, `D14` T2, `D27` T2).
4. **Stability across repeated runs is not yet proven:** `D01` scored `8/11` with `0` traps in `v3` vs. `5/11` with `3` traps in `v3_full`, and `D12` Art. 116 appeared in `v3` but not in `v3_full`.
5. **Trade-off between latency and Pass 2 depth:** Max latency reached `87.4s` (under the `90s` target, well under `180s`). Further multi-pass loops could risk hitting `90s` on slow network days.

---

## 6. What We Would Do Next

1. **Add fast SQLite/lookup caching for deterministic statute verification:** In `extract.sqlite`, unindexed `get_section` calls take several seconds each; if the production lookup API is `< 1s`, pre-fetching the top 2–3 domain sections before Pass 1 would further boost statutory accuracy.
2. **Tune Pass 2 Critic strictly on `D01`/`D02`-style trap patterns:** Keep Pass 2 focused on verifying whether a flagged item is explicitly contradicted elsewhere in the bundle.

---

## 7. Suggested Format & Lookup Improvements

1. **`get_section` version disambiguation (`lookups.py`):** Calling `get_section("Income-tax Act", "275")` without a year returns the **Income-tax Act, 2025** instead of the **1961** Act (we added a hint in `tools.py` to work around this). Returning a list or defaulting to the in-force Act for the assessment year would prevent silent mismatches.
2. **Allow `pointed_question` + `full` cleanly in `validate.py`:** Cases like `D03` and `D29` expect a `full` review *plus* a direct answer to an embedded question (`answer` field), which is currently only enforced for `direct_answer`. Clarifying that `answer` may be populated on `full` reviews when a question is present helps downstream UI rendering.
3. **Slightly wider `[cite:...]` proximity window or structured citation list:** `validate.py` checks 160 characters on the same line after `[A-Z]` of the second party name; allowing sentence-level proximity (up to the period) avoids false positives when a sentence names two cases back-to-back.
