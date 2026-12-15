# Project 4 Part 1 — Granular Coverage & Gap Analysis Report

Generated: `2026-12-14T17:15:19Z` | Total pairs in map: `1296` | Unconfirmed: `43` | Conflicts: `151`

## 1. Independent Verification of Top-Level vs Finer-Level Mapping

- **2025 Act sections/Schedules in `pairs`**: `549` total -> `43` with explicit subsection/clause/part/table mappings vs **`506` mapped only at top level**.
- **1961 Act sections/Schedules in `pairs`**: `634` total -> `12` with explicit subsection/clause/part mappings vs **`622` mapped only at top level**.

## 2. Separated Metrics (Non-Combined)

| Metric | Income-tax Act, 2025 | Income-tax Act, 1961 |
|---|---:|---:|
| 1. Structural inventory completeness (top-level units) | `553 / 553 (100.0%)` | `840 / 894 (93.96%)` |
| 2. Provision-level accounting coverage (excl. chapters) | `915 / 9121 (10.03%)` | `1148 / 12474 (9.2%)` |
| 3a. Strict confirmed provisions (excl. partially-mapped parents) | `265 / 9121 (2.91%)` | `233 / 12474 (1.87%)` |
| 3b. Confirmed operative leaf provisions | `264 / 6845 (3.86%)` | `231 / 8181 (2.82%)` |
| 3c. Partially mapped container parents | `629` | `658` |
| 4. Unconfirmed provision entries | `13` | `5` |
| 5. Completely missing provisions | `7999` | `11117` |
| 6. Parser exceptions / duplicate IDs | `0` err / `207` dup | `0` err / `209` dup |
| 7. Source-verified mapped items (`new text`+`old text`) | `905` | `907` |

## 3. Breakdown by Provision Type (Income-tax Act, 2025)

| Provision Type | Confirmed | Partial Parent | New-Only | Unconfirmed | Missing | Duplicate |
|---|---:|---:|---:|---:|---:|---:|
| `chapter` | 23 | 0 | 0 | 0 | 0 | 0 |
| `clause` | 19 | 10 | 0 | 0 | 2937 | 39 |
| `definition` | 61 | 29 | 1 | 1 | 20 | 0 |
| `item` | 0 | 0 | 0 | 0 | 399 | 59 |
| `omitted_provision` | 0 | 0 | 2 | 0 | 0 | 0 |
| `proviso` | 0 | 0 | 0 | 0 | 1 | 0 |
| `repealed_provision` | 0 | 0 | 0 | 0 | 1 | 0 |
| `savings_provision` | 0 | 1 | 0 | 0 | 37 | 2 |
| `schedule` | 0 | 12 | 0 | 4 | 0 | 0 |
| `schedule_clause` | 2 | 0 | 0 | 0 | 629 | 69 |
| `schedule_note` | 0 | 0 | 1 | 0 | 52 | 0 |
| `schedule_paragraph` | 0 | 1 | 0 | 0 | 120 | 0 |
| `schedule_part` | 0 | 5 | 0 | 0 | 3 | 0 |
| `section` | 76 | 456 | 2 | 0 | 0 | 0 |
| `sub_clause` | 0 | 0 | 0 | 0 | 1276 | 27 |
| `sub_item` | 0 | 0 | 0 | 0 | 72 | 2 |
| `subsection` | 21 | 33 | 0 | 4 | 2095 | 9 |
| `table` | 0 | 16 | 0 | 0 | 43 | 0 |
| `table_row` | 86 | 66 | 2 | 4 | 314 | 0 |

## 4. Breakdown by Provision Type (Income-tax Act, 1961)

| Provision Type | Confirmed | Partial Parent | Old-Only | Unconfirmed | Missing | Duplicate |
|---|---:|---:|---:|---:|---:|---:|
| `chapter` | 29 | 13 | 0 | 0 | 3 | 0 |
| `clause` | 39 | 77 | 15 | 0 | 3017 | 74 |
| `definition` | 62 | 24 | 6 | 0 | 0 | 0 |
| `explanation` | 0 | 0 | 0 | 0 | 838 | 38 |
| `item` | 1 | 0 | 0 | 0 | 542 | 3 |
| `omitted_provision` | 0 | 0 | 33 | 0 | 228 | 0 |
| `proviso` | 1 | 1 | 0 | 1 | 1208 | 2 |
| `repealed_provision` | 0 | 0 | 0 | 0 | 1 | 0 |
| `savings_provision` | 0 | 1 | 0 | 0 | 0 | 0 |
| `schedule` | 0 | 4 | 7 | 0 | 0 | 0 |
| `schedule_clause` | 0 | 0 | 0 | 0 | 287 | 26 |
| `schedule_paragraph` | 0 | 0 | 0 | 0 | 196 | 7 |
| `schedule_part` | 0 | 0 | 0 | 0 | 19 | 0 |
| `section` | 105 | 524 | 186 | 1 | 0 | 0 |
| `sub_clause` | 20 | 0 | 1 | 1 | 2270 | 32 |
| `sub_item` | 0 | 0 | 0 | 0 | 28 | 0 |
| `subsection` | 5 | 26 | 0 | 2 | 2419 | 27 |
| `table` | 0 | 1 | 0 | 0 | 12 | 0 |
| `table_row` | 0 | 0 | 0 | 0 | 52 | 0 |
| `transitional_provision` | 0 | 0 | 4 | 0 | 0 | 0 |
