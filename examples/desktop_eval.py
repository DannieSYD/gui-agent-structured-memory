"""Preserve native OSWorld metrics while handling per-metric null expectations."""
import copy
import json
from pathlib import Path


def evaluate_components(env, output_dir, *, metric_overrides=None, strict_errors=False):
    """Evaluate each native metric, recording diagnostic results outside agent memory.

    OSWorld's list evaluator calls null expected getters unconditionally. Running
    the same metric through its scalar path implements the documented null case
    without replacing a metric, reference, options, or conjunction rule.
    """
    original = {key: getattr(env, key) for key in
                ("evaluator", "metric", "result_getter", "expected_getter", "metric_options")}
    evaluator = original["evaluator"]
    metric_overrides = metric_overrides or {}
    functions = evaluator["func"]
    if not isinstance(functions, list):
        try:
            env.metric = metric_overrides.get(functions, original["metric"])
            score = env.evaluate()
        finally:
            env.metric = original["metric"]
        records = [{"function": functions, "score": float(score)}]
    else:
        records = []
        try:
            for index, name in enumerate(functions):
                scalar = copy.deepcopy(evaluator)
                scalar["func"] = name
                # Apply the original save/window postconfig once, before reading results.
                if index:
                    scalar["postconfig"] = []
                for field in ("result", "expected", "options"):
                    if field in scalar:
                        value = scalar[field][index]
                        if value is None:
                            scalar.pop(field)
                        else:
                            scalar[field] = value
                env.evaluator = scalar
                for field in ("metric", "result_getter", "expected_getter", "metric_options"):
                    value = original[field]
                    setattr(env, field, value[index] if isinstance(value, list) else value)
                if name in metric_overrides:
                    env.metric = metric_overrides[name]
                try:
                    record = {"function": name, "score": float(env.evaluate())}
                    if name in metric_overrides:
                        record["repair"] = getattr(env.metric, "grading_repair_id", "explicit_metric_override")
                    records.append(record)
                except Exception as error:
                    records.append({"function": name,
                                    "error": f"{type(error).__name__}: {error}"})
        finally:
            for field, value in original.items():
                setattr(env, field, value)
        scores = [record["score"] for record in records if "score" in record]
        conjunction = evaluator.get("conj", "and")
        if strict_errors and len(scores) != len(records):
            Path(output_dir, "grading_components.json").write_text(json.dumps(records, indent=2))
            raise RuntimeError("Grading evidence error: " + str(next(
                record["error"] for record in records if "error" in record)))
        if conjunction == "and" and 0.0 in scores:
            score = 0.0
        elif conjunction == "or" and 1.0 in scores:
            score = 1.0
        elif len(scores) != len(records):
            Path(output_dir, "grading_components.json").write_text(json.dumps(records, indent=2))
            raise RuntimeError("Native metric failed: " + str(next(
                record["error"] for record in records if "error" in record)))
        else:
            score = sum(scores) / len(scores) if conjunction == "and" else max(scores)
    Path(output_dir, "grading_components.json").write_text(json.dumps(records, indent=2))
    return float(score)
