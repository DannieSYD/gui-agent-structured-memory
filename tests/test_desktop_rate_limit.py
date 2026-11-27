"""Server cooldowns survive task boundaries; a blocked project stops the batch."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import requests

from examples.desktop_rate_limit import PacedTransport, ProjectPacer, RateLimitCircuitOpen, retry_after_seconds


class Clock:
    def __init__(self):
        self.value = 0
        self.sleeps = []

    def monotonic(self):
        return self.value

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.value += seconds


def response(status, content, headers=None):
    value = requests.Response()
    value.status_code = status
    value._content = content
    value.headers.update(headers or {})
    return value


def test_retry_after_accepts_seconds_and_http_date():
    assert retry_after_seconds("90") == 90
    assert retry_after_seconds("Thu, 01 Jan 1970 00:02:00 GMT", now=30) == 90
    assert retry_after_seconds("nonsense") is None


def test_project_cooldown_applies_to_next_task_and_is_not_capped_to_thirty_seconds():
    clock = Clock()
    pacer = ProjectPacer(20, clock=clock)
    pacer.wait()
    pacer.cool_down(90)
    assert pacer.wait() == 90
    assert pacer.wait() == 20
    assert clock.sleeps == [90, 20]


def test_pacing_does_not_send_a_request_outside_rollout_deadline():
    clock = Clock()
    pacer = ProjectPacer(20, clock=clock)
    pacer.wait()
    pacer.cool_down(90)
    with pytest.raises(RateLimitCircuitOpen, match="remaining rollout"):
        pacer.wait(deadline=60)
    assert clock.sleeps == []


def test_plain_pacing_budget_is_not_mislabeled_as_a_server_rate_limit():
    pacer = ProjectPacer(20, clock=Clock())
    pacer.wait()
    with pytest.raises(RuntimeError, match="time budget exhausted") as error:
        pacer.wait(deadline=10)
    assert not isinstance(error.value, RateLimitCircuitOpen)


def test_429_honors_retry_after_then_recovers_with_same_request(tmp_path, monkeypatch):
    clock = Clock()
    pacer = ProjectPacer(0, clock=clock)
    bad = response(429, b'{"error":{"message":"input TPM"}}', {"Retry-After": "90"})
    good = response(200, b'{"choices":[{"message":{"content":"ok"}}]}')
    post = Mock(side_effect=[bad, good])
    monkeypatch.setattr("examples.desktop_rate_limit.requests.post", post)
    monkeypatch.setattr("examples.desktop_rate_limit.random.uniform", lambda *_: 0.5)
    transport = PacedTransport(SimpleNamespace(timeout=180, retry=5, endpoint="https://fixture.invalid/v1", key="fixture"),
                               tmp_path, pacer=pacer)
    assert transport({"model": "fixture"})["choices"]
    assert clock.sleeps == [90.5]
    assert post.call_count == 2
    assert transport.summary()["http429"] == 1


@pytest.mark.parametrize("extra_retries", [5, 10])
def test_persistent_429_trips_circuit_at_configured_attempt_cap(tmp_path, monkeypatch, extra_retries):
    bad = response(429, b'{"error":{"message":"output TPM"}}', {"Retry-After": "1"})
    post = Mock(return_value=bad)
    monkeypatch.setattr("examples.desktop_rate_limit.requests.post", post)
    transport = PacedTransport(SimpleNamespace(timeout=180, retry=extra_retries, endpoint="https://fixture.invalid/v1", key="fixture"),
                               tmp_path, pacer=ProjectPacer(0, clock=Clock()))
    with pytest.raises(RateLimitCircuitOpen, match="429 persisted"):
        transport({})
    assert post.call_count == extra_retries + 1
    assert transport.requests == 1


def test_tenth_retry_can_recover_without_using_another_model_turn(tmp_path, monkeypatch):
    bad = response(429, b'{"error":{"message":"project RPM"}}', {"Retry-After": "1"})
    good = response(200, b'{"choices":[{"message":{"content":"ok"}}]}')
    post = Mock(side_effect=[bad] * 10 + [good])
    monkeypatch.setattr("examples.desktop_rate_limit.requests.post", post)
    transport = PacedTransport(SimpleNamespace(timeout=180, retry=10, endpoint="https://fixture.invalid/v1", key="fixture"),
                               tmp_path, pacer=ProjectPacer(0, clock=Clock()))
    assert transport({})["choices"]
    assert post.call_count == 11
    assert transport.requests == 1 and transport.summary()["http429"] == 10


def test_auth_failure_is_not_retried(tmp_path, monkeypatch):
    post = Mock(return_value=response(401, b'{"error":{"message":"invalid credential"}}'))
    monkeypatch.setattr("examples.desktop_rate_limit.requests.post", post)
    transport = PacedTransport(SimpleNamespace(timeout=180, retry=5, endpoint="https://fixture.invalid/v1", key="fixture"),
                               tmp_path, pacer=ProjectPacer(0, clock=Clock()))
    with pytest.raises(RuntimeError, match="401"):
        transport({})
    assert post.call_count == 1


def test_malformed_http_200_is_retried_without_treating_reasoning_only_response_as_invalid(tmp_path, monkeypatch):
    bad = response(200, b'{"unexpected":"missing choices"}')
    good = response(200, b'{"choices":[{"finish_reason":"length","message":{"content":null}}]}')
    post = Mock(side_effect=[bad, good])
    monkeypatch.setattr("examples.desktop_rate_limit.requests.post", post)
    transport = PacedTransport(SimpleNamespace(timeout=180, retry=5, endpoint="https://fixture.invalid/v1", key="fixture"),
                               tmp_path, pacer=ProjectPacer(0, clock=Clock()))
    assert transport({})["choices"][0]["finish_reason"] == "length"
    assert post.call_count == 2


def test_exhausted_invalid_payload_retains_runtime_error_for_native_agent_trace(tmp_path, monkeypatch):
    post = Mock(return_value=response(200, b'{"unexpected":"missing choices"}'))
    monkeypatch.setattr("examples.desktop_rate_limit.requests.post", post)
    transport = PacedTransport(SimpleNamespace(timeout=180, retry=5, endpoint="https://fixture.invalid/v1", key="fixture"),
                               tmp_path, pacer=ProjectPacer(0, clock=Clock()))
    with pytest.raises(RuntimeError, match="missing choices"):
        transport({})
    assert post.call_count == 6
