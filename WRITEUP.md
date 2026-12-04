# LawgicHub Review Component — Engineering Write-Up (`feature/deterministic-legal-review-v2`)

## 1. Architectural Shift: Code-First, AI-Second (Round 1–Round 4 Offline Preparation)

In response to engineering and CEO audit feedback, `review_component` was refactored from a prompt-centric wrapper into a modular, **code-first, AI-second** legal verification engine implemented in Python 3.11:

1. **Deterministic Extraction (`review_component/extractors.py`):**
   - Indexes 1-based PDF `=== Page N ===` boundaries strictly matching `trial_kit.validate`, guaranteeing quotes are verbatim substrings on their true starting PDF page (never defaulting unlocated quotes to page `1`).
   - Implements calendar-exact arithmetic (`add_months`, `add_years`, `end_of_quarter`, `financial_year_end`) with leap-year (`Feb 28/29`) and varying month-length handling.
   - Extracts typed procedural events (assessment/penalty orders, demand notice service dates, civil decree pronouncement dates, certified-copy requisition/ready/delivery stamps, BNSS s.230 copy supply & application dates, arbitral award receipt & set-aside filing dates, Form 35 / appeal filing dates, lease date spans, criminal FIR/complaint & proceeding commencement dates).
   - Provides `analyze_criminal_transition` (`01.07.2024` BSA/BNSS commencement strictly separating FIR/proceeding commencement dates from `incident_date`, `copies_supplied_230`, document dates, and `service_termination` dates) and `analyze_income_tax_savings` (tri-state pre-`01.04.2026` `Tax Year`/`F.Y.`/`A.Y.` parsing with explicit conflict detection).
   - Extracts document consistency defects: sworn prior-application contradictions, tax/GST inclusive vs. exclusive clause conflicts, unanswered parawise reply paragraphs, worker headcount exclusion errors vs. statutory thresholds, itemized sum discrepancies, repeated prose sentences, and unverified pleadings.

2. **Structured Limitation Engine & Capability Registry (`review_component/limitation.py` & `models.py`):**
   - Represents limitation rules as explicit inspectable `LimitationRule` records (`Act`, `Section/Article`, `Jurisdiction`, `Proceeding`, `Triggering Event`, `Period`, `Exclusions`, `Extensions`, `Condonation Rule`, `Effective Dates`, `Source Reference`, `Verification Status`) and exposes an explicit 1:1 `RULE_CAPABILITY_REGISTRY` (`implemented_and_tested`: 8 statutory limitation rules including `ARB_34_3` with 30-day outer extension cap; `metadata_only`: `CPA_69`, `CGST_107`, `CPC_O8_R1`), plus lease-registration and writ-laches evaluators.
   - Evaluates statutory deadlines deterministically with reachable extension logic separating `within_limit`, `ambiguous`, `potentially_extendable`, `condonable_expired`, `expired`, and `unresolved` (`CalculationRecord` includes `fact_status`, `rule_status`, `conclusion_type`, `statutory_version`, `authority_source_status`, `missing_facts`, `extension_days`, and `extended_deadline`).
   - Enforces `Income-tax Act, 1961 s.275(1)(a)` vs. `s.275(1)(c)` precondition checks (`no_assess_appeal`, `has_assess_appeal`, `s.253`, `conflicting_evidence` -> `unresolved`, `unknown` -> `unresolved`) across every branch via `_verify_income_tax_rule`, propagating `conflicting_tax_year_evidence` and `conflicting_versions` so old assessment/penalty dates never override contradictory tax-year evidence; gates `BNSS s.262(1)` discharge timing strictly on verified FIR/proceeding commencement dates rather than `copies_supplied_230`.
   - Never silently substitutes `context.today` when required filing or application dates are missing (`status = "unresolved"`), and never asserts unverified time-bars or critical findings when authority verification fails or facts are incomplete.

3. **Strict Clause-Level, Version & Effective-Date Authority Verification (`review_component/authority.py`):**
   - `AuthorityResolver` independently verifies canonical Act identity (`wrong_act`), exact unit (`wrong_unit` — preventing `section` vs `article` vs `schedule` mix-ups), exact base section (`wrong_section`), exact subsection/clause (`wrong_subsection`, `clause_not_isolated`), statutory version/amendment effective dates (`future_effective_amendment`, `outdated_version`, `superseded_version`, `conflicting_versions`, `missing_effective_date`), repeal/savings provisions (`repealed_not_saved`, `not_applicable_due_to_savings` via `Income-tax Act, 2025 s.536(2)`, `BNSS s.531(2)`, and `BSA s.170(2)`, failing closed under `require_savings_when_undated=True` and `savings_conflict=True` when tax-year or criminal-transition applicability is missing, conflicting, or ineligible), and clause-scoped legal proposition checks (`partial_match`, `conflicting_text`, `proposition_not_established`).
   - Preserves `source_id`, UTC `retrieved_at`, `statutory_version`, `subsection`, `relevant_date`, `amendment_effective_date`, `version_applicable`, `effective_date_status`, `savings_note`, `matched_keywords`, `missing_keywords`, and `matched_excerpt`.
   - Enforces handle provenance: unverified or fabricated `[cite:...]` / `[sec:...]` handles and untagged bare case citations are stripped or converted to `[unverified: ...]`.

4. **General Legal Rule Engine (`review_component/rule_engine.py`):**
   - Executes deterministic statutory checks gated by `vs.is_authoritative`: `POCSO s.19/21` mandatory police/SJPU reporting, `HMA s.19` petitioner-residence jurisdiction defects, `Companies Act s.2(85)` small-company holding/subsidiary proviso omissions, `Social Security Code s.2(26)` contractor-worker headcount thresholds, `CPC Order VIII` unanswered pleading paragraphs, `Income-tax s.270A(7)` penalty-rate errors (strictly gated by established pre-`01.04.2026` tax-year savings under `s.536(2)`), and `BSA s.63` vs. `IEA s.65B` post-`01.07.2024` transitions (using proceeding commencement/FIR dates rather than arbitrary document or `service_termination` dates, and respecting `BSA s.170(2)` / `BNSS s.531(2)` savings when established).

5. **Fault-Isolated Pipeline, Modes, Cost/Model Guards & Telemetry (`review_component/__init__.py`, `llm.py`, `budget.py`, `postprocess.py`, `providers.py`, `benchmark_r4.py`):**
   - Exposes three strictly separated evaluation modes in `review(..., mode=...)`: `"deterministic_only"`, `"ai_only"` (deterministic findings, prechecks, prefetched hints, and failure fallbacks completely disabled), and `"hybrid"` (code-first + AI-second merge).
   - Enforces strict model pinning (`validate_model_id`, `verify_model_availability`, zero silent model fallback on HTTP retries) and hard pre-request USD budget protection (`BudgetGuard` & `ModelPricing`: rejects unset budgets, missing/unknown pricing as `unknown`, and missing response usage as `"unknown"` debited against worst-case estimates).
   - Captures per-case `.trace.json` telemetry (model ID/version, prompt version `r4.0`, temperature, input/output tokens, estimated/actual cost, latency, logical & HTTP requests, retries, timeouts, raw responses with secret redaction, deterministic/AI/merged/suppressed/duplicated/conflicting/lost findings).
   - Merges overlapping deterministic + AI findings into `provenance: "both"`, alongside `"deterministic"` and `"ai"` labels, 4-tier `side` resolution (`stated` -> `from_document` -> `assumed` -> `not_needed`), and `critical`-first severity ranking while preserving valid deterministic findings on AI crash/timeout/invalid JSON/`could_not_review`/budget exhaustion.

---

## 2. Verification & Measurement (Offline Verification Phase)

> **Scope disclosure:** Live OpenRouter calls were intentionally excluded during Round 1–Round 4 Offline Preparation (`NullAIProvider` / `MockAIProvider` only; `$0.00` live API spend). Fresh live `ai_only` and `hybrid` OpenRouter evaluations are **NOT RUN** pending explicit user credentials, verified model catalog, budget cap, and run-count approval. Historical live OpenRouter results (`runs/v3_full`) remain preserved on `main` (and tracked in `runs/v3_full/`) and are strictly separated below from fresh deterministic and synthetic offline sample runs.

### Automated Unit & Hardening Regression Tests
- **`106/106` offline unit & regression tests passing** (`tests/test_review_component.py` [24], `tests/test_limitation_engine.py` [9], `tests/test_rules_and_calibration.py` [10], `tests/test_round2_hardening.py` [16], `tests/test_round3_authority.py` [14], `tests/test_round3_1_transitions.py` [13], `tests/test_round3_2_cross_path.py` [11], `tests/test_round4_harness.py` [9]):
  - **Round 4 Offline Harness Suite (`test_round4_harness.py`, 9 tests):** proves `ai_only` isolation (deterministic findings, prechecks & fallback disabled), `hybrid` overlap/disjoint/duplicate/suppression/conflict auditing, deterministic preservation on `BudgetExceededError` & AI failure, strict model validation & catalog check (no silent fallback on `openai/gpt-5.6-luna` or custom IDs), pre-request USD budget blocking, missing pricing/usage treated as `"unknown"` (never zero), retry limits & secret redaction, complete `.trace.json` telemetry without answer-key leakage, repeatability across 3 runs, and hard refusal of unapproved live API calls.
  - **Round 3.2 Cross-Path Transition & Savings Suite (`test_round3_2_cross_path.py`, 11 tests):** `BNSS s.262(1)` transition gating across pre-cutoff incident + post-cutoff copies without FIR date (`missing_effective_date` / `unresolved`), pre-cutoff FIR + post-cutoff copies (`not_applicable_due_to_savings` via `BNSS s.531(2)`), post-cutoff FIR + post-cutoff copies (`verified` against FIR date), conflicting FIR/proceeding dates (`conflicting_versions` / `unresolved`), copies/document/`service_termination`-only cases (`unresolved`, never inferring transition from `copies_supplied_230`); plus Income-tax conflict propagation across `s.253`, missing-receipt `s.246/246A`, `s.249(2)(b)`, and pre-`01.04.2026` assessment orders (`conflicting_versions` / `conflicting_tax_year_evidence` preserved with zero false `s.275` findings) and preserved pre-2026 savings cases.
  - **Round 3.1 Transition-Date & Tax-Savings Suite (`test_round3_1_transitions.py`, 13 tests):** `BSA`/`BNSS` `01.07.2024` commencement boundary (before/on/Jul-Dec 2024/2025), pre-cutoff `service_termination` ignored as criminal savings, pre-cutoff FIR with later document date preserved as saved, conflicting incident/proceeding dates & missing proceeding date fail-closed (`unresolved`), plus `Income-tax Act` post-`01.04.2026` no-savings, qualifying saved tax year, conflicting tax years, missing tax-year evidence, and verified `s.536(2)` clause with ineligible `Tax Year 2026-27`/`A.Y. 2027-28`.
  - **Round 3 Adversarial Authority & Version Suite (`test_round3_authority.py`, 14 tests):** exact Act/unit/section/subsection/version verification, wrong subsection & unisolated clause rejection, wrong unit rejection, sibling-subsection keyword leakage rejection (Art. 116(b) vs (a), Companies s.2(85) vs (6), IT s.275(1)(a) vs (b)), outdated text & unsaved repeal, real-DB future-effective amendment rejection (`IT s.275 Note 22 w.e.f. 1-4-2025` tested on `2024-05-10`), dual-version selection & overlapping conflict rejection, missing effective-date & `BNSS s.531(2)` savings exclusion, snippet-only & unavailable failure, wrong Act with matching number/year (`Specific Relief Act, 1963` vs `Limitation Act, 1963` s.12), keyword-present proposition decoy rejection, and clause-level verification of all `11` `LIMITATION_RULES` plus `14` `rule_engine` clauses in `data/extract.sqlite`.
  - **Round 2 Hardening (`test_round2_hardening.py`, 16 tests):** AI provider timeout/exception/empty/malformed-JSON/`could_not_review` isolation, partial-review preservation, `both`/`deterministic`/`ai` provenance deduplication, `potentially_extendable` & `ARB_34_3` 30-day outer cap, missing-date no-`today`-substitution, 6-case `IT_275` precondition matrix, `RULE_CAPABILITY_REGISTRY` consistency, 8 authority strictness cases, and unresolved-authority uncertainty controls.
  - **Core & Rule Suites (43 tests):** leap years, quarter-end math, `Art. 116` & `s.12` ambiguity, saving clauses (`01.07.2024`), `POCSO s.19`, `HMA s.19`, `Companies Act s.2(85)`, contradictions, worker thresholds, blank-trap rejection, fake-handle stripping, multilingual scripts (`hindi`, `marathi`, `telugu`), and repeatability.

### Offline 30-Case Benchmark (`tests/benchmark_offline.py` -> git-ignored `runs/v4_offline/`)
- **Fresh Deterministic Only (`0` LLM calls, `115` SQLite lookups, `$0.00` spend):**
  - **Format validity (`trial_kit.validate`):** **`30/30` (`100%`)**
  - **`review_kind` accuracy:** **`30/30` (`100%`)**
  - **`handoff` accuracy:** **`29/30`** (`96.7%`)
  - **Side posture alignment:** **`28/30`** (`93.3%`)
  - **Emitted findings / planted recall / precision:** **`16` emitted**, **`15/235` recalled**, **`15/16` precision (`93.8%`)**
  - **Traps hit (false positives):** **`0/109`**
  - **Authority handles valid:** **`18/18`**
  - **Severity exact match:** **`15/15` (`100%`, `0` promotions, `0` demotions)**
  - **Latency:** **`565.59 ms` mean, `3994.89 ms` max**
- **CEO 6-Case Named Regression (`D01, D02, D09, D12, D16, D23` x `3` runs each):**
  - **`6/6` target defects found deterministically** (`D01 P1`, `D02 P2`, `D09 P7`, `D12 P1`, `D16 P1`, `D23 P1`), **`0` traps**, **`6/6` repeatable across `3` runs**.
- **Historical `v3_full` Offline Replay (historical `v3_full` AI outputs + fresh Round 2/3 deterministic merger/calibrator):**
  - **Valid schema & evidence:** **`30/30`**
  - **Emitted findings & provenance:** **`240`** total (`both: 8`, `ai: 224`, `deterministic: 8`)
  - **Planted recall / traps / authority:** **`126/235` recalled**, **`15/109` traps** (unchanged historical AI false alarms), **`225/225` valid handles**
  - **Severity exact match:** **`90/126` (`71.4%`, `30` promotions with `12` `important -> critical`, `6` demotions with `4` `critical -> important`)**
  - **CEO named defects:** **`6/6` found**.

---

## 3. Known Limitations & Items Requiring Human / DB Review

1. **`metadata_only` Limitation Rules:**
   - `CPA_69`, `CGST_107` (note s.107(4) grants 1 calendar month extension rather than fixed 30 days), and `CPC_O8_R1` (dual 90d ordinary vs 120d Commercial Courts caps) remain explicitly marked `metadata_only` in `RULE_CAPABILITY_REGISTRY`.
2. **Pre-01.04.2025 `Income-tax Act s.275` Text & Gazette Commencement Notes Missing from Extract DB:**
   - `data/extract.sqlite` holds only post-01.04.2025 `s.275` wording (`Note 22: Sub. by Act No. 7 of 2025, w.e.f. 1-4-2025`), so pre-01.04.2025 tax assessment penalty dates fail closed (`future_effective_amendment` -> `unresolved`) instead of guessing prior law.
   - `BNSS` (`s.1` / `s.262`), `BSA` (`s.1` / `s.63`), `Limitation Act Art. 116`, and substituted bracketed clauses (`NI Act s.138(b)` footnote `5`, `HMA s.19(iiia)` footnote `2`) omit explicit gazette commencement/`w.e.f.` dates in `extract.sqlite`, causing `require_effective_date=True` strict mode to return `missing_effective_date` until full bare-act footnotes are supplied.
3. **AI-Second Precedent & Ambiguity Reasoning Not Yet Re-Evaluated Live:**
   - Fresh live hybrid evaluation (`OpenRouterProvider`) was explicitly deferred from Round 2 and Round 3 (`NOT RUN`). Unreplayed semantic items across attached judgment PDFs and commercial drafting require the dedicated live OpenRouter phase.
4. **Legacy Historical `v3_full` Artifacts:**
   - Historical `runs/v3_full` remains in git only as the pre-refactor baseline reference and retains `15` historical AI traps during offline replay.
