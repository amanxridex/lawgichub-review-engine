"""OpenAI-compatible tool definitions and execution wrapper around LawgicHub lookups."""
from __future__ import annotations

import json
from typing import Any, Callable, Dict, List, Set, Tuple

MAX_JUDGMENT_CHARS = 12000
MAX_SECTION_CHARS = 16000

TOOL_SCHEMAS: List[Dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "search_judgments",
            "description": (
                "Search Indian court judgments by keywords/case name/legal issue. "
                "Returns handles, titles, courts, dates, citations, and snippets."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search keywords, case name, or legal proposition."},
                    "court": {"type": "string", "description": "Optional loose court filter, e.g. 'supreme', 'delhi high court'."},
                    "year_from": {"type": "integer", "description": "Optional start year (YYYY)."},
                    "year_to": {"type": "integer", "description": "Optional end year (YYYY)."},
                    "limit": {"type": "integer", "description": "Max results (1-15, default 8)."},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_judgment",
            "description": "Fetch the full text of a judgment by its handle returned by search_judgments.",
            "parameters": {
                "type": "object",
                "properties": {
                    "handle": {"type": "string", "description": "Opaque judgment handle from search_judgments."},
                },
                "required": ["handle"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_statutes",
            "description": (
                "Search Indian central and state statutes/provisions by keywords. "
                "Returns handles, act names, unit, section numbers, titles, and snippets."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Keywords or legal concept."},
                    "act": {"type": "string", "description": "Optional Act name or short name, e.g. 'BNSS', 'CPC', 'NI Act', 'Contract Act'."},
                    "limit": {"type": "integer", "description": "Max results (1-15, default 8)."},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_section",
            "description": (
                "Fetch a specific statutory provision by Act name and section/article/order number. "
                "Examples: act='NI Act', section='138'; act='Constitution', section='32', unit='article'; act='BNSS', section='479'."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "act": {"type": "string", "description": "Act full or short name. Include the year if old and new versions exist, e.g. 'Income-tax Act, 1961' vs 'Income-tax Act, 2025', 'BNS', 'BNSS', 'CPC', 'Constitution'."},
                    "section": {"type": "string", "description": "Section/article/order number as written, e.g. '138', '34A', '32'."},
                    "unit": {"type": "string", "description": "Unit type: 'section' (default), 'article', 'order', 'schedule', 'appendix', 'annexure'."},
                },
                "required": ["act", "section"],
            },
        },
    },
]


class LookupTracker:
    """Executes lookup tool calls, caches identical calls, and tracks every returned handle."""

    def __init__(self, lookups: Any):
        self._lookups = lookups
        self.handles_seen: Set[str] = set()
        self._cache: Dict[Tuple[str, str], Any] = {}
        self._fetched_texts: List[str] = []

    def fetched_summary(self, max_chars: int = 12000) -> str:
        joined = "\n---\n".join(self._fetched_texts)
        return joined[:max_chars]

    def _record(self, result: Any) -> Any:
        items = result if isinstance(result, list) else [result]
        for item in items:
            if isinstance(item, dict) and item.get("handle"):
                h = str(item["handle"])
                self.handles_seen.add(h)
                if isinstance(item.get("text"), str) and item["text"].strip():
                    label = item.get("act") or item.get("title") or h
                    sec = f" s.{item['section']}" if item.get("section") else ""
                    self._fetched_texts.append(f"[{h}] {label}{sec}:\n{item['text'][:2500]}")
        return result

    def execute(self, name: str, raw_args: str) -> str:
        try:
            args = json.loads(raw_args) if raw_args else {}
            if not isinstance(args, dict):
                args = {}
        except Exception:
            return json.dumps({"error": "Invalid JSON arguments"})

        cache_key = (name, json.dumps(args, sort_keys=True))
        if cache_key in self._cache:
            return self._cache[cache_key]

        try:
            res = self._dispatch(name, args)
        except Exception as e:
            res = {"error": f"Lookup failed: {e}"}

        out = json.dumps(res, ensure_ascii=False)
        self._cache[cache_key] = out
        return out

    def _dispatch(self, name: str, args: Dict[str, Any]) -> Any:
        dispatch: Dict[str, Callable[[Dict[str, Any]], Any]] = {
            "search_judgments": lambda a: self._record(
                self._lookups.search_judgments(
                    str(a.get("query", "")),
                    court=a.get("court"),
                    year_from=a.get("year_from"),
                    year_to=a.get("year_to"),
                    limit=min(15, max(1, int(a.get("limit") or 8))),
                )
            ),
            "get_judgment": lambda a: self._truncate_text(
                self._record(self._lookups.get_judgment(str(a.get("handle", "")))),
                MAX_JUDGMENT_CHARS,
            ),
            "search_statutes": lambda a: self._record(
                self._lookups.search_statutes(
                    str(a.get("query", "")),
                    act=a.get("act"),
                    limit=min(15, max(1, int(a.get("limit") or 8))),
                )
            ),
            "get_section": lambda a: self._truncate_text(
                self._record(
                    self._lookups.get_section(
                        str(a.get("act", "")),
                        str(a.get("section", "")),
                        unit=str(a.get("unit") or "section"),
                    )
                ),
                MAX_SECTION_CHARS,
            ),
        }
        fn = dispatch.get(name)
        if not fn:
            return {"error": f"Unknown tool: {name}"}
        return fn(args)

    @staticmethod
    def _truncate_text(obj: Any, limit: int) -> Any:
        if isinstance(obj, dict):
            copy = dict(obj)
            if isinstance(copy.get("text"), str) and len(copy["text"]) > limit:
                copy["text"] = copy["text"][:limit] + "\n...[truncated]"
            if copy.get("act") == "Income-tax Act, 2025":
                copy["note"] = "Returned Income-tax Act, 2025. For pre-2026 assessment years, call get_section with act='Income-tax Act, 1961'."
            return copy
        return obj
