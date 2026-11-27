"""Recovery selection and corrections do not change task or scoring semantics."""
import copy
import hashlib

import pytest

from examples.desktop_recovery import metrics_for, prepare_task, recovery_names, validate_readiness


def test_recovery_selects_infra_only_and_excludes_valid_budget_failures():
    summary = {"tasks": [
        {"task": "api", "status": "inference_error", "score": 0},
        {"task": "grader", "status": "blocked_preflight", "score": None},
        {"task": "setup", "status": "setup_or_evaluation_error", "score": None},
        {"task": "budget", "status": "budget_exhausted", "score": 0},
        {"task": "pass", "status": "completed", "score": 1}]}
    assert recovery_names(summary) == ["api", "grader", "setup"]


def test_setup_repair_preserves_instruction_and_evaluator_and_missing_grader():
    task = {"id": "osexpert_libreoffice_writer_libreoffice_writer_T7", "instruction": "fixture",
            "config": [{"type": "download", "parameters": {"files": [
                {"path": "/home/user/presentation_instruction_2023_Feb.docx"}]}}],
            "evaluator": {"func": "missing"}, "_preflight_errors": []}
    before = copy.deepcopy(task)
    fixed, changes = prepare_task(task, set())
    assert task == before
    assert fixed["instruction"] == before["instruction"]
    assert fixed["evaluator"] == before["evaluator"]
    assert len(changes) == 1
    assert fixed["config"][0]["parameters"]["files"][0]["path"].startswith("/home/user/Desktop/")
    assert fixed["_preflight_errors"] == ["Missing upstream evaluator: missing"]


def test_raw_zero_after_inference_error_is_not_an_effective_model_failure():
    values = metrics_for([{"status": "inference_error", "score": 0},
                         {"status": "blocked_preflight", "score": None},
                         {"status": "budget_exhausted", "score": 1},
                         {"status": "completed", "score": 0}])
    assert values == {"processed": 4, "valid": 2, "passed": 1,
                      "infrastructure_errors": 1, "missing_graders": 1}


def test_only_cleanup_launch_is_made_synchronous_and_scoring_is_preserved():
    task = {"id": "fixture", "evaluator": {"func": "native"}, "config": [
        {"type": "launch", "parameters": {"command": ["bash", "-c", "rm -rf /home/user/Downloads/*  && rm -rf /home/user/Desktop/*"]}},
        {"type": "launch", "parameters": {"command": ["gimp"]}}]}
    original = copy.deepcopy(task)
    fixed, changes = prepare_task(task, {"native"}, synchronous_cleanup=True)
    assert fixed["config"][0]["type"] == "execute"
    assert fixed["config"][1] == original["config"][1]
    assert fixed["evaluator"] == original["evaluator"]
    assert task == original and len(changes) == 1


@pytest.mark.parametrize("change", [{"ready": False}, {"validated_at_epoch": 500},
                                   {"credential_fingerprint": "other"}, {"largest_prompt_tokens": 3000},
                                   {"validated_min_interval_seconds": 30}])
def test_unready_stale_or_insufficient_quota_gate_never_authorizes_batch(change):
    report = {"ready": True, "model": "kimi-k3", "max_tokens": 4096, "largest_prompt_tokens": 93326,
              "base_url": "https://api-staging.flashflame.ai/v1",
              "credential_fingerprint": hashlib.sha256(b"fixture").hexdigest(),
              "validated_at_epoch": 990, "validated_min_interval_seconds": 20}
    report.update(change)
    with pytest.raises(ValueError):
        validate_readiness(report, "fixture", 20, now=1000)


def test_fresh_long_context_readiness_authorizes_same_key_and_validated_pacing():
    report = {"ready": True, "model": "kimi-k3", "base_url": "https://api-staging.flashflame.ai/v1",
              "max_tokens": 4096, "largest_prompt_tokens": 93326,
              "credential_fingerprint": hashlib.sha256(b"fixture").hexdigest(),
              "validated_at_epoch": 990, "validated_min_interval_seconds": 20}
    assert validate_readiness(report, "fixture", 20, now=1000) is report
