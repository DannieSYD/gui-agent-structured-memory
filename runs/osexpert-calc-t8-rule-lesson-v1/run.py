"""Prepare and run one Calc T8 episode with a lesson appended to the baseline prompt."""

import argparse
from functools import partial
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys


RUN = Path(__file__).resolve().parent
WORKSPACE = RUN.parents[1]
BASELINE = RUN.parent / "osexpert-long-horizon-kimi-baseline-v1"
TASK = "libreoffice_calc/libreoffice_calc_T8"
FROZEN_CACHE = RUN.parent / "osexpert-error-analysis-v1" / "frozen_cache"


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare-only", action="store_true")
    parser.add_argument("--base-url", help="Use an alternate model endpoint with --key-env")
    credentials = parser.add_mutually_exclusive_group()
    credentials.add_argument("--prompt-key", action="store_true", help="Use the runner's hidden key prompt")
    credentials.add_argument("--key-env", help="Environment variable holding the key for the selected endpoint")
    args = parser.parse_args()
    if args.base_url and not args.key_env:
        parser.error("Specify --key-env for the alternate endpoint")
    key = os.environ.get(args.key_env) if args.key_env and not args.prepare_only else None
    if args.key_env and not args.prepare_only and not key:
        parser.error(f"{args.key_env} is missing from the runner's environment")
    sys.path.insert(0, str(WORKSPACE / "OpenVLHarness"))
    from examples import osworld
    from examples.osexpert import asset_references

    manifest = json.loads((BASELINE / "run_manifest.json").read_text())
    command = json.loads(BASELINE.with_suffix(".job.json").read_text())["command"]
    upstream = Path(command[command.index("--osworld-repo") + 1])
    vm = Path(command[command.index("--vm") + 1])
    if not vm.is_file():
        parser.error(f"OSWorld disk image is unavailable: {vm}")
    baseline_prompt_hash = hashlib.sha256(osworld.SYSTEM_PROMPT.encode()).hexdigest()
    if baseline_prompt_hash != manifest["system_prompt_sha256"]:
        parser.error("The current base system prompt differs from the recorded baseline")
    lesson = (RUN / "lesson.txt").read_text().strip()
    prompt = osworld.SYSTEM_PROMPT + "\nExecution lesson:\n" + lesson + "\n"

    task_root = RUN / "tasks"
    task_file = task_root / f"{TASK}.json"
    source_task = WORKSPACE / "benchmarks/osexpert-long-horizon/tasks" / f"{TASK}.json"
    task = json.loads(source_task.read_text())
    if task["instruction"] != json.loads((BASELINE / TASK / "summary.json").read_text())["instruction"]:
        parser.error("The prepared instruction differs from the recorded baseline")
    task_file.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source_task, task_file)
    cache = RUN / "cache" / task["id"]
    cache.mkdir(parents=True, exist_ok=True)
    assets = []
    for asset in asset_references(task):
        source = FROZEN_CACHE / task["id"] / asset["cache_name"]
        target = cache / asset["cache_name"]
        shutil.copyfile(source, target)
        assets.append({"role": asset["role"], "name": target.name, "sha256": sha256(target)})

    settings = {key: manifest[key] for key in (
        "model", "base_url", "benchmark", "max_steps", "max_iterations", "max_tokens",
        "api_retries", "task_timeout", "pause",
    )}
    if args.base_url:
        settings["base_url"] = args.base_url
    output = RUN / "episode"
    osworld.atomic_json(RUN / "protocol.json", {
        "task": TASK, "settings": settings, "baseline": str(BASELINE), "osworld_repo": str(upstream),
        "vm": str(vm), "assets": assets, "task_sha256": sha256(task_file),
        "baseline_system_prompt_sha256": baseline_prompt_hash,
        "lesson_system_prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(),
        "baseline_runner_sha256": manifest["runner_sha256"],
        "current_runner_sha256": sha256(Path(osworld.__file__)),
        "baseline_base_url": manifest["base_url"],
    })
    (RUN / "system_prompt.txt").write_text(prompt)
    if args.prepare_only:
        return 0

    osworld.SYSTEM_PROMPT = prompt
    osworld.build_desktop_agent = partial(osworld.build_desktop_agent, system_prompt=prompt)
    if key:
        os.environ["FLASHFLAME_API_KEY"] = key
    sys.argv = [str(Path(osworld.__file__)), "--osworld-repo", str(upstream), "--vm", str(vm),
                "--task-root", str(task_root), "--task", TASK, "--cache-dir", str(cache.parent),
                "--output-dir", str(output)]
    for key, value in settings.items():
        sys.argv.extend(["--" + key.replace("_", "-"), str(value)])
    if args.prompt_key:
        sys.argv.append("--prompt-key")
    return osworld.main()


if __name__ == "__main__":
    raise SystemExit(main())
