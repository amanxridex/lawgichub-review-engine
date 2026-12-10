"""Part 1: Model-led end-to-end fact extraction with deterministic quote, value & page verification."""
from __future__ import annotations

import concurrent.futures
import re
import time
from typing import Any, Dict, List, Optional, Tuple

from .llm import OpenRouterClient
from .normalise import (
    _CANONICAL_ACT_DISPLAY,
    ACT_ALIASES,
    devanagari_digits,
    extract_mentions,
    flat_text,
    law_canonical_key,
    number_core_key,
    parse_indian_number_words,
    squash_text,
)
from .reader_helpers import (
    FastTextVerifier,
    quote_amounts_set,
    quote_dates_set,
    split_file_pages,
    value_in_quote,
    words_cover,
)
from .prompts import (
    CHUNK_SYSTEM_PROMPT,
    SYNTHESIS_SYSTEM_PROMPT,
    build_chunk_user_prompt,
    build_synthesis_user_prompt,
)

VALID_KINDS = {"party", "event", "amount", "number", "law", "court_case", "deadline", "property", "statement"}
VALID_IMPORTANCE = {"critical", "important", "minor"}
IMP_RANK = {"critical": 3, "important": 2, "minor": 1}

_DATE_NORM_RE = re.compile(r"^\d{4}(-\d{2}(-\d{2})?)?$")
_AMT_NORM_RE = re.compile(r"^([A-Z]{3} )?\d+(\.\d+)?$|^\d+(\.\d+)?% per ")
_PIN_OR_PHONE_RE = re.compile(r"^(?:\+?\d[\d\s\-]{8,14}\d|\d{6})$")
_JUNK_LABEL_RE = re.compile(
    r"^(?:annexure|form|schedule|table|para(?:graph)?|page|item|sl\.?\s*no\.?)[\s\-:]*(?:[ivxlcdm]+|\d+[a-z]?)$",
    re.I,
)
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
_HONORIFIC_RE = re.compile(r"^(?:(?:shri|smt|sri|mr|mrs|ms|miss|mst|dr|prof|late|adv|m/s)\b\.?\s*)+", re.I)


def _split_into_batches(
    text: str,
    pages_map: Dict[int, str],
    readable_pages: List[int],
) -> List[Tuple[str, str, List[int]]]:
    """Build full-coverage text batches: [(label, batch_text, page_nums)]."""
    if pages_map:
        if not readable_pages:
            return []
        total_words = sum(len(pages_map[p].split()) for p in readable_pages)
        if len(readable_pages) > 120 or total_words > 40000:
            max_words, max_pages = 7500, 22
        elif len(readable_pages) > 45 or total_words > 18000:
            max_words, max_pages = 4200, 12
        else:
            max_words, max_pages = 2300, 7

        batches: List[Tuple[str, str, List[int]]] = []
        cur_p: List[int] = []
        cur_w = 0
        for p in readable_pages:
            w = len(pages_map[p].split())
            if cur_p and (cur_w + w > max_words or len(cur_p) >= max_pages):
                lbl = f"Pages {cur_p[0]}-{cur_p[-1]}" if len(cur_p) > 1 else f"Page {cur_p[0]}"
                btxt = "\n".join(f"=== Page {pn} ===\n{pages_map[pn].strip()}" for pn in cur_p)
                batches.append((lbl, btxt, cur_p))
                cur_p, cur_w = [], 0
            cur_p.append(p)
            cur_w += w
        if cur_p:
            lbl = f"Pages {cur_p[0]}-{cur_p[-1]}" if len(cur_p) > 1 else f"Page {cur_p[0]}"
            btxt = "\n".join(f"=== Page {pn} ===\n{pages_map[pn].strip()}" for pn in cur_p)
            batches.append((lbl, btxt, cur_p))
        return batches

    # Unpaginated document: split safely along newlines without truncating any paragraph
    clean = text.strip()
    if not clean:
        return []
    words = clean.split()
    if len(words) <= 2600:
        return [("Full Document", clean, [])]
    paras = [p for p in re.split(r"\n{2,}", clean) if p.strip()]
    if len(paras) <= 1:
        paras = [p for p in clean.splitlines() if p.strip()]
    batches = []
    cur_lines: List[str] = []
    cur_w = 0
    idx = 1
    for pr in paras:
        w = len(pr.split())
        if cur_lines and cur_w + w > 2400:
            batches.append((f"Section {idx}", "\n\n".join(cur_lines), []))
            idx += 1
            cur_lines, cur_w = [], 0
        cur_lines.append(pr)
        cur_w += w
    if cur_lines:
        batches.append((f"Section {idx}", "\n\n".join(cur_lines), []))
    return batches


def _is_likely_non_fact(kind: str, val: str, quote: str, about: str) -> bool:
    """Reject unmistakable non-facts defined in FACTS.md (phone numbers, PIN codes, emails, form labels)."""
    v_s = val.strip()
    q_l = quote.lower()
    a_l = about.lower()
    if _EMAIL_RE.search(v_s):
        return True
    if _JUNK_LABEL_RE.fullmatch(v_s) and not any(k in q_l for k in ("ex.", "exhibit", "ex ")) and kind == "number":
        return True
    if kind == "number":
        digs = re.sub(r"\D", "", v_s)
        if len(digs) == 10 and re.fullmatch(r"[+\d\s\-()]+", v_s):
            if any(w in q_l or w in a_l for w in ("mobile", "phone", "tel", "contact", "call", "mob", "whatsapp")):
                return True
            if not any(w in q_l or w in a_l for w in ("account", "a/c", "cheque", "policy", "chasis", "chassis", "fir", "cnr", "case")):
                return True
        if len(digs) == 6 and v_s == digs:
            if any(w in q_l or w in a_l for w in ("pin", "pincode", "postal code", "zip")) and "cheque" not in q_l and "account" not in q_l:
                return True
    return False


_OCR_TRANS = str.maketrans("OoIlS", "00115")


def _subseq(a: str, b: str) -> bool:
    it = iter(b)
    return all(ch in it for ch in a)


def _number_digits_wrong(norm_str: str, quote: str) -> bool:
    """Mirror trial_kit.score._number_wrong: every digit group in normalised number must appear in quote."""
    clusters = [re.sub(r"\D", "", c) for c in re.findall(r"\d[\d\s/\-.,]*\d|\d", (quote or "").translate(_OCR_TRANS))]
    groups = re.findall(r"\d+", norm_str)
    if not groups or not clusters:
        return False
    whole = "".join(groups)
    if any(len(c) <= len(whole) + 3 and _subseq(whole, c) for c in clusters):
        return False
    return any(not any(len(c) <= len(g) + 3 and _subseq(g, c) for c in clusters) for g in groups)


def _normalise_fact_value(kind: str, raw_norm: str, val: str, quote: str) -> Optional[str]:
    """Repair and strictly enforce FORMAT.md & score._value_wrong normalisation rules."""
    n = str(raw_norm or "").strip()
    if kind in ("event", "deadline"):
        if _DATE_NORM_RE.fullmatch(n):
            if len(n) == 10:
                qd = quote_dates_set(quote)
                if qd and n not in qd:
                    # Check if verbatim value itself parses to a date inside quote
                    for m in extract_mentions(val):
                        if m.kind == "event" and m.normalised in qd:
                            return m.normalised
                    return None
            return n
        if kind == "deadline":
            for m in extract_mentions(n or val):
                if m.kind == "deadline" or m.kind == "event":
                    return m.normalised
            # Plain English period e.g. "15 days"
            if re.search(r"\b\d+\s+(?:days?|months?|years?|weeks?)\b", n, re.I):
                return re.sub(r"\s+", " ", n.lower())
        for m in extract_mentions(val):
            if m.kind == "event":
                return m.normalised
        return None

    if kind == "amount":
        n_clean = re.sub(r",", "", n).strip()
        # Handle rates cleanly
        rm = re.fullmatch(r"(\d+(?:\.\d+)?)\s*%.*", n_clean)
        if rm:
            return f"{rm.group(1)}% per annum" if "month" not in n_clean.lower() else f"{rm.group(1)}% per month"
        if _AMT_NORM_RE.fullmatch(n_clean):
            if n_clean.replace(".", "", 1).isdigit():
                qa = quote_amounts_set(quote)
                n_int = int(float(n_clean))
                if qa and n_int not in qa:
                    for m in extract_mentions(val):
                        if m.kind == "amount" and m.normalised.replace(".", "", 1).isdigit():
                            if int(float(m.normalised)) in qa:
                                return m.normalised
                    return None
                if n_clean.endswith(".0") or n_clean.endswith(".00"):
                    return str(int(round(float(n_clean))))
            return n_clean
        for m in extract_mentions(n or val):
            if m.kind == "amount":
                if m.normalised.replace(".", "", 1).isdigit():
                    qa = quote_amounts_set(quote)
                    if qa and int(float(m.normalised)) not in qa:
                        continue
                return m.normalised
        return None

    if kind == "number":
        raw_num = devanagari_digits(n or val).upper()
        raw_num = re.sub(r"\bNO\.?\b", " ", raw_num)
        raw_num = re.sub(r"(\d)\s*(?:/|OF)\s*(\d)", r"\1/\2", raw_num)
        cand = re.sub(r"\s+", " ", raw_num).strip(" ,.;:") or number_core_key(n or val)
        if cand and _number_digits_wrong(cand, quote):
            cand2 = number_core_key(val)
            if cand2 and not _number_digits_wrong(cand2, quote):
                return cand2
            return None
        return cand

    if kind == "law":
        s = re.sub(r"\s+", " ", (n or val)).strip()
        if not s:
            return None
        # Preserve reported case citations cleanly
        if re.search(r"\b(SCC|AIR|INSC|SCR|Supp|SCALE|OnLine)\b", s, re.I):
            return s
        # Format Act + provision cleanly if Act matches known table
        lk = law_canonical_key(s)
        for _, short in sorted(ACT_ALIASES, key=lambda kv: -len(kv[1])):
            if lk.startswith(short) and len(lk) > len(short):
                disp = _CANONICAL_ACT_DISPLAY.get(short, short.upper())
                rest = lk[len(short):].upper()
                return f"{disp} {rest}"
        return s.upper()

    if kind == "party":
        cleaned = _HONORIFIC_RE.sub("", n or val).strip(" ,.;:")
        return cleaned or (n or val).strip()

    return (n or val).strip()


def _verify_and_repair_fact(
    raw: Dict[str, Any],
    verifier: FastTextVerifier,
    batch_pages: List[int],
) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict):
        return None
    kind = str(raw.get("kind") or "").strip().lower()
    if kind not in VALID_KINDS:
        return None
    imp = str(raw.get("importance") or "important").strip().lower()
    if imp not in VALID_IMPORTANCE:
        imp = "important"
    raw_val = str(raw.get("value") or "").strip()
    raw_q = str(raw.get("quote") or "").strip()
    about = str(raw.get("about") or raw.get("normalised") or raw_val).strip()
    if not raw_val or not about:
        return None
    if _is_likely_non_fact(kind, raw_val, raw_q, about):
        return None

    has_pages = verifier.has_pages
    verified_pair: Optional[Tuple[str, str]] = None
    hint_page = raw.get("page")
    search_keys: List[int] = []
    if has_pages:
        if isinstance(hint_page, int) and hint_page in verifier.pages_map and hint_page in batch_pages:
            search_keys.append(hint_page)
        for bp in batch_pages:
            if bp != hint_page and bp in verifier.pages_map:
                search_keys.append(bp)
    else:
        search_keys.append(-1)

    for pk in search_keys:
        res = verifier.locate_on(pk, raw_val, raw_q)
        if res is not None:
            verified_pair = res
            break
    if verified_pair is None:
        return None

    ver_val, ver_q = verified_pair
    if not (4 <= len(ver_q) <= 300) or not value_in_quote(ver_val, ver_q) or not verifier.quote_in_full(ver_q):
        return None

    # Enforce strict page invariants matching validate_sheet
    other_pages: List[int] = []
    final_page: Optional[int] = None
    if has_pages:
        pgs = verifier.pages_of_quote(ver_q)
        if not pgs:
            return None
        preferred = [p for p in pgs if p in batch_pages]
        if isinstance(hint_page, int) and hint_page in preferred:
            final_page = hint_page
        elif preferred:
            final_page = preferred[0]
        else:
            final_page = pgs[0]
        other_pages = [p for p in pgs if p != final_page]

    # Normalise & enforce _value_wrong compatibility (retrying tighter verbatim windows around distractions)
    raw_norm_str = str(raw.get("normalised") or "")
    norm_val = _normalise_fact_value(kind, raw_norm_str, ver_val, ver_q)
    if not norm_val:
        pk = final_page if (has_pages and final_page is not None and final_page in verifier.pages_map) else -1
        for cand_v, cand_q in verifier.candidate_tight_pairs(pk, ver_val, ver_q, kind):
            if not (4 <= len(cand_q) <= 300) or not value_in_quote(cand_v, cand_q) or not verifier.quote_in_full(cand_q):
                continue
            cand_pg = final_page
            cand_other = other_pages
            if has_pages:
                cpgs = verifier.pages_of_quote(cand_q)
                if not cpgs:
                    continue
                if cand_pg not in cpgs:
                    pref = [p for p in cpgs if p in batch_pages]
                    cand_pg = pref[0] if pref else cpgs[0]
                cand_other = [p for p in cpgs if p != cand_pg]
            if kind == "amount" and re.fullmatch(r"\d+(?:\.\d+)?", raw_norm_str.replace(",", "").strip()):
                target_num = float(raw_norm_str.replace(",", "").strip())
                parsed_w = parse_indian_number_words(cand_v)
                cand_digits = re.sub(r"\D", "", cand_v.translate(_OCR_TRANS))
                tgt_digits = re.sub(r"\D", "", str(int(target_num)))
                same_val = (
                    (parsed_w is not None and abs(parsed_w - target_num) < 1.0)
                    or (cand_v == ver_val and tgt_digits and (tgt_digits in cand_digits or cand_digits in tgt_digits))
                )
                if not same_val:
                    continue
            cand_norm = _normalise_fact_value(kind, raw_norm_str, cand_v, cand_q)
            if cand_norm:
                ver_val, ver_q, norm_val = cand_v, cand_q, cand_norm
                final_page, other_pages = cand_pg, cand_other
                break
    if not norm_val:
        return None

    sure_raw = raw.get("sure", 90)
    try:
        sure = max(0, min(100, int(round(float(sure_raw)))))
    except (TypeError, ValueError):
        sure = 85
    doubt = raw.get("doubt")
    doubt_str = str(doubt).strip() if isinstance(doubt, str) and doubt.strip() else None

    if "[illegible" in ver_q.lower() or "???" in ver_q:
        sure = min(sure, 75)
        doubt_str = doubt_str or "illegible/OCR uncertainty near quote"
    elif ver_val != raw_val and squash_text(ver_val) != squash_text(raw_val):
        sure = min(sure, 85)

    return {
        "kind": kind,
        "value": ver_val,
        "normalised": norm_val,
        "about": about,
        "page": final_page,
        "other_pages": sorted(set(other_pages)),
        "quote": ver_q,
        "importance": imp,
        "sure": sure,
        "doubt": doubt_str,
    }


def _dedup_key(f: Dict[str, Any]) -> Tuple[str, str]:
    k = f["kind"]
    n = f["normalised"]
    if k == "law":
        return k, law_canonical_key(n)
    if k == "number":
        return k, number_core_key(n) or squash_text(n)
    if k == "party":
        return k, flat_text(n)
    return k, squash_text(n)


def _deduplicate_facts(
    facts: List[Dict[str, Any]], merged_into: Dict[int, Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Merge truly identical repeated facts across pages without merging distinct same-date events or conflicting values."""
    out: List[Dict[str, Any]] = []
    by_key: Dict[Tuple[str, str], List[int]] = {}
    for f in facts:
        dk = _dedup_key(f)
        merged = False
        for existing_idx in by_key.get(dk, []):
            ex = out[existing_idx]
            same_meaning = (
                squash_text(ex["about"]) == squash_text(f["about"])
                or f["kind"] == "law"
                or (
                    words_cover(ex["about"], f["about"]) >= 0.60
                    and words_cover(f["about"], ex["about"]) >= 0.60
                )
            )
            if same_meaning:
                # Merge page metadata cleanly
                all_pages = set(ex["other_pages"])
                if ex["page"] is not None:
                    all_pages.add(ex["page"])
                if f["page"] is not None:
                    all_pages.add(f["page"])
                all_pages.update(f["other_pages"])
                if IMP_RANK[f["importance"]] > IMP_RANK[ex["importance"]] or (
                    IMP_RANK[f["importance"]] == IMP_RANK[ex["importance"]] and f["sure"] > ex["sure"]
                ):
                    ex.update(f)
                if ex["page"] is not None:
                    all_pages.discard(ex["page"])
                ex["other_pages"] = sorted(all_pages)
                merged_into[id(f)] = ex
                merged = True
                break
        if not merged:
            idx = len(out)
            out.append(f)
            by_key.setdefault(dk, []).append(idx)
    return out


def _clean_tables(
    raw_tables: List[Tuple[Dict[str, Any], List[int]]], has_pages: bool,
) -> List[Dict[str, Any]]:
    cleaned: List[Dict[str, Any]] = []
    total_rows = 0
    for t, batch_pages in raw_tables:
        if not isinstance(t, dict) or total_rows >= 1000:
            continue
        what = str(t.get("what") or "").strip()
        rows_raw = t.get("rows") or []
        if not what or not isinstance(rows_raw, list):
            continue
        rows_clean: List[Dict[str, Any]] = []
        pages_set: set[int] = set()
        for r in rows_raw:
            if total_rows >= 1000:
                break
            if not isinstance(r, dict):
                continue
            cells_raw = r.get("cells") or []
            if not isinstance(cells_raw, list) or not any(str(c).strip() for c in cells_raw):
                continue
            cells = [str(c).strip() for c in cells_raw]
            pg = r.get("page") if has_pages else None
            if has_pages and (type(pg) is not int or pg not in batch_pages):
                if len(batch_pages) != 1:
                    continue
                pg = batch_pages[0]
            if pg is not None:
                pages_set.add(pg)
            try:
                sr = max(0, min(100, int(r.get("sure", 90))))
            except (TypeError, ValueError):
                sr = 90
            rows_clean.append({"page": pg, "cells": cells, "sure": sr})
            total_rows += 1
        if rows_clean:
            cleaned.append(
                {
                    "id": f"t{len(cleaned) + 1}",
                    "what": what,
                    "pages": sorted(pages_set),
                    "columns": [str(c).strip() for c in _list_field(t, "columns")],
                    "rows": rows_clean,
                }
            )
    return cleaned


def _norm_conflicts(
    raw_confs: List[Dict[str, Any]],
    valid_ids: set[str],
) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    seen_pairs: set[Tuple[str, ...]] = set()
    for c in raw_confs or []:
        if not isinstance(c, dict):
            continue
        fids = [str(x) for x in _list_field(c, "facts") if str(x) in valid_ids]
        # Unique preserving order
        uniq = list(dict.fromkeys(fids))
        if len(uniq) < 2:
            continue
        key = tuple(sorted(uniq))
        if key in seen_pairs:
            continue
        seen_pairs.add(key)
        about = str(c.get("about") or c.get("why") or "Conflicting values found in document").strip()
        out.append({"facts": uniq, "about": about})
    return out


def _list_field(obj: Dict[str, Any], field: str) -> List[Any]:
    value = obj.get(field)
    return value if isinstance(value, list) else []


def read(file: Dict[str, Any], client: Optional[OpenRouterClient] = None) -> Dict[str, Any]:
    """Read an uploaded legal file end-to-end and return a validated fact sheet."""
    file_id = str(file.get("file_id") or "")
    text = str(file.get("text") or "")
    pages_map, marker_unreadable = split_file_pages(text)
    has_pages = bool(pages_map)

    input_unreadable = [int(x) for x in (file.get("unreadable_pages") or []) if isinstance(x, int)]
    unreadable_set = set(marker_unreadable)
    if not pages_map:
        unreadable_set.update(input_unreadable)
    else:
        for ip in input_unreadable:
            if ip in pages_map and (not pages_map[ip].strip() or "NOT READ" in pages_map[ip][:80].upper()):
                unreadable_set.add(ip)
    unreadable_pages = sorted(unreadable_set)
    readable_pages = sorted(p for p in pages_map if p not in unreadable_set and pages_map[p].strip())

    batches = _split_into_batches(text, pages_map, readable_pages)
    if not batches:
        return {
            "file_id": file_id,
            "what_it_is": "Empty or unreadable document.",
            "documents": [],
            "facts": [],
            "tables": [],
            "conflicts": [],
            "unreadable_pages": unreadable_pages,
            "could_not_read": "Document contains no readable text.",
            "checked": {"model_calls": 0, "pages_read": 0},
        }

    llm = client or OpenRouterClient()
    deadline_ts = time.monotonic() + 255.0
    is_long_doc = (len(readable_pages) > 50) or (len(text.split()) > 16000)

    def _run_batch(b: Tuple[str, str, List[int]]) -> Tuple[Tuple[str, str, List[int]], Any]:
        lbl, btxt, pnums = b
        uprompt = build_chunk_user_prompt(file, btxt, lbl, has_pages, is_long_doc)
        res = llm.call_json(CHUNK_SYSTEM_PROMPT, uprompt, deadline_ts=deadline_ts)
        return b, res

    batch_results: List[Tuple[Tuple[str, str, List[int]], Any]] = []
    if len(batches) == 1:
        batch_results.append(_run_batch(batches[0]))
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, len(batches))) as pool:
            futs = [pool.submit(_run_batch, b) for b in batches]
            for fut in concurrent.futures.as_completed(futs):
                batch_results.append(fut.result())

    # Preserve document page order deterministically after parallel execution
    batch_order = {b[0]: idx for idx, b in enumerate(batches)}
    batch_results.sort(key=lambda item: batch_order.get(item[0][0], 0))

    model_calls = 0
    errors: List[str] = []
    verified_facts: List[Dict[str, Any]] = []
    raw_tables: List[Tuple[Dict[str, Any], List[int]]] = []
    doc_hints: List[Dict[str, str]] = []
    local_conflicts: List[Dict[str, Any]] = []
    failed_batches: List[Dict[str, Any]] = []
    pages_read: set[int] = set()

    verifier = FastTextVerifier(text, pages_map)

    for (lbl, _, bpnums), res in batch_results:
        model_calls += 1
        if res.error or not isinstance(res.data, dict) or not isinstance(res.data.get("facts"), list):
            reason = res.error or "model response did not contain a facts array"
            errors.append(f"{lbl}: {reason}")
            failed_batches.append({"batch": lbl, "pages": bpnums, "error": reason})
            continue
        pages_read.update(bpnums)
        batch_facts = {}
        for position, rf in enumerate(res.data["facts"], 1):
            vf = _verify_and_repair_fact(rf, verifier, bpnums)
            if vf is not None:
                verified_facts.append(vf)
                batch_facts[position] = vf
        for tb in _list_field(res.data, "tables"):
            if isinstance(tb, dict):
                raw_tables.append((tb, bpnums))
        for ds in _list_field(res.data, "document_sections"):
            if isinstance(ds, dict) and ds.get("what"):
                doc_hints.append({"pages": str(ds.get("pages") or lbl), "what": str(ds.get("what"))})
        for lc in _list_field(res.data, "local_conflicts"):
            if isinstance(lc, dict):
                facts = [
                    batch_facts[pos] for pos in _list_field(lc, "fact_positions")
                    if type(pos) is int and pos in batch_facts
                ]
                if len(facts) >= 2:
                    local_conflicts.append({"facts": facts, "about": str(lc.get("about") or "")})

    merged_into: Dict[int, Dict[str, Any]] = {}
    deduped = _deduplicate_facts(verified_facts, merged_into)

    # Assign temporary IDs for synthesis & cross-document conflict resolution
    for i, f in enumerate(deduped, 1):
        f["id"] = f"f{i}"

    what_it_is = str(file.get("name") or "Legal document")
    if doc_hints:
        what_it_is = "; ".join(list(dict.fromkeys(d["what"] for d in doc_hints[:4])))[:220]
    documents = doc_hints[:25]
    fact_ids = {f["id"] for f in deduped}
    local_links = _norm_conflicts(
        [
            {"facts": [merged_into.get(id(f), f)["id"] for f in c["facts"]], "about": c["about"]}
            for c in local_conflicts
        ],
        fact_ids,
    )
    conflicts_raw = list(local_links)

    if len(deduped) >= 2 and time.monotonic() < deadline_ts - 8.0:
        compact = [
            {
                "id": f["id"],
                "kind": f["kind"],
                "page": f["page"],
                "normalised": f["normalised"][:120],
                "about": f["about"][:160],
            }
            for f in deduped
        ]
        sprompt = build_synthesis_user_prompt(file, compact, doc_hints, local_links)
        sres = llm.call_json(SYNTHESIS_SYSTEM_PROMPT, sprompt, deadline_ts=deadline_ts)
        model_calls += 1
        if sres.data and isinstance(sres.data, dict):
            if sres.data.get("what_it_is"):
                what_it_is = str(sres.data["what_it_is"]).strip()
            if isinstance(sres.data.get("documents"), list) and sres.data["documents"]:
                documents = [
                    {"pages": str(d.get("pages") or ""), "what": str(d.get("what") or "")}
                    for d in sres.data["documents"]
                    if isinstance(d, dict) and d.get("what")
                ]
            conflicts_raw.extend(_norm_conflicts(_list_field(sres.data, "conflicts"), fact_ids))
            crit_ids = {str(x) for x in _list_field(sres.data, "critical_ids")}
            for f in deduped:
                if f["id"] in crit_ids and f["importance"] != "critical":
                    f["importance"] = "critical"
            protected_ids = {fid for c in conflicts_raw for fid in c["facts"]}
            drop_ids = {str(x) for x in (sres.data.get("drop_ids") or [])} - protected_ids
            if drop_ids:
                retained = [f for f in deduped if f["id"] not in drop_ids or f["importance"] == "critical"]
                if retained:
                    deduped = retained
        else:
            errors.append(f"Synthesis: {sres.error or 'empty model response'}")

    valid_ids_pre = {f["id"] for f in deduped}
    conflicts_clean = _norm_conflicts(conflicts_raw, valid_ids_pre)

    # Cap deterministically at <= 400 facts preserving all conflict-linked & highest-importance items
    if len(deduped) > 400:
        in_conflict = {fid for c in conflicts_clean for fid in c["facts"]}
        ranked = sorted(
            enumerate(deduped),
            key=lambda pair: (
                0 if pair[1]["id"] in in_conflict else 1,
                -IMP_RANK[pair[1]["importance"]],
                -pair[1]["sure"],
                pair[0],
            ),
        )[:400]
        # Restore reading order
        deduped = [pair[1] for pair in sorted(ranked, key=lambda pair: pair[0])]

    # Final sequential renumbering f1..fN and remapped conflict IDs
    id_remap: Dict[str, str] = {}
    final_facts: List[Dict[str, Any]] = []
    for new_i, f in enumerate(deduped, 1):
        new_id = f"f{new_i}"
        id_remap[f["id"]] = new_id
        f_copy = dict(f)
        f_copy["id"] = new_id
        final_facts.append(f_copy)

    final_conflicts: List[Dict[str, Any]] = []
    for c in conflicts_clean:
        mapped = [id_remap[x] for x in c["facts"] if x in id_remap]
        if len(mapped) >= 2:
            final_conflicts.append({"facts": mapped, "about": c["about"]})

    tables_clean = _clean_tables(raw_tables, has_pages)
    could_not_read: Optional[str] = None
    if not final_facts:
        err_note = f" ({errors[0]})" if errors else ""
        could_not_read = f"Could not extract verified facts{err_note}."

    return {
        "file_id": file_id,
        "what_it_is": what_it_is,
        "documents": documents,
        "facts": final_facts,
        "tables": tables_clean,
        "conflicts": final_conflicts,
        "unreadable_pages": unreadable_pages,
        "could_not_read": could_not_read,
        "checked": {
            "model_calls": model_calls,
            "pages_read": len(pages_read) if has_pages else int(not failed_batches),
            "errors": errors,
            "failed_batches": failed_batches,
        },
    }
