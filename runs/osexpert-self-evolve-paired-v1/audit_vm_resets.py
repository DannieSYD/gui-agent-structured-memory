"""Check existing VM lifecycle logs and native source bytes without contacting Docker."""
import hashlib
import json
from pathlib import Path
import subprocess
import time

ROOT = Path(__file__).resolve().parent
NATIVE = Path("/xuanwu-tank/center/dannie/projects/26summer/projects/self-evolving-agents/"
              "harness-repro/benchmarks/OSWorld")
SOURCE_PATHS = ("desktop_env/desktop_env.py", "desktop_env/providers/docker/provider.py")


def main():
    previous = json.loads((ROOT / "vm_reset_verification.json").read_text())
    manifest = json.loads((ROOT / "run_manifest.json").read_text())
    summary = json.loads((ROOT / "summary.json").read_text())
    progress = json.loads((ROOT / "progress.json").read_text())
    commit = manifest["osworld_commit"]
    sources = {}
    for name in SOURCE_PATHS:
        current = (NATIVE / name).read_bytes()
        recorded = subprocess.check_output(["git", "-C", str(NATIVE), "show", f"{commit}:{name}"])
        sources[name] = {"sha256": hashlib.sha256(current).hexdigest(),
                         "matches_declared_commit": current == recorded}
    lines = (ROOT / "environment.log").read_text().splitlines()
    counts = {
        "reverts": sum("Environment has been used, reverting to snapshot init_state..." in line
                       for line in lines),
        "starts": sum("Started container with ports" in line for line in lines),
        "stops": sum("Stopping VM..." in line for line in lines),
    }
    stop_errors = [line for line in lines
                   if line.startswith(("ERROR:", "WARNING:"))
                   and any(word in line.lower() for word in ("stop", "remove"))]
    counts["stop_errors"] = len(stop_errors)
    names = [row["task"] for row in summary["tasks"]]
    complete = (progress["state"] == "finished" and len(names) == len(set(names))
                and set(names) == set(manifest["task_names"]))
    closed_episodes = sum(row["status"] != "blocked_preflight" for row in summary["tasks"])
    active_episode = bool(progress.get("current_task"))
    closed_lifecycle = progress["state"] in {"finished", "interrupted"}
    checks = {
        "native_sources_equal_declared_commit": all(item["matches_declared_commit"]
                                                     for item in sources.values()),
        "one_start_per_closed_or_active_episode": counts["starts"] == closed_episodes + active_episode,
        "one_revert_between_started_episodes": counts["reverts"] == max(0, counts["starts"] - 1),
        "stop_count_matches_lifecycle": counts["stops"] == counts["starts"] - (not closed_lifecycle),
        "no_stop_or_remove_errors_logged": not stop_errors,
    }
    result = {"observed_at_epoch": time.time(), "native_commit": commit,
              "experiment_complete": complete,
              "scope": "Existing lifecycle logs and declared native source bytes. No Docker, VM, model "
                       "or network calls. A partial passing audit does not establish final cleanup.",
              "progress": progress, "closed_desktop_episodes": closed_episodes,
              "sources": sources, "runtime_log_counts": counts, "stop_error_lines": stop_errors,
              "checks": checks, "all_checks_passed": all(checks.values()),
              "verified_source_behavior": previous["verified_source_behavior"],
              "limitations": previous["limitations"]}
    target = ROOT / "vm_reset_verification.json"
    temporary = target.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    temporary.replace(target)
    print(json.dumps({key: result[key] for key in
                      ("experiment_complete", "closed_desktop_episodes", "runtime_log_counts",
                       "checks", "all_checks_passed")}))
    if not result["all_checks_passed"]:
        raise SystemExit("VM lifecycle audit mismatch; inspect or refresh after any snapshot race.")


if __name__ == "__main__":
    main()
