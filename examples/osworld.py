"""Run OSWorld tasks with the native agent loop, image memory and local zoom."""
import argparse
import ast
import base64
import copy
import getpass
import hashlib
import io
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
import time

from PIL import Image, ImageStat
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from openvlharness.agent.agent import MainAgent
from openvlharness.capabilities._base import failure
from openvlharness.capabilities.zoom import Capability as ZoomCapability
from openvlharness.contracts import ArtifactRef, CapabilityResult
from openvlharness.memory.store import MemoryStore
from openvlharness.services.models import ModelAdapter
from openvlharness.services.http import raise_for_status_with_detail, retry_with_exponential_backoff
from openvlharness.services.tools.zoom_in_image_by_bbox.tool import Zoom_In_Tool


SYSTEM_PROMPT = """You operate an Ubuntu desktop to complete the user's task.
Use Desktop_Action for GUI interaction. Its command is Python containing only
imports of pyautogui/time and calls to pyautogui with literal arguments, or
time.sleep(seconds). Use absolute screenshot pixel coordinates. You may issue
several GUI calls in one command, but inspect the resulting screenshot before
continuing. Do not access the evaluator, reference answers, host files or APIs.
Zoom_In_Tool can inspect small UI elements using remembered image IDs; its
coordinates are on a 0-1000 scale. Crops do not change desktop coordinates.
Save edited documents. When the task is complete, call Desktop_Action with DONE,
then provide <answer>Done</answer>. For an impossible task use FAIL instead.
After DONE/FAIL, do not interact further. Do not stop with a plan: execute it.
"""

GUI_METHODS = {
    "click", "doubleClick", "rightClick", "moveTo", "moveRel", "dragTo",
    "dragRel", "mouseDown", "mouseUp", "scroll", "hscroll", "vscroll",
    "press", "hotkey", "keyDown", "keyUp", "write", "typewrite", "sleep",
}


def validate_command(command):
    """Keep the bridge in OSWorld's GUI action space; Python runs only in the VM."""
    if not isinstance(command, str) or not command.strip():
        raise ValueError("command must be a nonempty string")
    if command in {"WAIT", "DONE", "FAIL"}:
        return
    for statement in ast.parse(command).body:
        if isinstance(statement, ast.Import):
            if all(n.name in {"pyautogui", "time"} and n.asname is None
                   for n in statement.names):
                continue
        if isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call):
            call = statement.value
            func = call.func
            if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
                module = func.value.id
                if ((module == "pyautogui" and func.attr in GUI_METHODS)
                        or (module == "time" and func.attr == "sleep")):
                    for arg in call.args:
                        ast.literal_eval(arg)
                    for keyword in call.keywords:
                        if keyword.arg is None:
                            raise ValueError("Expanded keyword arguments are unsupported")
                        ast.literal_eval(keyword.value)
                    continue
        raise ValueError("Use only pyautogui calls with literal arguments and time.sleep")


def image_url(screenshot):
    """Encode a VM screenshot without changing its coordinate system."""
    if not isinstance(screenshot, bytes) or not screenshot:
        raise ValueError("OSWorld returned no screenshot")
    return "data:image/png;base64," + base64.b64encode(screenshot).decode()


def wait_for_desktop(env, observation, *, timeout=60):
    """Wait for the VM's desktop instead of sending a black boot frame to the model."""
    deadline = time.monotonic() + timeout
    while True:
        screenshot = observation.get("screenshot")
        if screenshot:
            image = Image.open(io.BytesIO(screenshot)).convert("L")
            if ImageStat.Stat(image).stddev[0] > 1:
                return observation
        if time.monotonic() >= deadline:
            raise RuntimeError("VM screenshot stayed blank while waiting for the desktop")
        time.sleep(2)
        observation = env._get_obs()


class DesktopCapability:
    """Expose an official DesktopEnv as a native OpenVLHarness capability."""
    name = "Desktop_Action"

    def __init__(self, env, output_dir, *, max_steps=20, pause=2, deadline=None):
        self.env = env
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.max_steps = max_steps
        self.pause = pause
        self.steps = []
        self.terminal = False
        self.deadline = deadline

    def public_schema(self):
        return {"type": "function", "function": {
            "name": self.name,
            "description": "Execute GUI Python in the OSWorld VM and observe its screenshot; or WAIT/DONE/FAIL.",
            "parameters": {"type": "object", "properties": {
                "command": {"type": "string"}}, "required": ["command"],
                "additionalProperties": False},
        }}

    def invoke(self, call, memory):
        if self.deadline is not None and time.monotonic() >= self.deadline:
            raise RuntimeError("Task rollout time budget exhausted")
        if self.terminal:
            return failure(call, "episode_finished", "Return your final answer; the desktop episode has ended.")
        if self.max_steps is not None and len(self.steps) >= self.max_steps:
            raise RuntimeError("OSWorld desktop action budget exhausted")
        try:
            if set(call.arguments) != {"command"}:
                raise ValueError("Provide exactly one command argument")
            command = call.arguments["command"]
            validate_command(command)
        except (ValueError, TypeError, SyntaxError) as exc:
            return failure(call, "invalid_tool_arguments", str(exc))
        # DesktopEnv executes this code in the disposable guest, never on the host.
        started = time.monotonic()
        obs, _, done, info = self.env.step(command, pause=self.pause)
        step_seconds = time.monotonic() - started
        index = len(self.steps) + 1
        screenshot = obs["screenshot"]
        url = image_url(screenshot)
        path = self.output_dir / f"{index:04d}.png"
        path.write_bytes(screenshot)
        width, height = Image.open(io.BytesIO(screenshot)).size
        ref = memory.register_image(url, provenance=f"OSWorld desktop step {index}")
        self.terminal = bool(done)
        data = {"step": index, "command": command, "done": self.terminal,
                "info": info, "screenshot": str(path), "image_id": ref,
                "width": width, "height": height, "step_seconds": round(step_seconds, 4)}
        self.steps.append(data)
        with (self.output_dir / "actions.jsonl").open("a") as stream:
            stream.write(json.dumps(data) + "\n")
        print(json.dumps({"event": "action", **data}), flush=True)
        step_label = f"{index}/{self.max_steps}" if self.max_steps is not None else str(index)
        text = (f"Desktop step {step_label}. Latest screenshot: {ref}, "
                f"{width}x{height} pixels. Episode finished: {self.terminal}.")
        parts = [{"type": "text", "text": text},
                 {"type": "image_url", "image_url": {"url": url}}]
        payload = {"ok": True, "tool_name": self.name, "tool_call_id": call.call_id,
                   "result": data, "error": None}
        return CapabilityResult(ok=True, data=data, evidence=parts, payload=payload,
            artifact_refs=[ArtifactRef("image", ref)],
            prepared={"image_refs": [ref], "image_parts": parts[1:]},
            processor_info={"mode": "custom", "status": "ok"})


class LocalZoomClient:
    """Run the framework's existing CPU zoom backend without an HTTP router."""
    def execute(self, name, args, *, tool_call_id):
        if name != "Zoom_In_Tool":
            raise ValueError(f"Unsupported local backend: {name}")
        return {"ok": True, "tool_name": name, "tool_call_id": tool_call_id,
                "result": Zoom_In_Tool().execute(**args), "error": None}


class MeasuredTransport:
    """Preserve native retry semantics while recording API latency and overloads."""
    def __init__(self, adapter, output_dir, deadline=None):
        self.adapter = adapter
        self.output_dir = Path(output_dir)
        self.deadline = deadline
        self.requests = 0
        self.attempts = 0
        self.seconds = 0.0
        self.http_seconds = 0.0

    def log(self, event):
        with (self.output_dir / "api_requests.jsonl").open("a") as stream:
            stream.write(json.dumps(event) + "\n")

    def __call__(self, payload):
        self.requests += 1
        request_id = self.requests
        started = time.monotonic()
        attempts = 0

        def once():
            nonlocal attempts
            remaining = self.deadline - time.monotonic() if self.deadline is not None else self.adapter.timeout
            if remaining <= 0:
                raise RuntimeError("Task rollout time budget exhausted")
            attempts += 1
            self.attempts += 1
            event = {"event": "api_attempt", "request": request_id, "attempt": attempts}
            headers = {"Content-Type": "application/json"}
            if self.adapter.key:
                headers["Authorization"] = "Bearer " + self.adapter.key
            before_http = time.monotonic()
            try:
                response = requests.post(self.adapter.endpoint, json=payload, headers=headers,
                    timeout=min(self.adapter.timeout, remaining))
                event["status_code"] = response.status_code
                raise_for_status_with_detail(response, prefix="Model request failed")
                return response.json()
            except Exception as exc:
                event["error"] = str(exc).replace(self.adapter.key, "[REDACTED]") if self.adapter.key else str(exc)
                raise
            finally:
                elapsed = time.monotonic() - before_http
                self.http_seconds += elapsed
                event["seconds"] = round(elapsed, 4)
                self.log(event)
                if event.get("error"):
                    print(json.dumps(event), flush=True)

        try:
            return retry_with_exponential_backoff(once, max_retries=self.adapter.retry)()
        finally:
            elapsed = time.monotonic() - started
            self.seconds += elapsed
            event = {"event": "model_request", "request": request_id,
                     "attempts": attempts, "seconds": round(elapsed, 4)}
            self.log(event)
            print(json.dumps(event), flush=True)

    def summary(self):
        return {"requests": self.requests, "attempts": self.attempts,
                "seconds": round(self.seconds, 4), "http_seconds": round(self.http_seconds, 4),
                "retry_wait_seconds": round(max(0, self.seconds - self.http_seconds), 4)}


def build_desktop_agent(model_config, desktop, *, max_iterations, system_prompt=SYSTEM_PROMPT):
    zoom = ZoomCapability(backend="zoom_in_image_by_bbox", client_config={},
                          client=LocalZoomClient())
    adapter = ModelAdapter(model_config)
    return MainAgent(adapter, {desktop.name: desktop, zoom.name: zoom},
        lambda: MemoryStore(modules=("image", "tool_context")), system_prompt,
        "{user_query}", max_iterations=max_iterations)


def resume_report(output, settings):
    """Resume only unprocessed tasks, preserving every completed attempt and budget."""
    report = json.loads((output / "summary.json").read_text())
    for field in ("model", "base_url", "benchmark", "benchmark_commit", "observation",
                  "action_space", "capabilities", "max_steps", "max_tokens", "api_retries",
                  "task_timeout", "max_iterations", "pause", "task_names", "system_prompt_sha256"):
        if report.get(field) != settings.get(field):
            raise ValueError(f"Resume configuration differs from the saved run: {field}")
    completed = [row["task"] for row in report["tasks"]]
    if len(completed) != len(set(completed)) or set(completed) - set(settings["task_names"]):
        raise ValueError("Saved task records contain duplicate or unknown tasks")
    report.setdefault("continuations", []).append({
        "started_at_epoch": time.time(), "preserved_tasks": len(completed),
        "runner_sha256": settings["runner_sha256"],
    })
    return report, set(completed)


def atomic_json(path, value):
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, indent=2))
    temporary.replace(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--osworld-repo", type=Path, required=True)
    parser.add_argument("--vm", type=Path, required=True)
    parser.add_argument("--task", action="append", default=[],
                        help="Task path relative to evaluation_examples/examples, without .json")
    parser.add_argument("--task-root", type=Path, help="Override the task-definition directory")
    parser.add_argument("--task-list", type=Path, help="JSON list of relative task names")
    parser.add_argument("--cache-dir", type=Path, help="Reuse prefetched input/reference files")
    parser.add_argument("--preflight-report", type=Path)
    parser.add_argument("--benchmark", default="OSWorld-Verified")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--resume", action="store_true",
                        help="Continue unprocessed tasks in an existing output directory")
    parser.add_argument("--base-url", default="https://api-staging.flashflame.ai/v1")
    parser.add_argument("--model", default="kimi-k3", help="Registered OpenVLHarness model alias")
    parser.add_argument("--max-steps", type=int, default=20)
    parser.add_argument("--max-tokens", type=int, default=4096)
    parser.add_argument("--max-iterations", type=int)
    parser.add_argument("--task-timeout", type=float, default=0,
                        help="Rollout time budget in seconds, excluding setup and grading; 0 disables")
    parser.add_argument("--api-retries", type=int, default=5,
                        help="Maximum additional attempts for transient API failures (default: 5)")
    parser.add_argument("--pause", type=float, default=2)
    parser.add_argument("--prompt-key", action="store_true")
    args = parser.parse_args()
    if (args.max_steps <= 0 or args.max_tokens <= 0 or args.pause < 0 or args.api_retries < 0
            or args.task_timeout < 0 or (args.max_iterations is not None and args.max_iterations <= 0)):
        parser.error("Use positive step/token budgets and nonnegative pause/retries")
    key = os.environ.get("FLASHFLAME_API_KEY")
    if not key and args.prompt_key:
        key = getpass.getpass("API key (hidden): ")
    if not key:
        parser.error("Set FLASHFLAME_API_KEY or use --prompt-key")
    root = args.osworld_repo.resolve()
    tasks_root = args.task_root.resolve() if args.task_root else root / "evaluation_examples/examples"
    names = list(args.task)
    if args.task_list:
        listed = json.loads(args.task_list.read_text())
        if not isinstance(listed, list) or any(not isinstance(name, str) for name in listed):
            parser.error("--task-list must contain a JSON list of strings")
        names.extend(listed)
    if not names or len(names) != len(set(names)):
        parser.error("Provide a nonempty, duplicate-free task list")
    tasks = []
    for name in names:
        path = (tasks_root / f"{name}.json").resolve()
        if not path.is_relative_to(tasks_root):
            parser.error("Task paths must stay inside evaluation_examples/examples")
        tasks.append((name, json.loads(path.read_text())))
    output = args.output_dir.resolve()
    if not args.resume:
        output.mkdir(parents=True, exist_ok=False)
    cache_dir = args.cache_dir.resolve() if args.cache_dir else output / "cache"
    if args.preflight_report:
        (output / "preflight.json").write_bytes(args.preflight_report.read_bytes())
    sys.path.insert(0, str(root))
    from desktop_env.desktop_env import DesktopEnv

    commit = subprocess.check_output(["git", "-C", str(root), "rev-parse", "HEAD"], text=True).strip()
    report = {"model": args.model, "base_url": args.base_url,
        "benchmark": args.benchmark, "benchmark_commit": commit,
        "observation": "screenshot", "action_space": "pyautogui",
        "capabilities": ["Desktop_Action", "Zoom_In_Tool"],
        "max_steps": args.max_steps, "max_tokens": args.max_tokens,
        "api_retries": args.api_retries, "task_timeout": args.task_timeout,
        "max_iterations": args.max_iterations or args.max_steps + 5,
        "pause": args.pause, "task_names": names, "tasks": []}
    report["runner_sha256"] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    report["system_prompt_sha256"] = hashlib.sha256(SYSTEM_PROMPT.encode()).hexdigest()
    if args.preflight_report:
        report["task_source_commit"] = json.loads(args.preflight_report.read_text()).get("osexpert_commit")
    completed_names = set()
    if args.resume:
        report, completed_names = resume_report(output, report)
        atomic_json(output / "continuation_manifest.json", {
            **{key: value for key, value in report.items() if key != "tasks"},
            "remaining_tasks": [name for name in names if name not in completed_names],
        })
    else:
        atomic_json(output / "run_manifest.json", report)
    logging.basicConfig(filename=str(output / "environment.log"), level=logging.INFO,
                        format="%(asctime)s %(levelname)s:%(name)s:%(message)s")

    def checkpoint(current=None, state="running"):
        atomic_json(output / "summary.json", report)
        atomic_json(output / "progress.json", {"state": state, "current_task": current,
            "finished": len(report["tasks"]), "total": len(tasks)})

    env = None
    try:
        print(json.dumps({"event": "booting_vm", "output": str(output)}), flush=True)
        env = DesktopEnv(provider_name="docker", path_to_vm=str(args.vm.resolve()),
            action_space="pyautogui", headless=True, require_a11y_tree=False,
            cache_dir=str(cache_dir), client_password="password")
        for name, task in tasks:
            if name in completed_names:
                continue
            started = time.monotonic()
            record = {"task": name, "instruction": task["instruction"], "score": None}
            task_dir = output / name
            if args.resume and task_dir.exists():
                archived = output / "interrupted_attempts" / str(time.time_ns()) / name
                archived.parent.mkdir(parents=True)
                task_dir.rename(archived)
            task_dir.mkdir(parents=True)
            checkpoint(name)
            print(json.dumps({"event": "task_start", "task": name}), flush=True)
            if task.get("_preflight_errors"):
                record.update(status="blocked_preflight", errors=task["_preflight_errors"], seconds=0)
                report["tasks"].append(record)
                (task_dir / "summary.json").write_text(json.dumps(record, indent=2))
                checkpoint()
                print(json.dumps({"event": "task_blocked", **record}), flush=True)
                continue
            try:
                setup_started = time.monotonic()
                obs = wait_for_desktop(env, env.reset(task_config=copy.deepcopy(task)))
                record["setup_seconds"] = round(time.monotonic() - setup_started, 4)
                (task_dir / "0000.png").write_bytes(obs["screenshot"])
                deadline = time.monotonic() + args.task_timeout if args.task_timeout else None
                desktop = DesktopCapability(env, task_dir, max_steps=args.max_steps, pause=args.pause,
                                            deadline=deadline)
                agent = build_desktop_agent({"alias": args.model, "base": args.base_url,
                    "key": key, "max_tokens": args.max_tokens, "timeout": 180, "retry": args.api_retries},
                    desktop, max_iterations=args.max_iterations or args.max_steps + 5)
                transport = MeasuredTransport(agent.adapter, task_dir, deadline)
                agent.adapter.requester = transport
                width, height = Image.open(io.BytesIO(obs["screenshot"])).size
                result = agent.generate([
                    {"type": "image", "value": image_url(obs["screenshot"])},
                    {"type": "text", "value": f"Task: {task['instruction']}\nDesktop: {width}x{height} pixels. Action budget: {args.max_steps}."},
                ], task_id=name)
                (task_dir / "trajectory.json").write_text(json.dumps(result, indent=2))
                record.update(prediction=result["prediction"], steps=len(desktop.steps),
                    usage=result["extra_records"].get("usage", {}),
                    agent_error=result["extra_records"]["trajectory"].get("error"),
                    api=transport.summary(),
                    desktop_seconds=round(sum(step["step_seconds"] for step in desktop.steps), 4))
                record["status"] = "inference_error" if record["agent_error"] else "completed"
                if record["agent_error"] and any(word in record["agent_error"] for word in
                                                 ["budget exhausted", "Reached max_iterations"]):
                    record["status"] = "budget_exhausted"
                # The evaluator and its references are never supplied to the agent.
                grading_started = time.monotonic()
                record["score"] = float(env.evaluate())
                record["grading_seconds"] = round(time.monotonic() - grading_started, 4)
                (task_dir / "result.txt").write_text(str(record["score"]))
            except Exception as exc:
                record["status"] = "setup_or_evaluation_error"
                record["error"] = f"{type(exc).__name__}: {exc}".replace(key, "[REDACTED]")
            record["seconds"] = round(time.monotonic() - started, 2)
            report["tasks"].append(record)
            (task_dir / "summary.json").write_text(json.dumps(record, indent=2))
            checkpoint()
            print(json.dumps({"event": "task_complete", **record}), flush=True)
    finally:
        if env is not None:
            env.close()
        checkpoint(state="finished" if len(report["tasks"]) == len(tasks) else "interrupted")
    complete = (len(report["tasks"]) == len(tasks)
                and all(t["score"] is not None and not t.get("agent_error")
                        for t in report["tasks"]))
    return 0 if complete else 1


if __name__ == "__main__":
    raise SystemExit(main())
