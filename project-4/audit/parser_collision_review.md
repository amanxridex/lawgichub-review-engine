# Parser Collision Diagnostics Report — All 391 Duplicate Parser IDs

Generated: `2026-12-14T18:29:32Z`

- **Total Collision Groups:** `287`
- **Total `_DUP` Entries Diagnosed:** `391` (`1961`: `199`, `2025`: `192`)

## Root-Cause Breakdown (`_DUP` entries)
| Root Cause | `_DUP` Count | Recommended Structural Fix |
|---|---:|---|
| `1_and_16_inner_list_after_a_popped_to_parent_or_footnote_reset` | 104 | Keep active alphabetical inner-list `(a), (b), (c)...` nested inside its opening `sub_clause`/`item` instead of popping after `(a)` |
| `5_schedule_clause_not_recognized_as_parent_of_roman_subclause` | 63 | Include `schedule_clause` in parent clause lookup so `(i)`/`(ii)` nest inside `(a)`/`(b)` as `sub_clause`, and distinguish `(A)`/`(I)` under Schedules |
| `3_context_not_reset_between_subsections_or_paragraphs` | 47 | Reset/pop stack accurately at numbered paragraph/clause boundaries |
| `12_and_18_table_multicolumn_or_interleaved_conditions_collapsed_under_row` | 39 | Separate multi-column cells (`Rate`/`Threshold`/`Condition`) & exit single-purpose tables when outer clauses `(iv)`/`where` resume |
| `1_and_16_repeated_roman_or_subclause_numbering_under_same_parent` | 33 | Preserve intermediate clause/item/column context so distinct `(i)/(ii)` lists attach to their true opening clause |
| `9_multiple_explanations_under_wrong_parent_clause` | 32 | Attach Explanation to exact clause/proviso/sub-clause matching its scope phrase (`this sub-clause`, `this proviso`, `this clause`) |
| `10_schedule_part_header_resets_continuous_rule_numbering` | 30 | Keep continuous Schedule rule numbers across PART headers and parse `(1)` sub-rules inside open Rule nodes |
| `14_and_15_amendment_footnote_or_cross_ref_interpreted_as_provision` | 16 | Strip multi-line `[Omitted/Substituted...]` prior-text footnotes & inline citation wraps cleanly before tokenizing |
| `12_post_table_or_multi_tier_sub_conditions_flattened` | 14 | Isolate Table conditions/provisos/Notes cleanly and track multiple sub-lists separately |
| `8_nested_provisos_collided_under_same_parent` | 5 | Distinguish clause-level vs sub-clause-level vs outer provisos clearly |
| `4_case_folding_uppercase_vs_lowercase_collision` | 2 | Preserve case distinction `(a)` vs `(A)` and lowercase `(i)..(iv)` vs uppercase `(I)..(IV)` in both parser and ID builder |
| `2_and_20_definition_boundary_swallowed_by_trailing_comma_wrap_guard` | 2 | Do not treat trailing `,` before a new definition `(14) "..."` as a line wrap; nest inner excludes `(a)`..`(f)` inside `(ii)` |
| `11_and_18_table_columns_interleaved_before_subsection` | 2 | Scope s. 206 Additions vs Reductions / Table sub-clauses under Table container instead of reopening section-level `(1)`/`(2)` |
| `7_and_12_table_swallowed_outer_clauses_and_lowercased_uppercase_roman_IV` | 1 | Exit distance/inner Table after numbered rows finish; preserve case of `(I)..(IV)` vs `(i)..(iv)` outside Table |
| `18_redundant_duplicate_extraction_in_source_table_or_text` | 1 | Deduplicate/preserve distinct table column semantics or remove exact duplicate line extraction |

## Dispositions
| Disposition | `_DUP` Count |
|---|---:|
| `B_distinct_provisions_misnested_parent` | 390 |
| `A_genuine_duplicate_extraction` | 1 |

## Sample High-Impact Collision Groups (Incl. Prompt Examples)

### `ITA1961/S2/SS13A/CLAUSE_B` (`1961`, `n=2`)
- **Root Cause:** `2_and_20_definition_boundary_swallowed_by_trailing_comma_wrap_guard` | **Disposition:** `B_distinct_provisions_misnested_parent`
- **Fix:** Do not treat trailing `,` before a new definition `(14) "..."` as a line wrap; nest inner excludes `(a)`..`(f)` inside `(ii)`
  - `ITA1961/S2/SS13A/CLAUSE_B` (Other (clause), `PART: 3/18, line 98`): `[(b) any securities held by—`
  - `ITA1961/S2/SS13A/CLAUSE_B_DUP2` (Parenthesized lowercase alpha (a), `PART: 3/18, line 111`): `(b) archaeological collections;`

### `ITA1961/SCHEDULE2/PART_II/PARA1/CLAUSE_2` (`1961`, `n=5`)
- **Root Cause:** `10_schedule_part_header_resets_continuous_rule_numbering` | **Disposition:** `B_distinct_provisions_misnested_parent`
- **Fix:** Keep continuous Schedule rule numbers across PART headers and parse `(1)` sub-rules inside open Rule nodes
  - `ITA1961/SCHEDULE2/PART_II/PARA1/CLAUSE_2` (Parenthesized arabic numeral (1), `PART: 7/20, line 174`): `(2) Subject to such conditions as may be imposed by the Tax Recovery Officer in this behalf, either in the order of atta`
  - `ITA1961/SCHEDULE2/PART_II/PARA1/CLAUSE_2_DUP2` (Parenthesized arabic numeral (1), `PART: 7/20, line 195`): `(2) A copy of such order shall be affixed on some conspicuous part of the office of the Tax Recovery Officer, and anothe`
  - `ITA1961/SCHEDULE2/PART_II/PARA1/CLAUSE_2_DUP3` (Parenthesized arabic numeral (1), `PART: 8/20, line 207`): `(2) Where a civil court receives an application under clause (ii) of sub-rule (1), it shall, on the application of the T`
  - `ITA1961/SCHEDULE2/PART_II/PARA1/CLAUSE_2_DUP4` (Parenthesized arabic numeral (1), `PART: 11/20, line 288`): `(2) Where the crop from its nature does not admit of being stored or can be sold to a greater advantage in an unripe sta`
  - `ITA1961/SCHEDULE2/PART_II/PARA1/CLAUSE_2_DUP5` (Parenthesized arabic numeral (1), `PART: 11/20, line 297`): `(2) On payment of the purchase-money, the officer holding the sale shall grant a certificate specifying the property pur`

### `ITA2025/S2/SS22/CLAUSE_C/SUBCLAUSE_III/ITEM_B/TABLE1/ROW_3/ITEM_IV` (`2025`, `n=2`)
- **Root Cause:** `7_and_12_table_swallowed_outer_clauses_and_lowercased_uppercase_roman_IV` | **Disposition:** `B_distinct_provisions_misnested_parent`
- **Fix:** Exit distance/inner Table after numbered rows finish; preserve case of `(I)..(IV)` vs `(i)..(iv)` outside Table
  - `ITA2025/S2/SS22/CLAUSE_C/SUBCLAUSE_III/ITEM_B/TABLE1/ROW_3/ITEM_IV` (Parenthesized lowercase Roman (i), `PART 2/3, PART 3/3, PART 2/15, PART 3/15, PART 4/15, PART 5/15, PART 6/15, PART 7/15, PART 8/15, PART 9/15, PART 10/15, PART 11/15, PART 12/15, PART 13/15, PART 14/15, PART 15/15`): `(iv) Gold Deposit Bonds issued under the Gold Deposit Scheme, 1999 or deposit certificates issued under the Gold Monetis`
  - `ITA2025/S2/SS22/CLAUSE_C/SUBCLAUSE_III/ITEM_B/TABLE1/ROW_3/ITEM_IV_DUP2` (Parenthesized uppercase Roman (I), `PART 2/3, PART 3/3, PART 2/15, PART 3/15, PART 4/15, PART 5/15, PART 6/15, PART 7/15, PART 8/15, PART 9/15, PART 10/15, PART 11/15, PART 12/15, PART 13/15, PART 14/15, PART 15/15`): `(IV) paintings; or`

### `ITA2025/S206/SS3` (`2025`, `n=2`)
- **Root Cause:** `18_redundant_duplicate_extraction_in_source_table_or_text` | **Disposition:** `A_genuine_duplicate_extraction`
- **Fix:** Deduplicate/preserve distinct table column semantics or remove exact duplicate line extraction
  - `ITA2025/S206/SS3` (Parenthesized arabic numeral (1), `PART: 3/8, line 175`): `(3) Amount being one-fifth of the transition amount in the year of convergence and each of the following four tax years.`
  - `ITA2025/S206/SS3_DUP2` (Parenthesized arabic numeral (1), `PART: 3/8, line 175`): `(3) Amount being one-fifth of the transition amount in the year of convergence and each of the following four tax years.`

### `ITA2025/SCHEDULE15/PARA1/CLAUSE_I` (`2025`, `n=9`)
- **Root Cause:** `5_schedule_clause_not_recognized_as_parent_of_roman_subclause` | **Disposition:** `B_distinct_provisions_misnested_parent`
- **Fix:** Include `schedule_clause` in parent clause lookup so `(i)`/`(ii)` nest inside `(a)`/`(b)` as `sub_clause`, and distinguish `(A)`/`(I)` under Schedules
  - `ITA2025/SCHEDULE15/PARA1/CLAUSE_I` (Parenthesized lowercase Roman (i), `PART 1/6, PART 2/6, PART 3/6, PART 4/6, PART 5/6, PART 6/6`): `(i) in the case of an individual, on life of such individual, spouse of the individual and any child of the individual;`
  - `ITA2025/SCHEDULE15/PARA1/CLAUSE_I_DUP2` (Parenthesized lowercase Roman (i), `PART 1/6, PART 2/6, PART 3/6, PART 4/6, PART 5/6, PART 6/6`): `(i) in the case of an individual, such individual, spouse of the individual and any child of the individual;`
  - `ITA2025/SCHEDULE15/PARA1/CLAUSE_I_DUP3` (Parenthesized lowercase Roman (i), `PART 1/6, PART 2/6, PART 3/6, PART 4/6, PART 5/6, PART 6/6`): `(i) subscription to savings certificate as mentioned in section 3(k) of the Government Savings Banks Act, 1873 (5 of 187`
  - `ITA2025/SCHEDULE15/PARA1/CLAUSE_I_DUP4` (Parenthesized lowercase Roman (i), `PART 1/6, PART 2/6, PART 3/6, PART 4/6, PART 5/6, PART 6/6`): `(i) in the case of an individual, in the name of such individual, spouse of the individual and any child of the individu`
  - `ITA2025/SCHEDULE15/PARA1/CLAUSE_I_DUP5` (Parenthesized lowercase Roman (i), `PART 1/6, PART 2/6, PART 3/6, PART 4/6, PART 5/6, PART 6/6`): `(i) in the case of an individual, in the name of such individual, spouse of the individual and any child of the individu`
  - `ITA2025/SCHEDULE15/PARA1/CLAUSE_I_DUP6` (Parenthesized lowercase Roman (i), `PART 1/6, PART 2/6, PART 3/6, PART 4/6, PART 5/6, PART 6/6`): `(i) any Mutual Fund referred to in Schedule VII (Table: Sl. No. 20 or 21); or`
  - `ITA2025/SCHEDULE15/PARA1/CLAUSE_I_DUP7` (Parenthesized lowercase Roman (i), `PART 1/6, PART 2/6, PART 3/6, PART 4/6, PART 5/6, PART 6/6`): `(i) a public sector company engaged in providing long-term finance for construction or purchase of houses in India for r`
  - `ITA2025/SCHEDULE15/PARA1/CLAUSE_I_DUP8` (Parenthesized lowercase Roman (i), `PART 1/6, PART 2/6, PART 3/6, PART 4/6, PART 5/6, PART 6/6`): `(i) 10% of salary, including dearness allowance, if the terms of employ- ment so provide, but excluding all other allowa`
  - `ITA2025/SCHEDULE15/PARA1/CLAUSE_I_DUP9` (Parenthesized lowercase Roman (i), `PART 1/6, PART 2/6, PART 3/6, PART 4/6, PART 5/6, PART 6/6`): `(i) equity shares or debentures forming part of any eligible issue of capital approved by the Board on an application ma`

### `ITA2025/SCHEDULE15/PARA1/CLAUSE_II` (`2025`, `n=8`)
- **Root Cause:** `5_schedule_clause_not_recognized_as_parent_of_roman_subclause` | **Disposition:** `B_distinct_provisions_misnested_parent`
- **Fix:** Include `schedule_clause` in parent clause lookup so `(i)`/`(ii)` nest inside `(a)`/`(b)` as `sub_clause`, and distinguish `(A)`/`(I)` under Schedules
  - `ITA2025/SCHEDULE15/PARA1/CLAUSE_II` (Parenthesized lowercase Roman (i), `PART 1/6, PART 2/6, PART 3/6, PART 4/6, PART 5/6, PART 6/6`): `(ii) in the case of a Hindu undivided family, on life of any member of the Hindu undivided family, subject to paragraph `
  - `ITA2025/SCHEDULE15/PARA1/CLAUSE_II_DUP2` (Parenthesized lowercase Roman (i), `PART 1/6, PART 2/6, PART 3/6, PART 4/6, PART 5/6, PART 6/6`): `(ii) in the case of a Hindu undivided family, any member thereof;`
  - `ITA2025/SCHEDULE15/PARA1/CLAUSE_II_DUP3` (Parenthesized lowercase Roman (i), `PART 1/6, PART 2/6, PART 3/6, PART 4/6, PART 5/6, PART 6/6`): `(ii) in the case of a Hindu undivided family, in the name of any member thereof;`
  - `ITA2025/SCHEDULE15/PARA1/CLAUSE_II_DUP4` (Parenthesized lowercase Roman (i), `PART 1/6, PART 2/6, PART 3/6, PART 4/6, PART 5/6, PART 6/6`): `(ii) in the case of a Hindu undivided family, in the name of any member thereof;`
  - `ITA2025/SCHEDULE15/PARA1/CLAUSE_II_DUP5` (Parenthesized lowercase Roman (i), `PART 1/6, PART 2/6, PART 3/6, PART 4/6, PART 5/6, PART 6/6`): `(ii) the Administrator; or`
  - `ITA2025/SCHEDULE15/PARA1/CLAUSE_II_DUP6` (Parenthesized lowercase Roman (i), `PART 1/6, PART 2/6, PART 3/6, PART 4/6, PART 5/6, PART 6/6`): `(ii) an authority constituted in India by any law, for the purpose of dealing with and satisfying the need for housing a`
  - `ITA2025/SCHEDULE15/PARA1/CLAUSE_II_DUP7` (Parenthesized lowercase Roman (i), `PART 1/6, PART 2/6, PART 3/6, PART 4/6, PART 5/6, PART 6/6`): `(ii) 20% of gross total income during the tax year in the case of any other individual;`
  - `ITA2025/SCHEDULE15/PARA1/CLAUSE_II_DUP8` (Parenthesized lowercase Roman (i), `PART 1/6, PART 2/6, PART 3/6, PART 4/6, PART 5/6, PART 6/6`): `(ii) any units of any mutual fund referred to in Schedule VII (Table: Sl. No. 20 or 21) and approved by the Board on an `
