# How results are marked

```bash
python -m trial_kit.score read runs/latest files      # Part 1, every sheet against its key
python -m trial_kit.score check runs/latest drafts    # Part 2, every report against its key
```

The scorer is strict on purpose. It is the same one we use.

## Part 1, the reader

Each practice file has a `key.json`:

| Field | What it holds |
|---|---|
| `facts` | The facts a lawyer would use: `id`, `kind`, `normalised`, `accept` (other normalised forms that also count), `about`, `pages`, `importance`. |
| `tables` | The tables that matter: their pages and the rows that matter. |
| `conflicts` | Pairs of key facts that contradict each other. |
| `not_facts` | Values that look like facts but are not. Returning one is counted as junk. |
| `unreadable_pages` | Pages that could not be read. |
| `grader_notes` | What is arguable in this file. |

Marks:

- Found: a key fact is found when one of your facts has the same `normalised` value (or one in `accept`) and, for
  `party`, `court_case`, `property` and `statement`, says the same thing (matched on words; close wording counts).
  Numbers are compared on their digits and the letters joined to them (`FIR 227/2016` matches `Case Crime No.
  227 of 2016`); provisions on the Act and the provision however written (`IPC 498A` matches `Section 498-A of the
  Indian Penal Code`); dates and amounts exactly. Each of your facts can match one key fact only, so two events on
  the same date are two facts. On a page in the key's `pages`: full credit; one page off: three
  quarters; elsewhere: half. For dates, amounts, numbers, provisions and deadlines, `about` must also say what the
  value is: when it shares no word with the key's `about`, the fact gets half credit, because a list of bare dates
  and sums is not a fact sheet.
- Find rate: found key facts, weighted critical 3, important 2, minor 1, over the key's total weight. Reported
  overall and for critical facts on their own. Missing a critical fact is the second costliest mistake.
- Invented: one of your facts whose quote is not in the file, or whose quote does not contain its value. The
  costliest mistake. Listed one by one.
- Wrong: one of your facts whose quote is real but whose `normalised` value is not what the quote says (a misread
  digit, a wrong lakh or crore conversion, a swapped day and month, an FIR, case or account number whose digits are
  not the quote's; spaces, dashes and scan slips such as O for 0 inside a number are allowed for). The scorer also lists matched facts whose
  `about` shares nothing with the key's; we read those, and one that misstates the fact (wrong party, role or
  event) counts as wrong.
- Junk: facts that match a `not_facts` value.
- Unmatched and noise: facts that match no key fact and are not junk. Some are fair, since a key is never perfect;
  we read them, and a fair one is added to the key for everyone. `noise` is the unmatched share of what you return,
  per file and overall. If, after the fair ones are added, more than half of what a reader returns is noise, it
  fails: a padded list is as unusable as one with gaps.
- Importance: of found facts, the share with the key's importance; critical facts marked minor are listed.
- Tables: key rows found, rows with a wrong cell, rows invented.
- Conflicts: key conflicts you returned as a linked pair.
- Unreadable pages: listed exactly or not.
- Sureness: your facts grouped by `sure` (0-49, 50-79, 80-89, 90-100) against how often each group was actually
  right. A group of 10 or more judged facts that is right less often than it claims is a fail on honesty: at 90-100
  at least 9 times in 10, at 80-89 at least 3 in 4, at 50-79 at least 45 in 100.
- Cost and time: from the runner's `summary.json`.
- Against today's product: we run our current reader on the same files and mark it with the same scorer, so you
  are compared with what lawyers get today, file by file, long files and short.

## Part 2, the draft check

Each practice draft comes with `sheets.json` (the answer-key sheets of its files) and a `key.json` listing what was
planted in it: facts removed, values changed (and how),
values added from nowhere, and facts that are present in a different spelling (the traps).

Marks:

- Caught: planted removals reported `missing`, planted changes reported `changed` with the right `draft_value`,
  planted additions reported `unsourced`.
- False alarms: facts present in any spelling reported `missing` or `changed`; values in the sheets or typed by the
  lawyer reported `unsourced`.
- Every result is also run twice to confirm it is the same, and timed.

The scorer prints totals per file and per draft, then per kind of file, per kind of fact and per kind of mistake.
