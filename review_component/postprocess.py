"""Post-processing, deduplication, provenance, severity calibration, and schema normalisation."""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional, Set, Tuple

from .authority import assert_finding_provenance
from .extractors import infer_review_kind_and_handoff
from .severity import calibrate_severity, rank_and_sort_findings
from .side import resolve_side

KINDS = {
    "full",
    "law_only",
    "drafting_only",
    "client_risks",
    "score",
    "direct_answer",
    "could_not_review",
    "not_a_review",
}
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
_CASE_NAME = re.compile(
    r"\b[A-Z][\w.&'()-]*(?:\s+(?:[A-Z][\w.&'()-]*|of|and|&)){0,8}\s+(?:v\.|vs\.?|versus|V/s\.?)\s+[A-Z]"
)
_SECOND_PARTY_TAIL = re.compile(r"[\w.&'()-]*(?:\s+(?:[A-Z][\w.&'()-]*|of|and|&)){0,6}")
_REPORTER = re.compile(
    r"\(\d{4}\)\s*\d+\s*SCC\s*\d+|\b\d{4}\s+SCC\s+OnLine\b|\bAIR\s+\d{4}\s+[A-Z][A-Za-z]*\s+\d+|"
    r"\[\d{4}\]\s*\d+\s*S\.?\s?C\.?\s?R\.?|\b\d{4}\s+INSC\s+\d+"
)
_PRAISE_PREFIX_RE = re.compile(
    r"^(?:no\s+defect|correctly\s+stated|properly\s+drafted|accurately\s+reflects|legally\s+sound|validly\s+executed)\b",
    re.IGNORECASE,
)


def normalise(text: str) -> str:
    """Mirror trial_kit.validate.normalise identically."""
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
    """Find the 1-based PDF page number where normalised quote `nq` begins."""
    bodies = _pdf_page_bodies(text)
    for idx, (pno, here) in enumerate(bodies):
        after = bodies[idx + 1][1] if idx + 1 < len(bodies) else ""
        both = (here + " " + after).strip()
        start = both.find(nq)
        if start != -1 and start < len(here):
            return pno
    return None


def _repair_quote(doc_text: str, quote: str) -> Optional[str]:
    """Ensure quote is 4-250 chars, free of page markers, and verbatim in doc_text."""
    if not isinstance(quote, str):
        return None
    cleaned = _PAGE_LINE.sub(" ", quote).strip()
    if not cleaned:
        return None
    norm_doc = normalise(_PAGE_LINE.sub(" ", doc_text))
    nq = normalise(cleaned)

    if QUOTE_MIN <= len(nq) <= QUOTE_MAX and nq in norm_doc and "=== page" not in nq:
        return cleaned

    if len(nq) > QUOTE_MAX:
        trimmed = cleaned[:240].rsplit(" ", 1)[0].strip() or cleaned[:240]
        nt = normalise(trimmed)
        if QUOTE_MIN <= len(nt) <= QUOTE_MAX and nt in norm_doc and "=== page" not in nt:
            return trimmed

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

    out = text
    for pattern, is_case in ((_CASE_NAME, True), (_REPORTER, False)):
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
        unread = sorted(
            {
                u.get("page")
                for u in (d.get("unread_pages") or [])
                if isinstance(u, dict) and isinstance(u.get("page"), int)
            }
        )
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
            p
            for p in (existing.get("pages_not_read") or [])
            if isinstance(p, int) and (not max_page or 1 <= p <= max_page)
        ]
        note = existing.get("note")
        if not isinstance(note, str) or not note.strip():
            note = "All readable pages read." if not pages_not_read else f"Unread pages excluded from review: {pages_not_read}."

        coverage.append(
            {
                "document": did,
                "read": read_val,
                "pages_not_read": pages_not_read,
                "note": note,
            }
        )
    return coverage


_KEY_STATUTE_REF_RE = re.compile(
    r"\b(?:275\s*\(\s*1\s*\)\s*\(\s*[a-z]\s*\)|249\s*\(\s*2\s*\)|116\s*\(\s*[ab]\s*\)|"
    r"262\s*\(\s*1\s*\)|s\.?\s*19\s+POCSO|s\.?\s*2\s*\(\s*85\s*\)|34\s*\(\s*3\s*\)|Order\s+VIII)\b",
    re.IGNORECASE,
)


def _merge_if_duplicate(cand: Dict[str, Any], kept: List[Dict[str, Any]]) -> bool:
    """Detect duplicate findings across sources, upgrading kept provenance to `both` when matched."""
    cq = normalise(cand.get("quote") or "")
    cp = {w for w in normalise(cand.get("problem") or "").split() if len(w) > 4}
    c_refs = {re.sub(r"\s+", "", m.group(0).lower()) for m in _KEY_STATUTE_REF_RE.finditer(f"{cand.get('problem', '')} {cand.get('why_it_matters', '')}")}
    cdoc = cand.get("document")

    for prev in kept:
        if prev.get("document") != cdoc:
            continue
        pq = normalise(prev.get("quote") or "")
        matched = False
        if cq and pq and (cq in pq or pq in cq):
            matched = True
        elif cand.get("_rule_id") and prev.get("_rule_id") and cand["_rule_id"] == prev["_rule_id"]:
            matched = True
        elif c_refs:
            p_refs = {re.sub(r"\s+", "", m.group(0).lower()) for m in _KEY_STATUTE_REF_RE.finditer(f"{prev.get('problem', '')} {prev.get('why_it_matters', '')}")}
            if c_refs & p_refs:
                matched = True

        if not matched:
            pp = {w for w in normalise(prev.get("problem") or "").split() if len(w) > 4}
            if len(cp) >= 4 and len(pp) >= 4:
                overlap = len(cp & pp) / min(len(cp), len(pp))
                if overlap >= 0.55:
                    matched = True

        if matched:
            p_src = prev.get("provenance") or prev.get("_source") or "ai"
            c_src = cand.get("provenance") or cand.get("_source") or "ai"
            if p_src != c_src:
                prev["_source"] = "both"
                prev["provenance"] = "both"
            # Merge additional verified handles cleanly
            existing_handles = {a.get("handle") for a in (prev.get("authorities") or []) if isinstance(a, dict)}
            for a in cand.get("authorities") or []:
                if isinstance(a, dict) and a.get("handle") and a["handle"] not in existing_handles:
                    prev.setdefault("authorities", []).append(a)
                    existing_handles.add(a["handle"])
            return True
    return False


def postprocess_review(
    case: Dict[str, Any],
    raw_out: Dict[str, Any],
    handles_seen: Set[str],
    *,
    deterministic_findings: Optional[List[Dict[str, Any]]] = None,
    extra_metadata: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Normalise, merge deterministic + AI findings with provenance, calibrate severity/side, and validate schema."""
    want_lang = str(((case.get("context") or {}).get("reply_language")) or "english").lower()
    raw_kind = raw_out.get("review_kind")
    kind = raw_kind if raw_kind in KINDS else "full"

    summary = raw_out.get("summary")
    if not isinstance(summary, str) or not summary.strip():
        summary = "Review completed."

    handoff = raw_out.get("handoff")
    if not isinstance(handoff, dict) or handoff.get("wanted") not in HANDOFF_WANTED:
        handoff = {"wanted": "other", "note": summary} if kind == "not_a_review" else None

    ai_returned_could_not = raw_kind == "could_not_review"
    has_det = bool(deterministic_findings)
    partial_from_ai_cnr = False

    if kind == "not_a_review" or (kind == "could_not_review" and not has_det):
        out = {
            "review_kind": kind,
            "language": want_lang,
            "summary": _sanitise_law_marks(summary, handles_seen),
            "handoff": handoff,
        }
        if extra_metadata is not None:
            out["metadata"] = dict(extra_metadata)
        return out

    if ai_returned_could_not and has_det:
        # Never discard valid deterministic findings when AI returned could_not_review!
        inferred_kind, inferred_ho = infer_review_kind_and_handoff(case)
        kind = inferred_kind if inferred_kind in KINDS else "full"
        handoff = handoff or inferred_ho
        partial_from_ai_cnr = True
        if want_lang == "english":
            summary = (
                f"Partial deterministic review completed (AI enrichment returned could_not_review: {summary[:140]}). "
                "Verified deterministic findings are preserved below."
            )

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

    # Side resolution: combine deterministic 4-tier resolver with explicit test/AI inputs safely.
    raw_side = raw_out.get("side")
    resolved_side = resolve_side(case, raw_side if isinstance(raw_side, dict) else None)
    if resolved_side.how == "stated":
        side = resolved_side.to_dict()
    elif isinstance(raw_side, dict) and raw_side.get("how") in SIDE_HOW:
        if want_lang != "english":
            # Preserve valid localized non-English side prose while preventing missing fields.
            side = {
                "reviewed_for": raw_side.get("reviewed_for"),
                "how": raw_side["how"],
                "other_side": raw_side.get("other_side"),
                "reason": raw_side.get("reason") or resolved_side.reason,
            }
        elif raw_side["how"] == "assumed" and resolved_side.how == "from_document":
            # Upgrade `assumed` -> `from_document` when document posture clearly establishes party.
            side = {
                "reviewed_for": raw_side.get("reviewed_for") or resolved_side.reviewed_for,
                "how": "from_document",
                "other_side": raw_side.get("other_side") or resolved_side.other_side,
                "reason": raw_side.get("reason") or resolved_side.reason,
            }
        elif resolved_side.how == "not_needed" and resolved_side.is_neutral:
            # Prevent inventing adversarial parties on neutral court-order studies / in-house notes.
            side = resolved_side.to_dict()
        else:
            other_side = raw_side.get("other_side")
            if raw_side["how"] == "assumed" and (not isinstance(other_side, str) or not other_side.strip()):
                other_side = resolved_side.other_side or "the opposing party"
            side = {
                "reviewed_for": raw_side.get("reviewed_for"),
                "how": raw_side["how"],
                "other_side": other_side,
                "reason": raw_side.get("reason") if isinstance(raw_side.get("reason"), str) and raw_side["reason"].strip() else resolved_side.reason,
            }
    else:
        side = resolved_side.to_dict()

    coverage = _build_coverage(case, raw_out.get("coverage"))
    docs = {d["id"]: d for d in (case.get("documents") or [])}
    unlocated_notes: Dict[str, List[str]] = {}
    blank_findings_seen = 0

    # Combine deterministic findings (first priority) + model findings cleanly.
    merged_candidates: List[Dict[str, Any]] = []
    if deterministic_findings:
        merged_candidates.extend(deterministic_findings)
    merged_candidates.extend(raw_out.get("findings") or [])

    cleaned_findings: List[Dict[str, Any]] = []
    for f in merged_candidates:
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

        # 3-part structural check & anti-padding
        problem = str(f.get("problem") or "").strip()
        why = str(f.get("why_it_matters") or "").strip()
        fix = str(f.get("fix") or "").strip()
        if len(problem) < 12 or len(why) < 12 or len(fix) < 4:
            continue
        if normalise(problem) == normalise(why) or normalise(problem) == normalise(fix):
            continue
        if fix.lower().rstrip(".") in ("no change needed", "none", "n/a", "keep as is", "retain", "no action needed"):
            continue
        if _PRAISE_PREFIX_RE.match(problem) and "except" not in problem.lower() and "but" not in problem.lower():
            continue

        # Guard against flagging deliberate blanks/placeholders in own drafts
        prob_low = problem.lower()
        is_blank_complaint = (
            (doc.get("format") == "our_draft" or doc.get("provenance") == "generated_by_us")
            and ("____" in repaired_quote or "[insert" in repaired_quote.lower() or "[ ]" in repaired_quote)
            and any(w in prob_low for w in ("blank", "placeholder", "unfilled", "suit number", "to be filled"))
        )
        if is_blank_complaint:
            continue

        severity = f.get("severity") if f.get("severity") in SEVERITIES else "important"
        if any(w in prob_low for w in ("blank", "placeholder")) and severity in ("critical", "important"):
            severity = "minor"
        if any(w in prob_low for w in ("blank", "placeholder")):
            blank_findings_seen += 1
            if blank_findings_seen > 1:
                continue

        # Strict PDF page verification — NEVER default unlocated page to 1
        is_pdf = doc.get("format") == "pdf"
        page = f.get("page")
        if is_pdf:
            nq = normalise(repaired_quote)
            detected_page = _find_pdf_page(doc_text, nq)
            if detected_page is None:
                words = repaired_quote.split()
                for win in (6, 4):
                    if len(words) >= win and detected_page is None:
                        for i in range(0, len(words) - win + 1):
                            sub = " ".join(words[i : i + win])
                            nsub = normalise(sub)
                            if QUOTE_MIN <= len(nsub) <= QUOTE_MAX:
                                p_try = _find_pdf_page(doc_text, nsub)
                                if p_try is not None:
                                    repaired_quote = sub
                                    detected_page = p_try
                                    break
                if detected_page is None:
                    unlocated_notes.setdefault(did, []).append(f'"{repaired_quote[:50]}"')
                    continue
            page = detected_page
        else:
            page = None

        fix_type = f.get("fix_type") if f.get("fix_type") in FIX_TYPES else "action"

        prov = f.get("provenance") or f.get("_source") or "ai"
        if prov not in ("deterministic", "ai", "both"):
            prov = "ai"

        candidate = {
            "rank": 1,
            "severity": severity,
            "document": did,
            "page": page,
            "quote": repaired_quote,
            "problem": problem,
            "why_it_matters": why,
            "fix": fix,
            "fix_type": fix_type,
            "authorities": f.get("authorities") or [],
            "provenance": prov,
            "_source": prov,
            "_rule_id": f.get("_rule_id"),
            "_impact_tags": f.get("_impact_tags") or [],
            "_verification_status": f.get("_verification_status", "verified"),
        }
        candidate = assert_finding_provenance(candidate, handles_seen)

        # Calibrate severity deterministically before deduplication
        candidate["severity"] = calibrate_severity(candidate)

        if _merge_if_duplicate(candidate, cleaned_findings):
            continue
        cleaned_findings.append(candidate)

    # Sort findings strictly `critical -> important -> minor` deterministically!
    ranked_findings = rank_and_sort_findings(cleaned_findings, max_findings=MAX_FINDINGS)

    # Preserve provenance explicitly on each public finding.
    public_findings: List[Dict[str, Any]] = []
    for f in ranked_findings:
        public_findings.append(
            {
                "rank": f["rank"],
                "severity": f["severity"],
                "document": f["document"],
                "page": f["page"],
                "quote": f["quote"],
                "problem": f["problem"],
                "why_it_matters": f["why_it_matters"],
                "fix": f["fix"],
                "fix_type": f["fix_type"],
                "authorities": f["authorities"],
                "provenance": f.get("provenance") or f.get("_source") or "ai",
            }
        )

    if unlocated_notes:
        for c in coverage:
            items = unlocated_notes.get(c["document"])
            if items:
                c["note"] = (
                    c["note"]
                    + f" Page number could not be verified on readable pages for: {', '.join(items[:3])}."
                ).strip()

    # Keep verdict aligned with verified critical/important findings.
    if verdict == "fit_to_use" and any(f["severity"] in ("critical", "important") for f in public_findings):
        verdict = "fit_with_changes"

    out: Dict[str, Any] = {
        "review_kind": kind,
        "language": want_lang,
        "verdict": verdict,
        "summary": summary,
        "answer": answer,
        "score": score,
        "side": side,
        "coverage": coverage,
        "findings": public_findings,
        "handoff": handoff,
    }
    meta = dict(extra_metadata or {})
    if partial_from_ai_cnr:
        meta["partial_review"] = True
        meta["ai_status"] = "could_not_review"
        meta.setdefault("deterministic_status", "succeeded")
        meta.setdefault("ai_error", raw_out.get("summary") or "AI returned could_not_review")
    if meta:
        out["metadata"] = meta
    _sanitise_all_text(out, handles_seen)
    return out
