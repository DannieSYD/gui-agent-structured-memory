"""Extract auditable failure evidence from desktop trajectories without API calls."""
import argparse
from collections import Counter, defaultdict
import csv
import hashlib
import json
from pathlib import Path
import statistics


def read_lines(path):
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def analyze(root):
    summary = json.loads((root / "summary.json").read_text())
    rows = []
    errors = Counter()
    http = Counter()
    app_rows = defaultdict(list)
    for record in summary["tasks"]:
        directory = root / record["task"]
        trajectory = directory / "trajectory.json"
        turns = (json.loads(trajectory.read_text())["extra_records"]["trajectory"]["chat_history"]
                 if trajectory.exists() else [])
        tool_errors = [{"turn": turn["turn"], "tool": response["tool_name"],
                        "error": response.get("error")} for turn in turns
                       for response in turn["tool_responses"] if not response.get("ok")]
        for error in tool_errors:
            errors[str(error["error"].get("message", error["error"]))] += 1
        empty_turns = [turn["turn"] for turn in turns
                       if not turn["assistant"]["content"] and not turn["assistant"]["tool_calls"]]
        no_action_turns = [turn["turn"] for turn in turns if not turn["assistant"]["tool_calls"]
                           and not turn.get("final_answer")]
        attempts = [event for event in read_lines(directory / "api_requests.jsonl")
                    if event["event"] == "api_attempt"]
        for attempt in attempts:
            http[str(attempt.get("status_code") or "transport_error")] += 1
        status = record["status"]
        if status == "blocked_preflight":
            category = "missing_grader"
        elif status == "setup_or_evaluation_error":
            category = "setup_path" if "Setup step" in record.get("error", "") else "grading_compatibility"
        elif status == "inference_error":
            category = "malformed_response" if "missing choices" in (record.get("agent_error") or "") else "api_unavailable"
        elif record.get("score") == 1:
            category = "success_at_deadline" if status == "budget_exhausted" else "success"
        elif status == "budget_exhausted":
            category = "deadline_failure"
        else:
            category = "completed_native_zero"
        usage = record.get("usage", {}).get("total", {})
        actions = read_lines(directory / "actions.jsonl")
        row = {"task": record["task"], "status": status, "score": record.get("score"),
               "category": category, "seconds": record.get("seconds", 0),
               "steps": record.get("steps", 0), "turns": len(turns),
               "empty_turns": empty_turns, "no_action_turns": no_action_turns,
               "tool_errors": tool_errors, "api": record.get("api", {}),
               "http_status_counts": dict(Counter(str(a.get("status_code") or "transport_error") for a in attempts)),
               "prompt_tokens": usage.get("prompt_tokens", 0),
               "cached_prompt_tokens": usage.get("cached_tokens", 0),
               "completion_tokens": usage.get("completion_tokens", 0),
               "reasoning_tokens": usage.get("completion_tokens_details", {}).get("reasoning_tokens", 0),
               "error": record.get("error") or record.get("agent_error"),
               "final_screenshot": actions[-1]["screenshot"] if actions else str(directory / "0000.png"),
               "trajectory_sha256": hashlib.sha256(trajectory.read_bytes()).hexdigest() if trajectory.exists() else None}
        rows.append(row)
        app_rows[record["task"].split("/")[0]].append(row)
    valid = [row for row in rows if row["status"] in {"completed", "budget_exhausted"} and row["score"] is not None]
    return {"source_run": str(root.resolve()), "source_summary_sha256": hashlib.sha256(
        (root / "summary.json").read_bytes()).hexdigest(), "tasks": rows,
        "categories": dict(Counter(row["category"] for row in rows)),
        "tool_error_counts": dict(errors), "http_status_counts": dict(http),
        "valid_evaluations": len(valid), "successes": sum(row["score"] == 1 for row in valid),
        "tokens": {key: sum(row[key] for row in rows) for key in
                   ["prompt_tokens", "cached_prompt_tokens", "completion_tokens", "reasoning_tokens"]},
        "empty_turn_count": sum(len(row["empty_turns"]) for row in rows),
        "no_action_turn_count": sum(len(row["no_action_turns"]) for row in rows),
        "app_summary": {app: {"defined": len(values),
            "valid": sum(row in valid for row in values),
            "passed": sum(row in valid and row["score"] == 1 for row in values),
            "wall_minutes": round(sum(row["seconds"] for row in values) / 60, 2),
            "median_steps": statistics.median(row["steps"] for row in values)}
            for app, values in app_rows.items()}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_dir", type=Path)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    evidence = analyze(args.run_dir)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir / "evidence.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2))
    with (args.output_dir / "tasks.csv").open("w") as stream:
        fields = ["task", "status", "score", "category", "seconds", "steps", "turns",
                  "prompt_tokens", "completion_tokens", "reasoning_tokens", "error"]
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(evidence["tasks"])
    print(json.dumps({key: value for key, value in evidence.items() if key != "tasks"}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
