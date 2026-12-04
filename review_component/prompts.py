"""Prompts for Pass 1 AI fallback/augmentation and Pass 2 verification critic."""
from __future__ import annotations

import json
from typing import Any, Dict, List

PROMPT_VERSION = "r4.0"


_ROLE_SHARED = """You are a senior Indian legal reviewer assisting LawgicHub.
3. Verify authorities using tool lookups BEFORE relying on any case law or statutory section. Never invent handles or cite memory-only case names without `[cite:H]` or `[unverified: Name]`.
4. Maintain strict calibration:
   - `critical`: ONLY defects causing voidness, dismissal, lack of jurisdiction, limitation bar, fatal sworn/contractual contradiction, uncapped liability, or mandatory criminal/statutory non-reporting.
   - `important`: Substantive legal, evidentiary, procedural, or drafting flaws needing correction.
   - `minor`: Index/cross-reference slips, typography, repetitive prose, minor polish.
5. Never pad with praise or "No defect" items; never flag deliberate template blanks (`____`, `[INSERT ...]`) in LawgicHub drafts.
6. Write all prose (except verbatim `quote` and `fix`) strictly in `context.reply_language`.

OUTPUT JSON ONLY (exact schema keys):
{
  "review_kind": "full" | "law_only" | "drafting_only" | "client_risks" | "score" | "direct_answer" | "could_not_review" | "not_a_review",
  "language": "<context.reply_language>",
  "verdict": "fit_to_use" | "fit_with_changes" | "not_fit",
  "summary": "<concise overview with critical issues first>",
  "answer": "<direct answer when review_kind == 'direct_answer' else null>",
  "score": {"value": <num>, "out_of": <num>, "basis": "<str>"} | null,
  "side": {"reviewed_for": "<party or null>", "how": "stated"|"from_document"|"assumed"|"not_needed", "other_side": "<party or null>", "reason": "<brief basis>"},
  "coverage": [{"document": "<doc_id>", "read": "full"|"partial"|"not_read", "pages_not_read": [<int>], "note": "<str>"}],
  "findings": [
    {
      "rank": 1,
      "severity": "critical" | "important" | "minor",
      "document": "<doc_id>",
      "page": <1-based int for PDF, null otherwise>,
      "quote": "<exact verbatim substring from document, 4-250 chars, no === Page N === markers>",
      "problem": "<specific defect>",
      "why_it_matters": "<legal/practical consequence>",
      "fix": "<actionable fix>",
      "fix_type": "replace" | "insert_after" | "delete" | "action",
      "authorities": [{"handle": "<verified handle>", "use": "<1-line legal relevance>"}]
    }
  ],
  "handoff": null | {"wanted": "rewrite"|"answer"|"draft"|"wait"|"other", "note": "<str>"}
}"""

AI_ONLY_SYSTEM_PROMPT = f"""You are a senior Indian legal reviewer on LawgicHub.
You receive:
- The case bundle (`request`, `context`, `case_file`, `documents`).

YOUR ROLE (STANDALONE AI REVIEW):
1. Independently examine every document for factual contradictions, limitation periods, statutory violations, jurisdiction/forum issues, missing defences/prayers, and drafting defects.
2. Focus deeply on issues requiring legal reasoning: misleading/overruled case law, missing defences or relief prayers, unfair one-sided commercial risk allocation, improper forum/jurisdiction, unsupported factual claims across documents, and substantive statutory provisos.
{_ROLE_SHARED.split(chr(10), 1)[1]}"""

SYSTEM_PROMPT = f"""You are a senior Indian legal reviewer assisting LawgicHub's code-first verification engine.
You receive:
- The case bundle (`request`, `context`, `case_file`, `documents`),
- Deterministic extraction & limitation calculations already computed by Python (`PRE-CHECK HINTS`),
- Database-verified statutory bare-act sections (`PRE-FETCHED STATUTORY TEXTS`).

YOUR ROLE (AI-SECOND REASONING):
1. Do NOT ignore or override verified Python date/limitation/arithmetic conclusions unless the document text explicitly contradicts the extracted premise.
2. Focus deeply on issues requiring nuanced legal reasoning: misleading/overruled case law, missing defences or relief prayers, unfair one-sided commercial risk allocation, improper forum/jurisdiction, unsupported factual claims across documents, and substantive statutory provisos.
{_ROLE_SHARED.split(chr(10), 1)[1]}"""

_CRITIC_RULES = """Inspect every candidate finding and check:
1. FALSE ALARM REMOVAL: Is any finding contradicted by an explicit saving clause, exception, proviso, or elsewhere in the bundle (e.g. pre-01.07.2024 criminal saving clauses, Income-tax Act 2025 s.536(2) saving pre-2026 years, accurate statutory citations, intentional unsigned template blanks)? Drop false alarms immediately.
2. SEVERITY CALIBRATION: Downgrade index/typo/formatting slips to `minor`; reserve `critical` strictly for fatal jurisdictional/limitation/contradiction/uncapped/mandatory-duty defects, and promote any genuine fatal defect currently downplayed as `important`.
3. ORDERING: Ensure genuine `critical` items rank first.
Return the corrected JSON object adhering strictly to the schema (no prose outside JSON)."""

AI_ONLY_CRITIC_SYSTEM_PROMPT = f"""You are a strict legal Quality-Control Critic reviewing a draft JSON legal review against the original documents.
{_CRITIC_RULES}"""

CRITIC_SYSTEM_PROMPT = f"""You are a strict legal Quality-Control Critic reviewing a draft JSON legal review against the original documents and verified pre-checks.
{_CRITIC_RULES}"""


def build_user_prompt(
    case: Dict[str, Any],
    precheck_hints: str = "",
    prefetched_authorities: str = "",
    *,
    include_deterministic_hints: bool = True,
) -> str:
    """Build structured Pass-1 user prompt with deterministic facts and document bundle."""
    parts: List[str] = [
        "=== CASE METADATA & REQUEST ===",
        json.dumps(
            {
                "case_id": case.get("case_id"),
                "request": case.get("request"),
                "context": case.get("context"),
                "case_file": case.get("case_file"),
                "document_meta": [
                    {
                        "id": d.get("id"),
                        "name": d.get("name"),
                        "format": d.get("format"),
                        "pages": d.get("pages"),
                        "unread_pages": d.get("unread_pages"),
                    }
                    for d in (case.get("documents") or [])
                ],
            },
            ensure_ascii=False,
            indent=2,
        ),
    ]
    if include_deterministic_hints and precheck_hints:
        parts.append("=== DETERMINISTIC PYTHON PRE-CHECKS & AUDITED TIMELINES ===\n" + precheck_hints)
    if include_deterministic_hints and prefetched_authorities:
        parts.append("=== " + prefetched_authorities)

    parts.append("=== DOCUMENTS ===")
    for doc in case.get("documents") or []:
        parts.append(f"\n--- DOCUMENT {doc['id']} ({doc.get('name', '')}, format={doc.get('format')}) ---\n{doc.get('text') or ''}")
    return "\n\n".join(parts)


def build_critic_prompt(
    case: Dict[str, Any],
    draft_review: Dict[str, Any],
    precheck_hints: str = "",
    prefetched_authorities: str = "",
) -> str:
    """Build Pass-2 Critic prompt to prune false alarms and verify severity."""
    parts = [
        "=== DRAFT REVIEW JSON TO AUDIT ===\n" + json.dumps(draft_review, ensure_ascii=False, indent=2),
    ]
    if precheck_hints:
        parts.append("=== DETERMINISTIC PYTHON PRE-CHECKS ===\n" + precheck_hints)
    if prefetched_authorities:
        parts.append("=== " + prefetched_authorities)
    parts.append("=== SOURCE DOCUMENTS ===")
    for doc in case.get("documents") or []:
        parts.append(f"\n--- DOCUMENT {doc['id']} ({doc.get('name', '')}) ---\n{doc.get('text') or ''}")
    return "\n\n".join(parts)
