"""Load local statutory texts (extract.sqlite) and compact official CBDT snapshots."""

from __future__ import annotations

import gzip
import json
import os
import re
import sqlite3
from typing import Dict, List, Optional, Tuple

from common import NUM_TO_ORDINAL, NUM_TO_ROMAN, canon_base_key, clean_statute_text

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEFAULT_SQLITE_PATH = os.path.join(REPO_ROOT, "data", "extract.sqlite")
DEFAULT_SOURCES_DIR = os.path.join(REPO_ROOT, "project-4", "sources")


def _load_json_maybe_gz(path: str) -> object:
    if path.endswith(".gz"):
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            return json.load(fh)
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def _merge_2025_ordinance_schedule_iv(record_2025: dict, sources_dir: str) -> None:
    """Append Ordinance No. 2 of 2026 Sl. Nos. 13D, 13E, and Note 4 into Schedule IV in memory."""
    ord_path = os.path.join(sources_dir, "ordinance_2_2026.txt")
    if not os.path.isfile(ord_path):
        return
    with open(ord_path, "r", encoding="utf-8") as fh:
        ord_text = fh.read()
    if "13D." in ord_text and "13D." not in record_2025["text"]:
        record_2025["text"] = (
            record_2025["text"].rstrip()
            + "\n\n[Amended w.e.f. 1-4-2026 by Income-tax (Amendment) Ordinance, 2026 (No. 2 of 2026):\n"
            + ord_text[ord_text.find("13D.") :]
            + "]"
        )
        record_2025["has_ordinance_2_2026"] = True


def load_statutes_from_sqlite(
    db_path: str = DEFAULT_SQLITE_PATH,
    sources_dir: str = DEFAULT_SOURCES_DIR,
) -> Tuple[Dict[str, dict], Dict[str, dict], List[str]]:
    """
    Load canonical dictionaries keyed by `canon_base_key` for both:
      - `Income-tax Act, 2025` (`sections_2025`, including Finance Act 2026 omitted 443/447)
      - `Income-tax Act, 1961` (`sections_1961`, merging `unnumbered` continuation into `211`)

    When `extract.sqlite` is absent on a fresh checkout, falls back deterministically to the
    redistributable standalone `sources/income_tax_acts_snapshot.json.gz` bundle created by `prepare_sources.py`.
    Returns `(sec_2025, sec_1961, parser_notes)`.
    """
    snap_path = os.path.join(sources_dir, "income_tax_acts_snapshot.json.gz")
    if not os.path.isfile(db_path):
        if os.path.isfile(snap_path):
            snap = _load_json_maybe_gz(snap_path)
            return snap["sec_2025"], snap["sec_1961"], snap.get("parser_notes", []) + [
                f"Loaded standalone statutory snapshot ({snap_path}) without external SQLite."
            ]
        raise FileNotFoundError(
            f"Missing statutory SQLite DB ({db_path}) and standalone snapshot ({snap_path}). "
            "Run `python code/prepare_sources.py` where extract.sqlite is present or supply snapshot."
        )
    con = sqlite3.connect(db_path)
    notes: List[str] = []

    sec_2025: Dict[str, dict] = {}
    for unit, sec, title, text in con.execute(
        "SELECT unit, section, title, text FROM sections WHERE act = 'Income-tax Act, 2025'"
    ).fetchall():
        if unit == "schedule":
            ckey = f"SCH_{int(sec)}"
            printed = NUM_TO_ROMAN.get(int(sec), sec)
            printed_label = f"Schedule {printed}"
        else:
            ckey = sec.strip().upper()
            printed_label = sec.strip()
        body, footnotes = clean_statute_text(text or "")
        sec_2025[ckey] = {
            "canon_key": ckey,
            "unit": unit,
            "printed": printed_label,
            "title": (title or "").strip(),
            "text": text or "",
            "clean_body": body,
            "footnotes": footnotes,
            "omitted": False,
        }

    if "SCH_4" in sec_2025:
        _merge_2025_ordinance_schedule_iv(sec_2025["SCH_4"], sources_dir)

    # Repair extract.sqlite mis-split where clauses 2(16) row 3..2(112) landed inside section '3'
    if "2" in sec_2025 and "3" in sec_2025:
        raw_3 = sec_2025["3"]["text"]
        m_tax_yr = re.search(r"Definition of [“\"]tax year[”\"]\.", raw_3)
        if m_tax_yr and m_tax_yr.start() > 1000:
            leak_prefix = raw_3[: m_tax_yr.start()].rstrip()
            actual_3 = raw_3[m_tax_yr.start() :].lstrip()
            sec_2025["2"]["text"] = sec_2025["2"]["text"].rstrip() + "\n" + leak_prefix
            b2, f2 = clean_statute_text(sec_2025["2"]["text"])
            sec_2025["2"]["clean_body"] = b2
            sec_2025["2"]["footnotes"] = f2
            sec_2025["3"]["text"] = actual_3
            sec_2025["3"]["title"] = "Definition of “tax year”"
            b3, f3 = clean_statute_text(actual_3)
            sec_2025["3"]["clean_body"] = b3
            sec_2025["3"]["footnotes"] = f3
            notes.append(
                f"Repaired extract.sqlite split between 2025 sections 2 and 3 (restored {len(leak_prefix)} chars of s. 2(16)-(112))."
            )

    # Extract explicit Finance Act 2026 omitted stubs (sections 443 and 447) from adjacent section notes
    omitted_stubs_meta = [
        ("443", "442", "445", "Penalty in respect of certain income"),
        ("447", "446", "446", "Penalty for failure to furnish report under section 172"),
    ]
    for osec, hdr_holder, note_holder, default_title in omitted_stubs_meta:
        if osec not in sec_2025:
            prior_text = ""
            if note_holder in sec_2025:
                m_prior = re.search(rf"(Prior to its omission, section {osec} read as under\s*:.*?)(?=\([a-z]\)|$)", sec_2025[note_holder]["text"], re.S | re.I)
                if m_prior:
                    prior_text = m_prior.group(1).strip()
            if not prior_text and hdr_holder in sec_2025:
                prior_text = f"{osec}. [Omitted by the Finance Act, 2026, w.e.f. 1-4-2026.]"
            sec_2025[osec] = {
                "canon_key": osec,
                "unit": "section",
                "printed": osec,
                "title": default_title,
                "text": prior_text or f"{osec}. [***] Omitted by the Finance Act, 2026, w.e.f. 1-4-2026.",
                "clean_body": prior_text,
                "footnotes": "Omitted by the Finance Act, 2026, w.e.f. 1-4-2026.",
                "omitted": True,
            }
            notes.append(f"Recovered Finance Act 2026 omitted stub section {osec} for Income-tax Act, 2025.")

    sec_1961: Dict[str, dict] = {}
    unnumbered_text = ""
    for unit, sec, title, text in con.execute(
        "SELECT unit, section, title, text FROM sections WHERE act = 'Income-tax Act, 1961'"
    ).fetchall():
        if sec == "unnumbered":
            unnumbered_text = text or ""
            continue
        if unit == "schedule":
            ckey = f"SCH_{int(sec)}"
            printed_label = NUM_TO_ORDINAL.get(int(sec), f"Schedule {sec}")
        else:
            ckey = canon_base_key(sec)
            if not ckey:
                ckey = sec.strip().upper()
            printed_label = sec.strip()
        body, footnotes = clean_statute_text(text or "")
        # Only mark genuinely omitted/repealed 1961 provisions whose statutory body has no active text
        body_no_title = body
        if title and body_no_title.lower().startswith(title.lower()):
            body_no_title = body_no_title[len(title) :].strip(" .:-")
        body_no_sec = re.sub(r"^\d+[A-Z-]*\.\s*", "", body_no_title, count=1).strip()
        is_omitted = False
        if unit == "schedule":
            if re.match(r"^(?:the\s+\w+\s+schedule\s*)?(?:\[?see\s+section[^\]]+\]?\s*)?\[?\s*(?:omitted|repealed|\*\*\*)", body.lower()) and len(body) < 350:
                is_omitted = True
        else:
            if body_no_sec.startswith("[***]") or body_no_sec.lower().startswith("[omitted") or body_no_sec.lower().startswith("omitted by"):
                rem = re.sub(r"\[(?:\*{3}|omitted[^\]]*)\]", "", body_no_sec, flags=re.I).strip(" .;:-[]")
                if len(rem) < 55:
                    is_omitted = True
        sec_1961[ckey] = {
            "canon_key": ckey,
            "unit": unit,
            "printed": printed_label,
            "title": (title or "").strip(),
            "text": text or "",
            "clean_body": body,
            "footnotes": footnotes,
            "omitted": is_omitted,
        }

    # Merge the misplaced `unnumbered` continuation fragment back into section 211
    if unnumbered_text and "211" in sec_1961:
        sec_1961["211"]["text"] = sec_1961["211"]["text"].rstrip() + "\n" + unnumbered_text
        sec_1961["211"]["clean_body"] = (sec_1961["211"]["clean_body"] + " " + clean_statute_text(unnumbered_text)[0]).strip()
        notes.append("Merged extract.sqlite 'unnumbered' table fragment cleanly back into 1961 section 211.")

    con.close()
    return sec_2025, sec_1961, notes


def load_cbdt_snapshots(sources_dir: str = DEFAULT_SOURCES_DIR) -> dict:
    """Load offline gzipped/JSON snapshots of CBDT comparison tables and portal index."""
    comp_path = os.path.join(sources_dir, "cbdt_incometaxactcompares.json.gz")
    util_path = os.path.join(sources_dir, "cbdt_utilityincometaxacts.json.gz")
    idx_path = os.path.join(sources_dir, "cbdt_act2025_index.json.gz")
    nav_pages_path = os.path.join(sources_dir, "new_bill_navigator_pages.json")

    comp_all = _load_json_maybe_gz(comp_path)["items"] if os.path.isfile(comp_path) else []
    acts_comp = [x for x in comp_all if (x.get("parentEntityType") or {}).get("key") == "Acts"]
    util_items = _load_json_maybe_gz(util_path)["items"] if os.path.isfile(util_path) else []
    act25_index = _load_json_maybe_gz(idx_path)["items"] if os.path.isfile(idx_path) else []
    nav_pages = _load_json_maybe_gz(nav_pages_path) if os.path.isfile(nav_pages_path) else []

    return {
        "comp_acts": acts_comp,
        "comp_all_count": len(comp_all),
        "util_items": util_items,
        "act25_index": act25_index,
        "nav_pages": nav_pages,
    }
