"""OSExpert task normalization and API failure handling stay offline."""
import copy
import json
from unittest.mock import Mock

import pytest
import requests

from examples.osexpert import asset_references, normalize_task, preflight_errors
from examples.osworld import MeasuredTransport
from openvlharness.services.models import ModelAdapter


def test_normalization_preserves_scoring_and_merges_initialization():
    source = {"instruction": "Edit the document", "config": [{"type": "open"}],
              "initialization": [{"type": "sleep"}],
              "evaluator": {"func": ["first", "second"], "conj": "and"}}
    before = copy.deepcopy(source)
    result = normalize_task(source, "writer/T1")
    assert source == before
    assert result["id"] == "osexpert_writer_T1"
    assert result["config"] == source["config"] + source["initialization"]
    assert result["evaluator"] == source["evaluator"]


def test_missing_verifier_is_a_preflight_error():
    task = {"evaluator": {"func": ["available", "missing"]}}
    assert preflight_errors(task, {"available"}) == ["Missing upstream evaluator: missing"]


def test_input_and_reference_assets_have_separate_native_cache_names():
    task = {"config": [{"type": "download", "parameters": {"files": [
        {"url": "https://fixture.invalid/input.docx", "path": "/home/user/input.docx"}]}}],
        "evaluator": {"expected": [{"type": "cloud_file",
            "path": "https://fixture.invalid/gold.docx", "dest": "gold.docx"}, None]}}
    assets = asset_references(task)
    assert assets[0]["role"] == "input" and assets[0]["cache_name"].endswith("_input.docx")
    assert assets[1] == {"role": "reference", "url": "https://fixture.invalid/gold.docx",
                         "cache_name": "gold.docx"}


@pytest.mark.parametrize("recover", [False, True])
def test_overload_stops_after_five_retries_and_retains_attempt_timings(tmp_path, monkeypatch, recover):
    failure = requests.Response()
    failure.status_code = 503
    failure._content = b'{"error":{"message":"over capacity"}}'
    success = requests.Response()
    success.status_code = 200
    success._content = b'{"choices":[{"message":{"content":"<answer>Done</answer>"}}]}'
    post = Mock(side_effect=[failure] * 5 + [success if recover else failure])
    sleep = Mock()
    monkeypatch.setattr("examples.osworld.requests.post", post)
    monkeypatch.setattr("openvlharness.services.http.time.sleep", sleep)
    adapter = ModelAdapter({"alias": "kimi-k3", "base": "https://fixture.invalid/v1", "retry": 5})
    transport = MeasuredTransport(adapter, tmp_path)
    adapter.requester = transport
    if recover:
        assert adapter.request([{"role": "user", "content": "test"}])["choices"]
    else:
        with pytest.raises(RuntimeError, match="503"):
            adapter.request([{"role": "user", "content": "test"}])
    assert post.call_count == 6 and sleep.call_count == 5
    assert transport.summary()["attempts"] == 6
    events = [json.loads(line) for line in (tmp_path / "api_requests.jsonl").read_text().splitlines()]
    assert len([event for event in events if event["event"] == "api_attempt"]) == 6


def test_expired_rollout_does_not_send_another_request(tmp_path, monkeypatch):
    post = Mock()
    monkeypatch.setattr("examples.osworld.requests.post", post)
    adapter = ModelAdapter({"alias": "kimi-k3", "base": "https://fixture.invalid/v1", "retry": 5})
    transport = MeasuredTransport(adapter, tmp_path, deadline=0)
    adapter.requester = transport
    with pytest.raises(RuntimeError, match="time budget"):
        adapter.request([{"role": "user", "content": "test"}])
    post.assert_not_called()
