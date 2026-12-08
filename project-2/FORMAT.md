# Inputs and outputs

## Part 1, the reader

### Input: one file

`read()` receives one dict, the same as each practice file's `file.json`:

```json
{
  "file_id": "P01",
  "name": "Order dated 12.03.2024.pdf",
  "pages": 42,
  "unreadable_pages": [7, 8],
  "language_hint": "english | hindi | marathi | mixed",
  "today": "2026-12-08",
  "text": "=== Page 1 ===\n...\n=== Page 2 ===\n..."
}
```

- `text` is the file as our system reads it. For a PDF or a scan, each page starts with a line `=== Page N ===`; a
  page that could not be read appears as `=== Page N: NOT READ (reason); nothing from it is here ===`.
- Word and text files have no pages: `pages` is `null` and there are no page lines. Use `page: null`.
- Scans carry reading errors and marks such as `[illegible]` or `[Signature]`.
- `name` is the name the lawyer gave the file. It can be misleading or meaningless (`scan0004.pdf`).
- `language_hint` is our guess at the file's language; files often mix languages.
- `today` is the upload date. It is there only to tell a past date or deadline from a coming one; nothing is marked
  on it.
- One PDF can hold several documents (an FIR, a chargesheet, statements, an order, bundled). Say which pages hold
  which in `documents`; it helps our product but is not marked.

### Output: the sheet

```json
{
  "file_id": "P01",
  "what_it_is": "One line: a bundle with an FIR for cheating, the chargesheet and the bail order.",
  "documents": [
    {"pages": "1-4", "what": "FIR No. 112/2025, P.S. Kotwali"},
    {"pages": "5-38", "what": "Chargesheet with witness statements"},
    {"pages": "39-42", "what": "Order of the Sessions Court granting bail"}
  ],
  "facts": [
    {
      "id": "f1",
      "kind": "event",
      "value": "12.03.2024",
      "normalised": "2024-03-12",
      "about": "Sessions Court order granting regular bail to accused no. 2",
      "page": 39,
      "other_pages": [42],
      "quote": "Order dated 12.03.2024",
      "importance": "critical",
      "sure": 97,
      "doubt": null
    }
  ],
  "tables": [
    {
      "id": "t1",
      "what": "Statement of the loan account, 01.04.2022 to 31.03.2024",
      "pages": [20, 21, 22],
      "columns": ["date", "particulars", "debit", "credit", "balance"],
      "rows": [
        {"page": 20, "cells": ["2022-04-05", "EMI", "25000", "", "1175000"], "sure": 90}
      ]
    }
  ],
  "conflicts": [
    {"facts": ["f7", "f12"], "about": "Date of the incident given as 3 May on page 2 and 5 May on page 9"}
  ],
  "unreadable_pages": [7, 8],
  "could_not_read": null,
  "checked": {"model_calls": 6, "pages_read": 40}
}
```

### Field rules (the checker enforces these)

- `kind`: one of `party`, `event`, `amount`, `number`, `law`, `court_case`, `deadline`, `property`, `statement`.
- `normalised`, by kind:
  - `event`, and `deadline` with a date: `YYYY-MM-DD` (month only `YYYY-MM`, year only `YYYY`). A period with no
    date: the period in words, `15 days`.
  - `amount`: whole rupees as digits, no commas (`1087500`); lakh and crore converted; paise dropped unless they
    matter (`1087500.50`); a rate as `9% per annum`; another currency with its code (`USD 21482`).
  - `number`: no spaces, upper case, `/` kept, with what it is first: `FIR 112/2025`, `CC 1623/2024`,
    `VEHICLE MH12AB1234`, `SURVEY 45/2A`, `CHEQUE 004512`, `ACCOUNT 30451234567`.
  - `law`: the Act's short form and the provision: `BNS 318(4)`, `IPC 420`, `CRPC 438`, `BNSS 482`, `NI ACT 138`,
    `CPC O39 R1`, `CONSTITUTION ART 226`. Spell out an Act with no common short form. One fact per provision
    (`Sections 3/4 of the Dowry Prohibition Act` is two facts). A judgment the file relies on as authority: its
    citation as the file gives it, `(2013) 3 SCC 330`, with the case name in `about`.
  - `party`: the name as the file gives it, cleaned of misreadings; the role goes in `about`.
  - `court_case`, `property`, `statement`: a short plain form.
- `quote`: copied from the file and containing the value as the file writes it. Allowed differences: whitespace,
  line breaks, quote style, dash style, letter case. 4 to 300 characters.
- `page`: the number from the `=== Page N ===` line the quote sits under, or `null` for files without pages.
- `importance`: `critical`, `important` or `minor`.
- `sure`: whole number 0 to 100.
- `doubt`: `null`, or one line on why the value may be wrong.
- `tables[].rows[].cells`: dates and amounts normalised as above, other cells as written.
- `could_not_read`: `null`, or one line when the whole file gave nothing usable (`facts` is then empty).
- At most 400 facts and 1,000 table rows per file.

## Part 2, the draft check

### Input

`check(draft, sheets)` receives the draft and the sheets of the files it was written from:

```json
{
  "draft_id": "D01",
  "language": "english | hindi | marathi | mixed",
  "typed_by_lawyer": "everything the lawyer typed in the chat, which also counts as a source",
  "text": "the finished draft, as plain text with markdown"
}
```

`sheets` is a list of Part 1 outputs. In the practice drafts, `sheets.json` holds the answer-key sheets (their
quotes are empty), so Part 2 is marked on its own, whatever Part 1 does.

### Output: the report

```json
{
  "draft_id": "D01",
  "facts": [
    {"file_id": "P01", "fact_id": "f1", "importance": "critical", "status": "present",
     "in_draft": "order dated 12th March, 2024", "draft_value": "2024-03-12"},
    {"file_id": "P01", "fact_id": "f9", "importance": "critical", "status": "changed",
     "in_draft": "Rs. 10,78,500/-", "draft_value": "1078500", "why": "two digits swapped from 1087500"},
    {"file_id": "P02", "fact_id": "f3", "importance": "important", "status": "missing",
     "in_draft": null, "draft_value": null}
  ],
  "unsourced": [
    {"kind": "number", "in_draft": "FIR No. 121/2025", "normalised": "FIR 121/2025",
     "near": {"file_id": "P01", "fact_id": "f2"}, "why": "in no sheet and not typed; close to FIR 112/2025"}
  ],
  "checked": {"facts_checked": 212, "seconds": 0.4}
}
```

### Rules

- Report every fact in the sheets whose value can be compared (`event` and `deadline` with a date, `amount`,
  `number`, `law`, and `party` by name) as `present`, `missing` or `changed`. Other kinds: `not_compared`.
- `present` means the same value in any spelling: dates in any format, in words, in Hindi or Marathi numerals;
  amounts with or without commas, in lakh or crore, in words in English or Hindi; numbers with spaces, dashes or
  `No.`; sections as `S. 138`, `Section 138 of the N.I. Act`, `u/s 138 NI Act`; names with initials, titles, or in
  Devanagari when the file had them so.
- `changed` means a value in the draft that is close to a sheet value but different: a digit changed or swapped,
  day and month swapped, a lakh and crore slip, a year off by one, a different section of the same Act.
- `unsourced` lists dates, amounts, numbers and sections in the draft found in no sheet and not in
  `typed_by_lawyer`. A total the draft worked out will appear here; that is expected, list it.
- No model calls. Deterministic: the same input gives the same output.
