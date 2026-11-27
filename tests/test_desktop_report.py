"""Do not count infrastructure failures as model successes or silently change coverage."""
import json

from examples.desktop_report import build_report


def test_infrastructure_score_is_excluded_and_blocked_coverage_stays_visible(tmp_path):
    rows = [
        {"task": "a", "status": "completed", "score": 1.0},
        {"task": "b", "status": "inference_error", "score": 1.0},
        {"task": "c", "status": "budget_exhausted", "score": 0.0},
        {"task": "d", "status": "blocked_preflight", "score": None},
    ]
    (tmp_path / "summary.json").write_text(json.dumps({"task_names": list("abcd"),
        "tasks": rows, "benchmark": "fixture", "model": "fixture"}))
    (tmp_path / "progress.json").write_text(json.dumps({"state": "finished", "current_task": None}))
    (tmp_path / "preflight.json").write_text(json.dumps({"tasks": [
        {"name": "d", "errors": ["missing grader"]}]}))
    report = build_report(tmp_path)
    assert report["eligible_tasks"] == 3
    assert report["valid_model_evaluations"] == 2
    assert report["successful_tasks"] == 1
    assert report["success_rate_on_valid_evaluations"] == 0.5
    assert report["valid_evaluation_coverage"] == 2 / 3
    assert report["infrastructure_error_tasks"] == ["b"]


def test_empty_run_has_no_accuracy_claim(tmp_path):
    (tmp_path / "summary.json").write_text(json.dumps({"task_names": ["a"],
        "tasks": [], "benchmark": "fixture", "model": "fixture"}))
    (tmp_path / "progress.json").write_text(json.dumps({"state": "running", "current_task": "a"}))
    report = build_report(tmp_path)
    assert report["success_rate_on_valid_evaluations"] is None
    assert report["valid_evaluation_coverage"] == 0
