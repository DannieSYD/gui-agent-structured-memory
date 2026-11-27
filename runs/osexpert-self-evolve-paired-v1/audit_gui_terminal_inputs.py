"""Locate possible GUI-mediated terminal inputs in closed records; no API/VM calls."""
import ast
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent
SHELL_PREFIX = re.compile(
    r"(?m)^\s*(?:cd|find|grep|unzip|python[0-9.]*|cat|ls|sed|awk|gsettings|dconf|"
    r"convert|magick|sudo|apt|bash|sh|xdotool|rm|curl|wget|echo|zip|wc|import)\b")


def main():
    runs = {"original_baseline": ROOT.parent / "osexpert-long-horizon-kimi-baseline-v1",
            "paired": ROOT}
    candidates, coverage = [], {}
    for label, folder in runs.items():
        summary = json.loads((folder / "summary.json").read_text())
        action_count = 0
        for row in summary["tasks"]:
            path = folder / row["task"] / "actions.jsonl"
            if not path.exists():
                continue
            for line in path.read_text().splitlines():
                action = json.loads(line)
                action_count += 1
                for node in ast.walk(ast.parse(action["command"])):
                    if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                        continue
                    values = [arg.value for arg in node.args if isinstance(arg, ast.Constant)]
                    kinds, typed = [], None
                    if node.func.attr in {"typewrite", "write"} and values and isinstance(values[0], str):
                        typed = values[0]
                        if re.search(r"\b(?:terminal|gnome-terminal|xterm)\b", typed.lower()):
                            kinds.append("terminal_keyword_in_typed_text")
                        if SHELL_PREFIX.search(typed):
                            kinds.append("shell_like_prefix_in_typed_text")
                    if (node.func.attr == "hotkey" and len(values) == len(node.args)
                            and {str(value).lower() for value in values} == {"ctrl", "alt", "t"}):
                        kinds.append("terminal_hotkey")
                    if kinds:
                        candidates.append({"run": label, "task": row["task"], "step": action["step"],
                                           "kinds": kinds, "typed_text": typed,
                                           "screenshot": action.get("screenshot"),
                                           "command_sha256": hashlib.sha256(action["command"].encode()).hexdigest()})
        coverage[label] = {"closed_records": len(summary["tasks"]), "desktop_actions_inspected": action_count}
    progress = json.loads((ROOT / "progress.json").read_text())
    result = {"generated_at": datetime.now(timezone.utc).isoformat(),
              "paired_complete": progress["state"] == "finished"
                                 and coverage["paired"]["closed_records"] == progress["total"],
              "scope": "Heuristic AST inspection of literal typed strings and Ctrl+Alt+T in closed episodes. "
                       "Candidates need screenshot review; ordinary document text can match and other "
                       "terminal entry methods can be missed. No policy violation or reference/host access "
                       "is inferred from a match or from its absence.",
              "policy_context": "The frozen student prompt forbids evaluator, reference-answer, host-file "
                                "and API access. The bridge accepts literal PyAutoGUI typing; this is "
                                "not an enforcement mechanism against a GUI-opened guest terminal.",
              "coverage": coverage, "candidates": candidates,
              "candidate_tasks": sorted({item["run"] + "/" + item["task"] for item in candidates})}
    (ROOT / "gui_terminal_input_audit.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"paired_complete": result["paired_complete"], "coverage": coverage,
                      "candidate_tasks": result["candidate_tasks"], "candidate_inputs": len(candidates)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
