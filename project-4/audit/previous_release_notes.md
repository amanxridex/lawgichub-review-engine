# Archived before the 15 December review

# Project 4 Notes — Part 1 (`income_tax_2025` Bidirectional Crosswalk)

> **Scope & Status:** Per the phased delivery scope, this deliverable completes **Part 1 (`income_tax_2025`: Income-tax Act, 2025 [`30 of 2025`] vs. Income-tax Act, 1961 [`43 of 1961`], reference date `2026-04-01`)** with exhaustive hierarchical statutory inventories, honest granular accounting, official-source investigations, mutation-tested validation, and an automated independent accuracy audit. **Part 2 (Labour Codes)** and **Part 3 (legislative repeal register)** have **not** been started. All unrelated projects (`project-1`, `project-2`, `project-3`, `pdf_downloader`) are untouched.
>
> **Verification Caveat:** 100% provision accounting does **not** claim 100% legal equivalence without counsel sign-off. All verification reported here is **automated deterministic verification** (independent statutory text/inventory cross-checks and stratified sampling). **Human legal counsel review has not been performed.**

---

## 1. Before vs. After Coverage & Accounting Summary

Comparing the Phase 0 frozen handoff state (`audit/final_repair_baseline.json`) and earlier pre-collision baseline (`audit/pre_repair_baseline.json`) against the **Final Verified Deliverable**:

| Metric | Pre-Collision Baseline (`8,634`) | Frozen Handoff (`10,900`, Phase 0) | Final Verified Deliverable |
|---|---:|---:|---:|
| **1961 top-level units** | `910 / 910` | `910 / 910 (100.00%)` | **`910 / 910 (100.00%)`** *(incl. 74 embedded omitted stubs)* |
| **2025 top-level units** | `553 / 553` | `553 / 553 (100.00%)` | **`553 / 553 (100.00%)`** *(466 finer-mapped; 82 top-level only)* |
| **1961 granular inventory** | `12,611` excl. chaps | `12,792` excl. chaps (`12,834` incl. `42`) | **`12,792`** excl. chaps (`12,834` incl. `42` chaps) |
| **2025 granular inventory** | `9,123` excl. chaps | `9,497` excl. chaps (`9,520` incl. `23`) | **`9,497`** excl. chaps (`9,520` incl. `23` chaps) |
| **1961 accounting coverage (excl. chaps)** | `98.42%` | `100.00%` | **`12,792 / 12,792 (100.00%)`** |
| **2025 accounting coverage (excl. chaps)** | `97.90%` | `100.00%` | **`9,497 / 9,497 (100.00%)`** |
| **1961 strict confirmed (excl. chaps)** | `56.49%` *(leaf: `58.98%`)* | `60.87%` *(leaf: `67.68%`)* | **`7,944 / 12,792 (62.10%)`** *(leaf: `6,036 / 8,808 = 68.53%`)* |
| **2025 strict confirmed (excl. chaps)** | `78.83%` *(leaf: `80.08%`)* | `84.45%` *(leaf: `90.18%`)* | **`8,327 / 9,497 (87.68%)`** *(leaf: `6,492 / 7,037 = 92.26%`)* |
| **1961 partially mapped parents** | `78` *(pre-descendant check)* | `831` *(recomputed `831`->`765`)* | **`765`** *(downgraded if any descendant is `unconfirmed`)* |
| **2025 partially mapped parents** | `82` *(pre-descendant check)* | `668` | **`534`** *(downgraded if any descendant is `unconfirmed`)* |
| **Duplicate parser `_DUP` / `/ALT` IDs** | `391` (`199` + `192`) | `0` | **`0`** *(`391 / 391` resolved at parser source; `0` unresolved)* |
| **Missing non-chapter granular nodes** | `0` *(excl. dups)* | `0` (`2025`) + `0` (`1961`) | **`0` (`2025`)** + **`0` (`1961`)** |
| **Mapping `pairs` (`confirmed`)** | `8,634` | `10,900` | **`11,129`** (`same: 2,107`, `partly: 2,159`, `merged: 2,006`, `split: 2,198`, `moved: 2,659`) |
| **`new_only` / `old_only` entries** | `47` / `2,881` | `48` / `3,024` | **`71`** / **`3,062`** *(confirmed no-counterpart excl. chaps: `73` / `3,061`)* |
| **`unconfirmed` entries** | `3,867` | `1,891` *(`759` + `1,151` nodes)* | **`1,576`** *(`563` 2025 nodes + `1,022` 1961 nodes; `1,891/1,891` investigated)* |
| **`conflicts` investigated / reverified** | `153` logged | `153 / 153` | **`153 / 153` reverified against post-Phase-3 map (`0` unresolved)** |
| **Flagged audit ledger (`52` baseline)** | `234` (`seed=42`) | `52 / 566` *(truncated `[:50]`/`[:25]`)* | **`52 / 52` adjudicated (incl. `#562`, `#563`); zero audit truncation** |
| **Parser exceptions** | `0` unhandled (`4` logged) | `0` unhandled (`4` logged) | **`0` unhandled** (`4` logged `LOADER_REPAIR` entries; `0` orphaned/empty leaves) |
| **Unit & mutation tests** | `8 / 8` passing | `12 / 12` passing | **`18 / 18` passing** *(both `python` & `python -O`, incl. 16 mutation + integrity tests)* |
| **Independent expanded audit sample** | `234` (`seed=42`) | `566` (`seed=20260401`) | **`1,027` pairs** (`1,000` stratified + `27` targeted, `seed=20261215`) + `70` spot-checks |

---

## 2. Granular Breakdown by Provision Type

From [`audit/coverage_report.md`](./audit/coverage_report.md) (generated `2026-12-14T22:23:30Z`; zero `missing`, zero `_DUP` duplicates):

### Income-tax Act, 2025 (`9,520` inventory nodes; `9,497` excl. `23` chapters)
| Provision Type | Confirmed | Partial Parent | `new_only` | `unconfirmed` | Missing | Duplicate |
|---|---:|---:|---:|---:|---:|---:|
| `chapter` | 23 | 0 | 0 | 0 | 0 | 0 |
| `section` | 364 | 166 | 3 | 1 | 0 | 0 |
| `subsection` | 1,916 | 120 | 8 | 103 | 0 | 0 |
| `clause` | 3,140 | 67 | 7 | 228 | 0 | 0 |
| `sub_clause` | 1,204 | 11 | 2 | 115 | 0 | 0 |
| `item` / `sub_item` | 420 | 11 | 0 | 28 | 0 | 0 |
| `definition` | 104 | 5 | 1 | 2 | 0 | 0 |
| `proviso` | 1 | 0 | 0 | 0 | 0 | 0 |
| `savings_provision` / `repealed` / `omitted` | 12 | 2 | 25 | 2 | 0 | 0 |
| `schedule` / `schedule_part` / `schedule_paragraph` | 98 | 37 | 1 | 9 | 0 | 0 |
| `schedule_clause` / `schedule_note` | 604 | 16 | 15 | 45 | 0 | 0 |
| `table` / `table_column` / `table_row` | 464 | 99 | 11 | 30 | 0 | 0 |

### Income-tax Act, 1961 (`12,834` inventory nodes; `12,792` excl. `42` chapters)
| Provision Type | Confirmed | Partial Parent | `old_only` | `unconfirmed` | Missing | Duplicate |
|---|---:|---:|---:|---:|---:|---:|
| `chapter` | 40 | 0 | 2 *(empty omitted chaps `VI-B`, `XII-C`)* | 0 | 0 | 0 |
| `section` | 393 | 234 | 187 | 2 | 0 | 0 |
| `subsection` | 1,576 | 206 | 594 | 116 | 0 | 0 |
| `clause` | 3,219 | 171 | 846 | 385 | 0 | 0 |
| `sub_clause` | 911 | 43 | 228 | 102 | 0 | 0 |
| `item` / `sub_item` | 280 | 2 | 67 | 64 | 0 | 0 |
| `definition` | 86 | 7 | 1 | 1 | 0 | 0 |
| `proviso` | 696 | 33 | 252 | 233 | 0 | 0 |
| `explanation` | 560 | 43 | 165 | 114 | 0 | 0 |
| `omitted_provision` / `repealed` / `transitional` / `savings` | 1 | 1 | 287 | 0 | 0 | 0 |
| `schedule` / `schedule_part` / `schedule_paragraph` / `schedule_clause` | 187 | 23 | 407 | 4 | 0 | 0 |
| `table` / `table_row` | 35 | 2 | 27 | 1 | 0 | 0 |

*(Note: Eliminated the false inline-prose `ITA1961/CH_XVII_D` chapter node in `s. 285` and classified genuinely block-omitted empty chapters `VI-B` and `XII-C` cleanly as `old_only`, yielding `0` missing provisions across both chapters and non-chapter statutory items.)*

---

## 3. Methodology, Final Pipeline Repairs & Official Sources

All `8` primary and reference source artifacts with SHA-256 checksums are documented in [`audit/source_manifest.json`](./audit/source_manifest.json):
1. **Compact Redistributable Statutory Snapshot ([`sources/income_tax_acts_snapshot.json.gz`](./sources/income_tax_acts_snapshot.json.gz), `1.33 MB`, SHA-256 `d2aa378140b4...`):** Deterministic gzipped JSON export of all `553` (2025) and `836` (1961) statutory units from `data/extract.sqlite` (excluded from Git via `.gitignore`). Enables fresh offline checkouts to rebuild bit-identical inventories (`0` hash diffs) and run the full pipeline cleanly without `extract.sqlite`.
2. **CBDT Finance Act, 2026 Portal Index ([`sources/cbdt_act2025_index.json.gz`](./sources/cbdt_act2025_index.json.gz)):** `553` portal entries.
3. **CBDT Enacted Compare API ([`sources/cbdt_incometaxactcompares.json.gz`](./sources/cbdt_incometaxactcompares.json.gz)):** `1,943` items (`1,368` Acts, `363` Rules, `212` Forms).
4. **CBDT Bill Clause Utility ([`sources/cbdt_utilityincometaxacts.json.gz`](./sources/cbdt_utilityincometaxacts.json.gz)):** `1,156` clause comparison items.
5. **CBDT 22-Page Bill Navigator ([`sources/new_bill_navigator_pages.json`](./sources/new_bill_navigator_pages.json)).**
6. **Income-tax (Amendment) Ordinance, 2026 [No. 2 of 2026] ([`sources/ordinance_2_2026.txt`](./sources/ordinance_2_2026.txt)):** Inserts `Schedule IV` `Table: Sl. Nos. 13D, 13E, Note 4` deemed effective `2026-04-01`.
7. **CBDT Official Transition FAQs ([`sources/faqs_transition_536.txt`](./sources/faqs_transition_536.txt), `F. No. 370149/107/2026-TPL`):** `23` Q&As on `s. 536`.
8. **Consolidated SQLite Corpus (`data/extract.sqlite`, local-only, `.gitignore`d):** Original raw store used to generate `sources/income_tax_acts_snapshot.json.gz`.

### Final Completion Stages (`project-4/code/`)
1. **Audit Truncation Elimination ([`audit_sample.py`](./code/audit_sample.py), [`analyse_mapping_gaps.py`](./code/analyse_mapping_gaps.py)):** Removed `anomalies[:50]` and `[:25]` slicing permanently; emits complete machine-readable `audit/all_flagged_pairs.json`, `audit/all_flagged_pairs.csv`, and `audit/audit_integrity_report.json` with disk round-trip parity checks and uncapped `all_missing_ids` in `audit/coverage_gaps.json`. Synthetic anomaly tests (`0, 1, 25, 26, 50, 51, 52, 100, 500, 2000`) confirm zero truncation.
2. **Numerical & Legal-Context Normalization + All 52 Flagged Adjudication ([`numeric_normalizer.py`](./code/numeric_normalizer.py), [`adjudicate_flagged_pairs.py`](./code/adjudicate_flagged_pairs.py)):** Normalizes spelled numbers (`twenty per cent` -> `20%`, `[Two] per cent` -> `2%`), compound lakh/crore amounts without prefix duplication (`two lakh and fifty thousand rupees` -> `250000`), Gazette backtick currency symbols, periods, dates, and strict bound operators (`not less than` -> `GTE` ahead of `LT`, `not below the rank` excluded, bare plural `exceed` -> `GT`), always pairing numeric agreement with statutory context checks (`audit_id_409_safe_for_same: true`, `audit_id_454_safe_for_same: true`). Fixed `_node_text_lookup` so Ordinance `TABLE2` no longer shadows `Schedule IV` (`AUDIT ID 563`). Adjudicated all `52 / 52` baseline flagged pairs (`audit/flagged_pair_adjudication.{json,md}`), plus expanded-audit repairs (`49` spurious/redundant edges removed, `43` replacements added, `7` obsolete entries moved to `old_only`, and verified `same` -> `partly`/`split` downgrades).
3. **Full Investigation of All `1,891` Frozen Unconfirmed Entries ([`final_resolve_unconfirmed.py`](./code/final_resolve_unconfirmed.py)):** Froze `UC_0001..UC_1891` (`audit/final_unconfirmed_queue.json`) and executed Passes A–G with checkpoints (`audit/final_repair_progress.json`). Resolved **`235`** confirmed mappings (`+235` `pairs`), retired **`24`** Phase 2 already-resolved entries, verified **`23`** Finance Act 2026 / Ordinance 2 of 2026 / omission `new_only` additions (`+23`, incl. footnote `ibid.` resolution on `439(11)(g)`), verified **`31`** abolished FBT/Investment Allowance/Development Rebate/historical bond/sunset/`[***]` `old_only` entries (`+31`), and honestly retained **`1,578 -> 1,576`** unresolved items with top candidates and review priorities (`audit/final_unconfirmed_resolution.json`, `audit/final_unconfirmed_summary.md`). Enforced word-boundary guards so active `s. 132A` / `s. 32AD` / `s. 17(2)(viii)` never trigger false `old_only`, disallowed `old_only`/`new_only` targets in candidate search, and blocked coarse whole-section absorption via `Gate D3`.
4. **Conflict Reverification, Fail-Closed Validators & End-to-End Offline Reproducibility ([`audit_investigations.py`](./code/audit_investigations.py), [`check_coverage.py`](./code/check_coverage.py), [`verify_reproducibility.py`](./code/verify_reproducibility.py)):** Reverified all `153 / 153` conflicts against the final post-Phase-3 map (`audit/conflict_review.json`); hardened `check_coverage.py` (under both `python` and `python -O`) to enforce zero overlap between `unconfirmed` and `pairs`/`new_only`/`old_only`, zero duplicate `new_only`/`old_only`, `1,891/1,891` & `52/52` ledger reconciliation, and `audit_integrity_report.json` parity; and upgraded `verify_reproducibility.py` to regenerate both inventories (`100%` exact hash match) AND run the complete from-scratch mapping pipeline in an isolated temporary directory without `extract.sqlite` or backups (`11,054` pairs from scratch vs `11,129` preserved-lineage pairs, edge-pair Jaccard `0.9231`, `100.0%` accounting coverage).

---

## 4. Applicability, Repeal & Savings Verification (`s. 536` & Transition Rules)

Verified clause-by-clause against enacted `2025 Act` text and CBDT Transition OM in [`audit/applicability_repeal_savings.json`](./audit/applicability_repeal_savings.json):
- **Commencement (`s. 1(3)`):** Enforced from **`2026-04-01`**; replaces dual *previous year / assessment year* terminology with unified **`tax year`** (`s. 3`, amended by Finance Act, 2026 — see footnotes 33–36 preserving pre-amendment historical notes).
- **Repeal & Savings (`s. 536(1)-(4)` + General Clauses Act, 1897 `s. 6`):**
  - `s. 536(1)` repeals `Act 43 of 1961` w.e.f. `2026-04-01`, **not** retroactively: `1961 Act` continues to govern all tax years / assessment years prior to `2026-04-01`.
  - All **`26` sub-clauses of `s. 536(2)` (`(a)`–`(v)` including `(h)(i)-(ii)`)** and all **`5` loss carry-forward Table rows (`s. 536(2)(m)`)** explicitly save pending proceedings, existing/reopened assessments, reassessments, appeals (`CIT(A)`, `ITAT`, `HC`, `SC`), refunds, penalties, prosecution, tax recovery, notifications/schemes/rules, unabsorbed depreciation (`32(2)` -> `536(2)(n)`), MAT/AMT credits, and loss carry-forwards.
  - All **`23` official CBDT Transition FAQ Q&As** (`F. No. 370149/107/2026-TPL`) cross-verified against `s. 536(2)`.

---

## 5. Independent Expanded Accuracy Audit Findings (`seed=20261215`, `n=1,027`)

Executed via [`code/audit_sample.py`](./code/audit_sample.py) using **character 4-gram containment/Jaccard, quoted-term/statute citation matching, container-child consensus verification, numeric/bound/period/context normalization** — independent of the generator heuristic:
- **Sample Size:** `1,000` stratified random pairs across `16` strata (including Phase 3 resolutions, all `5` relations: `same: 158, split: 197, moved: 239, partly: 235, merged: 198`; all `7` provision types: `clause: 225, proviso: 161, explanation: 169, table_row: 131, top_level: 123, subsection: 151, schedule: 67`) **+** `27` targeted high-risk pairs (`1,027` total + `70` `new_only`/`old_only`/`unconfirmed` spot-checks).
- **Verdict Counts ([`audit/accuracy_audit.md`](./audit/accuracy_audit.md)):**
  - `PASS`: **`874` (`85.10%`)**
  - `PASS_CONTAINER_CONSENSUS`: **`67` (`6.52%`)**
  - `PASS_STRUCTURAL_OR_INCORPORATED`: **`54` (`5.26%`)** *(combined automated pass: `995 / 1,027 = 96.88%`)*
  - `UNCERTAIN_NEEDS_HUMAN_REVIEW`: **`32` (`3.12%`)** *(concise container intros, tabular rewrites, paraphrased Schedule notes/clauses — all `32/32` exported cleanly in `audit/all_flagged_pairs.{json,csv}`)*
  - **`FLAG_RELATION_OVERCLAIM_SAME`: `0` (`0.00%`)** *(down from `11 -> 7 -> 5 -> 1 -> 0` after repairing genuine `same` overclaims including `478(3)`, `77(1)`, `298(1)(b)`, `Schedule XIII`, `363(5)`, `5(2)`, `2(22)(c)`, `17(1)`, `268(1)`, `303(1)`, `152(1)`, `273(7)(c)` plus Schedule XI/XIV Part swaps and bound-operator ordering)*
- **Audit Mode:** **Automated deterministic audit only** — human legal counsel sign-off has **not** been performed.

---

## 6. Remaining Limitations & Surprising Discoveries

### Remaining Limitations
1. **No Human Legal Sign-Off:** External legal reliance requires qualified Indian tax counsel sign-off, especially on the **`1,576`** retained `unconfirmed` entries (`563` 2025 + `1,022` 1961 nodes), the `32` automated low-overlap `UNCERTAIN_NEEDS_HUMAN_REVIEW` audit items (e.g., `Schedule VII [Note 4] <-> 10(30)`), and the `153` logged official-source divergences.
2. **Legacy Lineage vs. Fresh-Checkout Pipeline (`11,129` vs. `11,054` pairs):** `maps/income_tax_2025.json` preserves the audited Phase 0 lineage (`10,900` pairs + `1,891` frozen unconfirmed queue + `52` baseline flagged pairs -> `11,129` pairs). Rebuilding completely from scratch via `sources/` without historical migration produces `11,054` pairs (`0.9231` edge-pair Jaccard, `100.0%` accounting, `0` missing) — minor differences occur only where intermediate relation downgrades/migrations differed on boundary clusters.
3. **Container-Level Partial Counts (`534` in 2025; `765` in 1961):** Parent sections/subsections whose own subtree contains at least one `unconfirmed` child are honestly classified `partially_mapped` rather than strict-confirmed.
4. **`2` Empty Omitted 1961 Chapters & Exclusions:** `CHAPTER VI-B` and `CHAPTER XII-C` retain bare omitted chapter headers (`old_only`); `363` Income-tax Rules and `212` Forms in `cbdt_incometaxactcompares.json.gz` remain outside Part 1 Act-to-Act scope.

### Surprising Discoveries
1. **1961 -> 2025 Structural Flattening:** Our independent inventory verified **`1,214` provisos and `882` Explanations** in the `1961 Act`, versus only **`1` proviso (`s. 35`) and `0` Explanations** in the `2025 Act` — Parliament systematically dissolved provisos/Explanations into numbered subsections, clauses, and tabular rows.
2. **`74` Embedded Omitted Sections in 1961:** Over 70 omitted sections (`[Omitted by ...]`, e.g., `194L`, `80VVA` block) sit concatenated inside adjacent sections in the raw text store, shifting true 1961 top-level count from `836` to `910`.
3. **Post-Assent 2026 Amendments & Hidden Truncation Bugs:** Finance Act, 2026 (including cascading `"Inserted, ibid."` footnotes such as `s. 439(11)(g)`) and Ordinance No. 2 of 2026 modified enacted 2025 provisions w.e.f. `2026-04-01` while CBDT's live Compare API retained stale Bill/pre-amendment links (`271B -> 446`, `148A <-> 284`); meanwhile, `anomalies[:50]` truncation in prior audits concealed Schedule II/IV incorporation pairs `#562` and `#563`, and `"below the rank"` / `"not less than"` orderings skewed automated bound checks until hardened.

---

## 7. Maintenance Strategy & Estimated Update Cost

- **Automated Monitor (weekly + daily during Union Budget / Parliament / Ordinance windows):** Headless Chromium/Playwright diffing (`incometaxindia.gov.in` blocks bare HTTP with WAF `403`) across CBDT `/o/c/incometaxactcompares/`, `/o/c/utilityincometaxacts/`, Finance Act / Ordinance gazettes on `egazette.gov.in`, and SCI rulings -> runs [`code/build_provision_inventory.py`](./code/build_provision_inventory.py), [`code/build_income_tax_map.py`](./code/build_income_tax_map.py), [`code/check_coverage.py`](./code/check_coverage.py), [`code/verify_reproducibility.py`](./code/verify_reproducibility.py), and [`code/audit_sample.py`](./code/audit_sample.py) in CI (`fail-closed` on any regression), queuing only changed diffs & `unconfirmed`/`conflicts` for human tax counsel sign-off.
- **Estimated Operating Cost:** **\$10–\$20/mo** CI/crawler VM (`~₹850–₹1,700/mo`) + **\$5–\$15/mo** optional LLM pre-triage on statutory diffs (**\$30–\$50** in Finance Act month; `\$0` for core deterministic map pipeline) + **4–6 hrs/mo** qualified tax counsel QA (**~20 hrs** during Finance Act month).
