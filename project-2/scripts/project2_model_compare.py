"""Run a controlled Project 2 model comparison without changing the reader."""

import json
import os
import sys
import time
from pathlib import Path
from urllib.error import HTTPError

PROJECT = Path.cwd()
sys.path.insert(0, str(PROJECT))

from fact_reader.llm import OpenRouterClient
from fact_reader.reader import read
from trial_kit.score import score_sheet
from trial_kit.validate import validate_sheet

MODELS = {
    "gpt6-luna": ("openai/gpt-6-luna", "amazon-bedrock", "amazon-bedrock/global", "Amazon Bedrock"),
    "deepseek": ("deepseek/deepseek-v4.1-flash", "deepinfra", "deepinfra/fp8", "DeepInfra"),
}
FILES = ("P06", "P07", "P11", "P14", "P23", "P32")


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


class BenchmarkClient(OpenRouterClient):
    def __init__(self, model, provider, endpoint):
        super().__init__(model=model, provider_order=(provider,), allow_fallbacks=False)
        self.endpoint = endpoint
        self.sent = []

    def _http_post(self, payload, timeout):
        routed = {**payload, "provider": {
            **payload["provider"], "only": [self.endpoint],
            "order": [self.endpoint], "require_parameters": True,
        }}
        routed.pop("temperature", None)
        event = {"reasoning": routed.get("reasoning"), "json_mode": routed.get("response_format")}
        self.sent.append(event)
        try:
            response = super()._http_post(routed, timeout)
        except HTTPError as error:
            event["http_status"] = error.code
            raise
        event["id"] = response.get("id")
        return response


def main():
    label = sys.argv[1]
    model, provider, endpoint, expected_provider = MODELS[label]
    if not os.environ.get("OPENROUTER_API_KEY"):
        raise SystemExit("OPENROUTER_API_KEY is missing")
    destination = PROJECT / "runs" / "model-comparison-six" / label
    destination.mkdir(parents=True, exist_ok=False)
    summary = {"model": model, "endpoint": endpoint, "files": []}
    for file_id in FILES:
        fixture = PROJECT / "files" / file_id
        file = load(fixture / "file.json")
        client = BenchmarkClient(model, provider, endpoint)
        start = time.perf_counter()
        sheet = read(file, client=client)
        elapsed = time.perf_counter() - start
        errors = validate_sheet(file, sheet)
        score = score_sheet(file, load(fixture / "key.json"), sheet)
        usage = [request.get("usage") or {} for request in client.request_log]
        costs = [entry.get("cost") for entry in usage]
        providers = sorted({request["provider"] for request in client.request_log})
        row = {
            "file_id": file_id, "pages": file.get("pages"), "elapsed_s": round(elapsed, 3),
            "validation_errors": errors, "unreadable_pages": sheet["unreadable_pages"],
            "checked": sheet["checked"], "providers": providers,
            "provider_verified": providers == [expected_provider],
            "requests_without_reported_cost": sum(cost is None for cost in costs),
            "reported_cost_usd": round(sum(cost for cost in costs if cost is not None), 9),
            "requests": client.request_log, "request_options": client.sent, "score": score,
        }
        save(destination / f"{file_id}.json", sheet)
        summary["files"].append(row)
        save(destination / "benchmark.json", summary)
        print(json.dumps({
            "file": file_id, "elapsed_s": row["elapsed_s"], "cost": row["reported_cost_usd"],
            "recall": score["find_rate"], "critical": score["critical_find_rate"],
            "failed_batches": len(sheet["checked"].get("failed_batches", [])),
            "providers": providers, "validation_errors": errors,
        }), flush=True)
        if not row["provider_verified"] or (not sheet["facts"] and sheet["checked"].get("errors")):
            print(json.dumps({"errors": sheet["checked"].get("errors")}), flush=True)
            raise SystemExit("Stopped after a failed endpoint or file. See benchmark.json.")
        if sum(item["reported_cost_usd"] for item in summary["files"]) >= 0.45:
            raise SystemExit("Stopped launching files at the per-model spend threshold.")


if __name__ == "__main__":
    main()
