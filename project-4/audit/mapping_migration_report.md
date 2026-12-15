# Phase 3 — Existing Mapping Migration & Revalidation Report

Generated: `2026-12-14T19:54:28Z`

## Summary Counts

- Pre-repair pairs audited: **8634**
- Post-migration pairs (before new-node expansion): **8863**
- Post-expansion pairs total: **8863**
- Post-expansion `new_only`: **48**
- Post-expansion `old_only`: **3035**
- Post-expansion `unconfirmed` (work queue for Phase 4): **4431**
- Existing `unconfirmed` path strings migrated: **1124** (artifact-removed dropped: **9**)

## Pair Dispositions (8,634 Audited Pairs)

| Disposition | Count |
|---|---:|
| `REVALIDATED_UNCHANGED` | 6074 |
| `MIGRATED_CANONICAL_PATH_UPDATED` | 2180 |
| `MIGRATED_DISAMBIGUATED_COLLISION` | 298 |
| `REOPENED_BROKEN_OR_ARTIFACT_REF` | 38 |
| `DEDUPLICATED_POST_MIGRATION` | 33 |
| `VALIDATED_COMPOUND_RANGE` | 31 |
| `REOPENED_COLLISION_AMBIGUOUS` | 6 |
| `REOPENED_LOW_TEXT_SUPPORT` | 5 |
| `REVALIDATED_RELATION_DOWNGRADED` | 2 |

## Defects & Adjustments Detected

| Defect / Check | Count |
|---|---:|
| `source_text_slice_changed` | 472 |
| `pre_repair_key_collided_dup` | 316 |
| `not_found` | 34 |
| `duplicate_pair_merged` | 33 |
| `collision_ambiguous` | 6 |
| `low_text_support` | 5 |
| `artifact_removed` | 3 |
| `same_downgraded_substantive_diff` | 2 |
| `removed_footnote_candidate` | 2 |
| `pre_repair_key_collided_dup(2)` | 1 |
