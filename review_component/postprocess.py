"""Code-only verification, quote/page anchoring, handle sanitisation, and schema normalisation.

Strict V3 Rules:
- Never adds findings of its own.
- Never overrides the model's semantic decisions (`side`, `review_kind`, `verdict`, `severity`) via word matching.
- Checks quotes, exact 1-based PDF starting pages, opaque lookup handles, document coverage, and output limits.
"""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional, Set, Tuple

from .severity import rank_and_sort_findings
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

_PAGE_REF_RE = re.compile(r"\b(pages?\s+)(\d+)\b", re.IGNORECASE)
_TOKEN_ID_RE = re.compile(r"\b\d+(?:[./-]\d+)+\b|\b\d{4,}\b")
_QUOTED_WORD_RE = re.compile(r"['\"]([A-Za-z]{4,})['\"]")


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
    """Find the exact 1-based PDF page number where normalised quote `nq` begins."""
    bodies = _pdf_page_bodies(text)
    for idx, (pno, here) in enumerate(bodies):
        after = bodies[idx + 1][1] if idx + 1 < len(bodies) else ""
        both = (here + " " + after).strip()
        start = both.find(nq)
        if start != -1 and start < len(here):
            return pno
    return None


def _resolve_pdf_page(doc_text: str, quote: str) -> Tuple[str, Optional[int]]:
    """Locate a repaired quote's starting PDF page, falling back to 6/4-word spans cleanly."""
    page = _find_pdf_page(doc_text, normalise(quote))
    if page is not None:
        return quote, page
    words = quote.split()
    for win in (6, 4):
        if len(words) < win:
            continue
        for i in range(0, len(words) - win + 1):
            sub = " ".join(words[i : i + win])
            nsub = normalise(sub)
            if QUOTE_MIN <= len(nsub) <= QUOTE_MAX:
                p_try = _find_pdf_page(doc_text, nsub)
                if p_try is not None:
                    return sub, p_try
    return quote, None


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


def _is_no_action_fix(fix: str) -> bool:
    return fix.strip().lower().rstrip(".") in {
        "no change needed",
        "no change required",
        "retain as drafted",
        "leave unchanged",
        "none",
        "n/a",
        "keep as is",
        "retain",
        "no action needed",
    }


def _resolve_doc_id(raw_did: Any, docs: Dict[str, Any], raw_quote: Any) -> Optional[str]:
    """Resolve doc ID cleanly without regex meaning inference; handles 'doc1 और doc2' if quote uniquely lives in a doc."""
    if isinstance(raw_did, str) and raw_did in docs:
        return raw_did
    if not isinstance(raw_quote, str) or not raw_quote.strip():
        return None
    # Deterministic lookup across actual uploaded documents: check which docs contain the verbatim quote.
    hits = [did for did, d in docs.items() if _repair_quote(d.get("text") or "", raw_quote)]
    if len(hits) == 1:
        return hits[0]
    if hits and isinstance(raw_did, str):
        for did in hits:
            if did in raw_did:
                return did
    return None


def _extract_compare_context(docs: Dict[str, Any], raw_did: Any, raw_cmp_quote: Any) -> str:
    """Resolve optional `compare_quote` via pure quote lookup so Pass-2 sees both ends of a contradiction."""
    if not isinstance(raw_cmp_quote, str) or not raw_cmp_quote.strip():
        return ""
    cmp_did = _resolve_doc_id(raw_did, docs, raw_cmp_quote)
    if cmp_did is None:
        return ""
    cmp_text = (docs[cmp_did].get("text") or "")
    repaired = _repair_quote(cmp_text, raw_cmp_quote)
    if not repaired:
        return ""
    excerpt = extract_quote_context(cmp_text, repaired, window=450)
    return f"[{cmp_did}] {excerpt}".strip() if excerpt else ""


def extract_quote_context(doc_text: str, repaired_quote: str, window: int = 450) -> str:
    """Return a clean ±`window`-char local excerpt around `repaired_quote` inside `doc_text`."""
    clean_doc = _PAGE_LINE.sub(" ", doc_text or "")
    nq = normalise(repaired_quote)
    if not nq or not clean_doc:
        return ""
    norm_doc = normalise(clean_doc)
    pos = norm_doc.find(nq)
    if pos == -1:
        return clean_doc[: window * 2]
    # Map normalized index approximately onto clean_doc characters cleanly
    ratio = len(clean_doc) / max(1, len(norm_doc))
    approx_start = max(0, int(pos * ratio) - window)
    approx_end = min(len(clean_doc), int((pos + len(nq)) * ratio) + window)
    excerpt = re.sub(r"\s+", " ", clean_doc[approx_start:approx_end]).strip()
    return excerpt


def preverify_candidates(
    case: Dict[str, Any],
    raw_findings: Any,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Deterministically verify quote existence & PDF page before Pass-2 Check.

    Returns (verified_candidates, suppressed_records).
    Zero semantic filtering: only mechanical quote/doc/page/length verification.
    """
    docs = {d["id"]: d for d in (case.get("documents") or [])}
    verified: List[Dict[str, Any]] = []
    suppressed: List[Dict[str, Any]] = []

    if not isinstance(raw_findings, list):
        return verified, suppressed

    for idx, f in enumerate(raw_findings):
        if not isinstance(f, dict):
            suppressed.append({"idx": idx, "reason": "non_dict_finding"})
            continue
        did = _resolve_doc_id(f.get("document"), docs, f.get("quote"))
        if did is None:
            suppressed.append({"idx": idx, "reason": "unknown_document", "document": f.get("document")})
            continue
        doc = docs[did]
        doc_text = doc.get("text") or ""
        repaired = _repair_quote(doc_text, f.get("quote") or "")
        if not repaired:
            suppressed.append(
                {
                    "idx": idx,
                    "reason": "quote_not_in_document",
                    "document": did,
                    "quote_preview": str(f.get("quote") or "")[:90],
                    "problem": str(f.get("problem") or "")[:140],
                }
            )
            continue

        page = None
        if doc.get("format") == "pdf":
            repaired, page = _resolve_pdf_page(doc_text, repaired)
            if page is None:
                suppressed.append(
                    {
                        "idx": idx,
                        "reason": "unlocated_pdf_page",
                        "document": did,
                        "quote_preview": repaired[:90],
                        "problem": str(f.get("problem") or "")[:140],
                    }
                )
                continue

        problem = str(f.get("problem") or "").strip()
        why = str(f.get("why_it_matters") or "").strip()
        fix = str(f.get("fix") or "").strip()
        if not problem or not why or not fix:
            suppressed.append(
                {
                    "idx": idx,
                    "reason": "missing_required_field",
                    "document": did,
                    "quote_preview": repaired[:90],
                    "problem": problem[:140],
                }
            )
            continue
        if _is_no_action_fix(fix):
            suppressed.append(
                {
                    "idx": idx,
                    "reason": "no_action_fix",
                    "document": did,
                    "quote_preview": repaired[:90],
                    "problem": problem[:140],
                }
            )
            continue

        item = dict(f)
        raw_cmp_quote = item.pop("compare_quote", None)
        raw_cmp_doc = item.pop("compare_document", None) or did
        item["document"] = did
        item["quote"] = repaired
        item["page"] = page
        item["_context_window"] = extract_quote_context(doc_text, repaired, window=750)
        cmp_ctx = _extract_compare_context(docs, raw_cmp_doc, raw_cmp_quote)
        if cmp_ctx:
            item["_compare_window"] = cmp_ctx
        verified.append(item)

    return verified, suppressed


def _extract_clause_identifiers(text: str) -> set[str]:
    ids = {m.group(0).lower() for m in _TOKEN_ID_RE.finditer(text or "")}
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


def _match_verified_handle(
    snippet: str,
    handles_seen: Set[str],
    handle_meta: Optional[Dict[str, Dict[str, str]]] = None,
) -> Optional[str]:
    """Return matching verified J- handle ONLY if snippet shares key words/citation with fetched handle metadata."""
    if not handle_meta or not snippet:
        return None
    ns = normalise(snippet)
    # Reporter/numeric citation check first (e.g. (1978) 4 SCC 257 or 2015 INSC 55)
    snip_nums = set(re.findall(r"\b\d{4}\b|\b\d{1,5}\b", ns))
    snip_words = [w for w in re.findall(r"[a-z]{4,}", ns) if w not in {"state", "union", "india", "versus", "private", "limited", "others", "government"}]
    for h in handles_seen:
        if not h.startswith("J-"):
            continue
        meta = handle_meta.get(h) or {}
        title_norm = normalise(meta.get("title") or "")
        cit_norm = normalise(meta.get("citations") or "")
        if cit_norm and ns in cit_norm:
            return h
        if len(snip_words) >= 1 and title_norm:
            # First distinctive party token in case name must appear in fetched title
            t_words = set(re.findall(r"[a-z]{4,}", title_norm))
            shared_w = [w for w in snip_words if w in t_words]
            if shared_w and (snip_words[0] in t_words or len(shared_w) >= 2):
                return h
        if len(snip_nums) >= 2 and cit_norm:
            c_nums = set(re.findall(r"\b\d{1,5}\b", cit_norm))
            if snip_nums <= c_nums:
                return h
    return None


def _sanitise_law_marks(
    text: str,
    handles_seen: Set[str],
    handle_meta: Optional[Dict[str, Dict[str, str]]] = None,
) -> str:
    """Replace unseen [cite:H]/[sec:H] with [unverified: H] and tag bare case names without handles."""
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
                matched_h = _match_verified_handle(snippet, handles_seen, handle_meta)
                tag = f"[cite:{matched_h}]" if matched_h else f"[unverified: {snippet}]"
                out = out[:insert_pos] + f" {tag}" + out[insert_pos:]
    return out


def _sanitise_all_text(
    out: Dict[str, Any],
    handles_seen: Set[str],
    handle_meta: Optional[Dict[str, Dict[str, str]]] = None,
) -> None:
    for key in ("summary", "answer"):
        if isinstance(out.get(key), str):
            out[key] = _sanitise_law_marks(out[key], handles_seen, handle_meta)
    if isinstance(out.get("score"), dict) and isinstance(out["score"].get("basis"), str):
        out["score"]["basis"] = _sanitise_law_marks(out["score"]["basis"], handles_seen, handle_meta)
    if isinstance(out.get("side"), dict) and isinstance(out["side"].get("reason"), str):
        out["side"]["reason"] = _sanitise_law_marks(out["side"]["reason"], handles_seen, handle_meta)
    for c in out.get("coverage") or []:
        if isinstance(c, dict) and isinstance(c.get("note"), str):
            c["note"] = _sanitise_law_marks(c["note"], handles_seen, handle_meta)
    for f in out.get("findings") or []:
        if isinstance(f, dict):
            f_handles = {a["handle"] for a in (f.get("authorities") or []) if isinstance(a, dict) and a.get("handle") in handles_seen} or handles_seen
            for fld in ("problem", "why_it_matters", "fix"):
                if isinstance(f.get(fld), str):
                    f[fld] = _sanitise_law_marks(f[fld], f_handles, handle_meta)
            for a in f.get("authorities") or []:
                if isinstance(a, dict) and isinstance(a.get("use"), str):
                    a["use"] = _sanitise_law_marks(a["use"], f_handles, handle_meta)
    meta_sec = (out.get("metadata") or {}).get("section_analysis") if isinstance(out.get("metadata"), dict) else None
    if isinstance(meta_sec, dict):
        for sk, sv in list(meta_sec.items()):
            if isinstance(sv, str):
                meta_sec[sk] = _sanitise_law_marks(sv, handles_seen, handle_meta)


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


def _filter_authorities(raw_auths: Any, handles_seen: Set[str]) -> List[Dict[str, str]]:
    """Keep ONLY handles actually returned by a lookup in this review."""
    kept: List[Dict[str, str]] = []
    seen_h: Set[str] = set()
    if not isinstance(raw_auths, list):
        return kept
    for a in raw_auths:
        if not isinstance(a, dict):
            continue
        h = a.get("handle")
        if isinstance(h, str) and h.strip() and h.strip() in handles_seen and h.strip() not in seen_h:
            seen_h.add(h.strip())
            kept.append({"handle": h.strip(), "use": str(a.get("use") or "").strip() or "Relied authority."})
    return kept


def _merge_if_duplicate(cand: Dict[str, Any], kept: List[Dict[str, Any]], dup_out: Optional[List[Dict[str, Any]]] = None) -> bool:
    """Drop only near-identical duplicate quote entries targeting the same passage in the same doc."""
    cdoc = cand.get("document")
    cq = normalise(cand.get("quote") or "")
    for prev in kept:
        if prev.get("document") != cdoc:
            continue
        pq = normalise(prev.get("quote") or "")
        if cq and pq and cq == pq and normalise(prev.get("problem") or "") == normalise(cand.get("problem") or ""):
            if dup_out is not None:
                dup_out.append({"document": cdoc, "quote_preview": (cand.get("quote") or "")[:90]})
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
    disable_deterministic_overrides: bool = True,
    handle_meta: Optional[Dict[str, Dict[str, str]]] = None,
) -> Dict[str, Any]:
    """Verify quotes, PDF pages, handles, coverage, and schema without altering model meaning."""
    _ = deterministic_findings, disable_deterministic_overrides  # Never merge Python-added findings or override meaning.
    want_lang = str(((case.get("context") or {}).get("reply_language")) or "english").lower()
    raw_kind = raw_out.get("review_kind")
    kind = raw_kind if raw_kind in KINDS else "full"

    summary = raw_out.get("summary")
    if not isinstance(summary, str) or not summary.strip():
        summary = "Review completed."

    handoff = raw_out.get("handoff")
    if not isinstance(handoff, dict) or handoff.get("wanted") not in HANDOFF_WANTED:
        handoff = {"wanted": "other", "note": summary} if kind == "not_a_review" else None

    raw_side = raw_out.get("side")
    side = resolve_side(case, raw_side if isinstance(raw_side, dict) else None).to_dict()

    if kind in ("not_a_review", "could_not_review"):
        cnr_cov = _build_coverage(case, raw_out.get("coverage")) if case.get("documents") else []
        out_min: Dict[str, Any] = {
            "review_kind": kind,
            "language": want_lang,
            "verdict": None,
            "summary": _sanitise_law_marks(summary, handles_seen, handle_meta),
            "side": side,
            "coverage": cnr_cov,
            "findings": [],
            "handoff": handoff,
        }
        if extra_metadata is not None:
            out_min["metadata"] = dict(extra_metadata)
        return out_min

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

    coverage = _build_coverage(case, raw_out.get("coverage"))
    docs = {d["id"]: d for d in (case.get("documents") or [])}
    unlocated_notes: Dict[str, List[str]] = {}
    suppressed_audit: List[Dict[str, Any]] = []
    duplicated_audit: List[Dict[str, Any]] = []

    def _log_suppress(cand_dict: Any, reason: str) -> None:
        suppressed_audit.append(
            {
                "source": "ai",
                "reason": reason,
                "document": cand_dict.get("document") if isinstance(cand_dict, dict) else None,
                "quote_preview": str(cand_dict.get("quote") or "")[:90] if isinstance(cand_dict, dict) else "",
                "problem": str(cand_dict.get("problem") or "")[:140] if isinstance(cand_dict, dict) else "",
            }
        )

    cleaned_findings: List[Dict[str, Any]] = []
    for f in raw_out.get("findings") or []:
        if not isinstance(f, dict):
            _log_suppress(f, "non_dict_finding")
            continue
        did = _resolve_doc_id(f.get("document"), docs, f.get("quote"))
        if did is None:
            _log_suppress(f, "unknown_document")
            continue
        doc = docs[did]
        doc_text = doc.get("text") or ""
        repaired_quote = _repair_quote(doc_text, f.get("quote") or "")
        if not repaired_quote:
            _log_suppress(f, "unrepairable_quote")
            continue

        problem = str(f.get("problem") or "").strip()
        why = str(f.get("why_it_matters") or "").strip()
        fix = str(f.get("fix") or "").strip()
        if not problem or not why or not fix:
            _log_suppress(f, "missing_required_field")
            continue
        if _is_no_action_fix(fix):
            _log_suppress(f, "no_action_fix")
            continue

        severity = f.get("severity") if f.get("severity") in SEVERITIES else "important"
        is_pdf = doc.get("format") == "pdf"
        page = None
        if is_pdf:
            repaired_quote, detected_page = _resolve_pdf_page(doc_text, repaired_quote)
            if detected_page is None:
                unlocated_notes.setdefault(did, []).append(f'"{repaired_quote[:50]}"')
                _log_suppress(f, "unlocated_pdf_page")
                continue
            page = detected_page

        fix_type = f.get("fix_type") if f.get("fix_type") in FIX_TYPES else "action"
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
            "authorities": _filter_authorities(f.get("authorities"), handles_seen),
            "_source": "ai",
            "provenance": "ai",
        }
        if _merge_if_duplicate(candidate, cleaned_findings, dup_out=duplicated_audit):
            continue
        cleaned_findings.append(candidate)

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
                "conflicting": [],
                "cleaned_before_cap": len(cleaned_findings),
            }
        )

    public_findings: List[Dict[str, Any]] = [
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
            "provenance": "ai",
        }
        for f in ranked_findings
    ]

    if unlocated_notes:
        for c in coverage:
            items = unlocated_notes.get(c["document"])
            if items:
                c["note"] = (
                    c["note"]
                    + f" Page number could not be verified on readable pages for: {', '.join(items[:3])}."
                ).strip()

    if summary and public_findings and any(d.get("format") == "pdf" for d in docs.values()):
        summary = _reconcile_summary_page_refs(summary, public_findings)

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
    if meta:
        out["metadata"] = meta
    _sanitise_all_text(out, handles_seen, handle_meta)
    return out
