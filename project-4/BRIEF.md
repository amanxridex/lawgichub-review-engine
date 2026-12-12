# Project 4: which law applies now

## The problem

India keeps replacing whole Acts. The criminal codes changed on 1 July 2024, the labour codes on 21 November 2025,
and income tax on 1 April 2026, and Parliament replaces or renames more Acts every year. Some new Acts come into
force all at once. Others come into force in parts over months or years, and the old Act stays alive for the parts
that haven't started.

When this happens, a lawyer needs three answers, and gets them wrong easily:

1. **Which section is it now?** A lawyer who knows "section 147" of the 1961 Act needs to find it in the 2025 Act,
   and the other way round: a judgment from 2015 discusses the old number, while today's notice cites the new one.
2. **Which Act applies to this matter?** That depends on the dates of the events, not today's date. A tax year
   before 1 April 2026 still runs under the 1961 Act; an offence committed in 2023 is still an IPC offence.
3. **What is in force today?** A provision may be enacted but not yet started, or omitted, or saved for older
   matters only.

A wrong answer is worse than none. If we say a provision is gone when it isn't, a lawyer drops a good argument; if
we say an old section is still law when it isn't, they file on a dead provision.

## What already exists, and the standard to match

We already have this for the criminal codes: 1,287 section pairs between the BNS, BNSS and BSA and the IPC, CrPC
and Evidence Act. They were read from the official correspondence tables published by the police training academy
(CAPT Bhopal, under the Ministry of Home Affairs), and every pair was checked against the Gazette text of the new
code and the official text of the old one. Pairs the check couldn't confirm were left out, and the one error found
in the official table (two sub-sections swapped) was corrected and recorded.

That is the standard here: every pair traceable to an official source and checked against both Acts' texts.

## What to build

Work in this order.

### 1. Income tax: the Income-tax Act, 1961 against the Income-tax Act, 2025

- Every section, sub-section, clause, proviso, Explanation and Schedule of the 2025 Act, paired with where it came
  from in the 1961 Act. Then the other way round: every provision of the 1961 Act, paired with where it went.
- Provisions with no counterpart, marked as such: new in 2025, or dropped.
- When the two Acts apply: tax years, and what the repeal and savings section keeps under the 1961 Act.
- If you have time: the Income-tax Rules against the 1962 Rules, the same way.

### 2. Labour: the 29 Acts against the four labour codes

The four codes and the Acts they are reported to replace:

- **Code on Wages, 2019:** Payment of Wages Act, 1936; Minimum Wages Act, 1948; Payment of Bonus Act, 1965; Equal
  Remuneration Act, 1976.
- **Industrial Relations Code, 2020:** Trade Unions Act, 1926; Industrial Employment (Standing Orders) Act, 1946;
  Industrial Disputes Act, 1947.
- **Code on Social Security, 2020:** Employee's Compensation Act, 1923; Employees' State Insurance Act, 1948;
  Employees' Provident Funds and Miscellaneous Provisions Act, 1952; Employment Exchanges (Compulsory Notification
  of Vacancies) Act, 1959; Maternity Benefit Act, 1961; Payment of Gratuity Act, 1972; Cine-Workers Welfare Fund
  Act, 1981; Building and Other Construction Workers' Welfare Cess Act, 1996; Unorganised Workers' Social Security
  Act, 2008.
- **Occupational Safety, Health and Working Conditions Code, 2020:** Factories Act, 1948; Plantations Labour Act,
  1951; Mines Act, 1952; Working Journalists and other Newspaper Employees (Conditions of Service) and Miscellaneous
  Provisions Act, 1955; Working Journalists (Fixation of Rates of Wages) Act, 1958; Motor Transport Workers Act,
  1961; Beedi and Cigar Workers (Conditions of Employment) Act, 1966; Contract Labour (Regulation and Abolition)
  Act, 1970; Sales Promotion Employees (Conditions of Service) Act, 1976; Inter-State Migrant Workmen (Regulation of
  Employment and Conditions of Service) Act, 1979; Cine-Workers and Cinema Theatre Workers (Regulation of
  Employment) Act, 1981; Dock Workers (Safety, Health and Welfare) Act, 1986; Building and Other Construction Workers
  (Regulation of Employment and Conditions of Service) Act, 1996.

This list is the commonly reported one. Confirm each against the codes' own repeal sections and the commencement
notifications, and tell us where reality differs.

For each code: every section paired with the old Acts' sections, both ways, and the same no-counterpart marking as
for income tax. Also, for each code, which of its sections are in force and from when, and which are not yet.

### 3. A register of replaced and changed central Acts

Central Acts only. State Acts come later.

Every central Act that, since 1 January 2019, was:

- replaced by a new Act;
- repealed, wholly or in part;
- renamed; or
- amended so substantially that a lawyer citing the old version would be wrong.

The criminal codes, the labour codes and income tax belong in it, as do others across aviation, shipping,
immigration, telecom, posts, the press and more. Finding them all is part of the job.

For each entry:

- what replaced or changed it;
- the date each part came into force, with the notification;
- which parts are enacted but not yet in force;
- which parts a court has stayed or struck down, with the case, court and date;
- what still runs under the old Act for older matters, with the section that says so;
- the official sources for every point.

## Rules

- **Official sources are the source of record:** the Gazette of India (https://egazette.gov.in), India Code
  (https://www.indiacode.nic.in), the Legislative Department (https://legislative.gov.in), and the ministries' and
  the tax department's own tables (for income tax: https://www.incometaxindia.gov.in/income-tax-act-20251).
- **Other tables are for cross-checking only.** Law publishers, professional bodies and blogs publish
  concordances. They disagree with each other, and sometimes with the Acts. Where an official table and the Act's
  text disagree, the Act's text wins: record the conflict.
- **Check every pair against the official text of both Acts.** A matching heading isn't enough. The substance has
  to match.
- **Never guess.** A pair you can't confirm goes in the unconfirmed list with the reason.
- **Granularity matters.** One old section can become three new ones, or three old ones one new one. A proviso can
  move into a different section. An Explanation can become a definition. Record these exactly.
- **Dates come from notifications,** not news reports. If you can only find a secondary source for a date, say so.

## Format

### Map files

One file per new law in `project-4/maps/`, for example `income_tax_2025.json`, `code_on_wages_2019.json`.

```json
{
  "new_act": {
    "name": "Income-tax Act, 2025",
    "number": "30 of 2025",
    "assent": "YYYY-MM-DD",
    "in_force": [{"provisions": "whole Act", "from": "2026-04-01", "notification": "...", "source": "<url>"}],
    "source": "<url of the official text you used>",
    "text_as_of": "YYYY-MM-DD"
  },
  "old_acts": [{
    "name": "Income-tax Act, 1961",
    "number": "43 of 1961",
    "repealed_from": "2026-04-01",
    "repeal_section": "536(1)",
    "savings_section": "536(2)",
    "older_matters": "plain words: what still runs under the old Act",
    "source": "<url>"
  }],
  "tables_used": [{"title": "...", "publisher": "...", "url": "...", "official": true}],
  "pairs": [{
    "new": {"section": "...", "sub": "...", "part": "first proviso"},
    "old": {"act": "43 of 1961", "section": "...", "sub": "...", "part": null},
    "relation": "same | split | merged | partly | moved",
    "confirmed_against": ["new text", "old text", "<table and page>"],
    "note": null
  }],
  "new_only": [{"section": "...", "why": "new provision with no earlier counterpart"}],
  "old_only": [{"act": "...", "section": "...", "why": "dropped / omitted earlier / spent"}],
  "unconfirmed": [{"new": "...", "old": "...", "why": "..."}],
  "conflicts": [{"what": "...", "table_says": "...", "act_says": "...", "kept": "..."}]
}
```

Number provisions as the Acts print them: `"80C"`, `"80CCD"` with sub `"(1B)"`, `"10"` with sub `"(10D)"`, `"2"`
with sub `"(24)(xviii)"`. Provisos and Explanations go in `part`.

For comparison, two rows of our criminal-code map in its older, shorter form (new section, new subsection, old
section, old subsection, old part, table page): `["103", "(1)", "302", null, null, "11"]` and
`["318", "(4)", "420", null, null, "32"]`.

### The register

`project-4/register.json`, a list of entries:

```json
{
  "old_act": {"name": "...", "number": "..."},
  "replaced_by": {"name": "...", "number": "..."},
  "change": "replaced | repealed | partly repealed | renamed | substantially amended",
  "in_force": [{"provisions": "...", "from": "YYYY-MM-DD", "notification": "S.O. ... (E)", "source": "<url>"}],
  "not_in_force_yet": [{"provisions": "...", "why": "..."}],
  "court_orders": [{"provisions": "...", "effect": "stayed | struck down | read down", "case": "...", "court": "...", "date": "YYYY-MM-DD", "source": "<url>"}],
  "older_matters": {"rule": "plain words", "section": "...", "source": "<url>"},
  "sources": ["<url>"],
  "notes": null
}
```

### Coverage

For every map, an account of every provision in both Acts: paired, in `new_only` or `old_only`, or in
`unconfirmed`. Nothing silently missing. Your code should print this coverage and fail if anything is unaccounted
for.

## What to hand back

All of it in this repository under `project-4/`:

- `maps/` and `register.json`, as above.
- `code/`: everything that builds and re-checks the files, runnable on Linux with Python 3.11, with a README.
- `NOTE.md`:
  - coverage per map;
  - how you built and checked it;
  - your own check of 100 random pairs against the texts, with the mistakes you found and fixed;
  - what you left out and why;
  - every conflict between official sources;
  - how you would keep all of it current as new notifications, amendments and court orders come out, and what
    that would cost;
  - anything surprising.

Send income tax first, as soon as it's done, then labour, then the register.

## How it's judged

- **Accuracy:** we check a sample of your pairs and every register date against the official texts and
  notifications.
- **Completeness:** coverage, and whether what's missing is listed honestly.
- **Resourcefulness:** what you found that isn't obvious. That includes provisions only partly in force, sections
  that moved, official tables that contradict the Act, and Acts reported as replaced that weren't entirely.
- **Speed and quality:** how fast each part lands, and whether the code reruns and the checks hold.
