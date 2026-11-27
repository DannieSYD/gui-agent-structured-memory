"""Prepare the released OSExpert Long-Horizon tasks for the desktop runner."""
import argparse
import ast
import concurrent.futures
import copy
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
from urllib.parse import urlparse
import uuid

import requests


def normalize_task(source, name):
    """Add runtime identity and merge initialization without changing scoring."""
    task = copy.deepcopy(source)
    task["id"] = "osexpert_" + name.replace("/", "_")
    task["config"] = list(task.get("config") or []) + list(task.get("initialization") or [])
    return task


def asset_references(task):
    """Return setup downloads and host-only reference files with native cache names."""
    assets = []
    for step in task["config"]:
        if step["type"] == "download":
            for item in step["parameters"]["files"]:
                url = item["url"]
                cache_name = f"{uuid.uuid5(uuid.NAMESPACE_URL, url)}_{Path(item['path']).name}"
                assets.append({"url": url, "cache_name": cache_name, "role": "input"})
    expected = task["evaluator"].get("expected") or []
    for item in expected if isinstance(expected, list) else [expected]:
        if item and item.get("type") == "cloud_file":
            urls = item["path"] if item.get("multi") else [item["path"]]
            dests = item["dest"] if item.get("multi") else [item["dest"]]
            assets.extend({"url": url, "cache_name": dest, "role": "reference"}
                          for url, dest in zip(urls, dests))
    return assets


def exported_names(path):
    """Read the evaluator registry without importing heavyweight dependencies."""
    return {alias.asname or alias.name for node in ast.walk(ast.parse(path.read_text()))
            if isinstance(node, ast.ImportFrom) for alias in node.names}


def preflight_errors(task, metrics):
    functions = task["evaluator"]["func"]
    functions = [functions] if isinstance(functions, str) else functions
    errors = [f"Missing upstream evaluator: {name}" for name in functions if name not in metrics]
    if task.get("State_Init_actions") or task.get("State_Init_INST"):
        errors.append("This adapter requires empty State_Init_actions/State_Init_INST")
    if task["evaluator"].get("postconfig_actions"):
        errors.append("This adapter requires empty evaluator.postconfig_actions")
    return errors


def download_asset(url, asset_dir):
    path = asset_dir / (hashlib.sha256(url.encode()).hexdigest() + Path(urlparse(url).path).suffix)
    if not path.exists():
        response = requests.get(url, timeout=(10, 90))
        response.raise_for_status()
        if not response.content:
            raise ValueError("Empty asset response")
        temporary = path.with_suffix(path.suffix + ".tmp")
        temporary.write_bytes(response.content)
        temporary.replace(path)
    return {"path": str(path), "bytes": path.stat().st_size,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--osexpert-repo", type=Path, required=True)
    parser.add_argument("--osworld-repo", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    root = args.osexpert_repo.resolve()
    source_root = root / "OSWorld/evaluation_examples_expert/OSExpert_Eval/long_horizon_json"
    source_files = sorted(source_root.glob("*/*.json"))
    if len(source_files) != 30:
        parser.error(f"Expected the released 30-task Long-Horizon subset; found {len(source_files)}")
    output = args.output_dir.resolve()
    task_dir = output / "tasks"
    asset_dir = output / "assets"
    asset_dir.mkdir(parents=True, exist_ok=True)
    task_dir.mkdir(parents=True, exist_ok=True)
    metrics = exported_names(args.osworld_repo / "desktop_env/evaluators/metrics/__init__.py")
    tasks = []
    for source in source_files:
        name = source.relative_to(source_root).with_suffix("").as_posix()
        task = normalize_task(json.loads(source.read_text()), name)
        assets = asset_references(task)
        tasks.append({"name": name, "task": task, "assets": assets,
                      "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
                      "errors": preflight_errors(task, metrics)})
    urls = sorted({asset["url"] for row in tasks for asset in row["assets"]})
    fetched = {}
    failures = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        futures = {pool.submit(download_asset, url, asset_dir): url for url in urls}
        for future in concurrent.futures.as_completed(futures):
            url = futures[future]
            try:
                fetched[url] = future.result()
            except Exception as exc:
                failures[url] = f"{type(exc).__name__}: {exc}"
    report = {"benchmark": "OSExpert-Eval/Long-Horizon",
        "osexpert_commit": subprocess.check_output(["git", "-C", str(root), "rev-parse", "HEAD"], text=True).strip(),
        "osworld_commit": subprocess.check_output(["git", "-C", str(args.osworld_repo), "rev-parse", "HEAD"], text=True).strip(),
        "assets": fetched, "asset_errors": failures, "tasks": []}
    for row in tasks:
        task = row["task"]
        cache = output / "cache" / task["id"]
        cache.mkdir(parents=True, exist_ok=True)
        for asset in row["assets"]:
            if asset["url"] in failures:
                row["errors"].append(f"Unavailable {asset['role']}: {failures[asset['url']]}")
            else:
                target = (cache / asset["cache_name"]).resolve()
                if not target.is_relative_to(cache.resolve()):
                    raise ValueError("Asset destination escapes the task cache")
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(fetched[asset["url"]]["path"], target)
        task["_preflight_errors"] = row["errors"]
        destination = task_dir / (row["name"] + ".json")
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(json.dumps(task, indent=2, ensure_ascii=False))
        report["tasks"].append({key: row[key] for key in ("name", "source_sha256", "errors")})
    (output / "task_list.json").write_text(json.dumps([row["name"] for row in tasks], indent=2))
    (output / "preflight.json").write_text(json.dumps(report, indent=2, ensure_ascii=False))
    ready = sum(not row["errors"] for row in tasks)
    print(json.dumps({"total": len(tasks), "ready": ready, "blocked": len(tasks) - ready,
                      "downloaded_assets": len(fetched), "asset_errors": len(failures),
                      "report": str(output / "preflight.json")}), flush=True)
    for row in tasks:
        if row["errors"]:
            print(json.dumps({"task": row["name"], "errors": row["errors"]}), flush=True)
    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
