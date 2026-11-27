"""Exercise evolution provenance, native grading compatibility and paired analysis offline."""
import copy
import json
from types import SimpleNamespace

import pytest

from examples.desktop_eval import evaluate_components
from examples.desktop_evolve import build_corpus, contract_evidence, retrieve_lessons, validate_lessons
from examples.desktop_experiment import compare_records, schedule_tasks


def test_null_expected_uses_unary_metric_and_restores_native_state(tmp_path):
    calls = []

    class Env:
        evaluator = {"func": ["unary", "binary"], "conj": "and",
            "result": [{"value": 1}, {"value": 2}], "expected": [None, {"value": 2}],
            "postconfig": ["save"]}
        metric = [lambda value: value, lambda value, expected: value == expected]
        result_getter = [lambda env, spec: spec["value"]] * 2
        expected_getter = [None, lambda env, spec: spec["value"]]
        metric_options = [{}, {}]

        def evaluate(self):
            calls.append(list(self.evaluator.get("postconfig", [])))
            result = self.result_getter(self, self.evaluator["result"])
            if "expected" in self.evaluator:
                return self.metric(result, self.expected_getter(self, self.evaluator["expected"]))
            return self.metric(result)

    env = Env()
    original = env.evaluator
    assert evaluate_components(env, tmp_path) == 1
    assert env.evaluator is original
    assert isinstance(env.metric, list)
    assert calls == [["save"], []]
    assert [row["score"] for row in json.loads((tmp_path / "grading_components.json").read_text())] == [1, 1]


@pytest.mark.parametrize("conjunction,scores,expected", [
    ("and", [1, 0], 0), ("and", [0.5, 1], 0.75),
    ("or", [0, 1], 1), ("or", [0.3, 0.5], 0.5)])
def test_aggregation_matches_native_semantics(tmp_path, conjunction, scores, expected):
    env = SimpleNamespace(evaluator={"func": ["a", "b"], "conj": conjunction},
        metric=[1, 2], result_getter=[None, None], expected_getter=[None, None],
        metric_options=[{}, {}])
    remaining = iter(scores)
    env.evaluate = lambda: next(remaining)
    assert evaluate_components(env, tmp_path) == expected


def test_corpus_does_not_read_transfer_trajectories(tmp_path):
    (tmp_path / "summary.json").write_text(json.dumps({"tasks": [
        {"task": "app/dev", "instruction": "development instruction", "status": "completed",
         "score": 1, "seconds": 10},
        {"task": "app/transfer", "instruction": "SECRET TRANSFER", "status": "completed", "score": 0}]}))
    directory = tmp_path / "app" / "dev"
    directory.mkdir(parents=True)
    (directory / "trajectory.json").write_text(json.dumps({"extra_records": {"trajectory": {
        "chat_history": [{"turn": 1, "assistant": {"content": "visible", "tool_calls": []},
                          "tool_responses": []}]}}}))
    corpus = build_corpus(tmp_path, ["app/dev"])
    assert len(corpus) == 1
    assert "SECRET TRANSFER" not in json.dumps(corpus)
    lesson = {"id": "observe", "scope": "general", "text": "Inspect the visible selection before modifying it.",
              "evidence": [{"task": "app/dev", "turn": 1}]}
    validate_lessons([lesson], corpus)
    invalid = copy.deepcopy(lesson)
    invalid["evidence"][0]["task"] = "app/transfer"
    with pytest.raises(ValueError, match="outside"):
        validate_lessons([invalid], corpus)


def test_retrieval_only_adds_general_and_matching_app_lessons():
    library = {"lessons": [{"id": "general", "scope": "general"},
                            {"id": "calc", "scope": "libreoffice_calc"},
                            {"id": "writer", "scope": "libreoffice_writer"}]}
    assert [row["id"] for row in retrieve_lessons(library, "libreoffice_calc/new_task")] == ["general", "calc"]


def test_schedule_is_reproducible_and_pairs_all_tasks_adjacent():
    schedule = schedule_tasks(["a/one", "a/two", "a/three"])
    assert schedule == schedule_tasks(["a/one", "a/two", "a/three"])
    assert len(set(schedule)) == 6
    for start in range(0, len(schedule), 2):
        assert schedule[start][1] == schedule[start + 1][1]
        assert schedule[start][0] != schedule[start + 1][0]


def test_paired_comparison_excludes_infrastructure_errors_and_known_grader_defects():
    rows = [
        {"variant": arm, "original_task": task, "score": score, "status": status}
        for arm, task, score, status in [
            ("control", "a/win", 0, "completed"), ("evolved", "a/win", 1, "completed"),
            ("control", "a/infra", 0, "inference_error"), ("evolved", "a/infra", 1, "completed"),
            ("control", "libreoffice_calc/libreoffice_calc_T9", 0, "completed"),
            ("evolved", "libreoffice_calc/libreoffice_calc_T9", 0, "completed")]]
    report = compare_records(rows, ["a/win", "a/infra", "libreoffice_calc/libreoffice_calc_T9"], [])
    assert report["all_released"]["paired"]["valid_pairs"] == 2
    assert report["audited"]["paired"]["valid_pairs"] == 1
    assert report["audited"]["paired"]["wins"] == ["a/win"]
    assert report["audited"]["control"]["infrastructure_errors"] == 1


def test_contract_counterexamples_are_generated_by_the_actual_validator():
    probes = {row["command"]: row["accepted"] for row in contract_evidence()["executable_probes"]}
    assert probes["pyautogui.typewrite('text', interval=0.05)"]
    assert probes["pyautogui.write('text')"]
    assert probes["pyautogui.click(10, 20, clicks=3)"]
    assert not probes["pyautogui.tripleClick(10, 20)"]
    assert not probes["pyautogui.screenshot()"]


@pytest.mark.parametrize("arm", ["control", "evolved"])
def test_real_agent_task_loop_applies_only_frozen_variant_policy(tmp_path, monkeypatch, arm):
    import io
    from PIL import Image
    from examples.desktop_experiment import run_task

    image = Image.new("RGB", (100, 60), "white")
    image.paste("black", (0, 0, 50, 60))
    output = io.BytesIO()
    image.save(output, format="PNG")

    class Desktop:
        evaluator = {"func": "fixture"}
        metric = None
        result_getter = None
        expected_getter = None
        metric_options = {}

        def reset(self, task_config):
            return {"screenshot": output.getvalue()}

        def step(self, command, pause):
            return {"screenshot": output.getvalue()}, 0, command == "DONE", {}

        def evaluate(self):
            return 1

    payloads = []

    class Transport:
        def __init__(self, *args):
            pass

        def __call__(self, payload):
            payloads.append(payload)
            if len(payloads) == 1:
                message = {"content": "", "tool_calls": [{"id": "finish", "type": "function",
                    "function": {"name": "Desktop_Action", "arguments": '{"command":"DONE"}'}}]}
            else:
                message = {"content": "<answer>Done</answer>"}
            return {"choices": [{"message": message}]}

        def summary(self):
            return {"requests": len(payloads)}

    monkeypatch.setattr("examples.desktop_experiment.ObservedTransport", Transport)
    library = {"development_tasks": [], "lessons": [
        {"id": "learned", "scope": "general", "text": "LESSON_FROM_DEVELOPMENT"}]}
    record = run_task(Desktop(), {"instruction": "fixture"}, "gimp/transfer", arm,
        SimpleNamespace(task_timeout=900, max_steps=50, base_url="https://fixture.invalid/v1"),
        "fixture", library, tmp_path / arm)
    assert record["score"] == 1
    assert record["status"] == "completed"
    assert record["fold"] == "transfer"
    assert record["steps"] == 1
    assert ("LESSON_FROM_DEVELOPMENT" in payloads[0]["messages"][0]["content"]) == (arm == "evolved")
    assert record["lesson_ids"] == (["learned"] if arm == "evolved" else [])
