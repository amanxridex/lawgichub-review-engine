# Project 4 — Statutory Provision Crosswalk (`income_tax_2025`)

Deterministic Python 3.11+ standard-library pipeline for generating, auditing, and validating [`../maps/income_tax_2025.json`](../maps/income_tax_2025.json) (Income-tax Act, 2025 [`30 of 2025`] <-> Income-tax Act, 1961 [`43 of 1961`]).

## Dependencies & Source Preparation

- **Python:** `3.11+` using the **pure Python standard library only** (`pip install` is **not** required; zero external packages or LLM API keys needed).
- **Redistributable Official Inputs (`project-4/sources/` — standalone, NO `extract.sqlite` required):**
  - `project-4/sources/income_tax_acts_snapshot.json.gz` (`1.33 MB`): Deterministic compressed JSON export of all `553` (2025) and `836` (1961) statutory units (automatically used whenever `data/extract.sqlite` is absent on a fresh checkout).
  - `project-4/sources/`: Compressed official CBDT & Gazette snapshots (`cbdt_incometaxactcompares.json.gz`, `cbdt_utilityincometaxacts.json.gz`, `cbdt_act2025_index.json.gz`, `new_bill_navigator_pages.json`, `ordinance_2_2026.txt`, `faqs_transition_536.txt`). Large raw PDFs & `data/extract.sqlite` are excluded via `.gitignore`.

Verify sources (works with or without `data/extract.sqlite`) and refresh `audit/source_manifest.json` & `s. 536` verification without altering baseline historical reviews:

```bash
python code/prepare_sources.py --verify-only
python code/audit_investigations.py --mode refresh-manifest-and-536
```

## Scripts

- [`common.py`](./common.py): Canonical section/Schedule keys (`canon_base_key`), nested-paren CBDT ref parser (`parse_cbdt_ref`), inline footnote/continuation isolation (`clean_statute_text`, `extract_clean_lines`), sub-section/clause/proviso/Schedule-row slicing (`extract_slice`), numeric/rate/period substantive-difference detection (`detect_substantive_differences`), and statutory overlap verifier (`verify_text_overlap`).
- [`sources_io.py`](./sources_io.py): Loads `data/extract.sqlite` when present or seamlessly falls back to `sources/income_tax_acts_snapshot.json.gz`, repairs DB extractor splits (`2025 s. 2(16)-(112)` inside `s. 3`; `1961 unnumbered` inside `s. 211`), recovers omitted stubs (`443`, `447`), appends Ordinance No. 2 of 2026, and loads compressed CBDT tables.
- [`prepare_sources.py`](./prepare_sources.py): Generates/verifies the compact `sources/income_tax_acts_snapshot.json.gz` standalone bundle (`1.33 MB`).
- [`verify_reproducibility.py`](./verify_reproducibility.py): Rebuilds both statutory inventories (`100%` exact hash match) AND runs the full from-scratch mapping pipeline inside an isolated temp directory with `extract.sqlite` disabled (`NONEXISTENT_SQLITE`, no backups) and compares every field of the reconstructed release after replaying the decision ledger.
- [`diagnose_parser_collisions.py`](./diagnose_parser_collisions.py): Diagnoses and verifies resolution of all `391` baseline `_DUP` parser collisions (`audit/parser_collision_*.json`, `audit/canonical_id_migration.json`).
- [`build_provision_inventory.py`](./build_provision_inventory.py): Independent hierarchical parser building `audit/inventory_2025.json`, `audit/inventory_1961.json`, `audit/inventory_summary.json`, and `audit/parser_exceptions.json` with `0` `_DUP`/orphan/empty spans.
- [`granular_mapper.py`](./granular_mapper.py): Bidirectional child-level alignment inside matched clusters with substantive diff downgrade (`same` -> `partly`).
- [`build_income_tax_map.py`](./build_income_tax_map.py): Builds initial `project-4/maps/income_tax_2025.json` from `sources/`.
- [`migrate_and_revalidate_map.py`](./migrate_and_revalidate_map.py): One-time baseline migration preserving historical `8,634`-pair lineage (`audit/existing_mapping_revalidation.json`).
- [`resolve_unconfirmed.py`](./resolve_unconfirmed.py): Multi-pass resolution (Passes A–F) (`audit/unconfirmed_resolution.json`).
- [`numeric_normalizer.py`](./numeric_normalizer.py): Legally conservative normalizer for spelled numbers, percentages (`[Two] per cent`, `twenty per cent`), compound lakh/crore INR, Gazette backtick currency, dates, strict bound comparators (`not less than` -> `GTE` before `LT`), formulas, and statutory context checks.
- [`adjudicate_flagged_pairs.py`](./adjudicate_flagged_pairs.py): Source-verified adjudication & repair of all `52 / 52` baseline flagged pairs (incl. restored `#562`, `#563`, numeric `#409`, `#454`) plus expanded-audit Schedule/property/Merger/`same`-overclaim repairs (`audit/flagged_pair_adjudication.{json,md}`).
- [`final_resolve_unconfirmed.py`](./final_resolve_unconfirmed.py): Systematic Passes A–G investigation & resolution over all `1,891` frozen unconfirmed entries (`UC_0001..UC_1891`) -> `audit/final_unconfirmed_queue.json`, `audit/final_unconfirmed_resolution.json`, and `audit/final_unconfirmed_summary.md`.
- [`audit_investigations.py`](./audit_investigations.py): Generates `audit/source_manifest.json`, `audit/applicability_repeal_savings.json`, and `audit/conflict_review.json` (`153 / 153` reverified against post-Phase-3 map via `--mode phase4-conflicts`).
- [`apply_phase9_adjudication.py`](./apply_phase9_adjudication.py): Post-audit adjudication removing `36` verified false/spurious edges (`audit/phase9_adjudication.json`).
- [`analyse_mapping_gaps.py`](./analyse_mapping_gaps.py): Strict per-node accounting against independent inventories (parent mappings cannot conceal missing/unconfirmed children; uncapped `all_missing_ids`) -> `audit/coverage_gaps.json` and `audit/coverage_report.md`.
- [`check_coverage.py`](./check_coverage.py): Fail-closed validator active under both `python` and `python -O` (`CoverageValidationError`), enforcing zero `_DUP`/orphans/empty spans, zero missing provisions, zero duplicate edges/`new_only`/`old_only`, zero `unconfirmed` contradiction overlap, `1,891/1,891` & `52/52` ledger reconciliation, and `audit_integrity_report.json` parity.
- [`audit_sample.py`](./audit_sample.py): Zero-truncation automated independent audit (`audit/accuracy_audit.{json,md}`, `audit/all_flagged_pairs.{json,csv}`, `audit/audit_integrity_report.json`) with JSON/CSV round-trip parity verification (`seed=20261215`, `1,000` stratified + `27` targeted pairs + `70` spot-checks).


## Release commands

Use Python 3.11 from project-4. The generator uses Python standard library modules. The original migration commands are historical and should only run on a separate working copy.

```sh
python code/verify_reproducibility.py --export rebuilt-map.json
python code/analyse_mapping_gaps.py
python code/audit_sample.py --n 11098 --seed 20261215
python code/review_candidates.py
python code/section_review.py
python code/release_gate.py
python code/check_coverage.py
python -O code/check_coverage.py
python -m unittest discover -s code/tests -v
python -O -m unittest discover -s code/tests -v
```

The export filename must be unused. Omit the export option for verification alone. The verifier starts a fresh interpreter with hash seed zero in a temporary project-4 folder. Only code, sources and decisions enter the build. The verifier reads the release map and inventories after the subprocess finishes. It checks ordered inventory IDs and text hashes, then compares complete mapping objects, including notes, evidence, conflicts and metadata. The saved release timestamps are historical provenance. Fresh stage timestamps are excluded from the baseline fingerprint.

The source-only engine yields 11,060 pairs with the pinned seed. The versioned delta stores SHA-256 withdrawals, replacement records and ordered row digests. It preserves earlier human and automated editorial choices as data. Never auto-accept a changed baseline or regenerate a delta merely to satisfy a test. Review the differences and decision evidence first. The snapshot plus this ledger is required to reproduce all 11,123 entries.

For consumers, add code to the module search path and call release_gate.checked_pairs with the project-4 Path. It verifies the release digest and checks each audit reference before filtering. Counts in historical investigation ledgers may differ from the current release. See NOTE.md for the reconciliation.

The audit defaults to every pair. A partial sample cannot satisfy the release gate. Run exploratory samples on a separate working copy to avoid replacing the authoritative reports.
