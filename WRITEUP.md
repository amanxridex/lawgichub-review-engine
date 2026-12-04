# LawgicHub Review Component — Engineering Write-Up (`feature/deterministic-legal-review-v2`)

## 1. Architectural Shift: Code-First, AI-Second (Round 1 + Round 2 Hardening)

In response to engineering and CEO audit feedback, `review_component` was refactored from a prompt-centric wrapper into a modular, **code-first, AI-second** legal verification engine implemented in Python 3.11:

1. **Deterministic Extraction (`review_component/extractors.py`):**
   - Indexes 1-based PDF `=== Page N ===` boundaries strictly matching `trial_kit.validate`, guaranteeing quotes are verbatim substrings on their true starting PDF page (never defaulting unlocated quotes to page `1`).
   - Implements calendar-exact arithmetic (`add_months`, `add_years`, `end_of_quarter`, `financial_year_end`) with leap-year (`Feb 28/29`) and varying month-length handling.
   - Extracts typed procedural events (assessment/penalty orders, demand notice service dates, civil decree pronouncement dates, certified-copy requisition/ready/delivery stamps, BNSS s.230 copy supply & application dates, arbitral award receipt & set-aside filing dates, Form 35 / appeal filing dates, lease date spans, criminal cutoff dates).
   - Extracts document consistency defects: sworn prior-application contradictions, tax/GST inclusive vs. exclusive clause conflicts, unanswered parawise reply paragraphs, worker headcount exclusion errors vs. statutory thresholds, itemized sum discrepancies, repeated prose sentences, and unverified pleadings.

2. **Structured Limitation Engine & Capability Registry (`review_component/limitation.py` & `models.py`):**
   - Represents limitation rules as explicit inspectable `LimitationRule` records (`Act`, `Section/Article`, `Jurisdiction`, `Proceeding`, `Triggering Event`, `Period`, `Exclusions`, `Extensions`, `Condonation Rule`, `Effective Dates`, `Source Reference`, `Verification Status`) and exposes an explicit 1:1 `RULE_CAPABILITY_REGISTRY` (`implemented_and_tested`: 8 statutory limitation rules including `ARB_34_3` with 30-day outer extension cap; `metadata_only`: `CPA_69`, `CGST_107`, `CPC_O8_R1`), plus lease-registration and writ-laches evaluators.
   - Evaluates statutory deadlines deterministically with reachable extension logic separating `within_limit`, `ambiguous`, `potentially_extendable`, `condonable_expired`, `expired`, and `unresolved` (`CalculationRecord` includes `fact_status`, `rule_status`, `conclusion_type`, `statutory_version`, `authority_source_status`, `missing_facts`, `extension_days`, and `extended_deadline`).
   - Enforces `Income-tax Act, 1961 s.275(1)(a)` vs. `s.275(1)(c)` precondition checks (`no_assess_appeal`, `has_assess_appeal`, `conflicting_evidence` -> `unresolved`, `unknown` -> `unresolved`) and strips negative phrasing (`"no appeal was filed..."`) before testing positive appeal patterns.
   - Never silently substitutes `context.today` when required filing or application dates are missing (`status = "unresolved"`), and never asserts unverified time-bars or critical findings when authority verification fails or facts are incomplete.

3. **Strict Database-Backed Authority Verification (`review_component/authority.py`):**
   - `AuthorityResolver` verifies statutory sections dynamically against `Lookups` (`get_section` / `get_judgment`), preserves `source_id`, UTC `retrieved_at`, `statutory_version` (`w.e.f.` markers), `matched_keywords`, `missing_keywords`, and `matched_excerpt`, and records fetched handles cleanly in `handles_seen`.
   - Enforces strict exactness (`VERIFIED_AUTHORITY_STATUSES = {"verified", "exact_match"}`): partial keyword matches yield `partial_match` (`is_authoritative = False`), alongside explicit states for `conflicting_text`, `wrong_section`, `superseded_version`, `search_snippet_only`, and `unavailable`. Snippet-only judgment matches are rejected.
   - Enforces handle provenance: unverified or fabricated `[cite:...]` / `[sec:...]` handles and untagged bare case citations are stripped or converted to `[unverified: ...]`.

4. **General Legal Rule Engine (`review_component/rule_engine.py`):**
   - Executes deterministic statutory checks gated by `vs.is_authoritative`: `POCSO s.19/21` mandatory police/SJPU reporting, `HMA s.19` petitioner-residence jurisdiction defects, `Companies Act s.2(85)` small-company holding/subsidiary proviso omissions, `Social Security Code s.2(26)` contractor-worker headcount thresholds, `CPC Order VIII` unanswered pleading paragraphs, `Income-tax s.270A(7)` penalty-rate errors, and `BSA s.63` vs. `IEA s.65B` post-01.07.2024 transitions while respecting saving clauses (`BNSS s.531(2)`, `Income-tax Act, 2025 s.536(2)`).

5. **Fault-Isolated Pipeline, Provenance & Calibration (`review_component/__init__.py`, `side.py`, `severity.py`, `postprocess.py`, `providers.py`):**
   - Splits `review()` into Phase A (independent deterministic pipeline), Phase B (fault-isolated AI provider execution handling timeouts, exceptions, invalid JSON, empty responses, and `could_not_review`), and Phase C (resilient merge, provenance tracking, side resolution, and severity calibration).
   - Preserves all valid deterministic findings even when the AI provider fails or returns `could_not_review`, emitting a valid partial review with explicit metadata (`partial_review: True`, `ai_status`, `deterministic_status`) while preserving `could_not_review` only when both layers fail or no deterministic output/calculation exists.
   - Merges overlapping deterministic + AI findings into `provenance: "both"`, alongside `"deterministic"` and `"ai"` labels, 4-tier `side` resolution (`stated` -> `from_document` -> `assumed` -> `not_needed`), and `critical`-first severity ranking.

---

## 2. Verification & Measurement (Offline Verification Phase)

> **Scope disclosure:** Live OpenRouter calls were intentionally excluded during Round 1 and Round 2 (`NullAIProvider` / `MockAIProvider` only). Historical live OpenRouter results (`runs/v3_full`) remain preserved on `main` (and tracked in `runs/v3_full/`) and are strictly separated below from fresh Round 2 deterministic runs.

### Automated Unit & Hardening Regression Tests
- **`59/59` offline unit & regression tests passing** (`tests/test_review_component.py` [24], `tests/test_limitation_engine.py` [9], `tests/test_rules_and_calibration.py` [10], `tests/test_round2_hardening.py` [16]):
  - **Round 2 Hardening (`test_round2_hardening.py`, 16 tests):** AI provider timeout/exception/empty/malformed-JSON/`could_not_review` isolation, partial-review preservation, `both`/`deterministic`/`ai` provenance deduplication, `potential_extension` & `ARB_34_3` 30-day outer cap, missing-date no-`today`-substitution, 6-case `IT_275` precondition matrix, `RULE_CAPABILITY_REGISTRY` consistency, 8 authority strictness cases (`partial_match`, `conflicting_text`, `wrong_section`, `superseded_version`, `search_snippet_only`, `unavailable`, valid metadata), and unresolved-authority uncertainty controls.
  - **Core & Rule Suites (43 tests):** leap years, quarter-end math, `Art. 116` & `s.12` ambiguity, saving clauses (`01.07.2024`), `POCSO s.19`, `HMA s.19`, `Companies Act s.2(85)`, contradictions, worker thresholds, blank-trap rejection, fake-handle stripping, multilingual scripts (`hindi`, `marathi`, `telugu`), and repeatability.

### Offline 30-Case Benchmark (`tests/benchmark_offline.py` -> git-ignored `runs/v4_offline/`)
- **Fresh Deterministic Only (`0` LLM calls, `122` SQLite lookups, `$0.00` spend):**
  - **Format validity (`trial_kit.validate`):** **`30/30` (`100%`)**
  - **`review_kind` accuracy:** **`30/30` (`100%`)**
  - **`handoff` accuracy:** **`29/30`** (`96.7%`)
  - **Side posture alignment:** **`28/30`** (`93.3%`)
  - **Emitted findings / planted recall / precision:** **`16` emitted**, **`15/235` recalled**, **`15/16` precision (`93.8%`)**
  - **Traps hit (false positives):** **`0/109`**
  - **Authority handles valid:** **`17/17`**
  - **Severity exact match:** **`15/15` (`100%`, `0` promotions, `0` demotions)**
  - **Latency:** **`667.47 ms` mean, `4030.2 ms` max**
- **CEO 6-Case Named Regression (`D01, D02, D09, D12, D16, D23` x `3` runs each):**
  - **`6/6` target defects found deterministically** (`D01 P1`, `D02 P2`, `D09 P7`, `D12 P1`, `D16 P1`, `D23 P1`), **`0` traps**, **`6/6` repeatable across `3` runs**.
- **Historical `v3_full` Offline Replay (historical `v3_full` AI outputs + fresh Round 2 deterministic merger/calibrator):**
  - **Valid schema & evidence:** **`30/30`**
  - **Emitted findings & provenance:** **`240`** total (`both: 8`, `ai: 224`, `deterministic: 8`)
  - **Planted recall / traps / authority:** **`126/235` recalled**, **`15/109` traps** (unchanged historical AI false alarms), **`224/224` valid handles**
  - **Severity exact match:** **`90/126` (`71.4%`, `30` promotions with `12` `important -> critical`, `6` demotions with `4` `critical -> important`)**
  - **CEO named defects:** **`6/6` found**.

---

## 3. Known Limitations & Next Phase

1. **`metadata_only` Limitation Rules:**
   - `CPA_69`, `CGST_107`, and `CPC_O8_R1` remain explicitly marked `metadata_only` in `RULE_CAPABILITY_REGISTRY` and do not yet invoke full dedicated deadline calculators (general statutory timing analysis applies).
2. **AI-Second Precedent & Ambiguity Reasoning Not Yet Re-Evaluated Live:**
   - Fresh live hybrid evaluation (`OpenRouterProvider`) was explicitly deferred from Round 2 (`NOT RUN`). Unreplayed semantic items across attached judgment PDFs and commercial drafting require the dedicated live OpenRouter phase to measure end-to-end improvements in AI recall and trap suppression.
3. **Legacy Historical `v3_full` Artifacts:**
   - Historical `runs/v3_full` remains in git only as the pre-refactor baseline reference and retains `15` historical AI traps during offline replay.
