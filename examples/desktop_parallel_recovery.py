"""Run explicitly selected OSExpert reruns on independent CPU desktop VMs."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
import logging
import multiprocessing
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from types import SimpleNamespace

from examples.desktop_experiment import atomic_json, run_task
from examples.desktop_rate_limit import PacedTransport
from examples.desktop_recovery import prepare_task
from examples.osexpert import asset_references, exported_names


SETTINGS = {"max_steps": None, "max_iterations": 75, "max_tokens": 4096,
            "task_timeout": None, "api_retries": 5, "request_timeout": 180,
            "pause": 2, "strict_turn_limit": True}


class ConcurrentPacer:
    """Fair project-wide request queue and shared server-directed cooldown."""
    def __init__(self, shared, lock, interval=20):
        self.shared, self.lock, self.interval = shared, lock, interval
        self.last_start = None

    def wait(self, deadline=None):
        before = time.monotonic()
        with self.lock:
            ticket = self.shared.issued_tickets
            self.shared.issued_tickets += 1
        while True:
            with self.lock:
                now = time.monotonic()
                target = max(self.shared.cooldown_until, self.shared.next_start)
                if ticket == self.shared.next_ticket and now >= target:
                    self.shared.next_ticket += 1
                    self.shared.next_start = now + self.interval
                    self.last_start = now
                    return now - before
            remaining = max(0.05, target - time.monotonic())
            time.sleep(min(1, remaining))

    def cool_down(self, seconds, reason="rate_limit"):
        with self.lock:
            self.shared.cooldown_until = max(self.shared.cooldown_until, time.monotonic() + seconds)


class TurnLimitedTransport(PacedTransport):
    """Retries stay within each turn; no hidden 76th logical model request."""
    def __call__(self, payload):
        if self.requests >= SETTINGS["max_iterations"]:
            raise RuntimeError("Reached max_iterations (75) logical model requests")
        return super().__call__(payload)


def worker(name, options, shared, lock):
    output = Path(options["output"])
    log = output / "worker_logs" / (name.replace("/", "--") + ".log")
    with log.open("a", buffering=1) as stream:
        sys.stdout = sys.stderr = stream
        logging.basicConfig(stream=stream, level=logging.INFO,
                            format="%(asctime)s %(levelname)s:%(name)s:%(message)s", force=True)
        atomic_json(output / "worker_states" / (name.replace("/", "--") + ".json"),
                    {"state": "initializing", "task": name, "pid": os.getpid(),
                     "started_at_epoch": time.time()})
        sys.path.insert(0, options["osworld_repo"])
        from desktop_env.evaluators import metrics
        from desktop_env.desktop_env import DesktopEnv
        from examples.desktop_missing_graders import register_missing_graders
        register_missing_graders(metrics)
        env = None
        started = time.monotonic()
        task = json.loads((output / "task_definitions" / (name + ".json")).read_text())
        args = SimpleNamespace(base_url="https://api-staging.flashflame.ai/v1", **options["settings"],
                               repair_known_graders=True)
        pacer = ConcurrentPacer(shared, lock)
        try:
            env = DesktopEnv(provider_name="docker", path_to_vm=options["vm"], action_space="pyautogui",
                             headless=True, require_a11y_tree=False, cache_dir=str(output / "cache"),
                             client_password="password")
            atomic_json(output / "worker_states" / (name.replace("/", "--") + ".json"),
                        {"state": "running", "task": name, "pid": os.getpid(),
                         "server_port": env.server_port, "started_at_epoch": time.time()})
            row = run_task(env, task, name, "control", args, os.environ["FLASHFLAME_API_KEY"],
                           {"development_tasks": [], "lessons": []}, output / name,
                           transport_factory=lambda adapter, directory, deadline:
                               TurnLimitedTransport(adapter, directory, deadline, pacer=pacer))
            row.update(task=name, variant="parallel_turns75_rerun")
        except Exception as error:
            row = {"task": name, "instruction": task["instruction"], "score": None,
                   "status": "setup_or_evaluation_error",
                   "error": str(error).replace(os.environ["FLASHFLAME_API_KEY"], "[REDACTED]"),
                   "seconds": round(time.monotonic() - started, 2)}
        finally:
            if env is not None:
                env.close()
        (output / name).mkdir(parents=True, exist_ok=True)
        atomic_json(output / name / "summary.json", row)
        atomic_json(output / "worker_states" / (name.replace("/", "--") + ".json"),
                    {"state": "finished", "task": name, "pid": os.getpid(), "status": row["status"]})
        return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--prepared", type=Path, required=True)
    parser.add_argument("--osworld-repo", type=Path, required=True)
    parser.add_argument("--vm", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--tasks", nargs="+", required=True)
    parser.add_argument("--workers", type=int, help="Maximum simultaneous desktop tasks; defaults to task count")
    parser.add_argument("--api-retries", type=int, default=5, help="Additional attempts per logical model request")
    args = parser.parse_args()
    if not os.environ.get("FLASHFLAME_API_KEY"):
        parser.error("Set FLASHFLAME_API_KEY")
    if len(set(args.tasks)) != len(args.tasks):
        parser.error("Task IDs must be unique")
    if args.api_retries < 0 or (args.workers is not None and args.workers <= 0):
        parser.error("Retries must be nonnegative and workers must be positive")
    parallelism = min(args.workers or len(args.tasks), len(args.tasks))
    settings = {**SETTINGS, "api_retries": args.api_retries}
    baseline_path = args.baseline / "summary.json"
    baseline_bytes = baseline_path.read_bytes()
    old = json.loads(baseline_bytes)
    if set(args.tasks) - {row["task"] for row in old["tasks"]}:
        parser.error("Task is absent from the original baseline")
    output = args.output_dir.resolve()
    output.mkdir(parents=True, exist_ok=False)
    for directory in ("source_snapshot", "worker_logs", "worker_states"):
        (output / directory).mkdir()
    sources = [Path(__file__).with_name(name) for name in
               ["desktop_parallel_recovery.py", "desktop_experiment.py", "desktop_eval.py",
                "desktop_grading_repairs.py", "desktop_missing_graders.py", "desktop_rate_limit.py",
                "desktop_recovery.py", "desktop_evolve.py", "osworld.py"]]
    for source in sources:
        shutil.copyfile(source, output / "source_snapshot" / source.name)
    metrics = exported_names(args.osworld_repo / "desktop_env/evaluators/metrics/__init__.py")
    corrections, assets = {}, []
    for name in args.tasks:
        source = args.prepared / "tasks" / (name + ".json")
        task, changes = prepare_task(json.loads(source.read_text()), metrics,
                                     synchronous_cleanup=True, repair_missing_graders=True)
        if task["_preflight_errors"]:
            raise RuntimeError("Preflight failed: " + str(task["_preflight_errors"]))
        target = output / "task_definitions" / (name + ".json")
        target.parent.mkdir(parents=True, exist_ok=True)
        atomic_json(target, task)
        corrections[name] = changes
        cache = output / "cache" / task["id"]
        cache.mkdir(parents=True)
        for asset in asset_references(task):
            source_asset = args.prepared / "cache" / task["id"] / asset["cache_name"]
            destination = cache / asset["cache_name"]
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source_asset, destination)
            assets.append({"task": name, "role": asset["role"], "file": asset["cache_name"],
                           "sha256": hashlib.sha256(source_asset.read_bytes()).hexdigest()})
    atomic_json(output / "input_assets.json", assets)
    from examples.desktop_missing_graders import OVERLAY_POLICY, SUPPLEMENT_SHA256, SUPPLEMENT_URL
    report = {"model": "kimi-k3", "base_url": "https://api-staging.flashflame.ai/v1",
              "benchmark": "OSExpert-Eval/Long-Horizon selected parallel turns-only rerun",
              "created_at": datetime.now(timezone.utc).isoformat(), "task_names": args.tasks,
              "settings": settings, "tasks": [], "concurrency": parallelism,
              "grading": "osexpert-goal-compat-v2; T6 local visual score reported separately",
              "supplemental_metric_source": {"url": SUPPLEMENT_URL, "sha256": SUPPLEMENT_SHA256,
                  "T5": "author palette-only rule", "T6": "local instruction-aligned visual repair",
                  "T6_policy": OVERLAY_POLICY},
              "system_prompt": "unchanged baseline; no retrieved lessons",
              "budget_change": "user removed task wall deadline and desktop-step cap; strict 75 logical model requests, no extra final request",
              "retry_policy": f"{args.api_retries} additional transient/status/protocol retries; HTTP timeout 180s; honor Retry-After",
              "rate_policy": {"minimum_request_start_interval_seconds": 20,
                  "parallel_workers": parallelism, "server_cooldown_shared": True,
                  "admission": "fair FIFO queue shared by all workers; desktop evaluations remain concurrent",
                  "remote_quota": "not exposed; parallelism is user-authorized, not proof of quota capacity"},
              "baseline_summary_sha256": hashlib.sha256(baseline_bytes).hexdigest(),
              "setup_corrections": corrections,
              "osworld_commit": subprocess.check_output(["git", "-C", str(args.osworld_repo), "rev-parse", "HEAD"], text=True).strip(),
              "code_sha256": {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in sources}}
    atomic_json(output / "run_manifest.json", report)
    started = time.time()

    def save(state):
        atomic_json(output / "summary.json", report)
        finished = {row["task"] for row in report["tasks"]}
        states = [json.loads(path.read_text()) for path in (output / "worker_states").glob("*.json")]
        active = {row["task"] for row in states if row["state"] in {"initializing", "running"}}
        atomic_json(output / "progress.json", {"state": state, "finished": len(finished), "total": len(args.tasks),
                    "active_tasks": [name for name in args.tasks if name in active and name not in finished],
                    "queued_tasks": [name for name in args.tasks if name not in active and name not in finished],
                    "pending_tasks": [name for name in args.tasks if name not in finished],
                    "maximum_parallel_tasks": parallelism,
                    "wall_seconds": round(time.time() - started, 2)})

    save("running")
    context = multiprocessing.get_context("spawn")
    try:
        with context.Manager() as manager:
            shared = manager.Namespace()
            shared.cooldown_until = 0.0
            shared.next_start = 0.0
            shared.next_ticket = 0
            shared.issued_tickets = 0
            lock = manager.Lock()
            options = {"output": str(output), "osworld_repo": str(args.osworld_repo.resolve()),
                       "vm": str(args.vm.resolve()), "settings": settings}
            with ProcessPoolExecutor(max_workers=parallelism, mp_context=context) as executor:
                futures = {executor.submit(worker, name, options, shared, lock): name for name in args.tasks}
                while futures:
                    for future in list(futures):
                        if future.done():
                            report["tasks"].append(future.result())
                            print(json.dumps({"event": "task_complete", "task": futures.pop(future),
                                              "processed": len(report["tasks"])}), flush=True)
                    save("running")
                    if futures:
                        time.sleep(5)
        report["tasks"].sort(key=lambda row: args.tasks.index(row["task"]))
        report["wall_seconds"] = round(time.time() - started, 2)
        save("finished")
    finally:
        unchanged = baseline_path.read_bytes() == baseline_bytes
        atomic_json(output / "baseline_integrity.json", {"unchanged": unchanged,
                    "sha256": hashlib.sha256(baseline_path.read_bytes()).hexdigest()})
        if not unchanged:
            raise RuntimeError("Original baseline changed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
