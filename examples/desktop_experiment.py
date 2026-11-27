"""Run a frozen, interleaved control-versus-evolved desktop experiment."""
import argparse
import copy
from datetime import datetime, timezone
import getpass
import hashlib
import io
import json
import logging
import os
from pathlib import Path
import random
import shutil
import subprocess
import sys
import time

from PIL import Image

from examples.desktop_eval import evaluate_components
from examples.desktop_evolve import lesson_prompt, retrieve_lessons
from examples.osworld import (DesktopCapability, MeasuredTransport, SYSTEM_PROMPT,
                             build_desktop_agent, image_url, wait_for_desktop)
from examples.osexpert import asset_references


# These native metrics have independently reproduced input/reference defects.
# Keep executing all released tasks, but separate them in the comparison report.
AUDIT_EXCLUSIONS = {
    "libreoffice_calc/libreoffice_calc_T2": "sheet_print requires absent CSV artifacts",
    "libreoffice_calc/libreoffice_calc_T6": "gold chart is discarded by native openpyxl reader",
    "libreoffice_calc/libreoffice_calc_T9": "sheet_print requires absent CSV artifacts",
    "libreoffice_writer/libreoffice_writer_T3": "find_default_font receives DOCX instead of registry XML",
    "libreoffice_writer/libreoffice_writer_T5": "DOCX passed to ODF loader; gold fails its own checks",
}


class ObservedTransport(MeasuredTransport):
    """Record truncation evidence without saving response bodies or reasoning text."""
    def __call__(self, payload):
        response = super().__call__(payload)
        choices = response.get("choices", []) if isinstance(response, dict) else []
        first = choices[0] if choices and isinstance(choices[0], dict) else {}
        message = first.get("message") or {}
        self.log({"event": "model_response", "request": self.requests,
            "finish_reason": first.get("finish_reason"),
            "content_characters": len(message.get("content") or ""),
            "tool_calls": len(message.get("tool_calls") or []),
            "usage": response.get("usage") if isinstance(response, dict) else None})
        return response


def atomic_json(path, value):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2))
    temporary.replace(path)


def schedule_tasks(names, seed=20261023):
    """Randomize tasks and alternate/randomize arm order to limit load confounding."""
    rng = random.Random(seed)
    names = list(names)
    rng.shuffle(names)
    schedule = []
    for name in names:
        arms = ["control", "evolved"]
        rng.shuffle(arms)
        schedule.extend((arm, name) for arm in arms)
    return schedule


def compare_records(records, task_names, development_tasks, blocked_tasks=()):
    by_arm = {arm: {row["original_task"]: row for row in records if row["variant"] == arm}
              for arm in ("control", "evolved")}

    def valid(row):
        return row is not None and row.get("status") in {"completed", "budget_exhausted"} and row.get("score") is not None

    result = {}
    for fold, selected in {"all_released": task_names,
        "audited": [name for name in task_names if name not in AUDIT_EXCLUSIONS],
        "development": [name for name in task_names if name in development_tasks and name not in AUDIT_EXCLUSIONS],
        "transfer": [name for name in task_names if name not in development_tasks and name not in AUDIT_EXCLUSIONS]}.items():
        metrics = {"defined_tasks": len(selected),
                   "eligible_tasks": len([name for name in selected if name not in blocked_tasks])}
        for arm, rows in by_arm.items():
            attempted = [rows[name] for name in selected if name in rows]
            scored = [row for row in attempted if valid(row)]
            metrics[arm] = {"processed": len(attempted), "valid": len(scored),
                "passed": sum(row["score"] == 1 for row in scored),
                "success_rate": sum(row["score"] == 1 for row in scored) / len(scored) if scored else None,
                "wall_seconds": sum(row.get("seconds", 0) for row in attempted),
                "infrastructure_errors": sum(row["status"] in {"inference_error", "setup_or_evaluation_error"} for row in attempted)}
        paired = [name for name in selected if valid(by_arm["control"].get(name)) and valid(by_arm["evolved"].get(name))]
        wins = [name for name in paired if by_arm["control"][name]["score"] != 1 and by_arm["evolved"][name]["score"] == 1]
        regressions = [name for name in paired if by_arm["control"][name]["score"] == 1 and by_arm["evolved"][name]["score"] != 1]
        metrics["paired"] = {"valid_pairs": len(paired), "wins": wins, "regressions": regressions,
            "net_successes": len(wins) - len(regressions),
            "control_passed": sum(by_arm["control"][name]["score"] == 1 for name in paired),
            "evolved_passed": sum(by_arm["evolved"][name]["score"] == 1 for name in paired)}
        result[fold] = metrics
    return result


def run_task(env, task, name, arm, args, key, library, directory, *, transport_factory=None):
    started = time.monotonic()
    record = {"task": f"{arm}/{name}", "original_task": name, "variant": arm,
        "fold": "development" if name in library["development_tasks"] else "transfer",
        "audit_exclusion": AUDIT_EXCLUSIONS.get(name), "instruction": task["instruction"], "score": None}
    directory.mkdir(parents=True)
    if task.get("_preflight_errors"):
        record.update(status="blocked_preflight", errors=task["_preflight_errors"], seconds=0)
        return record
    try:
        setup_started = time.monotonic()
        obs = wait_for_desktop(env, env.reset(task_config=copy.deepcopy(task)))
        record["setup_seconds"] = round(time.monotonic() - setup_started, 4)
        (directory / "0000.png").write_bytes(obs["screenshot"])
        grading_overrides = None
        if getattr(args, "repair_known_graders", False):
            from examples.desktop_grading_repairs import (
                GradingEvidenceError, metric_repairs, reference_contract_failures)
            functions = env.evaluator["func"]
            native = dict(zip(functions, env.metric)) if isinstance(functions, list) else {functions: env.metric}
            failures = reference_contract_failures(task, env.cache_dir, native)
            if failures:
                record["grading_reference_failures"] = failures
                raise GradingEvidenceError("Published reference fails its own native metrics: " + str(failures))
            grading_overrides = metric_repairs(name, native, directory / "grading_repair_references",
                                               task=task, cache=env.cache_dir)
            record["grading_mode"] = "osexpert-goal-compat-v2"
            record["grading_repairs"] = list(grading_overrides)
        deadline = time.monotonic() + args.task_timeout if args.task_timeout else None
        desktop = DesktopCapability(env, directory, max_steps=args.max_steps, pause=2, deadline=deadline)
        lessons = retrieve_lessons(library, name) if arm == "evolved" else []
        prompt = SYSTEM_PROMPT + (lesson_prompt(lessons) if lessons else "")
        record["lesson_ids"] = [lesson["id"] for lesson in lessons]
        record["system_prompt_sha256"] = hashlib.sha256(prompt.encode()).hexdigest()
        (directory / "agent_policy.json").write_text(json.dumps({"lesson_ids": record["lesson_ids"],
                                                               "system_prompt": prompt}, indent=2))
        max_iterations = getattr(args, "max_iterations", 75)
        agent = build_desktop_agent({"alias": "kimi-k3", "base": args.base_url,
            "key": key, "max_tokens": 4096, "timeout": 180,
            "retry": getattr(args, "api_retries", 5)}, desktop,
            max_iterations=max_iterations, system_prompt=prompt)
        if getattr(args, "strict_turn_limit", False):
            agent.adapter.profile = {**agent.adapter.profile, "extra_final_request": False}
        transport = (transport_factory or ObservedTransport)(agent.adapter, directory, deadline)
        agent.adapter.requester = transport
        width, height = Image.open(io.BytesIO(obs["screenshot"])).size
        budget = (f"Action budget: {args.max_steps}." if args.max_steps is not None else
                  f"Model turn budget: {max_iterations}. No separate desktop-step limit.")
        result = agent.generate([
            {"type": "image", "value": image_url(obs["screenshot"])},
            {"type": "text", "value": f"Task: {task['instruction']}\nDesktop: {width}x{height} pixels. {budget}"},
        ], task_id=name)
        (directory / "trajectory.json").write_text(json.dumps(result, indent=2))
        record.update(prediction=result["prediction"], steps=len(desktop.steps),
            usage=result["extra_records"].get("usage", {}),
            agent_error=result["extra_records"]["trajectory"].get("error"), api=transport.summary(),
            desktop_seconds=round(sum(step["step_seconds"] for step in desktop.steps), 4))
        record["status"] = "inference_error" if record["agent_error"] else "completed"
        if record["agent_error"] and any(word in record["agent_error"] for word in
            ["budget exhausted", "Reached max_iterations"]):
            record["status"] = "budget_exhausted"
        grading_started = time.monotonic()
        record["score"] = evaluate_components(env, directory, metric_overrides=grading_overrides,
                                               strict_errors=grading_overrides is not None)
        record["grading_seconds"] = round(time.monotonic() - grading_started, 4)
        (directory / "result.txt").write_text(str(record["score"]))
    except Exception as error:
        record["status"] = "setup_or_evaluation_error"
        record["error"] = f"{type(error).__name__}: {error}".replace(key, "[REDACTED]")
    record["seconds"] = round(time.monotonic() - started, 2)
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--osworld-repo", type=Path, required=True)
    parser.add_argument("--vm", type=Path, required=True)
    parser.add_argument("--prepared", type=Path, required=True)
    parser.add_argument("--library", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--base-url", default="https://api-staging.flashflame.ai/v1")
    parser.add_argument("--task-timeout", type=float, default=900)
    parser.add_argument("--max-steps", type=int, default=50)
    parser.add_argument("--prompt-key", action="store_true")
    args = parser.parse_args()
    if args.task_timeout <= 0 or args.max_steps <= 0:
        parser.error("Budgets must be positive")
    key = os.environ.get("FLASHFLAME_API_KEY")
    if not key and args.prompt_key:
        key = getpass.getpass("API key (hidden): ")
    if not key:
        parser.error("Set FLASHFLAME_API_KEY or use --prompt-key")
    args.output_dir.mkdir(parents=True, exist_ok=False)
    library_bytes = args.library.read_bytes()
    library = json.loads(library_bytes)
    (args.output_dir / "library.json").write_bytes(library_bytes)
    names = json.loads((args.prepared / "task_list.json").read_text())
    tasks = {name: json.loads((args.prepared / "tasks" / (name + ".json")).read_text()) for name in names}
    blocked_tasks = [name for name, task in tasks.items() if task.get("_preflight_errors")]
    if not set(library["development_tasks"]).issubset(names):
        parser.error("Library development tasks do not belong to this benchmark")
    corrections = []
    # Minimal upstream setup-path correction, applied to both arms; content unchanged.
    for name, task in tasks.items():
        if name == "libreoffice_writer/libreoffice_writer_T7":
            downloads = [item for step in task["config"] if step["type"] == "download"
                         for item in step["parameters"]["files"]]
            for item in downloads:
                original = item["path"]
                if original == "/home/user/presentation_instruction_2023_Feb.docx":
                    item["path"] = "/home/user/Desktop/presentation_instruction_2023_Feb.docx"
                    corrections.append({"task": name, "before": original, "after": item["path"]})
    schedule = schedule_tasks(names)
    definitions = args.output_dir / "task_definitions"
    for name, task in tasks.items():
        destination = definitions / (name + ".json")
        destination.parent.mkdir(parents=True, exist_ok=True)
        atomic_json(destination, task)
    for arm in ("control", "evolved"):
        for name, task in tasks.items():
            target = args.output_dir / "cache" / arm / task["id"]
            target.mkdir(parents=True)
            for asset in asset_references(task):
                shutil.copyfile(args.prepared / "cache" / task["id"] / asset["cache_name"], target / asset["cache_name"])
    preflight = json.loads((args.prepared / "preflight.json").read_text())
    preflight["tasks"] = [{**row, "name": f"{arm}/{row['name']}"} for arm in ("control", "evolved") for row in preflight["tasks"]]
    atomic_json(args.output_dir / "preflight.json", preflight)
    report = {"model": "kimi-k3", "benchmark": "OSExpert-Eval/Long-Horizon paired self-evolve v1",
        "created_at": datetime.now(timezone.utc).isoformat(), "task_names": [f"{arm}/{name}" for arm, name in schedule],
        "tasks": [], "library_sha256": hashlib.sha256(library_bytes).hexdigest(),
        "development_tasks": library["development_tasks"], "audit_exclusions": AUDIT_EXCLUSIONS,
        "setup_corrections": corrections, "grading": "native_metrics_scalar_null_compatibility",
        "settings": {"max_steps": args.max_steps, "max_tokens": 4096, "max_iterations": 75,
                     "task_timeout": args.task_timeout, "api_retries": 5, "pause": 2},
        "code_sha256": {name: hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()
                        for name in ["desktop_experiment.py", "desktop_eval.py", "desktop_evolve.py", "osworld.py"]},
        "osworld_commit": subprocess.check_output(["git", "-C", str(args.osworld_repo), "rev-parse", "HEAD"], text=True).strip(),
        "task_source_commit": preflight["osexpert_commit"]}
    report["task_config_sha256"] = {name: hashlib.sha256(
        (definitions / (name + ".json")).read_bytes()).hexdigest() for name in names}
    atomic_json(args.output_dir / "run_manifest.json", report)
    logging.basicConfig(filename=str(args.output_dir / "environment.log"), level=logging.INFO)

    def checkpoint(current=None, state="running"):
        atomic_json(args.output_dir / "summary.json", report)
        atomic_json(args.output_dir / "comparison.json", compare_records(
            report["tasks"], names, library["development_tasks"], blocked_tasks))
        atomic_json(args.output_dir / "progress.json", {"state": state, "current_task": current,
                    "finished": len(report["tasks"]), "total": len(schedule)})

    sys.path.insert(0, str(args.osworld_repo))
    from desktop_env.desktop_env import DesktopEnv
    env = None
    try:
        env = DesktopEnv(provider_name="docker", path_to_vm=str(args.vm.resolve()),
            action_space="pyautogui", headless=True, require_a11y_tree=False,
            cache_dir=str(args.output_dir / "cache" / "control"), client_password="password")
        for arm, name in schedule:
            checkpoint(f"{arm}/{name}")
            print(json.dumps({"event": "task_start", "variant": arm, "task": name}), flush=True)
            # reset() derives the per-task cache from this configured root.
            env.cache_dir_base = str(args.output_dir / "cache" / arm)
            record = run_task(env, tasks[name], name, arm, args, key, library, args.output_dir / arm / name)
            report["tasks"].append(record)
            atomic_json(args.output_dir / arm / name / "summary.json", record)
            checkpoint()
            print(json.dumps({"event": "task_complete", **record}), flush=True)
    finally:
        if env is not None:
            env.close()
        checkpoint(state="finished" if len(report["tasks"]) == len(schedule) else "interrupted")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
