# What counts as a fact

A fact is something specific to this matter that a lawyer drafting from the file (a reply, an application, a
petition, a notice, an appeal, a suit) would use, or would be wrong without. Every such fact goes in; numbers and
details a lawyer would never use do not. Think of the list a careful junior would make for a senior before
drafting: complete, and nothing in it that wastes the senior's time. List each fact once, at the page where the
file states it most clearly, and add the other pages where it appears.

## The kinds

| kind | What it covers | Examples |
|---|---|---|
| `party` | Each person or body with a role in the matter, their role, and relationships that matter legally. | complainant, accused no. 2, petitioner, respondent no. 3, landlord, tenant, borrower, guarantor, deceased, wife of the accused, director of the company, investigating officer, witness PW-3 |
| `event` | Something that happened, with its date (or time). | the incident, FIR registered, arrest, bail, notice sent and received, agreement signed, possession handed over, payment made, cheque issued and dishonoured, order passed, a hearing |
| `amount` | Money, with what it is. | sale consideration, loan, cheque amount, security deposit, rent, maintenance per month, compensation, fine, interest rate, arrears to a date, value of stolen goods |
| `number` | Numbers that identify something. | FIR, case, CNR, cheque, account, loan, vehicle, survey, plot, document registration, policy, GST, licence, tender numbers |
| `law` | Each provision invoked or applied, and by whom. | sections charged, sections an application is made under, Articles relied on, rules, an old section and its new equivalent (IPC 420 / BNS 318) |
| `court_case` | The forum, the proceeding, and what the court decided. | court and place, case type and number, judge or bench, stage, the operative order (allowed, dismissed, bail granted on conditions, directions, costs), the outcome of an earlier round |
| `deadline` | A period or a last date. | within 15 days of receipt, limitation, lock-in, notice period, date by which to pay or comply, period of a stay |
| `property` | The subject matter, as the file describes it. | survey number and area, boundaries, flat and building, vehicle, goods seized, shares, the account in dispute |
| `statement` | A stated position a lawyer would rely on or attack, in one line, with who says it. | the accused admitted receiving the amount; the bank says the loan was restructured; the complainant says the notice was never served; the court found the signature was forged |

## Tables

Payment schedules, lists of dates and events, schedules of property, lists of witnesses or documents, and the
parts of a statement of account the matter turns on: return them in `tables` (see `FORMAT.md`), with their pages.
For a long statement of account, return the rows the file or the dispute relies on (the disputed entries, the
defaults, the totals, the balances on the dates that matter), not every entry. Return the most important of these
as `facts` too.

## Importance

- `critical`: a document built from this file would be wrong, weak or rejected without it. The parties and their
  roles, the main case or FIR number, the sections charged or invoked, the dates that start a limitation period or
  decide the case, the amounts in dispute, the operative order, the main deadline.
- `important`: a careful lawyer would use it: supporting dates in the story, secondary amounts, key witnesses,
  earlier orders, numbers of related proceedings, the property description.
- `minor`: worth having, rarely decisive: incidental dates, small amounts, peripheral people.

## Sureness

Each fact carries `sure`: a whole number from 0 to 100, your reader's honest estimate that this fact is right,
meaning the value is read correctly, it is what `about` says it is, and the quote and page are right. Low sureness
is fine and useful: a misread scan, a value in a scrambled table, a date whose day and month could be swapped.
Sureness is marked for honesty (`SCORING.md`): facts at 90 and above should be right at least 9 times in 10.

## Not facts (do not list these)

- Page numbers, paragraph numbers, serial numbers in a list, annexure labels on their own.
- The year inside a citation of a reported case. A case the file relies on as authority is a `law` fact, once.
- Form numbers, printer's marks, stamp paper serial numbers (unless the document's validity turns on the stamp),
  page footers, website addresses.
- Phone numbers and email addresses, unless the matter turns on them (a threat sent from that number, notice served
  by that email).
- The same fact again because it is repeated: one fact, more pages.
- Boilerplate that says nothing specific to this matter.

## Contradictions

When the file states the same thing two ways (a date of incident on page 2 and another on page 9, an amount in
figures that differs from the amount in words, a different FIR number in the chargesheet), return both as facts and
add a `conflicts` entry linking them. Do not pick one.

## Pages that could not be read

A page marked `NOT READ` has no text. List it in `unreadable_pages`. Never guess what was on it.

## Messy text

Scans misread characters: `O` for `0`, `l` or `I` for `1`, `S` for `5`, broken words, lines out of order in tables.
Return the value as it is meant in `normalised`, the quote exactly as it appears in the file, a lower `sure`, and
one line in `doubt`.
