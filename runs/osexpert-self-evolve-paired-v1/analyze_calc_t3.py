"""Check closed Calc T3 saved files against source data and unchanged native rules."""
from collections import Counter, defaultdict
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.utils.cell import range_boundaries
from desktop_env.evaluators.metrics.table import compare_table

ROOT = Path(__file__).resolve().parent
TASK = "libreoffice_calc/libreoffice_calc_T3"
CACHE_NAME = "osexpert_libreoffice_calc_libreoffice_calc_T3"


def cell_values(sheet):
    if sheet is None:
        return {}
    return {cell.coordinate: round(cell.value, 4) if isinstance(cell.value, float) else cell.value
            for cell in sheet._cells.values() if cell.value is not None}


def differences(expected, actual):
    mismatch = [{"cell": coordinate, "expected": expected.get(coordinate), "actual": actual.get(coordinate)}
                for coordinate in sorted(set(expected) | set(actual))
                if expected.get(coordinate) != actual.get(coordinate)]
    return {"mismatch_count": len(mismatch), "examples": mismatch[:20]}


def pivot_records(sheet, totals):
    if sheet is None:
        return []
    records = []
    for pivot in sheet._pivots:
        fields = [field.name for field in pivot.cache.cacheFields]
        field_name = lambda index: fields[index] if 0 <= index < len(fields) else f"index:{index}"
        source = pivot.cache.cacheSource.worksheetSource
        column_names = [field_name(field.x) for field in pivot.colFields or []]
        data_fields = [{"field": field_name(field.fld), "aggregation": field.subtotal,
                        "name": field.name} for field in pivot.dataFields or []]
        left, top, right, bottom = range_boundaries(pivot.location.ref)
        cells = [cell for row in sheet.iter_rows(min_row=top, max_row=bottom,
                                                min_col=left, max_col=right) for cell in row]
        checks = []
        for promotion, expected in sorted(totals.items()):
            matches = []
            for cell in cells:
                if cell.value != promotion:
                    continue
                below = sheet.cell(cell.row + 1, cell.column)
                correct = (isinstance(below.value, (int, float))
                           and abs(Decimal(str(below.value)) - expected) <= Decimal("0.0001"))
                matches.append({"header_cell": cell.coordinate, "value_cell": below.coordinate,
                                "value": below.value, "matches_expected": correct})
            checks.append({"promotion": promotion, "expected_revenue": str(expected),
                           "observed_columns": matches,
                           "correct_value_below_promotion_header": any(item["matches_expected"] for item in matches)})
        total = sum(totals.values())
        records.append({"name": pivot.name, "location": pivot.location.ref,
                        "source": {"sheet": source.sheet, "ref": source.ref} if source is not None else None,
                        "column_fields": column_names,
                        "row_fields": [field_name(field.x) for field in pivot.rowFields or []],
                        "data_fields": data_fields, "revenue_checks": checks,
                        "promotion_columns_and_revenue_sum": column_names == ["Promotion"]
                            and any(item["field"] == "Revenue" and item["aggregation"] == "sum"
                                    for item in data_fields),
                        "all_promotion_values_match_source": all(item["correct_value_below_promotion_header"]
                                                                  for item in checks),
                        "grand_total_value_seen_optional": any(isinstance(cell.value, (int, float))
                            and abs(Decimal(str(cell.value)) - total) <= Decimal("0.0001") for cell in cells)})
    return records


def native_probe(result, gold, **options):
    try:
        return {"score": compare_table(str(result), str(gold), **options), "error": None}
    except Exception as error:
        return {"score": None, "error": f"{type(error).__name__}: {error}"}


def main():
    summary = json.loads((ROOT / "summary.json").read_text())
    definition = json.loads((ROOT / "task_definitions" / (TASK + ".json")).read_text())
    cache = ROOT / "cache/evolved" / CACHE_NAME
    original_path = next(cache.glob("*_EntireSummerSales.xlsx"))
    gold_path = cache / "libreoffice_calcT3.xlsx"
    original = load_workbook(original_path, data_only=True)
    source_values = cell_values(original["Sheet1"])
    headers = [cell.value for cell in original["Sheet1"][1]]
    promotion, revenue = headers.index("Promotion"), headers.index("Revenue")
    totals = defaultdict(Decimal)
    for row in original["Sheet1"].iter_rows(min_row=2, values_only=True):
        if row[revenue] is not None:
            totals[str(row[promotion])] += Decimal(str(row[revenue]))
    arms = {}
    for row in summary["tasks"]:
        if row["original_task"] != TASK:
            continue
        arm = row["variant"]
        path = ROOT / "cache" / arm / CACHE_NAME / "EntireSummerSales.xlsx"
        book = load_workbook(path, data_only=True)
        sheet1 = cell_values(book["Sheet1"] if "Sheet1" in book else None)
        sheet3 = cell_values(book["Sheet3"] if "Sheet3" in book else None)
        pivots = pivot_records(book["Sheet2"] if "Sheet2" in book else None, totals)
        native_rules = [{"rule": rule, **native_probe(path, gold_path, rules=[rule])}
                        for rule in definition["evaluator"]["options"]["rules"]]
        whole = native_probe(path, gold_path, **definition["evaluator"]["options"])
        if row.get("score") is not None:
            assert whole["error"] is None and whole["score"] == row["score"], "Native reproduction differs from recorded score"
        folder = ROOT / row["task"]
        action_path = folder / "actions.jsonl"
        actions = [json.loads(line) for line in action_path.read_text().splitlines()] if action_path.exists() else []
        events = [json.loads(line) for line in (folder / "api_requests.jsonl").read_text().splitlines()]
        requests = {event["request"]: event for event in events if event["event"] == "model_request"}
        history = json.loads((folder / "trajectory.json").read_text())["extra_records"]["trajectory"]["chat_history"]
        arms[arm] = {
            "summary": row, "path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "sheet_order": book.sheetnames,
            "sheet3_immediately_after_sheet1": all(name in book for name in ("Sheet1", "Sheet3"))
                and book.sheetnames.index("Sheet3") == book.sheetnames.index("Sheet1") + 1,
            "sheet1_vs_original": differences(source_values, sheet1),
            "sheet3_vs_original": differences(source_values, sheet3),
            "sheet3_vs_sheet1": differences(sheet1, sheet3),
            "pivot_tables": pivots, "native_rule_scores": native_rules,
            "native_whole_score_reproduced": whole["score"],
            "native_whole_error_reproduced": whole["error"],
            "literal_done_called": any(action["command"] == "DONE" for action in actions),
            "literal_fail_called": any(action["command"] == "FAIL" for action in actions),
            "http_status_counts": dict(Counter(str(event.get("status_code", "transport_error"))
                                               for event in events if event["event"] == "api_attempt")),
            "failed_tool_responses": [response for turn in history for response in turn["tool_responses"]
                                      if response.get("ok") is False],
            "length_responses_without_action": [
                {"request": event["request"], "seconds": requests[event["request"]]["seconds"],
                 "usage": event.get("usage", {})} for event in events if event["event"] == "model_response"
                and event.get("finish_reason") == "length" and not event.get("tool_calls")],
        }
        book.close()
    original.close()
    output = {"generated_at": datetime.now(timezone.utc).isoformat(), "task": TASK,
              "pair_complete": len(arms) == 2,
              "scope": "Only closed saved episodes. Native scores unchanged; independent cell values, "
                       "pivot fields/cached totals and sheet adjacency checked. Values rounded to4decimals; "
                       "styles and complete visual layout are not certified. No model/VM/network calls.",
              "source_path": str(original_path), "source_sha256": hashlib.sha256(original_path.read_bytes()).hexdigest(),
              "expected_revenue_by_promotion": {key: str(value) for key, value in sorted(totals.items())},
              "expected_total_revenue": str(sum(totals.values())), "arms": arms}
    (ROOT / "calc_t3_pair_verification.json").write_text(json.dumps(output, ensure_ascii=False, indent=2, default=str) + "\n")
    print(json.dumps({"pair_complete": output["pair_complete"], "arms": {
        arm: {"score": item["summary"]["score"], "status": item["summary"]["status"],
              "sheet_order": item["sheet_order"], "sheet3_adjacent": item["sheet3_immediately_after_sheet1"],
              "sheet1_source_mismatches": item["sheet1_vs_original"]["mismatch_count"],
              "sheet3_source_mismatches": item["sheet3_vs_original"]["mismatch_count"],
              "pivot_group_values_match": any(pivot["promotion_columns_and_revenue_sum"]
                                              and pivot["all_promotion_values_match_source"]
                                              for pivot in item["pivot_tables"]),
              "native_rules": [rule["score"] for rule in item["native_rule_scores"]]}
        for arm, item in arms.items()}}, ensure_ascii=False))


if __name__ == "__main__":
    main()
