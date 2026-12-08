"""Check a sheet (Part 1) or a report (Part 2) against FORMAT.md.

    python -m trial_kit.validate read  files/P01/file.json  runs/latest/P01.json
    python -m trial_kit.validate check drafts/D01           runs/latest/D01.report.json
"""
from __future__ import annotations

import json
import re
import sys
from typing import Any, Dict, List

from .text import page_texts, pages_of_quote, quote_in, value_in_quote

KINDS = {"party", "event", "amount", "number", "law", "court_case", "deadline", "property", "statement"}
IMPORTANCE = {"critical", "important", "minor"}
DATE = re.compile(r"^\d{4}(-\d{2}(-\d{2})?)?$")


def validate_sheet(file: Dict[str, Any], sheet: Any) -> List[str]:
    errs: List[str] = []
    if not isinstance(sheet, dict):
        return ["the result is not a JSON object"]
    if sheet.get("file_id") != file["file_id"]:
        errs.append("file_id does not match the input")
    facts = sheet.get("facts")
    if not isinstance(facts, list):
        return errs + ["facts is not a list"]
    if len(facts) > 400:
        errs.append(f"{len(facts)} facts: at most 400")
    if not facts and not sheet.get("could_not_read"):
        errs.append("no facts and no could_not_read")
    text = file.get("text") or ""
    has_pages = bool(page_texts(text))
    ids = set()
    for i, f in enumerate(facts):
        tag = f"fact {f.get('id', i)}"
        if not isinstance(f, dict):
            errs.append(f"{tag}: not an object"); continue
        if f.get("id") in ids:
            errs.append(f"{tag}: id repeated")
        ids.add(f.get("id"))
        if f.get("kind") not in KINDS:
            errs.append(f"{tag}: kind {f.get('kind')!r} is not one of {sorted(KINDS)}")
        if f.get("importance") not in IMPORTANCE:
            errs.append(f"{tag}: importance {f.get('importance')!r}")
        s = f.get("sure")
        if not isinstance(s, int) or not 0 <= s <= 100:
            errs.append(f"{tag}: sure must be a whole number 0-100")
        for k in ("value", "normalised", "about", "quote"):
            if not isinstance(f.get(k), str) or not f.get(k).strip():
                errs.append(f"{tag}: {k} missing")
        q = f.get("quote") or ""
        if not 4 <= len(q) <= 300:
            errs.append(f"{tag}: quote is {len(q)} characters (4-300)")
        elif not quote_in(text, q):
            errs.append(f"{tag}: quote not found in the file")
        elif not value_in_quote(f.get("value") or "", q):
            errs.append(f"{tag}: value {f.get('value')!r} is not in its quote")
        elif has_pages and f.get("page") not in pages_of_quote(text, q):
            errs.append(f"{tag}: quote is not on page {f.get('page')}")
        if not has_pages and f.get("page") is not None:
            errs.append(f"{tag}: this file has no pages, page must be null")
        n = f.get("normalised") or ""
        if f.get("kind") == "event" and not DATE.match(n):
            errs.append(f"{tag}: an event's normalised value must be a date YYYY-MM-DD (or YYYY-MM, YYYY)")
        if f.get("kind") == "amount" and not re.match(r"^([A-Z]{3} )?\d+(\.\d+)?$|^\d+(\.\d+)?% per ", n):
            errs.append(f"{tag}: amount normalised as whole rupees in digits ({n!r})")
    for c in sheet.get("conflicts") or []:
        if not isinstance(c, dict) or not all(x in ids for x in c.get("facts") or []) or len(c.get("facts") or []) < 2:
            errs.append(f"conflict {c}: must link two or more fact ids")
    rows = sum(len(t.get("rows") or []) for t in sheet.get("tables") or [] if isinstance(t, dict))
    if rows > 1000:
        errs.append(f"{rows} table rows: at most 1,000")
    if not isinstance(sheet.get("unreadable_pages", []), list):
        errs.append("unreadable_pages is not a list")
    return errs


def validate_report(draft: Dict[str, Any], sheets: List[Dict[str, Any]], report: Any) -> List[str]:
    errs: List[str] = []
    if not isinstance(report, dict):
        return ["the report is not a JSON object"]
    if report.get("draft_id") != draft["draft_id"]:
        errs.append("draft_id does not match the input")
    known = {(s["file_id"], f["id"]) for s in sheets for f in s.get("facts") or []}
    seen = set()
    for r in report.get("facts") or []:
        k = (r.get("file_id"), r.get("fact_id"))
        if k not in known:
            errs.append(f"report fact {k}: no such fact in the sheets")
        if k in seen:
            errs.append(f"report fact {k}: reported twice")
        seen.add(k)
        if r.get("status") not in {"present", "missing", "changed", "not_compared"}:
            errs.append(f"report fact {k}: status {r.get('status')!r}")
        if r.get("status") in ("present", "changed") and not quote_in(draft["text"], r.get("in_draft") or ""):
            errs.append(f"report fact {k}: in_draft is not in the draft")
    missing = known - seen
    if missing:
        errs.append(f"{len(missing)} sheet facts not reported (every fact gets a status)")
    for u in report.get("unsourced") or []:
        if not quote_in(draft["text"], u.get("in_draft") or ""):
            errs.append(f"unsourced {u.get('in_draft')!r}: not in the draft")
    return errs


def main(argv: List[str]) -> int:
    if len(argv) != 3 or argv[0] not in ("read", "check"):
        print(__doc__); return 2
    if argv[0] == "read":
        errs = validate_sheet(json.load(open(argv[1], encoding="utf-8")), json.load(open(argv[2], encoding="utf-8")))
    else:
        d = argv[1]
        errs = validate_report(json.load(open(f"{d}/draft.json", encoding="utf-8")),
                               json.load(open(f"{d}/sheets.json", encoding="utf-8")), json.load(open(argv[2], encoding="utf-8")))
    print("fits" if not errs else "\n".join(errs))
    return 0 if not errs else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
