# LawgicHub Review Component — Engineering Write-Up (`feature/deterministic-legal-review-v2`)

## 1. Architectural Shift: Code-First, AI-Second

In response to engineering and CEO audit feedback, `review_component` was refactored from a prompt-centric wrapper into a modular, **code-first, AI-second** legal verification engine implemented purely in Python 3.11 standard library:

1. **Deterministic Extraction (`review_component/extractors.py`):**
   - Indexes 1-based PDF `=== Page N ===` boundaries strictly matching `trial_kit.validate`, guaranteeing quotes are verbatim substrings on their true starting PDF page (never defaulting unlocated quotes to page `1`).
   - Implements calendar-exact arithmetic (`add_months`, `add_years`, `end_of_quarter`, `financial_year_end`) with leap-year (`Feb 28/29`) and varying month-length handling.
   - Extracts typed procedural events (assessment/penalty orders, demand notice service dates, civil decree pronouncement dates, certified-copy requisition/ready/delivery stamps, BNSS s.230 copy supply & application dates, lease date spans, criminal cutoff dates).
   - Extracts document consistency defects: sworn prior-application contradictions, tax/GST inclusive vs. exclusive clause conflicts, unanswered parawise reply paragraphs, worker headcount exclusion errors vs. statutory thresholds, itemized sum discrepancies, repeated prose sentences, and unverified pleadings.

2. **Structured Limitation Engine (`review_component/limitation.py` & `models.py`):**
   - Represents limitation rules as explicit inspectable `LimitationRule` records (`Act`, `Section/Article`, `Jurisdiction`, `Proceeding`, `Triggering Event`, `Period`, `Exclusions`, `Extensions`, `Condonation Rule`, `Effective Dates`, `Source Reference`, `Verification Status`).
   - Evaluates statutory deadlines deterministically and emits auditable `CalculationRecord`s (supporting `Income-tax Act, 1961 s.275(1)(a)` pre/post-01.04.2025 quarter rules & `s.249(2)(b)/(3)`, `Limitation Act, 1963 Art. 116(a)/(b)` + `s.12` certified copy exclusions + `s.5`, `BNSS s.262(1)`, `NI Act s.138/142`, `Registration Act s.17(1)(d)/49` + `TPA s.107`, `CPA 2019 s.69`, `Arbitration Act s.34(3)`, `CGST s.107`, `CPC O.VIII R.1`, and writ laches).
   - Explicitly detects ambiguous copy-exclusion intervals and refuses to assert unverified statutory time-bars when `lookups` resolution fails (`status = "unresolved"`).

3. **Database-Backed Authority Verification (`review_component/authority.py`):**
   - `AuthorityResolver` verifies statutory sections dynamically against `Lookups` (`get_section` / `get_judgment`) and records fetched handles cleanly in `handles_seen`.
   - Removes practice-case overfitting (e.g. removed `prefetch.py`'s prior special-case `s.249 -> s.275` heuristic in favor of general domain rule linking).
   - Enforces handle provenance: unverified or fabricated `[cite:...]` / `[sec:...]` handles and untagged bare case citations are stripped or converted to `[unverified: ...]`.

4. **General Legal Rule Engine (`review_component/rule_engine.py`):**
   - Executes deterministic statutory checks grounded via `AuthorityResolver`: `POCSO s.19/21` mandatory police/SJPU reporting, `HMA s.19` petitioner-residence jurisdiction defects, `Companies Act s.2(85)` small-company holding/subsidiary proviso omissions, `Social Security Code s.2(26)` contractor-worker headcount thresholds, `CPC Order VIII` unanswered pleading paragraphs, `Income-tax s.270A(7)` penalty-rate errors, and `BSA s.63` vs. `IEA s.65B` post-01.07.2024 transitions while respecting saving clauses (`BNSS s.531(2)`, `Income-tax Act, 2025 s.536(2)`).

5. **Deterministic Side Resolution & Severity Calibration (`review_component/side.py`, `severity.py`, `postprocess.py`):**
   - **4-tier `side` resolution (`stated` -> `from_document` -> `assumed` -> `not_needed`):** Eliminates false `assumed` classifications on one-sided pleadings/memos and avoids fabricating adversaries on neutral articles, government order studies, and disposed court orders.
   - **Severity calibration & `critical`-first ranking:** Enforces strict `critical` thresholds (statutory bars, lack of jurisdiction/registration, fatal sworn/contractual contradictions, uncapped exposure, mandatory criminal reporting duties), blocks inflation of index/typo/formatting slips, recovers genuine demoted criticals, deduplicates overlapping findings, and deterministically sorts `critical -> important -> minor` prior to assigning `rank`.
   - **Modular AI Provider Interface (`review_component/providers.py`):** Supports `NullAIProvider` (100% offline deterministic reviews), `MockAIProvider` (deterministic test replay), and `OpenRouterProvider` (`openai/gpt-5.6-luna`, `temperature=0.0`, `seed=42`, Amazon Bedrock preferred) for live AI-second reasoning on genuinely ambiguous legal and precedent issues.

---

## 2. Verification & Measurement (Offline Verification Phase)

> **Scope disclosure:** Live OpenRouter calls were intentionally excluded during this engineering phase. Historical live OpenRouter results (`runs/v3_full`) remain preserved on branch `main` and are strictly separated below from post-refactor offline results.

### Automated Unit Tests (`tests/test_review_component.py`, `tests/test_limitation_engine.py`, `tests/test_rules_and_calibration.py`)
- **`43/43` offline unit & synthetic tests passing in `5.89s`** (`python3.11 -m unittest discover -s tests -v`), covering:
  - **Category A (Limitation):** leap years (`Feb 29 -> Feb 28`), calendar months, exact deadline day vs. `+1` day, pre/post-01.04.2025 `s.275(1)(a)` quarter-end math, `Art. 116(a)` (90d) vs. `Art. 116(b)` (30d) + `s.12` certified-copy exclusion ambiguity handling, unresolved-lookup safety, and verification of all registered `LIMITATION_RULES` against `data/extract.sqlite`.
  - **Categories B–F:** criminal cutoff saving-clause safety (`01.07.2024`), `BSA s.63`, `POCSO s.19`, `HMA s.19`, `Companies Act s.2(85)`, contradictions, worker thresholds, unanswered paragraphs, deliberate blank-trap rejection, fake handle stripping, severity calibration & `critical`-first ranking, multilingual script validation (`hindi`, `marathi`, `telugu`), `MockAIProvider` hybrid merge, and 3x byte-for-byte repeatability.

### Offline 30-Case Benchmark (`tests/benchmark_offline.py` -> git-ignored `runs/v4_offline/`)
- **Pure Code-First Offline Engine (`0` LLM calls, `121` verified SQLite lookups):**
  - **Format validity (`trial_kit.validate`):** **`30/30` (`100%`)**
  - **`review_kind` accuracy:** **`30/30` (`100%`)**
  - **`handoff` accuracy:** **`29/30`** (`96.7%`)
  - **Side posture alignment:** **`28/30`** (`93.3%`)
  - **Traps hit (false positives):** **`0`** across all `30` cases
  - **Severity exact match:** **`15/15` (`100%`, `0` promotions, `0` demotions)**
  - **Latency:** **`0.77s` mean (`769.47 ms`), `5.26s` max (`5261.81 ms`)**; **`$0.00` spend**
- **CEO 6-Case Named Regression (`D01, D02, D09, D12, D16, D23` x `3` runs each):**
  - **`6/6` target defects found deterministically** (`D01 P1`, `D02 P2`, `D09 P7`, `D12 P1`, `D16 P1`, `D23 P1`), **`0` traps**, **`6/6` byte-for-byte repeatable across `3` runs**.
- **Deterministic Merger + Calibrator Offline Replay over Historical `runs/v3_full`:**
  - Applying the new deterministic findings merger, severity calibrator, and side resolver offline over the raw `v3_full` outputs improved:
    - CEO named defects: **`4/6` -> `6/6`**
    - Planted matches: **`123/235` -> `126/235`**
    - Severity exact match: **`68/123` (`55.3%`) -> `90/126` (`71.4%`)**, cutting `important -> critical` over-promotions from **`27` -> `12`** and `critical -> important` demotions from **`6` -> `4`**.

---

## 3. Known Limitations & Next Phase

1. **AI-Second Precedent & Ambiguity Reasoning Not Yet Re-Evaluated Live:**
   - Pure deterministic code targets statutory calculation, consistency, structure, and threshold rules (`15/235` deterministic core defects + `0` traps). Precedent misreading across attached judgment PDFs, commercial risk clauses in bespoke prose, and open-ended drafting polish (`~200+` semantic items) depend on the AI reasoning layer (`OpenRouterProvider`) and should be measured in the dedicated OpenRouter evaluation phase.
2. **Legacy Historical `v3_full` Artifacts:**
   - Historical `runs/v3_full` artifacts remain on `main` only as a baseline reference and contain `15` pre-refactor LLM false alarms that require live OpenRouter + upgraded Critic re-runs to re-measure end-to-end.
