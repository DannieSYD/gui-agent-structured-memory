"""Re-evaluate infrastructure failures in a new, isolated baseline run."""
import argparse
import copy
from datetime import datetime, timezone
import getpass
import hashlib
import json
import logging
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

from examples.desktop_experiment import atomic_json, run_task
from examples.desktop_rate_limit import PacedTransport, ProjectPacer
from examples.osexpert import asset_references, exported_names, preflight_errors


INFRA_STATUSES = {"inference_error", "setup_or_evaluation_error", "blocked_preflight"}
SETTINGS = {"max_steps": 50, "max_iterations": 75, "max_tokens": 4096,
            "task_timeout": 900, "api_retries": 5, "pause": 2}


def recovery_names(summary):
    return [row["task"] for row in summary["tasks"]
            if row["status"] in INFRA_STATUSES and row.get("score") != 1]


def prepare_task(task, metrics, *, synchronous_cleanup=False, repair_missing_graders=False):
    task = copy.deepcopy(task)
    changes = []
    if synchronous_cleanup:
        for index, step in enumerate(task.get("config", [])):
            command = step.get("parameters", {}).get("command")
            if step["type"] == "launch" and command == [
                "bash", "-c", "rm -rf /home/user/Downloads/*  && rm -rf /home/user/Desktop/*"
            ]:
                step["type"] = "execute"
                changes.append({"field": f"config[{index}].type", "before": "launch", "after": "execute",
                                "reason": "wait for cleanup before uploading task inputs"})
    if task["id"] == "osexpert_libreoffice_writer_libreoffice_writer_T7":
        for step in task.get("config", []):
            if step["type"] != "download":
                continue
            for item in step["parameters"]["files"]:
                if item["path"] == "/home/user/presentation_instruction_2023_Feb.docx":
                    before = item["path"]
                    item["path"] = "/home/user/Desktop/presentation_instruction_2023_Feb.docx"
                    changes.append({"field": "download.path", "before": before, "after": item["path"]})
    if repair_missing_graders:
        from examples.desktop_missing_graders import MISSING_METRICS, repair_export_path
        changes.extend(repair_export_path(task))
        metrics = set(metrics) | MISSING_METRICS
    task["_preflight_errors"] = preflight_errors(task, metrics)
    return task, changes


def metrics_for(records):
    valid = [row for row in records if row["status"] in {"completed", "budget_exhausted"}
             and row.get("score") is not None]
    return {"processed": len(records), "valid": len(valid),
            "passed": sum(row["score"] == 1 for row in valid),
            "infrastructure_errors": sum(row["status"] in INFRA_STATUSES - {"blocked_preflight"} for row in records),
            "missing_graders": sum(row["status"] == "blocked_preflight" for row in records)}


def validate_readiness(report, key, interval, *, now=None):
    now = time.time() if now is None else now
    if (not report.get("ready") or report.get("model") != "kimi-k3"
            or report.get("base_url") != "https://api-staging.flashflame.ai/v1"):
        raise ValueError("Representative quota readiness has not passed")
    if report.get("credential_fingerprint") != hashlib.sha256(key.encode()).hexdigest():
        raise ValueError("Readiness report belongs to a different credential")
    if not 0 <= now - report.get("validated_at_epoch", 0) <= 300:
        raise ValueError("Readiness is older than five minutes; revalidate before starting a batch")
    if interval < report.get("validated_min_interval_seconds", float("inf")):
        raise ValueError("Requested pacing is faster than the validated policy")
    if report.get("max_tokens") != SETTINGS["max_tokens"] or report.get("largest_prompt_tokens", 0) < 90000:
        raise ValueError("Readiness did not cover full output budget and long screenshot history")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--prepared", type=Path, required=True)
    parser.add_argument("--osworld-repo", type=Path, required=True)
    parser.add_argument("--vm", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--runnable-only", action="store_true")
    parser.add_argument("--tasks", nargs="+", help="Restrict recovery to these original infrastructure-failure task IDs")
    parser.add_argument("--repair-known-graders", action="store_true",
                        help="Opt in to separately reported goal-aligned repairs and gold-reference checks")
    parser.add_argument("--min-request-interval", type=float)
    parser.add_argument("--readiness-report", type=Path)
    parser.add_argument("--prompt-key", action="store_true")
    args = parser.parse_args()
    key = os.environ.get("FLASHFLAME_API_KEY")
    if not key and args.prompt_key:
        key = getpass.getpass("API key (hidden): ")
    if not key:
        parser.error("Set FLASHFLAME_API_KEY or use --prompt-key")
    readiness = None
    lease = None
    if args.min_request_interval is not None:
        if args.min_request_interval < 0 or args.readiness_report is None:
            parser.error("Paced recovery requires a nonnegative interval and --readiness-report")
        readiness = validate_readiness(json.loads(args.readiness_report.read_text()), key, args.min_request_interval)
        import fcntl
        lease = (args.output_dir.parent / "flashflame-kimi-batch.lock").open("a")
        try:
            fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            parser.error("Another paced Kimi batch is active; do not overlap project traffic")
    baseline_path = args.baseline / "summary.json"
    original_bytes = baseline_path.read_bytes()
    original = json.loads(original_bytes)
    names = recovery_names(original)
    if args.tasks:
        unknown = set(args.tasks) - set(names)
        if unknown:
            parser.error("Tasks are not original infrastructure failures: " + ", ".join(sorted(unknown)))
        names = [name for name in names if name in args.tasks]
    metrics = exported_names(args.osworld_repo / "desktop_env/evaluators/metrics/__init__.py")
    if args.repair_known_graders:
        from examples.desktop_missing_graders import MISSING_METRICS
        metrics |= MISSING_METRICS
    excluded = []
    if args.runnable_only:
        excluded = [name for name in names if preflight_errors(
            json.loads((args.prepared / "tasks" / (name + ".json")).read_text()), metrics)]
        names = [name for name in names if name not in excluded]
    if not names:
        parser.error("No failed infrastructure records in the baseline")
    output = args.output_dir.resolve()
    output.mkdir(parents=True, exist_ok=False)
    definitions, corrections, assets = {}, {}, []
    for name in names:
        source = args.prepared / "tasks" / (name + ".json")
        task, changes = prepare_task(json.loads(source.read_text()), metrics,
                                     synchronous_cleanup=readiness is not None,
                                     repair_missing_graders=args.repair_known_graders)
        definitions[name] = task
        corrections[name] = changes
        destination = output / "task_definitions" / (name + ".json")
        destination.parent.mkdir(parents=True, exist_ok=True)
        atomic_json(destination, task)
        cache = output / "cache" / task["id"]
        cache.mkdir(parents=True)
        for asset in asset_references(task):
            source_asset = args.prepared / "cache" / task["id"] / asset["cache_name"]
            destination_asset = cache / asset["cache_name"]
            destination_asset.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source_asset, destination_asset)
            assets.append({"task": name, "role": asset["role"], "file": asset["cache_name"],
                           "sha256": hashlib.sha256(source_asset.read_bytes()).hexdigest()})
    atomic_json(output / "input_assets.json", assets)
    snapshot = output / "source_snapshot"
    snapshot.mkdir()
    sources = [Path(__file__).with_name(name) for name in
               ["desktop_recovery.py", "desktop_experiment.py", "desktop_eval.py", "desktop_evolve.py", "osworld.py"]]
    if readiness is not None:
        sources.append(Path(__file__).with_name("desktop_rate_limit.py"))
        atomic_json(output / "readiness.json", readiness)
    if args.repair_known_graders:
        sources.extend(Path(__file__).with_name(name) for name in
                       ["desktop_grading_repairs.py", "desktop_missing_graders.py"])
    for source in sources:
        shutil.copyfile(source, snapshot / source.name)
    started = time.time()
    report = {"model": "kimi-k3", "base_url": "https://api-staging.flashflame.ai/v1",
              "benchmark": "OSExpert-Eval/Long-Horizon infrastructure recovery baseline",
              "created_at": datetime.now(timezone.utc).isoformat(),
              "baseline_summary_sha256": hashlib.sha256(original_bytes).hexdigest(),
              "task_names": names, "tasks": [], "settings": SETTINGS,
              "excluded_preflight_tasks": excluded,
              "system_prompt": "unchanged baseline; no retrieved lessons",
              "setup_corrections": corrections,
              "grading": "native_metrics_scalar_null_compatibility",
              "retry_policy": "unchanged: five additional transport/status retries; malformed HTTP-200 payloads remain errors",
              "osworld_commit": subprocess.check_output(
                  ["git", "-C", str(args.osworld_repo), "rev-parse", "HEAD"], text=True).strip(),
              "code_sha256": {source.name: hashlib.sha256(source.read_bytes()).hexdigest() for source in sources}}
    if readiness is not None:
        report["retry_policy"] = "five additional transient/status/protocol retries; honor Retry-After and shared project pacing"
        report["rate_policy"] = {"minimum_request_start_interval_seconds": args.min_request_interval,
            "retry_after": "honored, including values above the usual 30-second exponential-backoff cap",
            "rate_limit_fallback_wait_seconds": 65, "extra_retries": 5,
            "project_cooldown_shared_across_tasks": True, "persistent_429": "stop batch before remaining tasks",
            "malformed_200": "retry within the same five-extra-retry budget",
            "wall_budget": "unchanged 900s; includes client pacing and server-directed cooldown",
            "remote_tpm_quota": "not exposed by the service; no numeric quota assumed"}
    if args.repair_known_graders:
        from examples.desktop_missing_graders import OVERLAY_POLICY, SUPPLEMENT_SHA256, SUPPLEMENT_URL
        report["grading"] = "osexpert-goal-compat-v2; native historical scores are not rewritten"
        report["supplemental_metric_source"] = {"url": SUPPLEMENT_URL, "sha256": SUPPLEMENT_SHA256,
            "T5": "author's palette-only criterion", "T6": "local instruction-aligned visual repair",
            "T6_policy": OVERLAY_POLICY}
    atomic_json(output / "run_manifest.json", report)
    logging.basicConfig(filename=str(output / "environment.log"), level=logging.INFO,
                        format="%(asctime)s %(levelname)s:%(name)s:%(message)s")

    def checkpoint(current=None, state="running"):
        atomic_json(output / "summary.json", report)
        atomic_json(output / "progress.json", {"state": state, "current_task": current,
                    "finished": len(report["tasks"]), "total": len(names),
                    "remaining_task_names": [name for name in names if name not in {row['task'] for row in report['tasks']}],
                    "wall_seconds": round(time.time() - started, 2), "metrics": metrics_for(report["tasks"])})

    args.base_url = report["base_url"]
    args.task_timeout = SETTINGS["task_timeout"]
    args.max_steps = SETTINGS["max_steps"]
    sys.path.insert(0, str(args.osworld_repo))
    if args.repair_known_graders:
        from desktop_env.evaluators import metrics as registry
        from examples.desktop_missing_graders import register_missing_graders
        register_missing_graders(registry)
    from desktop_env.desktop_env import DesktopEnv
    library = {"development_tasks": [], "lessons": []}
    env = None
    completed = False
    stopped_state = None
    pacer = ProjectPacer(args.min_request_interval) if readiness is not None else None
    transport_factory = None
    if pacer is not None:
        pacer.cool_down(max(0, readiness.get("last_probe_finished_at_epoch", 0) + 65 - time.time()), reason="startup_quiet")
        transport_factory = lambda adapter, directory, deadline: PacedTransport(adapter, directory, deadline, pacer=pacer)
    try:
        # Record missing metrics without launching a desktop or model request.
        for name in [name for name in names if definitions[name].get("_preflight_errors")]:
            checkpoint(name)
            row = run_task(None, definitions[name], name, "control", args, key, library, output / name)
            row.update(task=name, variant="baseline_recovery")
            report["tasks"].append(row)
            atomic_json(output / name / "summary.json", row)
            checkpoint()
        runnable = [name for name in names if not definitions[name].get("_preflight_errors")]
        if runnable:
            checkpoint("booting_vm")
            env = DesktopEnv(provider_name="docker", path_to_vm=str(args.vm.resolve()),
                             action_space="pyautogui", headless=True, require_a11y_tree=False,
                             cache_dir=str(output / "cache"), client_password="password")
        for name in runnable:
            checkpoint(name)
            print(json.dumps({"event": "task_start", "task": name}), flush=True)
            row = run_task(env, definitions[name], name, "control", args, key, library, output / name,
                           transport_factory=transport_factory)
            row.update(task=name, variant="baseline_recovery")
            report["tasks"].append(row)
            atomic_json(output / name / "summary.json", row)
            checkpoint()
            print(json.dumps({"event": "task_complete", **row}), flush=True)
            if "RATE_LIMIT_CIRCUIT_OPEN" in str(row.get("agent_error", "")):
                stopped_state = "stopped_rate_limit"
                report["stop_reason"] = row["agent_error"]
                break
            if any(code in str(row.get("agent_error", "")) for code in ["401 ", "403 "]):
                raise RuntimeError("Model authorization rejected; remaining requests stopped")
        completed = len(report["tasks"]) == len(names)
    finally:
        if env is not None:
            env.close()
        unchanged = baseline_path.read_bytes() == original_bytes
        atomic_json(output / "baseline_integrity.json", {"unchanged": unchanged,
                    "sha256": hashlib.sha256(baseline_path.read_bytes()).hexdigest()})
        checkpoint(state="finished" if completed else stopped_state or "interrupted")
        if lease is not None:
            lease.close()
        if not unchanged:
            raise RuntimeError("Original baseline summary changed during recovery")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
