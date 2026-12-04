"""LawgicHub document review component."""
from __future__ import annotations

import time
from typing import Any, Dict, List

from .llm import chat_completion
from .postprocess import extract_json_object, postprocess_review
from .prechecks import run_prechecks
from .prefetch import prefetch_authorities
from .prompts import CRITIC_SYSTEM_PROMPT, SYSTEM_PROMPT, build_critic_prompt, build_user_prompt
from .tools import TOOL_SCHEMAS, LookupTracker

MAX_TOOL_ROUNDS = 7
SOFT_BUDGET_SECONDS = 155.0


def _could_not_review(case: Dict[str, Any], reason: str) -> Dict[str, Any]:
    lang = str(((case.get("context") or {}).get("reply_language")) or "english").lower()
    return {
        "review_kind": "could_not_review",
        "language": lang,
        "summary": reason,
        "handoff": None,
    }


def _has_readable_text(case: Dict[str, Any]) -> bool:
    for d in case.get("documents") or []:
        text = (d.get("text") or "").strip()
        # Strip page headers to check if any real content exists
        lines = [ln for ln in text.splitlines() if ln.strip() and not ln.strip().startswith("=== Page ")]
        if lines:
            return True
    return False


def _choose_reasoning_effort(case: Dict[str, Any]) -> str:
    docs = case.get("documents") or []
    total_chars = sum(len(d.get("text") or "") for d in docs)
    focus = (case.get("request") or {}).get("focus")
    if len(docs) > 1 or total_chars > 6000 or focus in ("legal_accuracy", "client_risks"):
        return "medium"
    return "low"


def review(case: Dict[str, Any], lookups: Any) -> Dict[str, Any]:
    """Review legal document(s) using OpenRouter and LawgicHub lookups. Never raises."""
    try:
        if not isinstance(case, dict) or not case.get("documents"):
            return _could_not_review(case if isinstance(case, dict) else {}, "No documents were provided to review.")

        if not _has_readable_text(case):
            return _could_not_review(case, "The attached document(s) contain no readable text to review.")

        deadline = time.time() + SOFT_BUDGET_SECONDS
        tracker = LookupTracker(lookups)
        effort = _choose_reasoning_effort(case)
        prefetched = prefetch_authorities(case, tracker)

        messages: List[Dict[str, Any]] = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": build_user_prompt(case, prefetched_authorities=prefetched)},
        ]

        raw_content = ""
        for round_idx in range(MAX_TOOL_ROUNDS):
            use_tools = TOOL_SCHEMAS if round_idx < MAX_TOOL_ROUNDS - 1 else None
            resp = chat_completion(
                messages,
                tools=use_tools,
                reasoning_effort=effort,
                deadline=deadline,
            )
            choice = (resp.get("choices") or [{}])[0]
            msg = choice.get("message") or {}
            tool_calls = msg.get("tool_calls") or []

            if tool_calls:
                messages.append(msg)
                for tc in tool_calls:
                    fn = tc.get("function") or {}
                    result_str = tracker.execute(fn.get("name", ""), fn.get("arguments", "{}"))
                    messages.append({
                        "role": "tool",
                        "tool_call_id": tc.get("id", ""),
                        "content": result_str,
                    })
                continue

            raw_content = msg.get("content") or ""
            if raw_content.strip():
                break

        if not raw_content.strip():
            # Force a final JSON response without tools if the last round didn't yield content
            messages.append({
                "role": "user",
                "content": "Return the final review JSON object now, following the exact schema.",
            })
            resp = chat_completion(
                messages,
                tools=None,
                response_format={"type": "json_object"},
                deadline=deadline,
            )
            raw_content = ((resp.get("choices") or [{}])[0].get("message") or {}).get("content") or ""

        try:
            parsed = extract_json_object(raw_content)
        except Exception:
            if time.time() + 5.0 >= deadline:
                raise
            messages.append({"role": "assistant", "content": raw_content})
            messages.append({
                "role": "user",
                "content": "Your previous response was not valid JSON. Return ONLY a single valid JSON object matching the schema, with no markdown fences or extra text.",
            })
            resp = chat_completion(
                messages,
                tools=None,
                response_format={"type": "json_object"},
                deadline=deadline,
            )
            raw_content = ((resp.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
            parsed = extract_json_object(raw_content)

        pass1_out = postprocess_review(case, parsed, tracker.handles_seen)

        # Pass 2: Precision, severity, consequence, and side critic (only if enough time remains)
        if (
            pass1_out.get("review_kind") not in ("could_not_review", "not_a_review")
            and len(pass1_out.get("findings") or []) > 0
            and time.time() + 35.0 < deadline
        ):
            try:
                critic_msgs = [
                    {"role": "system", "content": CRITIC_SYSTEM_PROMPT},
                    {
                        "role": "user",
                        "content": build_critic_prompt(
                            case,
                            pass1_out,
                            run_prechecks(case),
                            tracker.fetched_summary(),
                        ),
                    },
                ]
                critic_resp = chat_completion(
                    critic_msgs,
                    tools=None,
                    reasoning_effort="low",
                    response_format={"type": "json_object"},
                    deadline=deadline,
                )
                critic_raw = ((critic_resp.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
                if critic_raw.strip():
                    critic_parsed = extract_json_object(critic_raw)
                    pass2_out = postprocess_review(case, critic_parsed, tracker.handles_seen)
                    if pass2_out.get("review_kind") == pass1_out.get("review_kind"):
                        return pass2_out
            except Exception:
                pass

        return pass1_out
    except Exception as exc:
        return _could_not_review(
            case if isinstance(case, dict) else {},
            f"Could not complete the review due to an internal error: {type(exc).__name__}.",
        )
