# Project 4 · Income-tax crosswalk review · 16 December 2026

**Engineering review only.** The [map](maps/income_tax_2025.json) includes proposed correspondences still under review. Consult the [manual queue](audit/manual_review.csv) before relying on a link. No tax counsel sign-off is claimed.

## Review status

**Part 1 remains open.** The [review queue](audit/manual_review.csv) has 1,853 rows. Of these, 1,732 are unconfirmed and 121 are proposed links held by the independent audit. The gate excludes every held link. Of 10,972 proposed links, 10,851 passed automated screening. The map also records 71 new-only entries, 3,060 old-only entries and 153 source conflicts.

Both inventories have zero unaccounted entries. The [coverage report](audit/coverage_report.md) measures structural mapping at 86.34% for 2025 and 61.70% for 1961. These percentages include proposals still under review. No legal sign-off has been given.

## Changes since 01bf796

The [row-level reconciliation](audit/reconciliation_1908.csv) retains each original review ID. The [decision record](decisions/statutory_review.json) preserves the original wording, new evidence and withdrawals. The previous 1,908 investigations break down as follows.

| Outcome | Count |
|---|---:|
| Open from the prior unconfirmed list | 1,455 |
| Weak proposals transferred to unconfirmed | 277 |
| Documented but still held by the screen | 114 |
| Documented and screened | 51 |
| Rejected incorrect links | 11 |

The new screen also caught seven links outside those original rows. The net reduction is 55. A review row can involve several provisions and two rows can describe opposite ends of a single link. The number of closed rows does not measure legal accuracy.

- Replaced a reference to the aircraft row with the shipping row for receipts under section 44B(2)(ii). See [old section 44B](https://www.incometaxindia.gov.in/w/section-44b-13) and section 61 of the [new Act](https://www.incometaxindia.gov.in/documents/d/guest/income_tax_act_2025_as_amended_by_fa_act_2026-pdf).
- Separated exempt-income losses and bonus allotments under [section 94](https://www.incometaxindia.gov.in/hi/w/section-94-63) and section 175. Corrected the ordinary residence exclusion in section 6(8) and the four assigned officer definitions in section 273(5).
- The local 1961 section 14 extract ends at the introduction. The five mappings to section 13 refer to the printed letters in [the published list](https://www.incometaxindia.gov.in/hi/w/section-14-63). The inventory still represents the old provision as a single node.
- Where the new Act delegates details, 76 links identify the enabling provision and a rule locator. See [Rule 176](https://wmstatic-prd.incometaxindia.gov.in/web/guest/w/rule-176-1) and [Rule 199](https://www.incometaxindia.gov.in/documents/81799/11848482/En-Notified-IT-Rules-2026-20-03-2026.pdf/a332bf2a-da14-8b94-dde2-5a2ea1428318?t=1773990110473#page=152). These links cannot establish that a prior procedure applies unchanged.

## Limits of the evidence

The [location checks](audit/source_locations.json) compare normalized inventory text with the stored Acts. Across 22,032 reference components, 20,461 were located directly, 1,291 only in the cleaned text, two through the Schedule IV ordinance merge, 269 were short fragments and nine had different parser hierarchies. Repeated references are counted each time. A text match only establishes that words occur in the source. The flags and unresolved entries require review of the full clauses, conditions, exceptions and effective dates. For candidate rows the opposite text may be a suggestion. The [department utility](https://www.incometaxindia.gov.in/utility-to-check-provisions-of-income-tax-act-1961-vis-a-vis-income-tax-act-2025) supports section associations. It cannot confirm every narrower clause.

## Rebuild and maintenance

Follow [the release commands](code/README.md). The clean generator uses the bundled source snapshots. The [versioned change ledger](decisions/release_delta.json) preserves historical choices, references, investigation identifiers, evidence, ordering and the corrections above. It is an explicit input. The algorithm alone cannot infer those decisions. The verifier rejects changes to the clean baseline, repeated withdrawals, stale counts and any changed production field. Review source updates before rebasing the ledger.

[Earlier methods and version notes](audit/previous_release_notes.md) describe the source material, repeal and savings analysis, earlier tests, and update cost assumptions. The historical statistics there and in previous phase files do not describe this release. The offline run needs no paid API. Recheck the statutory versions and all unresolved items before relying on the mapping. The selected rule references do not constitute a complete Rules or Forms crosswalk.
