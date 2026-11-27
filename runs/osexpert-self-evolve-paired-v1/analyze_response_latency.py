"""Summarize recorded request latency without issuing model or desktop requests."""
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
from statistics import median


def analyze(root):
    summary = json.loads((root / "summary.json").read_text())
    progress = json.loads((root / "progress.json").read_text())
    seen = [row["task"] for row in summary["tasks"]]
    assert len(seen) == len(set(seen)), "Duplicate episode records"
    result = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "complete": progress["state"] == "finished" and set(seen) == set(summary["task_names"]),
        "closed_episode_records": len(seen),
        "scope": "Only ended episode records, including budget exits and infrastructure failures. "
                 "Active episodes omitted. Request seconds include any retry waits; "
                 "they are not server compute time.",
        "retry_wait_seconds_definition": "Logical request wall time minus HTTP-attempt wall time; "
                                         "includes retry backoff and small client/logging overhead. "
                                         "Not provider queue time or an exact isolated sleep timer.",
        "arms": {},
    }
    for arm in ("control", "evolved"):
        rows = [row for row in summary["tasks"] if row["variant"] == arm]
        cuts, successful_http = [], []
        statuses = Counter()
        for row in rows:
            path = root / row["task"] / "api_requests.jsonl"
            if not path.exists():
                continue
            events = [json.loads(line) for line in path.read_text().splitlines()]
            requests = {event["request"]: event for event in events
                        if event["event"] == "model_request"}
            for event in events:
                if event["event"] == "api_attempt":
                    statuses[str(event.get("status_code", "transport_error"))] += 1
                    if event.get("status_code") == 200:
                        successful_http.append(event["seconds"])
                elif (event["event"] == "model_response"
                      and event.get("finish_reason") == "length" and not event.get("tool_calls")):
                    usage = event.get("usage", {})
                    cuts.append({
                        "task": row["task"], "request": event["request"],
                        "seconds": requests[event["request"]]["seconds"],
                        "completion_tokens": usage.get("completion_tokens"),
                        "reasoning_tokens": usage.get("completion_tokens_details", {}).get("reasoning_tokens"),
                        "content_characters": event.get("content_characters"),
                        "tool_calls": event.get("tool_calls"),
                    })
        api_seconds = sum(row.get("api", {}).get("seconds", 0) for row in rows)
        cut_seconds = sum(cut["seconds"] for cut in cuts)
        result["arms"][arm] = {
            "closed_episode_records": len(rows), "model_and_retry_seconds": api_seconds,
            "retry_wait_seconds": sum(row.get("api", {}).get("retry_wait_seconds", 0) for row in rows),
            "no_action_length_responses": len(cuts), "their_request_seconds": cut_seconds,
            "fraction_of_model_and_retry_seconds": cut_seconds / api_seconds if api_seconds else None,
            "pure_reasoning_cap_responses": sum(cut["completion_tokens"] == cut["reasoning_tokens"] == 4096
                                                and cut["content_characters"] == 0 for cut in cuts),
            "http_status_counts": dict(statuses),
            "http200_median_seconds": median(successful_http) if successful_http else None,
            "http200_max_seconds": max(successful_http, default=None),
            "truncated_requests": cuts,
        }
    return result


if __name__ == "__main__":
    root = Path(__file__).resolve().parent
    output = analyze(root)
    (root / "response_latency_diagnostics.json").write_text(
        json.dumps(output, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"complete": output["complete"],
                      "closed_episode_records": output["closed_episode_records"],
                      "no_action_length_responses": {
                          arm: data["no_action_length_responses"]
                          for arm, data in output["arms"].items()}}))
