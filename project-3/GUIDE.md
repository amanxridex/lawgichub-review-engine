# What we learned on the High Courts

Lessons, not instructions. Tribunals are different, so take what fits.

## Sorting decisions from orders

How we did it: rules first (headings, length, type of matter). Rules alone missed about 40% of real judgments.
Then a scored model on the start and end of each document, with a second, slower look at the unsure middle. That
found 95% of real judgments, and 87% of what it kept really was one.

What carries over:
- Decide what to keep by use: would a lawyer read or cite it for what it decides?
- Hand-label a random set for each body before building anything. Never train or tune on it. Report on it, per
  body, the share of real decisions you found and the share of what you kept that really is a decision.
- Measure on random documents, not the easy ones.
- Length misleads both ways: long routine orders exist, and so do short real decisions.
- What happens to the documents you're unsure about is a decision to state, not a default.
- Check your misses from the outside too. When we compared one court and one day against Indian Kanoon, about a
  third of what we lacked had been in our own source and dropped by our own sorting.
- Bodies differ hugely. Across High Courts, real judgments ran from about 1% to 15% of documents.

What is different for tribunals, as far as we know:
- Nearly everything is titled "order", final decisions included, so the title tells you little.
- Some bodies are mostly daily orders.
- One decision is often copied under many appellants' case numbers.
- Interim orders matter more than in High Courts. Stay and pre-deposit orders, for example, are argued often.
- Some bodies issue heavily templated orders, or brief approvals.

## Fields

- Bench: take it from the source's own record first. When we read benches from the PDF first, lawyers' names ended
  up as judges in tens of thousands of rows.
- Date: documents print many dates (reserved, pronounced, typed, certified copy, lower orders quoted). Both of our
  date bugs came from taking a printed date that wasn't the decision's. When unsure, leave it empty and say why.
- Our title format is in `helpers.py` (`case_title`).
- We also checked: date against the source's own record, dates in the future, parties not named in the opening
  pages, a side the document anonymises but the record names, and the case number against the document.

## Text

- We remove e-signature stamps printed on every page, and cut office copy-to lists at the end. `helpers.py` has
  the High Court versions. Two warnings from using them: we once cut judgments short at a page stamp, and once at
  a "TRUE COPY" line that sat on a cover sheet before the judgment. Cut only at a real end of document.
- Scans with no text layer need OCR. Text in old Hindi fonts reads as Latin gibberish and needs OCR too.

## Long runs

What kept ours alive:
- One status line per item, with its reason. The status file doubles as the checkpoint, so a restart resumes.
- Downloads go to a temporary file and are renamed only when complete.
- Retries with a growing wait. A bad item is set aside and never blocks the batch.
- A status command anyone can read, and a watchdog for stalls. A run that looks alive from an old log line can be
  stuck for hours.
- Cloud machines that can be taken back mid-job only for work that checkpoints.
- Deliver the run files with the rows (status, OCR queue, logs). Without them, skipped and failed items can't be
  counted.
