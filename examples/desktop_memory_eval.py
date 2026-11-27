"""Fresh Calc T8 evaluation with a real structured-memory arm and optional control."""
import argparse
import hashlib
import io
import json
import logging
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time

from PIL import Image

from examples.desktop_eval import evaluate_components
from examples.desktop_parallel_recovery import TurnLimitedTransport
from examples.desktop_rate_limit import ProjectPacer
from examples.desktop_recovery import prepare_task
from examples.desktop_structured_memory import (
    MEMORY_PROMPT, RecordedCapability, StructuredMemory, TaskMemoryCapability)
from examples.osworld import DesktopCapability, build_desktop_agent, image_url, wait_for_desktop
from examples.osexpert import asset_references, exported_names


TASK = "libreoffice_calc/libreoffice_calc_T8"
SETTINGS = {"max_iterations": 75, "max_tokens": 4096, "api_retries": 10,
            "request_timeout": 180, "task_timeout": None, "max_steps": None,
            "pause": 2, "strict_turn_limit": True, "minimum_request_start_interval_seconds": 20}


def write(path, value):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str))
    temporary.replace(path)


def artifact_diagnostics(env, task, cache, *, input_path):
    """Runs after inference only; never returned through an agent capability."""
    import openpyxl
    from desktop_env.evaluators.metrics.table import compare_table

    result = Path(cache) / task["evaluator"]["result"]["dest"]
    gold = Path(cache) / task["evaluator"]["expected"]["dest"]
    report = {"after_inference_only": True, "result_available": result.is_file(),
              "reference_available": gold.is_file()}
    if not result.is_file() or not gold.is_file():
        return report
    report["native_rules"] = [{"rule": rule, "score": compare_table(str(result), str(gold), rules=[rule])}
                              for rule in task["evaluator"]["options"]["rules"]]
    source, actual = openpyxl.load_workbook(input_path), openpyxl.load_workbook(result)
    differences, fills, conditional, other_styles = [], {}, {}, []
    for name in source.sheetnames:
        if name not in actual:
            differences.append({"sheet": name, "missing": True}); continue
        a, b = source[name], actual[name]
        for address in sorted(set(a._cells) | set(b._cells)):
            x, y = a.cell(*address), b.cell(*address)
            if x.value != y.value:
                differences.append({"sheet": name, "cell": x.coordinate,
                                    "input": x.value, "output": y.value})
            changed = [field for field in ["font", "border", "alignment", "number_format", "protection"]
                       if str(getattr(x, field)) != str(getattr(y, field))]
            if changed: other_styles.append({"sheet": name, "cell": x.coordinate, "properties": changed})
        fills[name] = [{"cell": cell.coordinate, "rgb": cell.fill.fgColor.rgb}
                       for cell in b._cells.values() if cell.fill.patternType == "solid"
                       and cell.fill.fgColor.type == "rgb"]
        conditional[name] = [{"range": str(key.sqref), "rules": [str(rule) for rule in rules]}
                             for key, rules in b.conditional_formatting._cf_rules.items()]
    report.update(cell_value_change_count=len(differences), cell_value_changes=differences,
                  hidden_rows={name: [i for i, row in actual[name].row_dimensions.items() if row.hidden]
                               for name in actual.sheetnames},
                  autofilter={name: actual[name].auto_filter.ref for name in actual.sheetnames},
                  direct_solid_fills=fills, conditional_formats=conditional,
                  non_background_style_difference_count=len(other_styles), non_background_style_differences=other_styles,
                  result_sha256=hashlib.sha256(result.read_bytes()).hexdigest(),
                  input_sha256=hashlib.sha256(Path(input_path).read_bytes()).hexdigest(),
                  style_scope="Native style rule plus direct fills/conditional rules; blank regions are included by the unchanged native metric.")
    return report


def run_arm(arm, args, task, pacer, *, memory_protocol=None, transport_base=None):
    from desktop_env.desktop_env import DesktopEnv

    directory = args.output_dir / arm / TASK
    directory.mkdir(parents=True)
    started = time.monotonic(); env = None; store = None; desktop = None; transport = None
    row = {"arm": arm, "task": TASK, "score": None, "status": "initializing", "settings": getattr(args, "settings", SETTINGS),
           "fresh_inference": False, "native_grader_changed": False}
    try:
        env = DesktopEnv(provider_name="docker", path_to_vm=str(args.vm), action_space="pyautogui",
            headless=True, require_a11y_tree=False, cache_dir=str(args.output_dir / "cache" / arm), client_password="password")
        observation = wait_for_desktop(env, env.reset(task_config=task))
        (directory / "0000.png").write_bytes(observation["screenshot"])
        desktop = DesktopCapability(env, directory, max_steps=None, pause=2, deadline=None)
        from examples.osworld import SYSTEM_PROMPT
        memory_prompt = memory_protocol.MEMORY_PROMPT if memory_protocol else MEMORY_PROMPT
        system_prompt = getattr(memory_protocol, 'SYSTEM_PROMPT', SYSTEM_PROMPT) if memory_protocol else SYSTEM_PROMPT
        prompt = system_prompt + (memory_prompt if arm == "memory" else "")
        agent = build_desktop_agent({"alias": "kimi-k3", "base": args.base_url,
            "key": os.environ["FLASHFLAME_API_KEY"], "max_tokens": 4096, "timeout": 180, "retry": 10},
            desktop, max_iterations=75, system_prompt=prompt)
        if arm == "memory":
            memory_type = memory_protocol.StructuredMemory if memory_protocol else StructuredMemory
            wrapper_type = memory_protocol.RecordedCapability if memory_protocol else RecordedCapability
            capability_type = memory_protocol.TaskMemoryCapability if memory_protocol else TaskMemoryCapability
            store = memory_type(directory / "memory")
            agent.memory_factory = lambda: store
            agent.capabilities = {name: wrapper_type(capability) for name, capability in agent.capabilities.items()}
            agent.capabilities["Task_Memory"] = capability_type()
            agent.json_schema = [capability.public_schema() for capability in agent.capabilities.values()]
        agent.adapter.profile = {**agent.adapter.profile, "extra_final_request": False}
        # Capture the actual prepared policy before the first request so an
        # interrupted rollout still has prompt/schema provenance.
        write(directory / "agent_policy.json", {"system_prompt": prompt, "tools": [cap.public_schema() for cap in agent.capabilities.values()]})
        row["system_prompt_sha256"] = hashlib.sha256(prompt.encode()).hexdigest()

        base_transport = transport_base or TurnLimitedTransport

        class ObservedMemoryTransport(base_transport):
            def __call__(self, payload):
                if self.requests >= 75:
                    raise RuntimeError("Reached max_iterations (75) logical model requests")
                if store is not None:
                    store.note_model_request(payload, self.requests + 1)
                if not self.requests:
                    write(directory / "api_parameters.json", {key: value for key, value in payload.items()
                          if key not in {"messages", "tools"}})
                return super().__call__(payload)

        transport = ObservedMemoryTransport(agent.adapter, directory, None, pacer=pacer)
        agent.adapter.requester = transport
        width, height = Image.open(io.BytesIO(observation["screenshot"])).size
        result = agent.generate([
            {"type": "image", "value": image_url(observation["screenshot"])},
            {"type": "text", "value": f"Task: {task['instruction']}\nDesktop: {width}x{height} pixels. Model turn budget: 75. No separate desktop-step limit."}], task_id=TASK)
        write(directory / "trajectory.json", result)
        error = result["extra_records"]["trajectory"].get("error")
        status = "budget_exhausted" if error and "max_iterations" in error else "inference_error" if error else "completed"
        row.update(status=status, prediction=result["prediction"], agent_error=error,
                   steps=len(desktop.steps), api=transport.summary(),
                   system_prompt_sha256=hashlib.sha256(prompt.encode()).hexdigest(),
                   usage=result["extra_records"].get("usage", {}))
        # The original Calc T8 scalar evaluator, reference and options are unchanged.
        row["score"] = evaluate_components(env, directory)
        (directory / "result.txt").write_text(str(row["score"]))
        input_asset = next(asset for asset in asset_references(task) if asset["role"] == "input")
        diagnostics = artifact_diagnostics(env, task, env.cache_dir,
            input_path=Path(env.cache_dir) / input_asset["cache_name"])
        write(directory / "artifact_diagnostics.json", diagnostics)
        if store is not None:
            root = store.nodes["task"]
            if getattr(store, 'PRESERVE_MODEL_STATE_AFTER_GRADING', False):
                root['native_verification']={"score":row['score'],"after_inference_only":True}
                conclusion=store.user_conclusion(row['prediction'],row['score'],error)
                row['raw_model_prediction']=row['prediction']
                row['prediction']=conclusion['user_visible_text']
                row['user_visible_conclusion']=conclusion
                write(directory/'user_visible_conclusion.json',conclusion)
            else:
                root.update(status="done" if row["score"] == 1 and not error else "error" if error else "unconfirmed",
                            verified=row["score"] == 1 and not error, error_unresolved=bool(error),
                            native_verification={"score": row["score"], "after_inference_only": True})
            store.record("Native_Grader_after_inference", "Inference has ended; not exposed to the agent",
                         json.dumps({"score": row["score"], "agent_error": error}),
                         **({"target_node": "task"} if memory_protocol else {}))
            refs_path = store.directory / "reference_reads.jsonl"
            reads = [json.loads(line) for line in refs_path.read_text().splitlines()] if refs_path.exists() else []
            kinds = {item["ref"]["kind"] for read in reads for item in read["refs"]}
            row["memory_evidence"] = {"snapshots": len(store.snapshots), "records": len(store.records),
                "model_requests_with_memory_input": sum(bool(read["snapshot_ids"]) for read in store.model_reads),
                "reference_read_operations": len(reads), "reference_kinds_actually_read": sorted(kinds),
                "crop_files": len(list(store.directory.glob("ref-*.png"))),
                "actual_reference_usage_verified": kinds == {"text", "mermaid", "image"},
                "subtask_completion_is_model_verified": getattr(store, 'PROTOCOL_VERSION', '') != 'pixel-bounded-assessment-v3',
                "model_assessments_are_independent_validation": False, "logical_parallelism_only": True,
                "desktop_operations_serial": True}
            write(directory / "memory_evidence.json", row["memory_evidence"])
            if getattr(store, 'PRESERVE_MODEL_STATE_AFTER_GRADING', False):
                requirements=store.final_state()['requirements']
                row['memory_evidence']['claim_assurance_counts']={
                    level:sum(r['verified'] and r['level']==level for r in requirements) for level in ['M','P']}
                row['memory_evidence']['unconfirmed_claims']=sum(not r['verified'] for r in requirements)
                row['memory_evidence']['subtask_completion_is_model_verified']=any(r['verified'] and r['level']=='M' for r in requirements)
                write(directory/'memory_evidence.json',row['memory_evidence'])
    except Exception as error:
        key = os.environ.get("FLASHFLAME_API_KEY", "")
        text = f"{type(error).__name__}: {error}"
        row.update(status="setup_or_evaluation_error", error=text.replace(key, "[REDACTED]") if key else text)
    finally:
        if desktop is not None: row.setdefault("steps", len(desktop.steps))
        if transport is not None: row.setdefault("api", transport.summary())
        row["fresh_inference"] = bool(transport is not None and transport.requests)
        if env is not None: env.close()
    row["seconds"] = round(time.monotonic() - started, 2)
    write(directory / "summary.json", row)
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepared", type=Path, required=True)
    parser.add_argument("--osworld-repo", type=Path, required=True)
    parser.add_argument("--vm", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--wait-run", type=Path)
    parser.add_argument("--with-control", action="store_true")
    parser.add_argument("--base-url", default="https://api-staging.flashflame.ai/v1")
    args = parser.parse_args()
    if not os.environ.get("FLASHFLAME_API_KEY"): parser.error("Set FLASHFLAME_API_KEY")
    args.output_dir = args.output_dir.resolve(); args.output_dir.mkdir(parents=True, exist_ok=False)
    args.osworld_repo = args.osworld_repo.resolve(); args.vm = args.vm.resolve()
    sys.path.insert(0, str(args.osworld_repo))
    logging.basicConfig(filename=str(args.output_dir / "environment.log"), level=logging.INFO)
    names = exported_names(args.osworld_repo / "desktop_env/evaluators/metrics/__init__.py")
    task, repairs = prepare_task(json.loads((args.prepared / "tasks" / (TASK + ".json")).read_text()), names, synchronous_cleanup=True)
    assert not task["_preflight_errors"]
    write(args.output_dir / "task.json", task)
    arms = ["memory", "control"] if args.with_control else ["memory"]
    hashes = {}
    snapshot = args.output_dir / "source_snapshot"; snapshot.mkdir()
    for filename in ["desktop_memory_eval.py", "desktop_structured_memory.py", "osworld.py", "desktop_eval.py",
                     "desktop_rate_limit.py", "desktop_parallel_recovery.py", "desktop_recovery.py",
                     "desktop_experiment.py", "desktop_grading_repairs.py", "desktop_missing_graders.py", "desktop_evolve.py"]:
        path = Path(__file__).with_name(filename); shutil.copyfile(path, snapshot / filename)
        hashes[filename] = hashlib.sha256(path.read_bytes()).hexdigest()
    assets = []
    for arm in arms:
        cache = args.output_dir / "cache" / arm / task["id"]; cache.mkdir(parents=True)
        for asset in asset_references(task):
            source = args.prepared / "cache" / task["id"] / asset["cache_name"]
            shutil.copyfile(source, cache / asset["cache_name"])
            if arm == "memory": assets.append({**asset, "sha256": hashlib.sha256(source.read_bytes()).hexdigest()})
    report = {"task": TASK, "model": "kimi-k3", "base_url": args.base_url, "host": socket.gethostname(), "settings": SETTINGS, "tasks": [], "arms": arms,
              "input_assets": assets, "source_sha256": hashes, "setup_repairs": repairs,
              "memory_scope": "experimental recursive DAG and exact multimodal refs; not a generic lesson; model-verified subtasks, native full-task grader after inference"}
    report["runtime_git_commit"] = subprocess.check_output(["git", "-C", str(Path(__file__).resolve().parents[1]), "rev-parse", "HEAD"], text=True).strip()
    report["osworld_git_commit"] = subprocess.check_output(["git", "-C", str(args.osworld_repo), "rev-parse", "HEAD"], text=True).strip()
    report["task_sha256"] = hashlib.sha256((args.output_dir / "task.json").read_bytes()).hexdigest()
    write(args.output_dir / "manifest.json", report)
    if args.wait_run:
        write(args.output_dir / "progress.json", {"state": "waiting_for_existing_batch", "finished": 0, "total": len(arms)})
        while json.loads((args.wait_run / "progress.json").read_text())["state"] != "finished": time.sleep(5)
    started = time.monotonic(); pacer = ProjectPacer(min_interval=20)
    for arm in arms:
        write(args.output_dir / "progress.json", {"state": "running", "arm": arm, "finished": len(report["tasks"]), "total": len(arms)})
        row = run_arm(arm, args, task, pacer); report["tasks"].append(row)
        write(args.output_dir / "summary.json", report)
        if arm == "memory" and row["status"] in {"inference_error", "setup_or_evaluation_error"}:
            if args.with_control:
                report["control_skipped_reason"] = f"Memory arm ended with {row['status']}; optional control not started."
            break
    report["wall_seconds"] = round(time.monotonic() - started, 2)
    write(args.output_dir / "summary.json", report)
    write(args.output_dir / "progress.json", {"state": "finished", "finished": len(report["tasks"]),
          "total": len(arms), "wall_seconds": report["wall_seconds"]})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
