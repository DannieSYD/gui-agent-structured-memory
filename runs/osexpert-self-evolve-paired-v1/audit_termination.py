"""Audit literal desktop terminal commands using closed records only; no API calls."""
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path


def analyze(root):
    summary = json.loads((root / "summary.json").read_text())
    progress = json.loads((root / "progress.json").read_text())
    rows = summary["tasks"]
    names = [row["task"] for row in rows]
    checks = {
        "unique_closed_records": len(names) == len(set(names)),
        "known_closed_records": set(names).issubset(summary["task_names"]),
        "action_counts_match_recorded_steps": True,
        "literal_terminal_commands_set_done_flag": True,
        "no_desktop_actions_after_terminal_command": True,
    }
    episodes = []
    for row in rows:
        path = root / row["task"] / "actions.jsonl"
        actions = [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
        terminal = [action for action in actions if action["command"] in {"DONE", "FAIL"}]
        checks["action_counts_match_recorded_steps"] &= len(actions) == row.get("steps", 0)
        checks["literal_terminal_commands_set_done_flag"] &= all(action["done"] for action in terminal)
        checks["no_desktop_actions_after_terminal_command"] &= (
            not terminal or actions.index(terminal[0]) == len(actions) - 1)
        episodes.append({
            "task": row["task"], "variant": row["variant"],
            "status": row["status"], "score": row.get("score"),
            "action_count": len(actions), "actions_file_present": path.exists(),
            "done_steps": [action["step"] for action in terminal if action["command"] == "DONE"],
            "fail_steps": [action["step"] for action in terminal if action["command"] == "FAIL"],
            "generic_done_steps": [action["step"] for action in actions if action["done"]],
        })
    arms = {}
    for arm in ("control", "evolved"):
        items = [item for item in episodes if item["variant"] == arm]
        arms[arm] = {
            "closed_records": len(items),
            "statuses": dict(Counter(item["status"] for item in items)),
            "literal_done_episodes": sum(bool(item["done_steps"]) for item in items),
            "literal_fail_episodes": sum(bool(item["fail_steps"]) for item in items),
            "budget_exit_after_done": [item["task"] for item in items
                                       if item["status"] == "budget_exhausted" and item["done_steps"]],
            "native_pass_without_done": [item["task"] for item in items
                                         if item["score"] == 1 and not item["done_steps"]],
            "native_pass_after_budget_exit": [item["task"] for item in items
                                              if item["score"] == 1 and item["status"] == "budget_exhausted"],
        }
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "complete": progress["state"] == "finished" and set(names) == set(summary["task_names"]),
        "closed_records": len(rows), "checks": checks, "all_checks_passed": all(checks.values()),
        "scope": "Literal commands DONE and FAIL are counted separately. Native scores are unchanged; "
                 "a native pass or a generic done flag does not establish literal DONE. "
                 "Active episodes are excluded. No intermediate artifact was regraded.",
        "arms": arms, "episodes": episodes,
    }


if __name__ == "__main__":
    root = Path(__file__).resolve().parent
    result = analyze(root)
    target = root / "termination_audit.json"
    temporary = target.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    temporary.replace(target)
    print(json.dumps({key: result[key] for key in
                      ("complete", "closed_records", "all_checks_passed", "arms")}, ensure_ascii=False))
    if not result["all_checks_passed"]:
        raise SystemExit("Termination audit failed; inspect checks before reporting.")
