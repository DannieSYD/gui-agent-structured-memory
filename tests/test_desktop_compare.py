"""Use exact paired outcomes, not unmatched marginal rates, for significance."""
import json
import hashlib

from examples.desktop_compare import build_report, paired_test, response_diagnostics
from examples.desktop_experiment import compare_records


def test_no_discordance_and_balanced_discordance_are_not_significant():
    assert paired_test(0, 0) == 1
    assert paired_test(3, 3) == 1


def test_two_sided_exact_test_is_symmetric():
    assert paired_test(6, 0) == 0.03125
    assert paired_test(0, 6) == 0.03125


def test_report_leads_with_same_pair_counts_excluding_unmatched_success(tmp_path):
    rows = [{"task": f"{arm}/{task}", "original_task": task, "variant": arm,
             "score": score, "status": status, "seconds": 0}
            for arm, task, score, status in [
                ("control", "app/paired", 1, "completed"),
                ("evolved", "app/paired", 0, "completed"),
                ("control", "app/unmatched", None, "inference_error"),
                ("evolved", "app/unmatched", 1, "completed")]]
    library = b"{}"
    (tmp_path / "library.json").write_bytes(library)
    (tmp_path / "run_manifest.json").write_text(json.dumps({
        "library_sha256": hashlib.sha256(library).hexdigest(), "code_sha256": {}}))
    (tmp_path / "summary.json").write_text(json.dumps({
        "task_names": [row["task"] for row in rows], "tasks": rows,
        "development_tasks": [], "audit_exclusions": {}}))
    (tmp_path / "progress.json").write_text(json.dumps({"state": "finished"}))
    (tmp_path / "comparison.json").write_text(json.dumps(compare_records(
        rows, ["app/paired", "app/unmatched"], [])))
    markdown, details = build_report(tmp_path)
    lead = markdown.split("## 按预先声明的范围汇总", 1)[0]
    assert details["complete"]
    assert "对照版 1/1" in lead
    assert "经验库版 0/1" in lead
    assert "经验库版 1/2" not in lead


def test_truncation_is_distinguished_from_malformed_response_and_http_errors(tmp_path):
    directory = tmp_path / "arm" / "app" / "task"
    directory.mkdir(parents=True)
    events = [{"event": "api_attempt", "status_code": 503},
              {"event": "api_attempt", "status_code": 200},
              {"event": "model_response", "finish_reason": "length", "tool_calls": 0},
              {"event": "model_response", "finish_reason": None, "tool_calls": 0},
              {"event": "model_response", "finish_reason": "tool_calls", "tool_calls": 1}]
    (directory / "api_requests.jsonl").write_text("\n".join(json.dumps(event) for event in events))
    (directory / "trajectory.json").write_text(json.dumps({"extra_records": {"trajectory": {
        "chat_history": [{"tool_responses": [
            {"ok": False, "error": {"code": "invalid_tool_arguments"}},
            {"ok": False, "error": {"code": "invalid_tool_arguments"}},
            {"ok": True}, {}]}]}}}))
    diagnostics = response_diagnostics(tmp_path, [{"task": "arm/app/task", "usage": {
        "total": {"completion_tokens_details": {"reasoning_tokens": 123}}}}])
    assert diagnostics["http_status_counts"] == {"503": 1, "200": 1}
    assert diagnostics["token_limit_responses_without_tool_call"] == 1
    assert diagnostics["reasoning_tokens"] == 123
    assert diagnostics["failed_tool_calls"] == 2
    assert diagnostics["failed_tool_turns"] == 1
    assert diagnostics["tool_error_codes"] == {"invalid_tool_arguments": 2}
