"""Compare the original and lesson trajectories, native grading, and saved workbooks."""

import ast
import json
from pathlib import Path
import re
import sys

from openpyxl import load_workbook

from run import BASELINE, FROZEN_CACHE, RUN, TASK, WORKSPACE


def workbook_evidence(input_path, output_path):
    original = load_workbook(input_path)
    result = load_workbook(output_path)
    evidence = {}
    for name in original.sheetnames:
        before, after = original[name], result[name]
        before_values = {cell.coordinate: cell.value for row in before.rows for cell in row
                         if cell.value is not None}
        after_values = {cell.coordinate: cell.value for row in after.rows for cell in row
                        if cell.value is not None}
        changed = sorted(key for key in before_values.keys() | after_values.keys()
                         if before_values.get(key) != after_values.get(key))
        evidence[name] = {
            "changed_cell_contents": len(changed),
            "example_changes": [{"cell": key, "before": before_values.get(key),
                                 "after": after_values.get(key)} for key in changed[:5]],
            "hidden_rows": sorted(idx for idx, row in after.row_dimensions.items() if row.hidden),
            "autofilter": after.auto_filter.ref,
            "direct_red_cells": [cell.coordinate for row in after.rows for cell in row
                                 if cell.fill.patternType == "solid" and cell.fill.fgColor.type == "rgb"
                                 and cell.fill.fgColor.rgb[-6:].upper() == "FF0000"],
            "conditional_formats": [{"range": str(region.sqref), "type": rule.type, "formula": rule.formula}
                                    for region in after.conditional_formatting
                                    for rule in after.conditional_formatting[region]],
        }
    return evidence


def episode_evidence(directory, cache, task, metrics, diagnostic_grade):
    summary = json.loads((directory / "summary.json").read_text())
    evidence = {key: summary.get(key) for key in ("status", "score", "prediction", "steps", "seconds", "api")}
    trajectory_file = directory / "trajectory.json"
    if trajectory_file.is_file():
        trajectory = json.loads(trajectory_file.read_text())["extra_records"]["trajectory"]
        messages = [message for message in trajectory["messages"] if message.get("role") == "assistant"]
        evidence["turns_mentioning_condition_or_weekday"] = [
            index for index, message in enumerate(messages, 1)
            if re.search(r"conditional|weekday", (message.get("reasoning_content") or "") +
                         (message.get("content") or ""), re.IGNORECASE)
        ]
    actions_file = directory / "actions.jsonl"
    if actions_file.is_file():
        actions = [json.loads(line)["command"] for line in actions_file.read_text().splitlines() if line]
        evidence["done_called"] = "DONE" in actions
        evidence["maximum_drags_in_one_action"] = max((
            sum(isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr in {"dragTo", "dragRel"} for node in ast.walk(ast.parse(command)))
            for command in actions), default=0)
    input_path = next(cache.glob("*_Date_Budget_Variance_HideNA.xlsx"))
    output_path = cache / task["evaluator"]["result"]["dest"]
    if output_path.is_file():
        evidence["workbook"] = workbook_evidence(input_path, output_path)
        evidence["native_diagnostic"] = diagnostic_grade(task, cache, metrics)
    return evidence


def main():
    protocol = json.loads((RUN / "protocol.json").read_text())
    sys.path[:0] = [str(WORKSPACE / "OpenVLHarness"), protocol["osworld_repo"]]
    from desktop_env.evaluators import metrics
    from examples.desktop_regrade import diagnostic_grade

    task = json.loads((RUN / "tasks" / f"{TASK}.json").read_text())
    report = {"original": episode_evidence(BASELINE / TASK, FROZEN_CACHE / task["id"],
                                           task, metrics, diagnostic_grade)}
    if (RUN / "episode" / TASK / "summary.json").exists():
        report["with_lesson"] = episode_evidence(RUN / "episode" / TASK, RUN / "cache" / task["id"],
                                                 task, metrics, diagnostic_grade)
    (RUN / "comparison.json").write_text(json.dumps(report, indent=2, ensure_ascii=False, default=str) + "\n")


if __name__ == "__main__":
    main()
