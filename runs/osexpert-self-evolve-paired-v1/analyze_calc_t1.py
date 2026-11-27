"""Inspect saved Calc T1 files and closed episodes, without model or VM calls."""
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re

from openpyxl import load_workbook
from desktop_env.evaluators.metrics.table import compare_table

ROOT = Path(__file__).resolve().parent
TASK = "libreoffice_calc/libreoffice_calc_T1"


def inspect(arm, row, definition):
    cache = ROOT / "cache" / arm / "osexpert_libreoffice_calc_libreoffice_calc_T1"
    paths = {
        "input": next(cache.glob("*_Quarterly_Product_Sales_by_Zone.xlsx")),
        "result": cache / "Quarterly_Product_Sales_by_Zone.xlsx",
        "gold": cache / "Quarterly_Product_Sales_by_Zone_gold.xlsx",
    }
    formula = {key: load_workbook(path) for key, path in paths.items()}
    values = {key: load_workbook(path, data_only=True) for key, path in paths.items()}
    source, result, gold = (formula[key].worksheets[0] for key in ("input", "result", "gold"))
    result_values, gold_values = (values[key].worksheets[0] for key in ("result", "gold"))
    added, modified, mismatches = [], [], []
    for row_index in range(1, max(source.max_row, result.max_row, gold.max_row) + 1):
        for column in range(1, max(source.max_column, result.max_column, gold.max_column) + 1):
            original, candidate, target = (sheet.cell(row_index, column)
                                           for sheet in (source, result, gold))
            observed = result_values.cell(row_index, column).value
            expected = gold_values.cell(row_index, column).value
            item = {"cell": original.coordinate, "input": original.value,
                    "result_formula": candidate.value, "result_value": observed,
                    "gold_formula": target.value, "gold_value": expected}
            if original.value is None and candidate.value is not None:
                match = re.fullmatch(r"=SUM\(([A-Z]+\d+):([A-Z]+\d+)\)", str(candidate.value))
                independent_sum = None
                if match:
                    independent_sum = sum(cell.value for cells in result_values[
                        match.group(1) + ":" + match.group(2)] for cell in cells
                        if isinstance(cell.value, (int, float)))
                item.update(independent_sum=independent_sum,
                            formula_sum_matches_cached_value=match is not None and independent_sum == observed)
                added.append(item)
            elif original.value != candidate.value:
                modified.append(item)
            if observed != expected:
                mismatches.append(item)
    folder = ROOT / row["task"]
    actions = [json.loads(line) for line in (folder / "actions.jsonl").read_text().splitlines()]
    events = [json.loads(line) for line in (folder / "api_requests.jsonl").read_text().splitlines()]
    history = json.loads((folder / "trajectory.json").read_text())["extra_records"]["trajectory"]["chat_history"]
    failures = [response for turn in history for response in turn["tool_responses"]
                if response.get("ok") is False]
    native = [{"rule": rule, "score": compare_table(str(paths["result"]), str(paths["gold"]), rules=[rule])}
              for rule in definition["evaluator"]["options"]["rules"]]
    output = {
        "task": row["task"], "score": row["score"], "status": row["status"],
        "seconds": row["seconds"], "steps": row["steps"], "api": row["api"],
        "desktop_seconds": row["desktop_seconds"], "usage": row["usage"],
        "paths": {key: str(path) for key, path in paths.items()},
        "sha256": {key: hashlib.sha256(path.read_bytes()).hexdigest() for key, path in paths.items()},
        "native_rules": native,
        "zoom": {key: book.worksheets[0].sheet_view.zoomScale for key, book in formula.items()},
        "added_cells": added, "modified_existing_cells": modified,
        "value_mismatches_to_gold": mismatches,
        "all_added_sum_formulae_verified": bool(added) and all(
            item["formula_sum_matches_cached_value"] for item in added),
        "literal_done_called": any(action["command"] == "DONE" for action in actions),
        "literal_fail_called": any(action["command"] == "FAIL" for action in actions),
        "failed_tool_calls": failures,
        "http_status_counts": dict(Counter(str(event.get("status_code", "transport_error"))
                                           for event in events if event["event"] == "api_attempt")),
        "length_responses_without_action": sum(event["event"] == "model_response"
                                                and event.get("finish_reason") == "length"
                                                and not event.get("tool_calls") for event in events),
    }
    for book in list(formula.values()) + list(values.values()):
        book.close()
    return output


if __name__ == "__main__":
    summary = json.loads((ROOT / "summary.json").read_text())
    definition = json.loads((ROOT / "task_definitions" / (TASK + ".json")).read_text())
    rows = {row["variant"]: row for row in summary["tasks"] if row["original_task"] == TASK}
    arms = {arm: inspect(arm, row, definition) for arm, row in rows.items()}
    result = {"generated_at": datetime.now(timezone.utc).isoformat(), "task": TASK,
              "pair_complete": len(arms) == 2,
              "scope": "Saved files only; original native rules reproduced individually. "
                       "Formula sums independently checked against saved source cells. "
                       "No score, scope, model prompt or running episode is changed.",
              "arms": arms}
    if len(arms) == 2:
        control, evolved = (arms[arm] for arm in ("control", "evolved"))
        valid = all(item["status"] in {"completed", "budget_exhausted"}
                    and item["score"] is not None for item in arms.values())
        result["pair"] = {"both_valid": valid,
                          "control_score": control["score"], "evolved_score": evolved["score"],
                          "new_pass": valid and evolved["score"] == 1 and control["score"] != 1,
                          "regression": valid and control["score"] == 1 and evolved["score"] != 1,
                          "evolved_minus_control_seconds": evolved["seconds"] - control["seconds"]}
    (ROOT / "calc_t1_pair_verification.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"pair_complete": result["pair_complete"], "pair": result.get("pair"),
                      "arms": {arm: {"score": item["score"], "status": item["status"],
                                      "added_totals": len(item["added_cells"]),
                                      "all_added_sum_formulae_verified": item["all_added_sum_formulae_verified"],
                                      "modified_existing_cells": len(item["modified_existing_cells"]),
                                      "gold_value_mismatches": len(item["value_mismatches_to_gold"]),
                                      "native_rules": item["native_rules"], "zoom": item["zoom"]}
                               for arm, item in arms.items()}}, ensure_ascii=False))
