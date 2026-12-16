# Project 4 Part 1 — Granular Coverage & Gap Analysis Report

Generated: `2026-12-16T04:26:44Z` | Total pairs in map: `10972` | Unconfirmed: `1732` | Conflicts: `153`

## 1. Independent Verification of Top-Level vs Finer-Level Mapping

- **2025 Act sections/Schedules in `pairs`**: `548` total -> `469` with explicit subsection/clause/part/table mappings vs **`79` mapped only at top level**.
- **1961 Act sections/Schedules in `pairs`**: `637` total -> `530` with explicit subsection/clause/part mappings vs **`107` mapped only at top level**.

## 2. Separated Metrics (Non-Combined)

| Metric | Income-tax Act, 2025 | Income-tax Act, 1961 |
|---|---:|---:|
| 1. Structural inventory completeness (top-level units) | `553 / 553 (100.0%)` | `910 / 910 (100.0%)` |
| 2. Source extraction completeness | `9497 / 9497 (100.0%)` | `12792 / 12792 (100.0%)` |
| 3. Provision-level accounting coverage (excl. chapters) | `9497 / 9497 (100.0%)` | `12792 / 12792 (100.0%)` |
| 4a. Strict confirmed provisions (subtree-complete) | `8200 / 9497 (86.34%)` | `7893 / 12792 (61.7%)` |
| 4b. Confirmed operative leaf provisions | `6452 / 7037 (91.69%)` | `6034 / 8808 (68.51%)` |
| 4c. Confirmed no-counterpart (`new_only` / `old_only`) | `73 / 9497 (0.77%)` | `3059 / 12792 (23.91%)` |
| 4d. Partial mapping container parents | `567 / 9497 (5.97%)` | `775 / 12792 (6.06%)` |
| 5. Unconfirmed provisions | `657 / 9497 (6.92%)` | `1065 / 12792 (8.33%)` |
| 6. Completely missing / ambiguous provisions | `0` miss / `0` amb | `0` miss / `0` amb |
| 7. Parser exceptions / duplicate IDs | `0` err / `0` dup | `0` err / `0` dup |
| 8. Source-verified mapped items (`new text`+`old text`) | `8732 / 9497 (91.94%)` | `8708 / 12792 (68.07%)` |

## 3. Breakdown by Provision Type (Income-tax Act, 2025)

| Provision Type | Confirmed | Partial Parent | New-Only | Unconfirmed | Missing | Duplicate |
|---|---:|---:|---:|---:|---:|---:|
| `chapter` | 23 | 0 | 0 | 0 | 0 | 0 |
| `clause` | 3097 | 73 | 7 | 265 | 0 | 0 |
| `definition` | 104 | 5 | 1 | 2 | 0 | 0 |
| `item` | 312 | 10 | 0 | 31 | 0 | 0 |
| `omitted_provision` | 0 | 0 | 2 | 0 | 0 | 0 |
| `proviso` | 1 | 0 | 0 | 0 | 0 | 0 |
| `repealed_provision` | 1 | 0 | 0 | 0 | 0 | 0 |
| `savings_provision` | 11 | 2 | 23 | 2 | 0 | 0 |
| `schedule` | 2 | 14 | 0 | 0 | 0 | 0 |
| `schedule_clause` | 542 | 18 | 14 | 44 | 0 | 0 |
| `schedule_note` | 46 | 1 | 1 | 14 | 0 | 0 |
| `schedule_paragraph` | 93 | 19 | 1 | 8 | 0 | 0 |
| `schedule_part` | 2 | 6 | 0 | 0 | 0 | 0 |
| `section` | 365 | 165 | 3 | 1 | 0 | 0 |
| `sub_clause` | 1188 | 13 | 2 | 129 | 0 | 0 |
| `sub_item` | 102 | 1 | 0 | 3 | 0 | 0 |
| `subsection` | 1898 | 131 | 8 | 110 | 0 | 0 |
| `table` | 21 | 35 | 0 | 0 | 0 | 0 |
| `table_column` | 36 | 25 | 0 | 5 | 0 | 0 |
| `table_row` | 379 | 49 | 11 | 43 | 0 | 0 |

## 4. Breakdown by Provision Type (Income-tax Act, 1961)

| Provision Type | Confirmed | Partial Parent | Old-Only | Unconfirmed | Missing | Duplicate |
|---|---:|---:|---:|---:|---:|---:|
| `chapter` | 40 | 0 | 2 | 0 | 0 | 0 |
| `clause` | 3203 | 185 | 846 | 387 | 0 | 0 |
| `definition` | 86 | 7 | 1 | 1 | 0 | 0 |
| `explanation` | 549 | 47 | 165 | 121 | 0 | 0 |
| `item` | 228 | 1 | 55 | 67 | 0 | 0 |
| `omitted_provision` | 1 | 0 | 282 | 0 | 0 | 0 |
| `proviso` | 682 | 33 | 252 | 247 | 0 | 0 |
| `repealed_provision` | 0 | 0 | 1 | 0 | 0 | 0 |
| `savings_provision` | 0 | 1 | 0 | 0 | 0 | 0 |
| `schedule` | 2 | 2 | 7 | 0 | 0 | 0 |
| `schedule_clause` | 90 | 9 | 225 | 2 | 0 | 0 |
| `schedule_paragraph` | 94 | 5 | 163 | 2 | 0 | 0 |
| `schedule_part` | 3 | 5 | 12 | 0 | 0 | 0 |
| `section` | 402 | 226 | 186 | 2 | 0 | 0 |
| `sub_clause` | 909 | 40 | 228 | 107 | 0 | 0 |
| `sub_item` | 43 | 0 | 12 | 7 | 0 | 0 |
| `subsection` | 1566 | 213 | 593 | 120 | 0 | 0 |
| `table` | 12 | 1 | 0 | 0 | 0 | 0 |
| `table_row` | 23 | 0 | 27 | 2 | 0 | 0 |
| `transitional_provision` | 0 | 0 | 4 | 0 | 0 | 0 |
