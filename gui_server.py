"""Localhost GUI server for inspecting LawgicHub review cases, keys, runs, and pre-checks."""
from __future__ import annotations

import glob
import json
import os
import sys
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List
from urllib.parse import parse_qs, urlparse

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from review_component.prechecks import run_prechecks
from tests.score_runs import score_case
from trial_kit.validate import validate

STATIC_DIR = os.path.join(ROOT, "gui_static")


def _load_json(path: str) -> Any:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _list_runs() -> List[str]:
    runs_dir = os.path.join(ROOT, "runs")
    if not os.path.isdir(runs_dir):
        return []
    return sorted(d for d in os.listdir(runs_dir) if os.path.isdir(os.path.join(runs_dir, d)))


def _list_cases() -> List[str]:
    cids = sorted(os.path.basename(d) for d in glob.glob(os.path.join(ROOT, "cases", "D*")) if os.path.isdir(d))
    if os.path.exists(os.path.join(ROOT, "example", "EX01.case.json")):
        cids.append("EX01")
    return cids


def _get_case_and_key(cid: str) -> Dict[str, Any]:
    if cid == "EX01":
        case = _load_json(os.path.join(ROOT, "example", "EX01.case.json"))
        return {"case": case, "key": None}
    cpath = os.path.join(ROOT, "cases", cid, "case.json")
    kpath = os.path.join(ROOT, "cases", cid, "key.json")
    case = _load_json(cpath)
    key = _load_json(kpath) if os.path.exists(kpath) else None
    return {"case": case, "key": key}


def _get_run_payload(run_name: str, cid: str) -> Dict[str, Any]:
    if cid == "EX01" and not os.path.exists(os.path.join(ROOT, "runs", run_name, "EX01.json")):
        out_path = os.path.join(ROOT, "example", "EX01.review.json")
        if os.path.exists(out_path):
            out = _load_json(out_path)
            case = _load_json(os.path.join(ROOT, "example", "EX01.case.json"))
            errs = validate(case, out, {"S-3235e9d49f", "S-2765715293"})
            return {"output": out, "handles": ["S-3235e9d49f", "S-2765715293"], "validate_errs": errs, "score": None}
        return {"output": None, "handles": [], "validate_errs": [], "score": None}

    out_path = os.path.join(ROOT, "runs", run_name, f"{cid}.json")
    if not os.path.exists(out_path):
        return {"output": None, "handles": [], "validate_errs": [], "score": None}

    out = _load_json(out_path)
    hpath = os.path.join(ROOT, "runs", run_name, f"{cid}.handles.json")
    handles = _load_json(hpath) if os.path.exists(hpath) else None
    ck = _get_case_and_key(cid)
    errs = validate(ck["case"], out, set(handles) if handles is not None else None)
    sc = score_case(cid, out, ck["key"]) if ck["key"] else None
    return {"output": out, "handles": handles or [], "validate_errs": errs, "score": sc}


def _build_run_overview(run_name: str) -> Dict[str, Any]:
    cases = _list_cases()
    summary_path = os.path.join(ROOT, "runs", run_name, "summary.json")
    raw_summary = _load_json(summary_path) if os.path.exists(summary_path) else {}
    row_meta = {r["case_id"]: r for r in raw_summary.get("rows", []) if isinstance(r, dict)}

    items = []
    for cid in cases:
        ck = _get_case_and_key(cid)
        case = ck["case"]
        key = ck["key"]
        rp = _get_run_payload(run_name, cid)
        meta = row_meta.get(cid, {})
        items.append({
            "case_id": cid,
            "reply_language": (case.get("context") or {}).get("reply_language", "english"),
            "doc_count": len(case.get("documents") or []),
            "req_via": (case.get("request") or {}).get("via"),
            "req_focus": (case.get("request") or {}).get("focus"),
            "key_kind": key.get("review_kind") if key else None,
            "key_profile": key.get("profile") if key else None,
            "has_output": rp["output"] is not None,
            "fits": (len(rp["validate_errs"]) == 0) if rp["output"] is not None else None,
            "seconds": meta.get("seconds"),
            "usd": meta.get("usd"),
            "lookups": meta.get("lookups"),
            "score": rp["score"],
        })

    return {
        "run": run_name,
        "summary": {
            "usd_total": raw_summary.get("usd_total"),
            "usd_mean": raw_summary.get("usd_mean"),
            "seconds_mean": raw_summary.get("seconds_mean"),
            "seconds_max": raw_summary.get("seconds_max"),
        },
        "items": items,
    }


class InspectorHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=STATIC_DIR, **kwargs)

    def _send_json(self, obj: Any, status: int = HTTPStatus.OK) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/api/runs":
            self._send_json({"runs": _list_runs(), "cases": _list_cases()})
            return
        if parsed.path == "/api/overview":
            qs = parse_qs(parsed.query)
            run_name = (qs.get("run") or ["final"])[0]
            self._send_json(_build_run_overview(run_name))
            return
        if parsed.path == "/api/case":
            qs = parse_qs(parsed.query)
            cid = (qs.get("id") or ["D01"])[0]
            run_name = (qs.get("run") or ["final"])[0]
            compare_run = (qs.get("compare") or [""])[0]
            ck = _get_case_and_key(cid)
            payload = {
                "case_id": cid,
                "case": ck["case"],
                "key": ck["key"],
                "prechecks": run_prechecks(ck["case"]),
                "primary": _get_run_payload(run_name, cid),
                "compare": _get_run_payload(compare_run, cid) if compare_run else None,
            }
            self._send_json(payload)
            return

        if parsed.path == "/":
            self.path = "/index.html"
        super().do_GET()

    def log_message(self, format: str, *args) -> None:
        pass


def main() -> None:
    port = int(os.environ.get("PORT", "8765"))
    server = ThreadingHTTPServer(("127.0.0.1", port), InspectorHandler)
    print(f"LawgicHub Review Inspector running at http://127.0.0.1:{port}")
    server.serve_forever()


if __name__ == "__main__":
    main()
