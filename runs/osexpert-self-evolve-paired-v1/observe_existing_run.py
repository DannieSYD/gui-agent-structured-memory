"""Read-only observer for an existing host process; never starts or restarts jobs."""
import argparse
import json
from pathlib import Path
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pid", type=int, required=True)
    parser.add_argument("--target-records", type=int, required=True)
    parser.add_argument("--after-reports", type=int, required=True)
    parser.add_argument("--max-seconds", type=int, default=1200)
    args = parser.parse_args()
    root = Path(__file__).resolve().parent
    started = time.monotonic()
    while True:
        try:
            state = Path(f"/proc/{args.pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
        except FileNotFoundError:
            print(json.dumps({"observer_finished": "original_runner_missing"}), flush=True)
            return
        progress = json.loads((root / "progress.json").read_text())
        monitor = json.loads((root / "hourly_monitor/state.json").read_text())
        item = {"runner_state": state, "progress": progress,
                "hourly_reports_sent": monitor["reports_sent"]}
        if progress.get("current_task"):
            folder = root / progress["current_task"]
            actions, api = (folder / name for name in ("actions.jsonl", "api_requests.jsonl"))
            item["desktop_steps"] = len(actions.read_text().splitlines()) if actions.exists() else 0
            if api.exists():
                lines = api.read_text().splitlines()
                last = json.loads(lines[-1]) if lines else {}
                item["latest_api_event"] = {key: last[key] for key in
                    ("event", "request", "attempt", "status_code", "seconds", "finish_reason") if key in last}
                item["seconds_since_api_log"] = round(time.time() - api.stat().st_mtime, 1)
        print(json.dumps(item), flush=True)
        if (progress["finished"] >= args.target_records or progress["state"] == "finished"
                or state == "Z" or monitor["reports_sent"] > args.after_reports):
            reason = "target_or_terminal_state"
        elif time.monotonic() - started >= args.max_seconds:
            reason = "observation_window_elapsed_original_runner_live"
        else:
            time.sleep(55)
            continue
        print(json.dumps({"observer_finished": reason,
                          "elapsed_seconds": round(time.monotonic() - started, 1)}), flush=True)
        return


if __name__ == "__main__":
    main()
