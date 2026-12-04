"""Post-processing, quote/page repair, handle verification, and schema normalisation."""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional, Set, Tuple

KINDS = {"full", "law_only", "drafting_only", "client_risks", "score", "direct_answer", "could_not_review", "not_a_review"}
VERDICTS = {"fit_to_use", "fit_with_changes", "not_fit"}
SIDE_HOW = {"stated", "from_document", "assumed", "not_needed"}
HANDOFF_WANTED = {"rewrite", "answer", "draft", "wait", "other"}
READ_STATES = {"full", "partial", "not_read"}
SEVERITIES = {"critical", "important", "minor"}
FIX_TYPES = {"replace", "insert_after", "delete", "action"}
MAX_FINDINGS = 25
QUOTE_MIN, QUOTE_MAX = 4, 250

_TRANSLATE = {
    **dict.fromkeys(map(ord, "‘’‚‛′ʼ`´"), "'"),
    **dict.fromkeys(map(ord, "“”„‟″«»"), '"'),
    **dict.fromkeys(map(ord, "‐‑‒–—―−"), "-"),
}
_INVISIBLE = set("\u200b\u200c\u200d\u2060\ufeff\u00ad")
_PAGE_HEAD = re.compile(r"(?m)^=== Page (\d+)(?: ===|: NOT READ .*===)$")
_PAGE_LINE = re.compile(r"(?m)^=== Page \d+(?: ===|: NOT READ .*===)\s*")
_MARK = re.compile(r"\[(?:cite|sec):([^\]\s]+)\]|\[unverified:[^\]]+\]")
_CASE_NAME = re.compile(r"\b[A-Z][\w.&'()-]*(?:\s+(?:[A-Z][\w.&'()-]*|of|and|&)){0,8}\s+(?:v\.|vs\.?|versus|V/s\.?)\s+[A-Z]")
_SECOND_PARTY_TAIL = re.compile(r"[\w.&'()-]*(?:\s+(?:[A-Z][\w.&'()-]*|of|and|&)){0,6}")
_REPORTER = re.compile(
    r"\(\d{4}\)\s*\d+\s*SCC\s*\d+|\b\d{4}\s+SCC\s+OnLine\b|\bAIR\s+\d{4}\s+[A-Z][A-Za-z]*\s+\d+|"
    r"\[\d{4}\]\s*\d+\s*S\.?\s?C\.?\s?R\.?|\b\d{4}\s+INSC\s+\d+"
)


def normalise(text: str) -> str:
    """Mirror trial_kit.validate.normalise exactly."""
    out: List[str] = []
    space = True
    for ch in text or "":
        if ch in _INVISIBLE:
            continue
        if ch.isspace():
            if not space:
                out.append(" ")
                space = True
            continue
        out.append(ch.translate(_TRANSLATE).lower())
        space = False
    return "".join(out).strip()


def extract_json_object(raw: str) -> Dict[str, Any]:
    """Extract a JSON object from raw LLM text, stripping markdown fences if present."""
    text = (raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            return obj
    except Exception:
        pass
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        obj = json.loads(text[start : end + 1])
        if isinstance(obj, dict):
            return obj
    raise ValueError("No valid JSON object found in model output")


def _pdf_page_bodies(text: str) -> List[Tuple[int, str]]:
    heads = list(_PAGE_HEAD.finditer(text or ""))
    bodies: List[Tuple[int, str]] = []
    for i, m in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
        bodies.append((int(m.group(1)), normalise(text[m.end() : end])))
    return bodies


def _find_pdf_page(text: str, nq: str) -> Optional[int]:
    """Find the PDF page number where normalised quote `nq` begins."""
    bodies = _pdf_page_bodies(text)
    for idx, (pno, here) in enumerate(bodies):
        after = bodies[idx + 1][1] if idx + 1 < len(bodies) else ""
        both = (here + " " + after).strip()
        start = both.find(nq)
        if start != -1 and start < len(here):
            return pno
    return None


def _repair_quote(doc_text: str, quote: str) -> Optional[str]:
    """Ensure quote is 4-250 chars, free of page markers, and present in doc_text."""
    if not isinstance(quote, str):
        return None
    cleaned = _PAGE_LINE.sub(" ", quote).strip()
    if not cleaned:
        return None
    norm_doc = normalise(_PAGE_LINE.sub(" ", doc_text))
    nq = normalise(cleaned)

    if QUOTE_MIN <= len(nq) <= QUOTE_MAX and nq in norm_doc and "=== page" not in nq:
        return cleaned

    # Try trimming to <= 240 chars if too long
    if len(nq) > QUOTE_MAX:
        trimmed = cleaned[:240].rsplit(" ", 1)[0].strip() or cleaned[:240]
        nt = normalise(trimmed)
        if QUOTE_MIN <= len(nt) <= QUOTE_MAX and nt in norm_doc and "=== page" not in nt:
            return trimmed

    # Try matching a 6-word or 4-word sub-window from the quote inside doc_text
    words = [w for w in cleaned.split() if "===" not in w]
    for win in (10, 7, 5, 3):
        if len(words) < win:
            continue
        for i in range(0, len(words) - win + 1):
            sub = " ".join(words[i : i + win])
            nsub = normalise(sub)
            if QUOTE_MIN <= len(nsub) <= QUOTE_MAX and nsub in norm_doc:
                return sub
    return None


def _sanitise_law_marks(text: str, handles_seen: Set[str]) -> str:
    """Replace unknown [cite:H]/[sec:H] with [unverified: H] and tag bare case names."""
    if not isinstance(text, str) or not text:
        return text

    def _replace_unknown(m: re.Match) -> str:
        h = m.group(1)
        if h and h not in handles_seen:
            return f"[unverified: {h}]"
        return m.group(0)

    text = _MARK.sub(_replace_unknown, text)

    # Ensure every case name or reporter citation has a [cite:...] or [unverified: ...] nearby
    out = text
    for pattern, is_case in ((_CASE_NAME, True), (_REPORTER, False)):
        # Iterate from right to left to keep indices valid when inserting
        matches = list(pattern.finditer(out))
        for m in reversed(matches):
            spans = [(k.start(), k.end()) for k in _MARK.finditer(out)]
            if any(a <= m.start() < b for a, b in spans):
                continue
            tail = out[m.start() : m.end() + 160].split("\n", 1)[0]
            if not _MARK.search(tail):
                insert_pos = m.end()
                if is_case:
                    sp = _SECOND_PARTY_TAIL.match(out[m.end() :])
                    if sp:
                        insert_pos = m.end() + sp.end()
                snippet = out[m.start() : insert_pos].strip()
                out = out[:insert_pos] + f" [unverified: {snippet}]" + out[insert_pos:]
    return out


def _sanitise_all_text(out: Dict[str, Any], handles_seen: Set[str]) -> None:
    for key in ("summary", "answer"):
        if isinstance(out.get(key), str):
            out[key] = _sanitise_law_marks(out[key], handles_seen)
    if isinstance(out.get("score"), dict) and isinstance(out["score"].get("basis"), str):
        out["score"]["basis"] = _sanitise_law_marks(out["score"]["basis"], handles_seen)
    if isinstance(out.get("side"), dict) and isinstance(out["side"].get("reason"), str):
        out["side"]["reason"] = _sanitise_law_marks(out["side"]["reason"], handles_seen)
    for c in out.get("coverage") or []:
        if isinstance(c, dict) and isinstance(c.get("note"), str):
            c["note"] = _sanitise_law_marks(c["note"], handles_seen)
    for f in out.get("findings") or []:
        if isinstance(f, dict):
            for fld in ("problem", "why_it_matters", "fix"):
                if isinstance(f.get(fld), str):
                    f[fld] = _sanitise_law_marks(f[fld], handles_seen)
            for a in f.get("authorities") or []:
                if isinstance(a, dict) and isinstance(a.get("use"), str):
                    a["use"] = _sanitise_law_marks(a["use"], handles_seen)


def _build_coverage(case: Dict[str, Any], raw_cov: Any) -> List[Dict[str, Any]]:
    by_id: Dict[str, Dict[str, Any]] = {}
    if isinstance(raw_cov, list):
        for item in raw_cov:
            if isinstance(item, dict) and isinstance(item.get("document"), str):
                by_id[item["document"]] = item

    coverage: List[Dict[str, Any]] = []
    for d in case.get("documents") or []:
        did = d["id"]
        unread = sorted({u.get("page") for u in (d.get("unread_pages") or []) if isinstance(u, dict) and isinstance(u.get("page"), int)})
        max_page = d.get("pages")
        if max_page:
            unread = [p for p in unread if 1 <= p <= max_page]

        existing = by_id.get(did) or {}
        read_val = existing.get("read")
        if unread:
            read_val = "not_read" if read_val == "not_read" else "partial"
        elif read_val not in READ_STATES:
            read_val = "full"

        pages_not_read = unread or [
            p for p in (existing.get("pages_not_read") or [])
            if isinstance(p, int) and (not max_page or 1 <= p <= max_page)
        ]
        note = existing.get("note")
        if not isinstance(note, str) or not note.strip():
            note = "All pages read." if not pages_not_read else f"Unread pages: {pages_not_read}."

        coverage.append({
            "document": did,
            "read": read_val,
            "pages_not_read": pages_not_read,
            "note": note,
        })
    return coverage


def postprocess_review(case: Dict[str, Any], raw_out: Dict[str, Any], handles_seen: Set[str]) -> Dict[str, Any]:
    """Normalise and repair model output so it satisfies trial_kit.validate."""
    want_lang = str(((case.get("context") or {}).get("reply_language")) or "english").lower()
    kind = raw_out.get("review_kind")
    if kind not in KINDS:
        kind = "full"

    summary = raw_out.get("summary")
    if not isinstance(summary, str) or not summary.strip():
        summary = "Review completed."

    handoff = raw_out.get("handoff")
    if not isinstance(handoff, dict) or handoff.get("wanted") not in HANDOFF_WANTED:
        handoff = {"wanted": "other", "note": summary} if kind == "not_a_review" else None

    if kind in ("could_not_review", "not_a_review"):
        out = {
            "review_kind": kind,
            "language": want_lang,
            "summary": _sanitise_law_marks(summary, handles_seen),
            "handoff": handoff,
        }
        return out

    verdict = raw_out.get("verdict")
    if verdict not in VERDICTS:
        verdict = "fit_with_changes"

    answer = raw_out.get("answer")
    if kind == "direct_answer" and (not isinstance(answer, str) or not answer.strip()):
        answer = summary
    elif kind != "direct_answer" and not isinstance(answer, str):
        answer = None

    score = raw_out.get("score")
    if kind == "score":
        if not (
            isinstance(score, dict)
            and isinstance(score.get("value"), (int, float))
            and isinstance(score.get("out_of"), (int, float))
            and 0 <= score["value"] <= score["out_of"]
        ):
            score = {"value": 5, "out_of": 10, "basis": summary}
    else:
        score = None

    side = raw_out.get("side")
    stated_side = (case.get("request") or {}).get("side") or ((case.get("context") or {}).get("case_file") or {}).get("acting_for")
    if isinstance(stated_side, str) and stated_side.strip():
        side = {
            "reviewed_for": stated_side.strip(),
            "how": "stated",
            "other_side": side.get("other_side") if isinstance(side, dict) else None,
            "reason": (side.get("reason") if isinstance(side, dict) and isinstance(side.get("reason"), str) and side["reason"].strip() else f"Explicitly stated as {stated_side.strip()}."),
        }
    elif not isinstance(side, dict):
        side = {"reviewed_for": None, "how": "not_needed", "other_side": None, "reason": "No specific side required."}
    else:
        how = side.get("how") if side.get("how") in SIDE_HOW else "not_needed"
        other_side = side.get("other_side")
        if how == "assumed" and (not isinstance(other_side, str) or not other_side.strip()):
            other_side = "the opposing party"
        side = {
            "reviewed_for": side.get("reviewed_for"),
            "how": how,
            "other_side": other_side,
            "reason": side.get("reason") if isinstance(side.get("reason"), str) and side["reason"].strip() else "Determined from request and document.",
        }

    coverage = _build_coverage(case, raw_out.get("coverage"))
    docs = {d["id"]: d for d in (case.get("documents") or [])}
    unlocated_notes: Dict[str, List[str]] = {}
    blank_findings_seen = 0

    cleaned_findings: List[Dict[str, Any]] = []
    for f in raw_out.get("findings") or []:
        if not isinstance(f, dict):
            continue
        did = f.get("document")
        if did not in docs:
            continue
        doc = docs[did]
        doc_text = doc.get("text") or ""
        repaired_quote = _repair_quote(doc_text, f.get("quote") or "")
        if not repaired_quote:
            continue

        # 3-part structural check: every finding must have distinct, non-trivial problem, impact, and actionable fix
        problem = str(f.get("problem") or "").strip()
        why = str(f.get("why_it_matters") or "").strip()
        fix = str(f.get("fix") or "").strip()
        if len(problem) < 12 or len(why) < 12 or len(fix) < 4:
            continue
        if normalise(problem) == normalise(why) or normalise(problem) == normalise(fix):
            continue
        if fix.lower().rstrip(".") in ("no change needed", "none", "n/a", "keep as is", "retain", "no action needed"):
            continue

        # Guard against flagging deliberate blanks/placeholders in LawgicHub's own drafts
        prob_low = problem.lower()
        is_blank_complaint = (
            (doc.get("format") == "our_draft" or doc.get("provenance") == "generated_by_us")
            and ("____" in repaired_quote or "[insert" in repaired_quote.lower() or "[ ]" in repaired_quote)
            and any(w in prob_low for w in ("blank", "placeholder", "unfilled", "suit number", "to be filled"))
        )
        if is_blank_complaint:
            continue

        severity = f.get("severity") if f.get("severity") in SEVERITIES else "important"
        # Also cap any remaining minor blank-mentioning findings to at most 1 line
        if any(w in prob_low for w in ("blank", "placeholder")) and severity in ("critical", "important"):
            severity = "minor"
        if any(w in prob_low for w in ("blank", "placeholder")):
            blank_findings_seen += 1
            if blank_findings_seen > 1:
                continue

        is_pdf = doc.get("format") == "pdf"
        page = f.get("page")
        if is_pdf:
            nq = normalise(repaired_quote)
            detected_page = _find_pdf_page(doc_text, nq)
            if detected_page is None:
                # Try recovering a shorter 5-word sub-quote that maps cleanly to a readable PDF page
                words = repaired_quote.split()
                recovered = False
                for win in (6, 4):
                    if len(words) >= win and not recovered:
                        for i in range(0, len(words) - win + 1):
                            sub = " ".join(words[i : i + win])
                            nsub = normalise(sub)
                            if QUOTE_MIN <= len(nsub) <= QUOTE_MAX:
                                p_try = _find_pdf_page(doc_text, nsub)
                                if p_try is not None:
                                    repaired_quote = sub
                                    detected_page = p_try
                                    recovered = True
                                    break
                if detected_page is None:
                    # Say so in coverage instead of silently guessing page 1 or hiding it
                    unlocated_notes.setdefault(did, []).append(f"\"{repaired_quote[:50]}\"")
                    continue
            page = detected_page
        else:
            page = None

        fix_type = f.get("fix_type") if f.get("fix_type") in FIX_TYPES else "action"

        auths = []
        for a in f.get("authorities") or []:
            if isinstance(a, dict) and isinstance(a.get("handle"), str) and a["handle"] in handles_seen:
                auths.append({"handle": a["handle"], "use": str(a.get("use") or "Supporting authority.")})

        cleaned_findings.append({
            "rank": len(cleaned_findings) + 1,
            "severity": severity,
            "document": did,
            "page": page,
            "quote": repaired_quote,
            "problem": problem,
            "why_it_matters": why,
            "fix": fix,
            "fix_type": fix_type,
            "authorities": auths,
        })
        if len(cleaned_findings) >= MAX_FINDINGS:
            break

    # Disclose any PDF quote whose page could not be verified on readable pages
    if unlocated_notes:
        for c in coverage:
            items = unlocated_notes.get(c["document"])
            if items:
                c["note"] = (c["note"] + f" Page number could not be verified on readable pages for: {', '.join(items[:3])}.").strip()

    out = {
        "review_kind": kind,
        "language": want_lang,
        "verdict": verdict,
        "summary": summary,
        "answer": answer,
        "score": score,
        "side": side,
        "coverage": coverage,
        "findings": cleaned_findings,
        "handoff": handoff,
    }
    _sanitise_all_text(out, handles_seen)
    return out
