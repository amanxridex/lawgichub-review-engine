# Project 3: every tribunal decision in India

## Where things are

LawgicHub's library holds about 23.7 lakh Supreme Court and High Court judgments, and no tribunal decisions at all.

The goal is every tribunal decision a lawyer could cite, ready to load. By tribunal we mean every body outside the
regular courts that decides cases: tribunals, commissions, and regulators acting as adjudicators, central and
state, down to district level.

A first collection exists. It holds about 1.4 lakh PDFs from five bodies (the Appellate Tribunal under SAFEMA/PMLA,
SEBI, the Competition Commission, TDSAT and MahaRERA), with machine-read text for most of them:

https://drive.google.com/drive/folders/1BWhCsKebkYD9NnaWB1IpgAZ79ORBa1Wj

It is raw and unchecked.

## What we load

Final decisions, review decisions, and interim orders that decide a point with reasons. This includes regulators'
own adjudication orders, such as SEBI's.

Not adjournments, notices, listings or other procedural orders; not disposals without reasons (withdrawn, not
pressed, settled, dismissed for default); not approvals that only record the result. One decision filed under
several case numbers is loaded once, with every case number.

Telling these apart is the hardest part of the job. GUIDE.md has what we learned doing it for the High Courts.
Tribunals work differently, so find your own way.

## Due two days after you receive this

1. **A plan we can hold you to**, covering:
   - every tribunal, bench and year that exists, and what the collection above lacks, measured against the
     official sites, Indian Kanoon and any other full collection you find;
   - which tribunals Indian lawyers need most, with your evidence, and so the order you would fill the gaps in;
   - for each tribunal, where its decisions are published and how you will collect them all;
   - for each body, what your rule loads and drops, and the accuracy you commit to, measured on a set you label
     yourself (send the set);
   - how you will clean the text, read the fields and remove repeats;
   - where you use AI and where plain code, and what free resources you use;
   - what it costs and how long it takes.
2. **The main pieces built** and run on the collection above.
3. **The sample:** the 200 files listed in `SAMPLE.txt`, taken from the collection. Return each one either as a row
   in our format (FORMAT.md), or with the reason it isn't loaded. It must meet the accuracy your plan commits to.
4. **The long runs going** in the background, with a status file we can open at any time.

Bulk downloading gets an IP blocked fast, so plan your collection around that. How you get the data is up to you.

Use the model key you already have, and tell us before spending money beyond it.

## Later, as the runs finish

Each tribunal in full, in the format in FORMAT.md, in the order your plan sets.

## Where to put it

The plan, code and status file go in this repository under `project-3/`. Data goes in a Drive folder of yours;
put the link in the plan.

## What must hold for anything we load

- Every field is read from the decision itself. Never fill a field you can't read: leave it empty and say why.
- Keep every original file (PDF or page) unchanged, with where it came from and when.
- Anonymise victims of sexual offences, and complainants in workplace sexual-harassment cases: replace the name and
  anything that would identify them, everywhere it appears, title included.

## How it's judged

- The plan: is it specific, does it set numbers we can check, and does it face the hard parts?
- Understanding: what you find out on your own about the problem and about the collection.
- Moving correctly: the sample meets your numbers when we check it, and what you built does what your plan says.
- Accuracy, speed and quality throughout.
