# Project 2: the fact reader and the draft check

## The problem

Lawyers upload long papers to our product: court orders and judgments, FIRs and chargesheets, agreements and
deeds, notices and replies, petitions, bank statements, reports, and bundles of several of these in one PDF. A
typical long upload is about 25 pages, one in ten is over 140, and a few run past 500. Most are scans, so the
text we get from them is messy, and some are in Hindi or mix it with English.

Before drafting from these papers, our product needs the facts in them: who the parties are and in what role, what
happened on which date, the amounts, the case, FIR, account, vehicle and survey numbers, the sections invoked, the
court and what it ordered, and the deadlines. Today it builds that list from part of each file, so facts in the
middle of long files can be missed, and a draft built on a missed fact leaves it out or gets it wrong. There is
also no check yet of the finished draft against the papers.

## What you build

Two parts, in one Python package.

**Part 1, the reader.** It reads one uploaded file, all of it, and returns the facts a lawyer would use from it.
Each fact comes with the exact words it was taken from, the page, how important it is, and how sure the reader is.

```python
from fact_reader import read
sheet = read(file)        # one file in, one fact sheet out
```

For example, from a page that says *"…cheque No. 004512 dated 25.08.2026 for Rs. 7,40,000/-…"*, the reader returns
three facts: the cheque number (`CHEQUE 004512`), the cheque date (`2026-08-25`) and the amount (`740000`), each
with that quote, the page, `critical`, and a sureness such as `97`.

The reader runs when the file is uploaded, before we know what the lawyer will ask, and its sheet is reused for
every later request on that file. So it never sees the request: it lists every fact a lawyer drafting anything
from this file would use. Choosing which facts a particular draft needs is our product's job.

**Part 2, the draft check.** After our product writes a draft, the check compares it with the sheets of the files it
was written from: which facts made it into the draft, which are missing, which came out with a different value,
and which dates, amounts or numbers in the draft appear in no file and were not typed by the lawyer. It is plain
code: no model calls, the same answer every time, and fast. It must recognise a value however the draft writes
it: `12th March 2024` for `12.03.2024`, `Rs. 10.875 lakh` for `10,87,500/-`, Hindi numerals, amounts in words,
`u/s 138 NI Act` for `Section 138 of the Negotiable Instruments Act`. And it must notice that `12.03.2025` or
`10,78,500` is a different value.

```python
from fact_reader import check
report = check(draft, sheets)
```

`FORMAT.md` gives the exact inputs and outputs of both parts. `FACTS.md` says what counts as a fact. `SCORING.md`
says how results are marked. `TESTING.md` says what to test on.

## What good looks like

- Complete, at the standard real use needs: every fact a lawyer would use or be wrong without, wherever it sits in
  the file. Not every number: page and paragraph numbers, citation years and form numbers are not facts, and a
  statement of account's thousand entries are not a thousand facts. A list padded with noise is as unusable as a
  list with gaps.
- Nothing invented. Every fact is in the file, at its quote.
- Contradictions found. When the file gives the same date or amount two different ways, both are returned and
  linked; the lawyer needs to know.
- Honest sureness. When the reader says 95, it is right about 95 times in 100.
- Clearly better than what our product does today on long files, and no worse on short ones.

## What is in the pack

- 37 practice files of the kinds lawyers upload, from 4 to 87 pages, each with its answer key (`files/`). Four
  are public court judgments; in the rest, the people, companies, places, dates, amounts and case numbers are
  made up.
- Practice drafts with planted mistakes for the check (`drafts/`), and one worked example of each part (`example/`).
- The kit we mark with (`trial_kit/`): a format checker, a runner that applies the limits below, and the scorer.
  `README.md` says how to set it up and run it.

## Before you start: try our product

You have a Pro account; its credits cover this (tell us if they run out).

1. Upload long files of the kinds in `TESTING.md`, alone and several together. Use public or invented papers only,
   never a real client's.
2. Ask for what lawyers ask for: a reply to the notice, a bail application from the FIR and chargesheet, a written
   statement to the plaint, a list of dates and events.
3. Compare each draft with the files: which facts it used, left out or got wrong, and whether that depends on where
   the fact sat (the first pages, the middle, the end) and on the file's length.

This is the baseline you are building against. Put what you found in your note.

## Rules

- Everything you return must be in the file: each fact carries a quote copied from the file that contains it.
- The model decides meaning; code finds, checks and counts. Do not decide what a passage means with word lists or
  phrase matching. Code that finds every date or amount, checks a quote is really in the file, normalises a value,
  compares values or splits a file into parts is fine and expected.
- Build for the files you have not seen. The practice files are for learning the format and the marking, not the
  test: we mark you on files you have not seen and on a much larger set on our side. A reader tuned to the practice
  files that does worse on new ones fails. Hold some practice files aside to check yourself on, and build your own
  test files (`TESTING.md`), at least 100, and report your scores on them.
- To keep the test fair, nothing from the practice files goes into your code or prompts: no names, numbers or
  phrases from them.
- Pages that could not be read are listed, never guessed at.
- The reader handles one file at a time and keeps nothing between files (the provider's own prompt caching is fine).

## Technical ground rules

- Python 3.11. A package named `fact_reader` in this folder, next to `trial_kit/`, with its dependencies pinned in
  `requirements.txt`.
- Always return a valid result, even when a model call fails or a file is empty or unreadable: say what could not
  be read rather than crash. A crash counts as a failed file.
- No network calls except model calls through OpenRouter, using `OPENROUTER_API_KEY` and `OPENROUTER_BASE_URL`. Use the
  key you already have from round 1, and ask if you need more credit on it.
- Models: our product runs on OpenAI GPT-5.6 Luna (`openai/gpt-5.6-luna` on OpenRouter) at low reasoning effort,
  served through Amazon Bedrock. Use it unless you have a reason not to; other models are fine at no more than its
  price ($0.20 per million input tokens, $1.20 per million output tokens). Ask for Amazon Bedrock first
  (`"provider": {"order": ["amazon-bedrock"]}`), with Azure and OpenAI as fallbacks. In real use these are client
  papers, so never use a provider that trains on prompts.
- Parallel model calls within one file are fine.

## Limits

- Reader cost: about ₹2 (about $0.025) per file on average, and no file over ₹10 (about $0.12). Short files should
  cost very little.
- Reader time: 9 in 10 files within 60 seconds. We stop a file at 5 minutes, and a stopped file counts as failed.
  Files are read in the background when uploaded, so a little slower is acceptable if it buys a lot.
- Check time: under 2 seconds for a 40-page draft against 10 sheets.

## How we judge it

We run both parts on files and drafts you have not seen, of the same kinds as the practice set, and on a larger set
on our side, and mark them with the same scorer you have. We also run our current reader on the same files, so you
are compared with what lawyers get today. We look at:

- the reader: facts found (weighted by importance, and critical facts on their own), facts invented or wrong,
  contradictions found, junk returned, honest sureness, cost and time;
- the check: planted missing and changed values caught, false alarms (a value that is in the draft in another
  spelling reported missing), values from nowhere caught, speed.

You get two scored submissions. To submit, send us the commit to score. After each, you get your totals overall
and per kind of file, fact and mistake, never the files themselves.

## What you send back

1. Your code, in your GitHub repository as in round 1, with `fact_reader/` and `requirements.txt`.
2. Your scores from `trial_kit/score.py`: on the practice files you tuned on, separately on the ones you held aside,
   and on your own test files, with a line on how you made them.
3. A short note: what you found on our product; how the reader handles long files, messy text, tables and
   contradictions; how it decides what is a fact and how important; how sureness is worked out; how the check
   matches spellings; your model choices; cost and time per file; and where it still goes wrong.

## Questions

Every answer to a question goes into `FAQ.md` and is sent to you, so no rule lives only in a chat.
