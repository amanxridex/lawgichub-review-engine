# Project 4 · Income-tax crosswalk review · 15 December 2026

**Engineering review only.** The [map](maps/income_tax_2025.json) includes proposed correspondences still under review. Consult the [manual queue](audit/manual_review.csv) before relying on a link. No tax counsel sign-off is claimed.

## Current results

| Measure | 2025 | 1961 |
|---|---:|---:|
| Inventory entries excluding chapters | 9,497 | 12,792 |
| Accounting within this inventory | 100% | 100% |
| Structurally confirmed by the existing coverage classifier | 87.68% | 62.18% |
| Operative leaf confirmation under that classifier | 92.33% | 68.60% |

These percentages measure the parser's inventory and classifications. They cannot establish completeness against the original statutes or legal accuracy. The structural classifier includes pairs awaiting review. See the [coverage report](audit/coverage_report.md) and [audit](audit/accuracy_audit.md).

The map contains 11,123 proposed links, 71 new-only entries, 3,060 old-only entries, 1,579 unconfirmed entries and 153 logged conflicts. Stage-specific counts and dates in metadata are historical. The counts object describes this release.

## Changes and evidence

- The [first review](audit/review_32.json) kept seven limited correspondences and reopened 25. The [second review](audit/second_review.json) narrowed five to partial and reopened 14 additional links. Review identifiers belong to each individual audit. Use both statutory references when comparing runs.
- [Nine prior investigations](audit/review_resolutions.json) resulted in seven granular links and one partial parent link. Two pairs of investigations covered opposite sides of the same correspondence. The blanket old-only entry for 260 and its 1A child were removed. Other residual subsections stay separate. Each new link has statutory locators. These are proposed research judgments.
- The [resolution ledger](audit/review_resolutions.json) now covers 36 of the 1,576 original investigations. In this pass 27 investigations led to 25 links. Two links each reconciled two review records. Of those 25 links, 12 concern penalty authorities and remain flagged.
- The [scope review](audit/scope_review.json) preserves all 444 previous warnings. It narrows 127 equality claims to partial links, with a specific scope, source excerpts and original warnings. Numeric and polarity warnings test equality only. Clearing that warning after narrowing a link does not verify that two legal rules have identical effects.
- The [new audit](audit/accuracy_audit.md) checked 11,123 links. It held 313 for uncertain correspondence and 16 for possible overstatement of equality. All 317 unchanged holds from the previous audit remain on hold. The [release gate](audit/release_gate.json) excludes these and all 12 new flags from the 10,794 automated passes.
- The [manual queue](audit/manual_review.csv) contains 1,908 investigations. It combines 329 flags, 1,540 pending original records and 39 reopened links. A provision can appear more than once. There are also 153 separately logged source conflicts.
- The [section search](audit/section_candidates.json) orders suggestions within CBDT-linked sections and includes the original proposed counterpart where available. It scores up to eight candidates using the first 450 tokens and returns up to three. Section support alone cannot confirm a clause. The [global search](audit/candidate_review.json) is independent. Reopened rows retain their historical source excerpts.

## Rebuild and maintenance

Follow [the release commands](code/README.md). The clean generator uses the bundled source snapshots. The [versioned change ledger](decisions/release_delta.json) preserves historical choices, references, investigation identifiers, evidence, ordering and the corrections above. It is an explicit input. The algorithm alone cannot infer those decisions. The verifier rejects changes to the clean baseline, repeated withdrawals, stale counts and any changed production field. Review source updates before rebasing the ledger.

[Earlier methods and version notes](audit/previous_release_notes.md) describe the source material, repeal and savings analysis, earlier tests, and update cost assumptions. The historical statistics there and in previous phase files do not describe this release. The offline run needs no paid API. Recheck the statutory versions and all unresolved items before relying on the mapping. Rules and Forms remain outside this Act-to-Act deliverable.
