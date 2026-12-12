# Project 4: which law applies now

## The problem

India keeps replacing whole Acts. When it does, a lawyer needs to know three things: which old section is now which
new section, from what date, and what still runs under the old Act. The criminal codes changed in 2024, the labour
codes in November 2025, and income tax on 1 April 2026, and more Acts are replaced every year.

We already have this for the criminal codes: 1,287 section pairs, each checked against the Gazette. We want the
same for everything else.

## What to build

1. **Income tax:** every section of the Income-tax Act, 1961 against the Income-tax Act, 2025.
2. **Labour:** every section of the 29 Acts the four labour codes replaced, against the codes.
3. **A register** of every central Act replaced, repealed, renamed or substantially amended since 1 January 2019.
   For each: what replaced it, from what date, which parts are not in force yet, and what still applies to older
   matters. Include the section and notification each point rests on.

Do them in that order. How you build them is up to you.

## Rules

- The source of record is official: the Gazette, India Code, and the ministries' and CBDT's own tables. Other tables
  may be used only to cross-check. They are known to disagree with each other and with the Acts.
- Check every pair against the official text of both Acts.
- Leave out any pair you can't confirm, and list it separately with the reason. A wrong pair tells a lawyer good
  law is bad law. A missing pair only says nothing.
- Splits, merges, provisos, Explanations and Schedules count. One old section can become three new ones, or the
  other way round.

## Format

One JSON file per new law, for example `income_tax_2025.json`, and one `register.json`.

A map file is shaped like the one we already use for the criminal codes:

```json
{
  "new_act": {"name": "Income-tax Act, 2025", "number": "30 of 2025", "in_force_from": "2026-04-01",
              "source": "<url of the official text>"},
  "old_acts": [{"name": "Income-tax Act, 1961", "number": "43 of 1961", "repealed_from": "2026-04-01",
                "repeal_section": "536(1)", "savings_section": "536(2)", "source": "<url>"}],
  "tables_used": ["<url of each official table used>"],
  "pairs": [
    ["<new section>", "<new subsection or null>", "<old Act number>", "<old section>", "<old subsection or null>",
     "<part of the old section, if only part, else null>", "<part of the new section, if only part, else null>",
     "<where you confirmed it>"]
  ],
  "unconfirmed": [{"new": "...", "old": "...", "why": "..."}]
}
```

From our criminal-code map, for comparison (new section, new subsection, old section, old subsection, old part,
table page): `["103", "(1)", "302", null, null, "11"]` and `["318", "(4)", "420", null, null, "32"]`.

A register entry:

```json
{"old_act": "...", "old_number": "...", "replaced_by": "...", "replaced_by_number": "...",
 "status": "repealed | partly repealed | renamed | amended", "in_force_from": "YYYY-MM-DD",
 "not_in_force_yet": ["sections, with why"], "older_matters": "what still runs under the old Act, with the section",
 "sources": ["Gazette / S.O. numbers and URLs"]}
```

## What to hand back

The JSON files, the code that builds and re-checks them, and a short note. The note covers what you covered, what
you left out and why, and anything surprising you found. All of it goes in this repository under `project-4/`.

## How it's judged

- Accuracy: we check pairs and register entries against the official texts.
- Completeness: how much you covered, and whether what you left out is listed honestly.
- Resourcefulness: the traps you found, such as Acts only partly in force, sections moved between Acts, and
  official tables that contradict the Act.
- Speed and quality.
