"""Run the remaining GPT-6 Luna practice files and emit trial-kit reports."""

import concurrent.futures
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from project2_model_compare import BenchmarkClient, load, save
from trial_kit.run_case import LIMIT
from trial_kit.score import main as score_main
from trial_kit.validate import validate_sheet

PROJECT = Path.cwd()
RUN = PROJECT / "runs" / "gpt6-luna-37"
PREVIOUS = PROJECT / "runs" / "model-comparison-six" / "gpt6-luna"
MODEL = "openai/gpt-6-luna"
ENDPOINT = "amazon-bedrock/global"
WORKERS = 3


class LoggedClient(BenchmarkClient):
    def __init__(self, log_path):
        super().__init__(MODEL, "amazon-bedrock", ENDPOINT)
        self.log_path = log_path
        self.log_lock = threading.Lock()

    def _record_request(self, entry):
        with self.log_lock, self.log_path.open("a", encoding="utf-8") as log:
            log.write(json.dumps(entry, ensure_ascii=False) + "\n")
        super()._record_request(entry)


def paths(file_id):
    return RUN / f"{file_id}.json", RUN / f"{file_id}.usage.jsonl", RUN / f"{file_id}.wall.json"


def worker(file_id):
    from fact_reader.reader import read

    sheet_path, log_path, wall_path = paths(file_id)
    source = load(PROJECT / "files" / file_id / "file.json")
    client = LoggedClient(log_path)
    started = time.perf_counter()
    sheet = read(source, client=client)
    elapsed = round(time.perf_counter() - started, 3)
    save(sheet_path, sheet)
    save(wall_path, {"seconds": elapsed})


def run_case(file_id):
    sheet_path, log_path, wall_path = paths(file_id)
    started = time.perf_counter()
    problems = []
    try:
        result = subprocess.run(
            [sys.executable, "-B", str(Path(__file__).resolve()), "--worker", file_id],
            cwd=PROJECT, timeout=LIMIT, capture_output=True, text=True, encoding="utf-8",
        )
        status = "ok" if result.returncode == 0 else "crash"
        if status == "crash":
            problems.append("Reader worker exited with code " + str(result.returncode))
    except subprocess.TimeoutExpired:
        status = "stopped"
        problems.append(f"Reader exceeded the {LIMIT}-second limit")

    elapsed = load(wall_path)["seconds"] if status == "ok" else round(time.perf_counter() - started, 3)
    requests = [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines()] if log_path.exists() else []
    costs = [(request.get("usage") or {}).get("cost") for request in requests]
    providers = sorted({request["provider"] for request in requests})
    if providers != ["Amazon Bedrock"]:
        problems.append(f"Amazon Bedrock not verified for all calls: {providers}")
    known_cost = round(sum(value for value in costs if value is not None), 9)
    sheet = load(sheet_path) if status == "ok" else None
    if sheet is None:
        save(sheet_path, None)
    return summarize(file_id, sheet, elapsed, known_cost, issues=problems, status=status,
                     cost_complete=status == "ok" and bool(costs) and all(value is not None for value in costs),
                     providers=providers, reused=False)


def summarize(file_id, sheet, elapsed, cost, *, issues, status, cost_complete, providers, reused):
    source = load(PROJECT / "files" / file_id / "file.json")
    problems = issues + (validate_sheet(source, sheet) if sheet is not None else [])
    checked = sheet.get("checked", {}) if sheet is not None else {}
    return {
        "file_id": file_id, "seconds": elapsed, "usd": cost, "cost_complete": cost_complete,
        "fits": status == "ok" and not problems, "problems": problems, "status": status,
        "providers": providers, "reused": reused, "pages_read": checked.get("pages_read"),
        "unreadable_pages": sheet["unreadable_pages"] if sheet is not None else None,
        "failed_batches": checked.get("failed_batches", []), "reader_errors": checked.get("errors", []),
    }


def main():
    if not os.environ.get("OPENROUTER_API_KEY"):
        raise SystemExit("OPENROUTER_API_KEY is missing")
    cases = sorted(path.name for path in (PROJECT / "files").iterdir() if (path / "key.json").exists())
    previous = load(PREVIOUS / "benchmark.json")
    assert len(cases) == 37 and previous["model"] == MODEL and previous["endpoint"] == ENDPOINT
    assert len(previous["files"]) == 6
    assert all(r["provider_verified"] and not r["validation_errors"] and r["elapsed_s"] <= LIMIT
               and r["file_id"] in cases for r in previous["files"])
    RUN.mkdir(parents=True, exist_ok=False)
    rows = []
    for row in previous["files"]:
        file_id = row["file_id"]
        shutil.copy2(PREVIOUS / f"{file_id}.json", RUN)
        rows.append(summarize(file_id, load(RUN / f"{file_id}.json"), row["elapsed_s"], row["reported_cost_usd"],
                              issues=[], status="ok", cost_complete=not row["requests_without_reported_cost"],
                              providers=row["providers"], reused=True))
    prior_ids = {r["file_id"] for r in rows}
    remaining = [file_id for file_id in cases if file_id not in prior_ids]
    print(f"Reused {len(rows)} matching runs; starting {len(remaining)} new files with {WORKERS} file workers.", flush=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=WORKERS) as pool:
        pending = {pool.submit(run_case, file_id): file_id for file_id in remaining}
        for task in concurrent.futures.as_completed(pending):
            row = task.result()
            rows.append(row)
            save(RUN / "progress.json", sorted(rows, key=lambda r: r["file_id"]))
            print(f"{len(rows)}/37 {row['file_id']} {row['status']} "
                  f"{row['seconds']:.1f}s ${row['usd']:.4f}, failed batches {len(row['failed_batches'])}", flush=True)

    rows.sort(key=lambda r: r["file_id"])
    seconds = sorted(r["seconds"] for r in rows)
    dollars = [r["usd"] for r in rows]
    summary = {
        "model": MODEL, "endpoint": ENDPOINT, "files": len(rows), "fit": sum(r["fits"] for r in rows),
        "new_files": len(remaining), "reused_files": len(prior_ids), "parallel_file_workers": WORKERS,
        "timeout_seconds": LIMIT, "within_60_seconds": sum(r["fits"] and r["seconds"] <= 60 for r in rows),
        "seconds_p90": seconds[int(.9 * (len(seconds) - 1))], "seconds_max": max(seconds),
        "usd_total": round(sum(dollars), 9), "usd_mean": round(sum(dollars) / len(rows), 9), "usd_max": max(dollars),
        "cost_source": "OpenRouter charges visible in returned responses. Charges for terminated or unanswered requests may be absent.",
        "rows": rows,
    }
    save(RUN / "read-summary.json", summary)
    return score_main(["read", str(RUN), str(PROJECT / "files")])


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--worker":
        worker(sys.argv[2])
    else:
        sys.exit(main())
