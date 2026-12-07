"""OpenAI-compatible tool definitions for the 4 law lookups + general Date & Number tools."""
from __future__ import annotations

import calendar
import json
import re
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

MAX_JUDGMENT_CHARS = 8000
MAX_SECTION_CHARS = 10000

_MONTH_NAMES = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}

TOOL_SCHEMAS: List[Dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "search_judgments",
            "description": (
                "Search Indian court judgments by keywords, case name, or legal issue. "
                "Returns handles, titles, courts, dates, citations, and snippets."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search keywords, case name, or legal proposition."},
                    "court": {"type": "string", "description": "Optional loose court filter, e.g. 'supreme', 'bombay high court'."},
                    "year_from": {"type": "integer", "description": "Optional start year (YYYY)."},
                    "year_to": {"type": "integer", "description": "Optional end year (YYYY)."},
                    "limit": {"type": "integer", "description": "Max results (1-15, default 6)."},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_judgment",
            "description": "Fetch the text of a judgment by its opaque handle returned by search_judgments.",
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
                    "limit": {"type": "integer", "description": "Max results (1-15, default 6)."},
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
                    "act": {"type": "string", "description": "Act full or short name. Include year when versions differ, e.g. 'Income-tax Act, 1961' vs 'Income-tax Act, 2025', 'BNS', 'BNSS', 'BSA', 'IPC', 'CrPC', 'CPC', 'Constitution'."},
                    "section": {"type": "string", "description": "Section/article/order number; include subsection if inside long Definitions sections, e.g. '138', '2(85)', '2(26)', '116', '32'."},
                    "unit": {"type": "string", "description": "Unit type: 'section' (default), 'article', 'order', 'schedule', 'appendix', 'annexure'."},
                },
                "required": ["act", "section"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "calculate_date_deadline",
            "description": (
                "Exact calendar calculator for limitation, notice periods, copy exclusions, lease terms, and statutory deadlines. "
                "Computes end date and exact days late or days left relative to reference_date (defaults to context.today)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "start_date": {"type": "string", "description": "Trigger/start date identified in the papers (YYYY-MM-DD or DD.MM.YYYY)."},
                    "period_years": {"type": "integer", "description": "Period in years (default 0)."},
                    "period_months": {"type": "integer", "description": "Period in months (default 0)."},
                    "period_days": {"type": "integer", "description": "Period in days (default 0)."},
                    "days_to_exclude": {"type": "integer", "description": "Explicit integer days to exclude (default 0)."},
                    "exclude_start_date": {"type": "string", "description": "Optional inclusive start date of excluded interval (e.g. certified-copy application date)."},
                    "exclude_end_date": {"type": "string", "description": "Optional inclusive end date of excluded interval (e.g. certified-copy ready/delivery date)."},
                    "align_period_end": {
                        "type": "string",
                        "enum": ["none", "end_of_month", "end_of_quarter", "end_of_financial_year"],
                        "description": "Optional explicit statutory period alignment (e.g. 'end_of_month' or 'end_of_financial_year').",
                    },
                    "reference_date": {"type": "string", "description": "Optional comparison/filing date (YYYY-MM-DD or DD.MM.YYYY); defaults to context.today."},
                },
                "required": ["start_date"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "calculate_numbers",
            "description": (
                "Exact Decimal arithmetic calculator for invoice sums, itemized claim totals, threshold counts, penalty percentages, and numeric comparisons."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "numbers": {
                        "type": "array",
                        "items": {"type": "number"},
                        "description": "List of numbers extracted from the document to compute/compare.",
                    },
                    "operation": {
                        "type": "string",
                        "enum": ["sum", "subtract", "multiply", "divide", "percentage", "compare"],
                        "description": (
                            "'sum': add all; 'subtract': first minus sum of rest; 'multiply': product; "
                            "'divide': sequential division; 'percentage': numbers[0]% of numbers[1] AND share %; "
                            "'compare': compare numbers[0] vs remaining sum/numbers[1]."
                        ),
                    },
                },
                "required": ["numbers", "operation"],
            },
        },
    },
]


def _parse_date_strict(raw: Optional[str]) -> Optional[date]:
    if not raw or not isinstance(raw, str):
        return None
    s = raw.strip()
    m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", s)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    m = re.fullmatch(r"(\d{1,2})[./-](\d{1,2})[./-](\d{4})", s)
    if m:
        try:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            return None
    m = re.fullmatch(r"(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]+),?\s+(\d{4})", s, re.I)
    if m and m.group(2).lower() in _MONTH_NAMES:
        try:
            return date(int(m.group(3)), _MONTH_NAMES[m.group(2).lower()], int(m.group(1)))
        except ValueError:
            return None
    return None


def _add_calendar_months(d: date, months: int) -> date:
    if months == 0:
        return d
    total = (d.year * 12 + (d.month - 1)) + months
    yr = total // 12
    mo = (total % 12) + 1
    day = min(d.day, calendar.monthrange(yr, mo)[1])
    return date(yr, mo, day)


def run_date_deadline_tool(args: Dict[str, Any], default_today: Optional[str] = None) -> Dict[str, Any]:
    start = _parse_date_strict(args.get("start_date"))
    if start is None:
        return {"error": f"Invalid start_date {args.get('start_date')!r}; pass YYYY-MM-DD or DD.MM.YYYY."}
    try:
        p_years = int(args.get("period_years") or 0)
        p_months = int(args.get("period_months") or 0)
        p_days = int(args.get("period_days") or 0)
        explicit_excl = int(args.get("days_to_exclude") or 0)
    except (TypeError, ValueError) as exc:
        return {"error": f"Invalid integer period/exclusion argument: {exc}"}

    ex_interval_days = 0
    if args.get("exclude_start_date") or args.get("exclude_end_date"):
        ex_s = _parse_date_strict(args.get("exclude_start_date"))
        ex_e = _parse_date_strict(args.get("exclude_end_date"))
        if ex_s is None or ex_e is None or ex_e < ex_s:
            return {"error": "Invalid exclude_start_date / exclude_end_date interval."}
        ex_interval_days = (ex_e - ex_s).days + 1

    total_excluded = max(0, explicit_excl) + ex_interval_days

    base = _add_calendar_months(start, p_years * 12 + p_months)
    if p_days:
        base = base + timedelta(days=p_days)

    align = str(args.get("align_period_end") or "none").lower()
    if align == "end_of_month":
        base = date(base.year, base.month, calendar.monthrange(base.year, base.month)[1])
    elif align == "end_of_quarter":
        q_mo = ((base.month - 1) // 3 + 1) * 3
        base = date(base.year, q_mo, calendar.monthrange(base.year, q_mo)[1])
    elif align == "end_of_financial_year":
        fy_yr = base.year + (1 if base.month >= 4 else 0)
        base = date(fy_yr, 3, 31)

    end_dt = base + timedelta(days=total_excluded)
    ref = _parse_date_strict(args.get("reference_date") or default_today)

    out: Dict[str, Any] = {
        "start_date": start.isoformat(),
        "base_expiry_date": base.isoformat(),
        "days_excluded": total_excluded,
        "end_date": end_dt.isoformat(),
    }
    if ref is not None:
        diff = (ref - end_dt).days
        out["reference_date"] = ref.isoformat()
        out["days_late"] = max(0, diff)
        out["days_left"] = max(0, -diff)
        out["is_expired"] = diff > 0
    return out


def _to_dec(val: Any) -> Decimal:
    if isinstance(val, bool):
        raise ValueError("Boolean not numeric")
    return Decimal(str(val).replace(",", "").strip())


def _fmt_dec(d: Decimal) -> str:
    q = d.normalize() if d == d.to_integral_value() else d.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    s = format(q, "f")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s or "0"


def run_number_tool(args: Dict[str, Any]) -> Dict[str, Any]:
    raw_nums = args.get("numbers")
    op = str(args.get("operation") or "").strip().lower()
    if not isinstance(raw_nums, list) or not raw_nums:
        return {"error": "'numbers' must be a non-empty list."}
    try:
        vals = [_to_dec(x) for x in raw_nums]
    except (InvalidOperation, ValueError) as exc:
        return {"error": f"Invalid numeric input: {exc}"}

    if op == "sum":
        res = sum(vals, Decimal("0"))
        return {"operation": op, "count": len(vals), "result": float(res), "formatted": _fmt_dec(res)}
    if op == "subtract":
        res = vals[0] - sum(vals[1:], Decimal("0"))
        return {"operation": op, "result": float(res), "formatted": _fmt_dec(res)}
    if op == "multiply":
        res = Decimal("1")
        for v in vals:
            res *= v
        return {"operation": op, "result": float(res), "formatted": _fmt_dec(res)}
    if op == "divide":
        res = vals[0]
        for v in vals[1:]:
            if v == 0:
                return {"error": "Division by zero."}
            res /= v
        return {"operation": op, "result": float(res), "formatted": _fmt_dec(res)}
    if op == "percentage":
        if len(vals) < 2:
            return {"error": "'percentage' needs [value_or_rate, base]."}
        pct_of = (vals[0] / Decimal("100")) * vals[1]
        share_pct = (vals[0] / vals[1] * Decimal("100")) if vals[1] != 0 else None
        return {
            "operation": op,
            "percent_of_base": float(pct_of),
            "percent_of_base_formatted": _fmt_dec(pct_of),
            "ratio_as_percent": float(share_pct) if share_pct is not None else None,
            "ratio_as_percent_formatted": _fmt_dec(share_pct) + "%" if share_pct is not None else None,
        }
    if op == "compare":
        if len(vals) < 2:
            return {"error": "'compare' needs at least 2 numbers."}
        left = vals[0]
        right = vals[1] if len(vals) == 2 else sum(vals[1:], Decimal("0"))
        diff = left - right
        return {
            "operation": op,
            "left": float(left),
            "right": float(right),
            "difference": float(diff),
            "abs_difference": float(abs(diff)),
            "equal": diff == 0,
        }
    return {"error": f"Unsupported operation {op!r}."}


class LookupTracker:
    """Executes law lookups + date/number tools on demand, caches calls, and tracks handles."""

    def __init__(self, lookups: Any = None, *, default_today: Optional[str] = None):
        self._lookups = lookups
        self._default_today = default_today
        self.handles_seen: Set[str] = set()
        self.handle_meta: Dict[str, Dict[str, str]] = {}
        self._cache: Dict[Tuple[str, str], str] = {}
        self._fetched_texts: List[str] = []
        self.calc_records: List[Dict[str, Any]] = []

    def fetched_summary(self, max_chars: int = 12000) -> str:
        joined = "\n---\n".join(self._fetched_texts)
        return joined[:max_chars]

    def _record(self, result: Any) -> Any:
        items = result if isinstance(result, list) else [result]
        for item in items:
            if isinstance(item, dict) and item.get("handle"):
                h = str(item["handle"])
                self.handles_seen.add(h)
                self.handle_meta[h] = {
                    "title": str(item.get("title") or item.get("act") or ""),
                    "citations": str(item.get("citations") or ""),
                }
                if isinstance(item.get("text"), str) and item["text"].strip():
                    label = item.get("act") or item.get("title") or h
                    cit = f" ({item['citations']})" if item.get("citations") else ""
                    sec = f" s.{item['section']}" if item.get("section") else ""
                    self._fetched_texts.append(f"[{h}] TITLE={label}{cit}{sec}:\n{item['text'][:2500]}")
                elif isinstance(item.get("snippet"), str) and item["snippet"].strip():
                    label = item.get("act") or item.get("title") or h
                    cit = f" ({item['citations']})" if item.get("citations") else ""
                    sec = f" s.{item['section']}" if item.get("section") else ""
                    self._fetched_texts.append(
                        f"[{h}] TITLE={label}{cit}{sec} (search snippet only — verify TITLE matches before citing): {item['snippet'][:500]}"
                    )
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
            res = {"error": f"Tool failed: {e}"}

        out = json.dumps(res, ensure_ascii=False)
        self._cache[cache_key] = out
        return out

    def _dispatch(self, name: str, args: Dict[str, Any]) -> Any:
        if name == "calculate_date_deadline":
            res = run_date_deadline_tool(args, default_today=self._default_today)
            self.calc_records.append({"tool": name, "args": args, "result": res})
            return res
        if name == "calculate_numbers":
            res = run_number_tool(args)
            self.calc_records.append({"tool": name, "args": args, "result": res})
            return res

        if self._lookups is None:
            return {"error": f"Lookups backend not available for {name}"}

        dispatch: Dict[str, Callable[[Dict[str, Any]], Any]] = {
            "search_judgments": lambda a: self._record(
                self._lookups.search_judgments(
                    str(a.get("query", "")),
                    court=a.get("court"),
                    year_from=a.get("year_from"),
                    year_to=a.get("year_to"),
                    limit=min(15, max(1, int(a.get("limit") or 6))),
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
                    limit=min(15, max(1, int(a.get("limit") or 6))),
                )
            ),
            "get_section": lambda a: self._get_section_with_subsection(
                str(a.get("act", "")),
                str(a.get("section", "")),
                unit=str(a.get("unit") or "section"),
            ),
        }
        fn = dispatch.get(name)
        if not fn:
            return {"error": f"Unknown tool: {name}"}
        return fn(args)

    def _get_section_with_subsection(self, act: str, section: str, *, unit: str = "section") -> Any:
        raw = self._lookups.get_section(act, section, unit=unit)
        sub_marker = ""
        if raw is None:
            m = re.match(r"^\s*([0-9]+[A-Za-z]*)\s*(\([^)]+\).*)$", section.strip())
            if m:
                base_sec, sub_marker = m.group(1), m.group(2).strip()
                raw = self._lookups.get_section(act, base_sec, unit=unit)
        self._record(raw)
        if sub_marker and isinstance(raw, dict) and isinstance(raw.get("text"), str):
            text = raw["text"]
            head = re.match(r"^\((\d+|[a-zA-Z]+)\)", sub_marker)
            needle = head.group(0) if head else sub_marker
            idx = text.find(f"\n{needle}")
            if idx == -1:
                idx = text.find(needle)
            if idx != -1:
                copy = dict(raw)
                header = text[:600].rstrip()
                start = max(0, idx - 250)
                snippet = text[start : start + MAX_SECTION_CHARS - 700]
                copy["text"] = f"{header}\n...[focused around {needle}]...\n{snippet}"
                return copy
        return self._truncate_text(raw, MAX_SECTION_CHARS)

    @staticmethod
    def _truncate_text(obj: Any, limit: int) -> Any:
        if obj is None:
            return {"found": False, "error": "Not found in lookups database; mark [unverified: Act/Case] instead of inventing handles."}
        if isinstance(obj, dict):
            copy = dict(obj)
            if isinstance(copy.get("text"), str) and len(copy["text"]) > limit:
                copy["text"] = copy["text"][:limit] + "\n...[truncated]"
            return copy
        return obj
