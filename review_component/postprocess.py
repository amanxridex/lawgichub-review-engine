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


_PAGE_REF_RE = re.compile(r"\b(pages?\s+)(\d+)\b", re.IGNORECASE)
_TOKEN_ID_RE = re.compile(r"\b\d+(?:[./-]\d+)+\b|\b\d{4,}\b")
_QUOTED_WORD_RE = re.compile(r"['\"]([A-Za-z]{4,})['\"]")


def _extract_clause_identifiers(text: str) -> set[str]:
    ids = {m.group(0).lower() for m in _TOKEN_ID_RE.finditer(text or "")}
    # Expand composite refs like 1617/2013 or 24.06.2013 with the leading 4+ digit segment.
    for tok in list(ids):
        for seg in re.split(r"[./-]", tok):
            if len(seg) >= 4:
                ids.add(seg)
    for m in _QUOTED_WORD_RE.finditer(text or ""):
        ids.add(m.group(1).lower())
    return ids


def _reconcile_summary_page_refs(summary: str, findings: List[Dict[str, Any]]) -> str:
    """Correct provably mismatched PDF page numbers in prose summary against verified finding pages."""
    if not summary or not findings or "page" not in summary.lower():
        return summary
    finding_index: List[Tuple[int, set[str]]] = []
    for f in findings:
        p = f.get("page")
        if isinstance(p, int) and p >= 1:
            toks = _extract_clause_identifiers(f"{f.get('quote') or ''} {f.get('problem') or ''}")
            if toks:
                finding_index.append((p, toks))
    if not finding_index:
        return summary

    def _replace(match: re.Match[str]) -> str:
        prefix, num_str = match.group(1), match.group(2)
        try:
            stated_page = int(num_str)
        except ValueError:
            return match.group(0)
        # Split clause safely on semicolons, newlines, or sentence-ending periods (never inside dates/abbreviations like 24.06.2013 or Sec.).
        left_chunk = summary[:match.start()]
        right_chunk = summary[match.end():]
        sep_left = [m.end() for m in re.finditer(r"(?:;\s*|\n+|(?<!\d)\.(?!\d)(?=\s|$))", left_chunk)]
        start = sep_left[-1] if sep_left else 0
        sep_right = re.search(r"(?:;|\n+|(?<!\d)\.(?!\d)(?=\s|$))", right_chunk)
        end = match.end() + (sep_right.start() if sep_right else len(right_chunk))
        clause = summary[start:end]
        clause_ids = _extract_clause_identifiers(clause)
        if not clause_ids:
            return match.group(0)
        matched_pages: set[int] = set()
        for f_page, f_toks in finding_index:
            if clause_ids & f_toks:
                matched_pages.add(f_page)
        if stated_page in matched_pages or len(matched_pages) != 1:
            return match.group(0)
        verified_page = next(iter(matched_pages))
        return f"{prefix}{verified_page}"

    return _PAGE_REF_RE.sub(_replace, summary)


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
    meta_sec = (out.get("metadata") or {}).get("section_analysis") if isinstance(out.get("metadata"), dict) else None
    if isinstance(meta_sec, dict):
        for sk, sv in list(meta_sec.items()):
            if isinstance(sv, str):
                meta_sec[sk] = _sanitise_law_marks(sv, handles_seen)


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

        readable_body = _PAGE_LINE.sub("", d.get("text") or "").strip()
        existing = by_id.get(did) or {}
        read_val = existing.get("read")
        if not readable_body or (max_page and len(unread) >= int(max_page)):
            read_val = "not_read"
        elif unread:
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
            if read_val == "not_read":
                note = f"Document could not be read ({pages_not_read or 'no extractable text'})."
            elif not pages_not_read:
                note = "All readable pages read."
            else:
                note = f"Unread pages excluded from review: {pages_not_read}."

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


def _detect_conflict(
    cand: Dict[str, Any],
    kept: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Identify conflicts across candidates (e.g. severity disagreement or limitation contradiction)."""
    conflicts: List[Dict[str, Any]] = []
    cdoc = cand.get("document")
    cq = normalise(cand.get("quote") or "")
    cp = _collapse_ws_words(cand.get("problem") or "")
    c_src = cand.get("provenance") or cand.get("_source") or "ai"
    c_sev = cand.get("severity")
    c_prob_low = (cand.get("problem") or "").lower()
    c_no_bar = bool(re.search(r"\b(?:within\s+(?:limitation|time)|not\s+(?:time[- ]?barred|barred)|timely\s+filed)\b", c_prob_low))
    c_bar = bool(re.search(r"\b(?:time[- ]?barred|barred\s+by\s+limitation|exceed(?:ed|ing)\s+the[^\n]{0,30}(?:limit|period)|expired)\b", c_prob_low))

    for prev in kept:
        if prev.get("document") != cdoc:
            continue
        p_src = prev.get("provenance") or prev.get("_source") or "ai"
        pq = normalise(prev.get("quote") or "")
        p_sev = prev.get("severity")
        p_prob_low = (prev.get("problem") or "").lower()
        p_no_bar = bool(re.search(r"\b(?:within\s+(?:limitation|time)|not\s+(?:time[- ]?barred|barred)|timely\s+filed)\b", p_prob_low))
        p_bar = bool(re.search(r"\b(?:time[- ]?barred|barred\s+by\s+limitation|exceed(?:ed|ing)\s+the[^\n]{0,30}(?:limit|period)|expired)\b", p_prob_low))

        same_spot = bool(cq and pq and (cq in pq or pq in cq))
        pp = _collapse_ws_words(prev.get("problem") or "")
        word_overlap = bool(cp and pp and (len(cp & pp) / max(1, min(len(cp), len(pp))) >= 0.45))

        if (c_bar and p_no_bar) or (c_no_bar and p_bar):
            conflicts.append(
                {
                    "conflict_type": "limitation_position_conflict",
                    "document": cdoc,
                    "quote_preview": (cand.get("quote") or "")[:90],
                    "source_a": p_src,
                    "severity_a": p_sev,
                    "problem_a": (prev.get("problem") or "")[:140],
                    "source_b": c_src,
                    "severity_b": c_sev,
                    "problem_b": (cand.get("problem") or "")[:140],
                }
            )
        elif (same_spot or word_overlap) and p_src != c_src and p_sev and c_sev and p_sev != c_sev:
            conflicts.append(
                {
                    "conflict_type": "severity_mismatch",
                    "document": cdoc,
                    "quote_preview": (cand.get("quote") or "")[:90],
                    "source_a": p_src,
                    "severity_a": p_sev,
                    "problem_a": (prev.get("problem") or "")[:140],
                    "source_b": c_src,
                    "severity_b": c_sev,
                    "problem_b": (cand.get("problem") or "")[:140],
                }
            )
    return conflicts


def _collapse_ws_words(text: str) -> Set[str]:
    return {w for w in normalise(text).split() if len(w) > 4}


def _merge_if_duplicate(
    cand: Dict[str, Any],
    kept: List[Dict[str, Any]],
    dup_out: Optional[List[Dict[str, Any]]] = None,
) -> bool:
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
            if dup_out is not None:
                dup_out.append(
                    {
                        "kept_source": p_src,
                        "merged_source": c_src,
                        "updated_provenance": prev.get("provenance"),
                        "document": cdoc,
                        "quote_preview": (cand.get("quote") or "")[:90],
                        "problem": (cand.get("problem") or "")[:140],
                    }
                )
            return True
    return False


def postprocess_review(
    case: Dict[str, Any],
    raw_out: Dict[str, Any],
    handles_seen: Set[str],
    *,
    deterministic_findings: Optional[List[Dict[str, Any]]] = None,
    extra_metadata: Optional[Dict[str, Any]] = None,
    audit_out: Optional[Dict[str, Any]] = None,
    disable_deterministic_overrides: bool = False,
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
        cnr_cov = _build_coverage(case, raw_out.get("coverage")) if case.get("documents") else []
        raw_side = raw_out.get("side")
        cnr_side = (
            raw_side
            if isinstance(raw_side, dict) and raw_side.get("how") in SIDE_HOW
            else resolve_side(case, raw_side if isinstance(raw_side, dict) else None).to_dict()
        )
        out = {
            "review_kind": kind,
            "language": want_lang,
            "verdict": None,
            "summary": _sanitise_law_marks(summary, handles_seen),
            "side": cnr_side,
            "coverage": cnr_cov,
            "findings": [],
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
    if disable_deterministic_overrides and isinstance(raw_side, dict) and raw_side.get("how") in SIDE_HOW:
        other_side = raw_side.get("other_side")
        if raw_side["how"] == "assumed" and (not isinstance(other_side, str) or not other_side.strip()):
            other_side = "the opposing party"
        side = {
            "reviewed_for": raw_side.get("reviewed_for"),
            "how": raw_side["how"],
            "other_side": other_side,
            "reason": raw_side.get("reason") if isinstance(raw_side.get("reason"), str) and raw_side["reason"].strip() else "As determined by AI.",
        }
    else:
        resolved_side = resolve_side(case, raw_side if isinstance(raw_side, dict) else None)
        if resolved_side.how == "stated":
            side = resolved_side.to_dict()
        elif isinstance(raw_side, dict) and raw_side.get("how") in SIDE_HOW:
            if want_lang != "english":
                side = {
                    "reviewed_for": raw_side.get("reviewed_for"),
                    "how": raw_side["how"],
                    "other_side": raw_side.get("other_side"),
                    "reason": raw_side.get("reason") or resolved_side.reason,
                }
            elif raw_side["how"] == "assumed" and resolved_side.how == "from_document":
                side = {
                    "reviewed_for": raw_side.get("reviewed_for") or resolved_side.reviewed_for,
                    "how": "from_document",
                    "other_side": raw_side.get("other_side") or resolved_side.other_side,
                    "reason": raw_side.get("reason") or resolved_side.reason,
                }
            elif resolved_side.how == "not_needed" and resolved_side.is_neutral:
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

    suppressed_audit: List[Dict[str, Any]] = []
    duplicated_audit: List[Dict[str, Any]] = []
    conflicting_audit: List[Dict[str, Any]] = []

    def _log_suppress(cand_dict: Any, reason: str) -> None:
        src = (
            cand_dict.get("provenance") or cand_dict.get("_source") or "ai"
            if isinstance(cand_dict, dict)
            else "unknown"
        )
        suppressed_audit.append(
            {
                "source": src,
                "reason": reason,
                "document": cand_dict.get("document") if isinstance(cand_dict, dict) else None,
                "quote_preview": str(cand_dict.get("quote") or "")[:90] if isinstance(cand_dict, dict) else "",
                "problem": str(cand_dict.get("problem") or "")[:140] if isinstance(cand_dict, dict) else "",
            }
        )

    # Combine deterministic findings (first priority when present) + model findings cleanly.
    merged_candidates: List[Dict[str, Any]] = []
    if deterministic_findings:
        merged_candidates.extend(deterministic_findings)
    merged_candidates.extend(raw_out.get("findings") or [])

    cleaned_findings: List[Dict[str, Any]] = []
    for f in merged_candidates:
        if not isinstance(f, dict):
            _log_suppress(f, "non_dict_finding")
            continue
        did = f.get("document")
        if did not in docs:
            _log_suppress(f, "unknown_document")
            continue
        doc = docs[did]
        doc_text = doc.get("text") or ""
        repaired_quote = _repair_quote(doc_text, f.get("quote") or "")
        if not repaired_quote:
            _log_suppress(f, "unrepairable_quote")
            continue

        # 3-part structural check & anti-padding
        problem = str(f.get("problem") or "").strip()
        why = str(f.get("why_it_matters") or "").strip()
        fix = str(f.get("fix") or "").strip()
        if len(problem) < 12 or len(why) < 12 or len(fix) < 4:
            _log_suppress(f, "structural_length_failed")
            continue
        if normalise(problem) == normalise(why) or normalise(problem) == normalise(fix):
            _log_suppress(f, "repeated_field_text")
            continue
        if fix.lower().rstrip(".") in ("no change needed", "none", "n/a", "keep as is", "retain", "no action needed"):
            _log_suppress(f, "no_action_fix")
            continue
        if _PRAISE_PREFIX_RE.match(problem) and "except" not in problem.lower() and "but" not in problem.lower():
            _log_suppress(f, "praise_padding")
            continue

        # Guard against flagging deliberate blanks/placeholders in own drafts
        prob_low = problem.lower()
        is_blank_complaint = (
            (doc.get("format") == "our_draft" or doc.get("provenance") == "generated_by_us")
            and ("____" in repaired_quote or "[insert" in repaired_quote.lower() or "[ ]" in repaired_quote)
            and any(w in prob_low for w in ("blank", "placeholder", "unfilled", "suit number", "to be filled"))
        )
        if is_blank_complaint:
            _log_suppress(f, "deliberate_blank_trap")
            continue

        severity = f.get("severity") if f.get("severity") in SEVERITIES else "important"
        if any(w in prob_low for w in ("blank", "placeholder")) and severity in ("critical", "important"):
            severity = "minor"
        if any(w in prob_low for w in ("blank", "placeholder")):
            blank_findings_seen += 1
            if blank_findings_seen > 1:
                _log_suppress(f, "excess_blank_finding")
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
                    _log_suppress(f, "unlocated_pdf_page")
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

        # Detect conflicts before calibration/deduplication overwrites severity or merges.
        conflicting_audit.extend(_detect_conflict(candidate, cleaned_findings))

        # Calibrate severity deterministically before deduplication
        candidate["severity"] = calibrate_severity(candidate)

        if _merge_if_duplicate(candidate, cleaned_findings, dup_out=duplicated_audit):
            continue
        cleaned_findings.append(candidate)

    # Sort findings strictly `critical -> important -> minor` deterministically!
    ranked_findings = rank_and_sort_findings(cleaned_findings, max_findings=MAX_FINDINGS)
    if len(cleaned_findings) > MAX_FINDINGS:
        kept_ids = {id(x) for x in ranked_findings}
        for dropped in cleaned_findings:
            if id(dropped) not in kept_ids:
                _log_suppress(dropped, "exceeded_max_findings")

    if audit_out is not None:
        audit_out.update(
            {
                "suppressed": suppressed_audit,
                "duplicated": duplicated_audit,
                "conflicting": conflicting_audit,
                "cleaned_before_cap": len(cleaned_findings),
            }
        )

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

    # Reconcile any free-text PDF page mentions in `summary` against verified finding pages.
    if summary and public_findings and any(d.get("format") == "pdf" for d in docs.values()):
        summary = _reconcile_summary_page_refs(summary, public_findings)

    # Keep verdict aligned with verified findings and extraction/review completeness.
    any_non_full_cov = any(c.get("read") != "full" for c in coverage)
    meta = dict(extra_metadata or {})
    if verdict == "fit_to_use" and (
        any(f["severity"] in ("critical", "important") for f in public_findings)
        or (public_findings and meta.get("ai_status") not in (None, "succeeded"))
        or any_non_full_cov
    ):
        verdict = "fit_with_changes"
    if any_non_full_cov:
        meta["partial_review"] = True

    # Preserve structured legal ratio / section analysis inside metadata without altering validate() findings[] contract.
    raw_sec = raw_out.get("section_analysis") if isinstance(raw_out, dict) else None
    if isinstance(raw_sec, dict):
        allowed_sec_keys = (
            "jurisdiction_and_maintainability",
            "limitation",
            "procedural_compliance",
            "statutory_provisions",
            "legal_review_and_compliance",
            "risk_assessment",
        )
        cleaned_sec: Dict[str, str] = {}
        is_pdf_bundle = any(d.get("format") == "pdf" for d in docs.values())
        for sk in allowed_sec_keys:
            sv = raw_sec.get(sk)
            if isinstance(sv, str) and sv.strip():
                sv_clean = sv.strip()[:1800]
                if is_pdf_bundle and public_findings:
                    sv_clean = _reconcile_summary_page_refs(sv_clean, public_findings)
                cleaned_sec[sk] = sv_clean
        if cleaned_sec:
            meta["section_analysis"] = cleaned_sec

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
    if partial_from_ai_cnr:
        meta["partial_review"] = True
        meta["ai_status"] = "could_not_review"
        meta.setdefault("deterministic_status", "succeeded")
        meta.setdefault("ai_error", raw_out.get("summary") or "AI returned could_not_review")
    if meta:
        out["metadata"] = meta
    _sanitise_all_text(out, handles_seen)
    return out
