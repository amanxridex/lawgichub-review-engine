# Format

## Folder per tribunal

```
<tribunal-code>/
  rows/<bench-code>/<year>.jsonl.gz      what you would load: one decision per line, fields below
  manifest.parquet                       every document, one row each, whatever happened to it
  report.md
  run/                                   status file, OCR queue, logs
  code/                                  everything needed to rerun it on Linux, Python 3.11, with a README
```

Keep the original files wherever suits you. The manifest says where each one is.

## Row fields

Our loader writes only the columns in `helpers.COLS`. `_meta` is for checking and never reaches the database.

| Field | What goes in it |
|---|---|
| `url` | `tribunal://<tribunal-code>/<bench-code>/<source-id>`. Unique per document, never per case number, and never reused. If the source has no stable id, use the PDF's sha256. This is how we tell later whether a decision is already loaded. |
| `h2_1` | The tribunal's name, the same as `court_name`. |
| `h2_2` | Our title format (`helpers.case_title`): `"<first appellant/complainant> vs <first respondent/opposite party> on <D Month, YYYY>"`. With no opposing party, `"In re <name> on <D Month, YYYY>"`. The date part must equal `date`; with no date, no date part. Never empty: a decision with no title is held. |
| `doc_citations` | Citations printed on the decision itself, as plain text. Empty if none. |
| `doc_author` | The member who wrote it, only when the decision names one. |
| `doc_bench` | Every member on the bench, comma-separated, names only (no "Shri", no "Member", no stenographer or counsel). |
| `pre_tag` | The text up to where the decision begins: cause title, case numbers, coram, appearances, dates. |
| `p_tag` | The rest. `pre_tag` and `p_tag` together are the whole text, with nothing lost at the split. Plain text, not HTML. |
| `date` | The date the decision was pronounced, `YYYY-MM-DD`. Documents print many dates; when unsure, leave it empty and say why in `problems`. |
| `court_name` | One fixed spelling per body, never varied. The bench goes in `url` and `_meta`, not here. |
| `source_database` | `tribunal_<code>_<yyyymmdd of delivery>`, so a delivery can be found and undone as a group. |
| `original_id` | The source's own numeric id, or empty. Text ids go in `url`. |
| `_meta` | The object below. |

`_meta`:

| Field | What goes in it |
|---|---|
| `tribunal`, `bench` | Your codes (list them in the report). |
| `source_id` | The source's own id, as given. |
| `case_numbers` | Every case number the decision covers, as printed, e.g. `["FPA-PMLA-6523/BNG/2023", "MP-PMLA-13148/BNG/2023"]`. |
| `case_type`, `case_year` | Of the main case. |
| `parties` | `{"appellants": [...], "respondents": [...]}` as the cause title prints them. |
| `order_type` | `final`, `review` or `interim`. |
| `outcome` | `allowed`, `dismissed`, `partly allowed`, `remanded`, or empty. |
| `sort` | `{"label": ..., "score": ..., "decided_by": "rule" / "model" / "hand"}`. |
| `date_evidence` | Where the date came from: the exact text it was read from. |
| `text_hash` | Of the normalised text, to find repeats. |
| `victim_check` | Whether it is a sexual-offence or workplace sexual-harassment matter, and whether names were anonymised. |
| `language`, `hindi_share` | `en`, `hi` or other; the share of the text in Devanagari, 0 to 1. |
| `pdf_url`, `source_page_url`, `fetched_at` | Where the original came from, and when (UTC). |
| `pdf_sha256`, `pages`, `chars` | Of the original file and the delivered text. |
| `ocr`, `ocr_engine` | Whether the text came from OCR, and which engine. |
| `problems` | Anything wrong with the record, in plain words ("date on the decision differs from the listing", "garbled page 3"). Empty when clean. |

Where the decision and the source's listing disagree, keep the decision's value and add an entry in `problems`.
Text is UTF-8 with no NUL bytes.

## Manifest columns

`source_id, tribunal, bench, year, listing_date, pdf_url, file_path, text_hash, status, url`

`status` is one of:
- `loaded`
- `held: <why>`
- `not loaded: <kind>`, for example `not loaded: adjournment`
- `duplicate of <url>`
- `failed: <why>`
- `not published`

## report.md

1. Completeness: what the source lists, by bench and year, against what you deliver. Every gap with its reason.
2. Counts: loaded by bench and year; each kind not loaded; held and why; OCR'd; Hindi; records with problems, by
   kind.
3. Sorting: what your rule loads and drops for this body, and its accuracy on your hand-labelled set.
4. The source: how you got it, and any period it doesn't hold.
5. Field quality: your own check of 50 random decisions against the originals, with the mistakes found and fixed.
6. Cost and time: the model spend and machine time per 1,000 documents.
