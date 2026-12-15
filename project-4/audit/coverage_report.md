# Project 4 Part 1 — Granular Coverage & Gap Analysis Report

Generated: `2026-12-14T23:39:17Z` | Total pairs in map: `11123` | Unconfirmed: `1579` | Conflicts: `153`

## 1. Independent Verification of Top-Level vs Finer-Level Mapping

- **2025 Act sections/Schedules in `pairs`**: `548` total -> `468` with explicit subsection/clause/part/table mappings vs **`80` mapped only at top level**.
- **1961 Act sections/Schedules in `pairs`**: `637` total -> `528` with explicit subsection/clause/part mappings vs **`109` mapped only at top level**.

## 2. Separated Metrics (Non-Combined)

| Metric | Income-tax Act, 2025 | Income-tax Act, 1961 |
|---|---:|---:|
| 1. Structural inventory completeness (top-level units) | `553 / 553 (100.0%)` | `910 / 910 (100.0%)` |
| 2. Source extraction completeness | `9497 / 9497 (100.0%)` | `12792 / 12792 (100.0%)` |
| 3. Provision-level accounting coverage (excl. chapters) | `9497 / 9497 (100.0%)` | `12792 / 12792 (100.0%)` |
| 4a. Strict confirmed provisions (subtree-complete) | `8327 / 9497 (87.68%)` | `7954 / 12792 (62.18%)` |
| 4b. Confirmed operative leaf provisions | `6497 / 7037 (92.33%)` | `6042 / 8808 (68.6%)` |
| 4c. Confirmed no-counterpart (`new_only` / `old_only`) | `73 / 9497 (0.77%)` | `3059 / 12792 (23.91%)` |
| 4d. Partial mapping container parents | `535 / 9497 (5.63%)` | `760 / 12792 (5.94%)` |
| 5. Unconfirmed provisions | `562 / 9497 (5.92%)` | `1019 / 12792 (7.97%)` |
| 6. Completely missing / ambiguous provisions | `0` miss / `0` amb | `0` miss / `0` amb |
| 7. Parser exceptions / duplicate IDs | `0` err / `0` dup | `0` err / `0` dup |
| 8. Source-verified mapped items (`new text`+`old text`) | `8835 / 9497 (93.03%)` | `8754 / 12792 (68.43%)` |

## 3. Breakdown by Provision Type (Income-tax Act, 2025)

| Provision Type | Confirmed | Partial Parent | New-Only | Unconfirmed | Missing | Duplicate |
|---|---:|---:|---:|---:|---:|---:|
| `chapter` | 23 | 0 | 0 | 0 | 0 | 0 |
| `clause` | 3139 | 67 | 7 | 229 | 0 | 0 |
| `definition` | 104 | 5 | 1 | 2 | 0 | 0 |
| `item` | 318 | 10 | 0 | 25 | 0 | 0 |
| `omitted_provision` | 0 | 0 | 2 | 0 | 0 | 0 |
| `proviso` | 1 | 0 | 0 | 0 | 0 | 0 |
| `repealed_provision` | 1 | 0 | 0 | 0 | 0 | 0 |
| `savings_provision` | 11 | 2 | 23 | 2 | 0 | 0 |
| `schedule` | 3 | 13 | 0 | 0 | 0 | 0 |
| `schedule_clause` | 552 | 17 | 14 | 35 | 0 | 0 |
| `schedule_note` | 49 | 1 | 1 | 11 | 0 | 0 |
| `schedule_paragraph` | 95 | 17 | 1 | 8 | 0 | 0 |
| `schedule_part` | 2 | 6 | 0 | 0 | 0 | 0 |
| `section` | 370 | 160 | 3 | 1 | 0 | 0 |
| `sub_clause` | 1203 | 12 | 2 | 115 | 0 | 0 |
| `sub_item` | 101 | 1 | 0 | 4 | 0 | 0 |
| `subsection` | 1922 | 121 | 8 | 96 | 0 | 0 |
| `table` | 23 | 33 | 0 | 0 | 0 | 0 |
| `table_column` | 37 | 25 | 0 | 4 | 0 | 0 |
| `table_row` | 396 | 45 | 11 | 30 | 0 | 0 |

## 4. Breakdown by Provision Type (Income-tax Act, 1961)

| Provision Type | Confirmed | Partial Parent | Old-Only | Unconfirmed | Missing | Duplicate |
|---|---:|---:|---:|---:|---:|---:|
| `chapter` | 40 | 0 | 2 | 0 | 0 | 0 |
| `clause` | 3215 | 172 | 846 | 388 | 0 | 0 |
| `definition` | 86 | 7 | 1 | 1 | 0 | 0 |
| `explanation` | 561 | 43 | 165 | 113 | 0 | 0 |
| `item` | 234 | 2 | 55 | 60 | 0 | 0 |
| `omitted_provision` | 1 | 0 | 282 | 0 | 0 | 0 |
| `proviso` | 700 | 32 | 252 | 230 | 0 | 0 |
| `repealed_provision` | 0 | 0 | 1 | 0 | 0 | 0 |
| `savings_provision` | 0 | 1 | 0 | 0 | 0 | 0 |
| `schedule` | 2 | 2 | 7 | 0 | 0 | 0 |
| `schedule_clause` | 90 | 9 | 225 | 2 | 0 | 0 |
| `schedule_paragraph` | 94 | 6 | 163 | 1 | 0 | 0 |
| `schedule_part` | 3 | 5 | 12 | 0 | 0 | 0 |
| `section` | 400 | 228 | 186 | 2 | 0 | 0 |
| `sub_clause` | 908 | 42 | 228 | 106 | 0 | 0 |
| `sub_item` | 43 | 0 | 12 | 7 | 0 | 0 |
| `subsection` | 1582 | 209 | 593 | 108 | 0 | 0 |
| `table` | 12 | 1 | 0 | 0 | 0 | 0 |
| `table_row` | 23 | 1 | 27 | 1 | 0 | 0 |
| `transitional_provision` | 0 | 0 | 4 | 0 | 0 | 0 |
