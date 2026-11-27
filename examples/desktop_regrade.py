"""Diagnose frozen result artifacts with native metrics, without a VM or model."""
import argparse
import copy
import json
from pathlib import Path
import sys


def diagnostic_grade(task, cache, metrics, *, reference_as_result=False):
    evaluator = task["evaluator"]
    names = evaluator["func"]
    multiple = isinstance(names, list)
    names = names if multiple else [names]

    def get(field, index):
        value = evaluator.get(field)
        return value[index] if multiple and value is not None else value

    def resolve(spec):
        if spec is None:
            return None
        if spec["type"] == "rule":
            return spec["rules"]
        if spec["type"] in {"vm_file", "cloud_file", "gimp_config_file"}:
            if spec.get("multi"):
                return [str(cache / dest) for dest in spec["dest"]]
            return str(cache / spec["dest"])
        raise ValueError("Offline artifact resolver does not support " + spec["type"])

    results = []
    for index, name in enumerate(names):
        entry = {"function": name}
        try:
            metric = getattr(metrics, name)
            result = resolve(get("result", index))
            expected = resolve(get("expected", index))
            if reference_as_result:
                if not isinstance(expected, str) or not Path(expected).is_file():
                    entry["skipped"] = "No file reference for a reference-against-itself check"
                    results.append(entry)
                    continue
                result = expected
            options = copy.deepcopy(get("options", index) or {})
            arguments = [result] + ([expected] if expected is not None else [])
            entry["score"] = float(metric(*arguments, **options))
            if name == "compare_table" and "rules" in options:
                entry["rules"] = []
                for rule in options["rules"]:
                    rule_entry = {"rule": rule}
                    try:
                        rule_entry["score"] = float(metric(*arguments, **{**options, "rules": [rule]}))
                    except Exception as error:
                        rule_entry["error"] = f"{type(error).__name__}: {error}"
                    entry["rules"].append(rule_entry)
        except Exception as error:
            entry["error"] = f"{type(error).__name__}: {error}"
        results.append(entry)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--osworld-repo", type=Path, required=True)
    parser.add_argument("--task-root", type=Path, required=True)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--gold-selfcheck", action="store_true")
    args = parser.parse_args()
    sys.path.insert(0, str(args.osworld_repo))
    from desktop_env.evaluators import metrics

    report = {}
    for path in sorted(args.task_root.glob("*/*.json")):
        task = json.loads(path.read_text())
        if task.get("_preflight_errors"):
            continue
        name = path.relative_to(args.task_root).with_suffix("").as_posix()
        report[name] = diagnostic_grade(task, args.cache / task["id"], metrics,
                                        reference_as_result=args.gold_selfcheck)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2))
    for name, results in report.items():
        print(json.dumps({"task": name, "components": results}, ensure_ascii=False))


if __name__ == "__main__":
    main()
