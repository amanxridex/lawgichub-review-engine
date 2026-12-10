"""Run fact_reader the way we will.

    python -m trial_kit.run_case read  files            every practice file (or one: files/P07)
    python -m trial_kit.run_case check drafts           every practice draft (or one: drafts/D03)
    ... --out runs/v3                                   where results go (default runs/latest)

read: calls fact_reader.read(file) once per file with a 5-minute limit, records time and (when OPENROUTER_API_KEY is
set) the key's spend before and after, then runs the checker. Writes <file_id>.json and read-summary.json.
check: calls fact_reader.check(draft, sheets) twice per draft (the two must be identical), records time, runs the
checker. Writes <draft_id>.report.json and check-summary.json. A crash or a stop is a failure, never skipped.
Spend comes from OpenRouter's key endpoint, which can lag a few seconds: single-file numbers are approximate.
"""
from __future__ import annotations

import importlib
import json
import multiprocessing as mp
import os
import sys
import time
import traceback
import urllib.request
from typing import List, Optional

from .validate import validate_report, validate_sheet

LIMIT = 300


def key_usage() -> Optional[float]:
    key = os.environ.get("OPENROUTER_API_KEY")
    if not key:
        return None
    base = os.environ.get("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1").rstrip("/")
    try:
        req = urllib.request.Request(f"{base}/key", headers={"Authorization": f"Bearer {key}"})
        with urllib.request.urlopen(req, timeout=15) as r:
            return float(json.load(r)["data"]["usage"])
    except Exception:
        return None


def _call_read(file, sender):
    with sender:
        try:
            result = ("ok", importlib.import_module("fact_reader").read(file))
        except Exception:
            result = ("crash", traceback.format_exc(limit=5))
        sender.send(result)


def _read_with_timeout(file):
    receiver, sender = mp.Pipe(duplex=False)
    with receiver, sender:
        process = mp.Process(target=_call_read, args=(file, sender))
        process.start()
        sender.close()
        try:
            if not receiver.poll(LIMIT):
                return "stopped", None
            try:
                return receiver.recv()
            except EOFError:
                return "crash", "no result"
        finally:
            if process.is_alive():
                process.join(0.1)
            if process.is_alive():
                process.terminate()
            process.join()
            process.close()


def _dirs(target: str, marker: str) -> List[str]:
    if os.path.exists(os.path.join(target, marker)):
        return [target]
    return sorted(os.path.join(target, d) for d in os.listdir(target) if os.path.exists(os.path.join(target, d, marker)))


def run_read(target: str, out_dir: str) -> int:
    rows = []
    for d in _dirs(target, "file.json"):
        file = json.load(open(os.path.join(d, "file.json"), encoding="utf-8"))
        before, t0 = key_usage(), time.time()
        status, out = _read_with_timeout(file)
        secs = round(time.time() - t0, 1)
        time.sleep(2 if before is not None else 0)
        after = key_usage()
        spend = round(after - before, 4) if before is not None and after is not None else None
        errs = [f"{status}: " + str(out).strip().splitlines()[-1]] if status != "ok" else validate_sheet(file, out)
        os.makedirs(out_dir, exist_ok=True)
        json.dump(out if status == "ok" else None, open(os.path.join(out_dir, f"{file['file_id']}.json"), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)
        checked = (out.get("checked") or {}) if isinstance(out, dict) else {}
        rows.append(dict(
            file_id=file["file_id"], seconds=secs, usd=spend, fits=not errs,
            problems=errs[:20], status=status, pages_read=checked.get("pages_read"),
            unreadable_pages=out.get("unreadable_pages") if isinstance(out, dict) else None,
            failed_batches=checked.get("failed_batches", []),
        ))
        print(f"{file['file_id']}: {'fits' if not errs else 'FAIL'}  {secs}s  ${spend if spend is not None else '?'}"
              + ("" if not errs else "\n    - " + "\n    - ".join(errs[:8])))
    spends = [r["usd"] for r in rows if r["usd"] is not None]
    secs = sorted(r["seconds"] for r in rows)
    summary = dict(files=len(rows), fit=sum(r["fits"] for r in rows),
                   seconds_p90=secs[int(0.9 * (len(secs) - 1))] if secs else 0, seconds_max=max(secs, default=0),
                   usd_total=round(sum(spends), 4) if spends else None, usd_mean=round(sum(spends) / len(spends), 4) if spends else None,
                   usd_max=max(spends) if spends else None, rows=rows)
    json.dump(summary, open(os.path.join(out_dir, "read-summary.json"), "w"), indent=1)
    print(f"\n{summary['fit']}/{summary['files']} fit; p90 {summary['seconds_p90']}s, max {summary['seconds_max']}s; "
          f"spend {summary['usd_total']} USD (mean {summary['usd_mean']}, max {summary['usd_max']})")
    return 0 if summary["fit"] == summary["files"] else 1


def run_check(target: str, out_dir: str) -> int:
    check = importlib.import_module("fact_reader").check
    rows = []
    for d in _dirs(target, "draft.json"):
        draft = json.load(open(os.path.join(d, "draft.json"), encoding="utf-8"))
        sheets = json.load(open(os.path.join(d, "sheets.json"), encoding="utf-8"))
        outs, secs, errs = [], [], []
        for _ in range(2):
            t0 = time.time()
            try:
                outs.append(check(json.loads(json.dumps(draft)), json.loads(json.dumps(sheets))))
            except Exception:
                errs.append("crash: " + traceback.format_exc(limit=5).strip().splitlines()[-1]); outs.append(None)
            secs.append(round(time.time() - t0, 2))
        if not errs:
            errs = validate_report(draft, sheets, outs[0])
            if json.dumps(outs[0], sort_keys=True) != json.dumps(outs[1], sort_keys=True):
                errs.append("the two runs gave different reports")
        os.makedirs(out_dir, exist_ok=True)
        json.dump(outs[0], open(os.path.join(out_dir, f"{draft['draft_id']}.report.json"), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)
        rows.append(dict(draft_id=draft["draft_id"], seconds=max(secs), fits=not errs, problems=errs[:20]))
        print(f"{draft['draft_id']}: {'fits' if not errs else 'FAIL'}  {max(secs)}s"
              + ("" if not errs else "\n    - " + "\n    - ".join(errs[:8])))
    summary = dict(drafts=len(rows), fit=sum(r["fits"] for r in rows), seconds_max=max((r["seconds"] for r in rows), default=0), rows=rows)
    json.dump(summary, open(os.path.join(out_dir, "check-summary.json"), "w"), indent=1)
    print(f"\n{summary['fit']}/{summary['drafts']} fit; max {summary['seconds_max']}s")
    return 0 if summary["fit"] == summary["drafts"] else 1


def main(argv: List[str]) -> int:
    if len(argv) < 2 or argv[0] not in ("read", "check"):
        print(__doc__); return 2
    out_dir = argv[argv.index("--out") + 1] if "--out" in argv else os.path.join("runs", "latest")
    return run_read(argv[1], out_dir) if argv[0] == "read" else run_check(argv[1], out_dir)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
