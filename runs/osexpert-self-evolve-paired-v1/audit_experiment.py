"""Independent provenance and arithmetic checks; no model, VM or network access."""
import ast
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import uuid


ROOT = Path(__file__).resolve().parent
WORKSPACE = ROOT.parent.parent


def read(path):
    return json.loads(path.read_text())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    manifest = read(ROOT / "run_manifest.json")
    summary = read(ROOT / "summary.json")
    progress = read(ROOT / "progress.json")
    comparison = read(ROOT / "comparison.json")
    library = read(ROOT / "library.json")
    job = read(ROOT.with_suffix(".job.json"))
    original = WORKSPACE / "runs/osexpert-long-horizon-kimi-baseline-v1"
    original_rows = {row["task"]: row for row in read(original / "summary.json")["tasks"]}
    library_source = Path(job["command"][job["command"].index("--library") + 1])
    corpus_path = library_source.parent / "development_corpus.json"
    corpus = read(corpus_path)
    assert digest(ROOT / "library.json") == manifest["library_sha256"] == digest(library_source)
    assert digest(corpus_path) == library["corpus_sha256"]
    assert {row["task"] for row in corpus} == set(library["development_tasks"])
    for row in corpus:
        assert digest(original / row["task"] / "trajectory.json") == row["trajectory_sha256"]
    for name, value in manifest["code_sha256"].items():
        assert digest(ROOT / "source_snapshot" / name) == value, name
    tree = ast.parse((ROOT / "source_snapshot/osworld.py").read_text())
    base_prompt = next(ast.literal_eval(node.value) for node in tree.body
        if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name)
            and target.id == "SYSTEM_PROMPT" for target in node.targets))
    assert hashlib.sha256(base_prompt.encode()).hexdigest() == read(original / "run_manifest.json")["system_prompt_sha256"]
    assert summary["settings"] == manifest["settings"]
    names = set(manifest["task_config_sha256"])
    prepared = WORKSPACE / "benchmarks/osexpert-long-horizon/tasks"
    asset_manifest = read(prepared.parent / "preflight.json")["assets"]
    asset_records = []
    blocked = set()
    for name in names:
        config_path = ROOT / "task_definitions" / (name + ".json")
        assert digest(config_path) == manifest["task_config_sha256"][name]
        task, source = read(config_path), read(prepared / (name + ".json"))
        assert task["instruction"] == source["instruction"] == original_rows[name]["instruction"]
        assert task["evaluator"] == source["evaluator"]
        if name == "libreoffice_writer/libreoffice_writer_T7":
            for step in source["config"]:
                if step["type"] == "download":
                    for item in step["parameters"]["files"]:
                        if item["path"] == "/home/user/presentation_instruction_2023_Feb.docx":
                            item["path"] = "/home/user/Desktop/presentation_instruction_2023_Feb.docx"
        assert task == source, name
        references = []
        for step in task["config"]:
            if step["type"] == "download":
                for item in step["parameters"]["files"]:
                    url = item["url"]
                    filename = f"{uuid.uuid5(uuid.NAMESPACE_URL, url)}_{Path(item['path']).name}"
                    references.append(("input", url, filename))
        targets = task["evaluator"].get("expected") or []
        for target in targets if isinstance(targets, list) else [targets]:
            if target and target.get("type") == "cloud_file":
                urls = target["path"] if target.get("multi") else [target["path"]]
                destinations = target["dest"] if target.get("multi") else [target["dest"]]
                assert len(urls) == len(destinations)
                references.extend(("reference", url, filename) for url, filename in zip(urls, destinations))
        for role, url, filename in sorted(set(references)):
            expected_digest = asset_manifest[url]["sha256"]
            paths = [prepared.parent / "cache" / task["id"] / filename]
            paths.extend(ROOT / "cache" / arm / task["id"] / filename for arm in ("control", "evolved"))
            for path in paths:
                assert digest(path) == expected_digest, str(path)
            asset_records.append({"task": name, "role": role, "url": url,
                                  "cache_name": filename, "sha256": expected_digest})
        if task.get("_preflight_errors"):
            blocked.add(name)
    expected = {f"{arm}/{name}" for arm in ["control", "evolved"] for name in names}
    assert set(manifest["task_names"]) == expected
    assert len(manifest["task_names"]) == len(expected) == 60
    for start in range(0, 60, 2):
        first, second = manifest["task_names"][start:start + 2]
        assert first.split("/", 1)[1] == second.split("/", 1)[1]
        assert first.split("/", 1)[0] != second.split("/", 1)[0]
    rows = summary["tasks"]
    assert len({row["task"] for row in rows}) == len(rows)
    assert {row["task"] for row in rows}.issubset(expected)
    by_arm = {arm: {} for arm in ["control", "evolved"]}
    for row in rows:
        arm, name = row["variant"], row["original_task"]
        assert row["task"] == f"{arm}/{name}"
        assert row["instruction"] == original_rows[name]["instruction"]
        by_arm[arm][name] = row
        folder = ROOT / row["task"]
        if row["status"] == "blocked_preflight":
            assert name in blocked and row["score"] is None
            continue
        policy_path = folder / "agent_policy.json"
        if policy_path.exists():
            policy = read(policy_path)
            selected = [lesson for lesson in library["lessons"]
                if arm == "evolved" and lesson["scope"] in {"general", name.split("/")[0]}]
            assert policy["lesson_ids"] == row["lesson_ids"] == [lesson["id"] for lesson in selected]
            assert hashlib.sha256(policy["system_prompt"].encode()).hexdigest() == row["system_prompt_sha256"]
            assert policy["system_prompt"].startswith(base_prompt)
            if arm == "control":
                assert policy["system_prompt"] == base_prompt
            for lesson in selected:
                assert lesson["text"] in policy["system_prompt"]
        if "api" in row:
            events = [json.loads(line) for line in (folder / "api_requests.jsonl").read_text().splitlines()]
            assert row["api"]["requests"] == sum(event["event"] == "model_request" for event in events)
            assert row["api"]["attempts"] == sum(event["event"] == "api_attempt" for event in events)
            for event in events:
                if event["event"] == "model_request":
                    assert 0 <= event["attempts"] <= manifest["settings"]["api_retries"] + 1
        if row.get("score") is not None:
            assert math.isfinite(row["score"]) and 0 <= row["score"] <= 1
            components = read(folder / "grading_components.json")
            scores = [item["score"] for item in components if "score" in item]
            config = read(ROOT / "task_definitions" / (name + ".json"))["evaluator"]
            conjunction = config.get("conj", "and")
            if conjunction == "and" and 0 in scores:
                value = 0
            elif conjunction == "or" and 1 in scores:
                value = 1
            else:
                assert len(scores) == len(components)
                value = sum(scores) / len(scores) if conjunction == "and" else max(scores)
            assert abs(row["score"] - value) < 1e-12

    def valid(row):
        return row is not None and row["status"] in {"completed", "budget_exhausted"} and row.get("score") is not None

    exclusions = set(manifest["audit_exclusions"])
    development = set(library["development_tasks"])
    scopes = {"all_released": names, "audited": names - exclusions,
              "development": (names & development) - exclusions,
              "transfer": names - development - exclusions}
    for scope, selected in scopes.items():
        observed = comparison[scope]
        assert observed["defined_tasks"] == len(selected)
        assert observed["eligible_tasks"] == len(selected - blocked)
        for arm, values in by_arm.items():
            selected_rows = [row for name, row in values.items() if name in selected]
            scored = [row for row in selected_rows if valid(row)]
            assert observed[arm]["processed"] == len(selected_rows)
            assert observed[arm]["valid"] == len(scored)
            assert observed[arm]["passed"] == sum(row["score"] == 1 for row in scored)
        paired = {name for name in selected if all(valid(by_arm[arm].get(name)) for arm in by_arm)}
        wins = {name for name in paired if by_arm["control"][name]["score"] != 1 and by_arm["evolved"][name]["score"] == 1}
        losses = {name for name in paired if by_arm["control"][name]["score"] == 1 and by_arm["evolved"][name]["score"] != 1}
        assert observed["paired"]["valid_pairs"] == len(paired)
        assert set(observed["paired"]["wins"]) == wins
        assert set(observed["paired"]["regressions"]) == losses
        assert observed["paired"]["net_successes"] == len(wins) - len(losses)
    complete = progress["state"] == "finished" and len(rows) == 60
    (ROOT / "input_asset_equivalence.json").write_text(json.dumps({
        "all_three_caches_match_download_manifest": True,
        "task_asset_entries": len(asset_records),
        "distinct_urls": len({item["url"] for item in asset_records}),
        "records": asset_records}, indent=2))
    result = {"all_checks_passed_for_current_records": True, "experiment_complete": complete,
        "matching_task_asset_entries": len(asset_records),
        "completed_records": len(rows), "required_records": 60,
        "status_counts": dict(Counter(row["status"] for row in rows)),
        "provenance": "Library, development corpus, original trajectories, frozen source, original control prompt, task instructions, evaluators, permitted setup correction, randomized paired schedule, both arms' input/reference bytes versus the download manifest.",
        "outcome_checks": "All recorded policies, API counts/retry caps, native score aggregation and independent paired counts.",
        "limitations": ["Retrospective development split.", "Teacher received the aggregate count of deadline successes.",
                         "Checks do not prove that every native evaluator is semantically correct.",
                         "A passing partial audit does not establish completion of the full experiment."]}
    (ROOT / "provenance_audit.json").write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
