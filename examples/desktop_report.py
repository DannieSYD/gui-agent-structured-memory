"""Summarize a desktop baseline while excluding infrastructure errors from accuracy."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import time


def build_report(root):
    summary = json.loads((root / "summary.json").read_text())
    progress = json.loads((root / "progress.json").read_text())
    rows = summary["tasks"]
    valid = [row for row in rows if row.get("status") in {"completed", "budget_exhausted"}
             and row.get("score") is not None]
    successful = sum(row["score"] == 1.0 for row in valid)
    blocked = []
    if (root / "preflight.json").exists():
        preflight = json.loads((root / "preflight.json").read_text())
        blocked = [row["name"] for row in preflight["tasks"] if row["errors"]]
    eligible = len(summary["task_names"]) - len(blocked)
    report = {"generated_at": datetime.now(timezone.utc).isoformat(),
        "state": progress["state"], "current_task": progress["current_task"],
        "benchmark": summary["benchmark"], "model": summary["model"],
        "defined_tasks": len(summary["task_names"]), "eligible_tasks": eligible,
        "preflight_blocked_tasks": blocked, "finished_tasks": len(rows),
        "task_status_counts": dict(Counter(row["status"] for row in rows)),
        "valid_model_evaluations": len(valid), "successful_tasks": successful,
        "success_rate_on_valid_evaluations": successful / len(valid) if valid else None,
        "valid_evaluation_coverage": len(valid) / eligible if eligible else None,
        "time_seconds": {"total_task_wall": round(sum(row.get("seconds", 0) for row in rows), 3),
            "setup": round(sum(row.get("setup_seconds", 0) for row in rows), 3),
            "model_with_retries": round(sum(row.get("api", {}).get("seconds", 0) for row in rows), 3),
            "retry_wait": round(sum(row.get("api", {}).get("retry_wait_seconds", 0) for row in rows), 3),
            "desktop": round(sum(row.get("desktop_seconds", 0) for row in rows), 3),
            "grading": round(sum(row.get("grading_seconds", 0) for row in rows), 3)},
        "model_requests": sum(row.get("api", {}).get("requests", 0) for row in rows),
        "http_attempts": sum(row.get("api", {}).get("attempts", 0) for row in rows),
        "infrastructure_error_tasks": [row["task"] for row in rows if row.get("status") in
                                        {"inference_error", "setup_or_evaluation_error"}]}
    if (root / "comparison.json").exists():
        report["comparison"] = json.loads((root / "comparison.json").read_text())
    return report


def alive(pid):
    try:
        os.kill(pid, 0)
        status = Path(f"/proc/{pid}/status")
        return not (status.exists() and "State:\tZ" in status.read_text())
    except ProcessLookupError:
        return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_dir", type=Path)
    parser.add_argument("--watch-pid", type=int)
    args = parser.parse_args()
    while True:
        report = None
        if (args.run_dir / "summary.json").exists():
            try:
                report = build_report(args.run_dir)
            except json.JSONDecodeError:
                # A checkpoint may be between truncation and its write completing.
                pass
        running = alive(args.watch_pid) if args.watch_pid else False
        if report is not None:
            if args.watch_pid and not running and report["state"] != "finished":
                report["state"] = "interrupted"
            temporary = args.run_dir / "aggregate.json.tmp"
            temporary.write_text(json.dumps(report, indent=2))
            temporary.replace(args.run_dir / "aggregate.json")
        if not args.watch_pid or not running or (report and report["state"] == "finished"):
            if report is not None:
                print(json.dumps(report), flush=True)
            return 0
        time.sleep(10)


if __name__ == "__main__":
    raise SystemExit(main())
