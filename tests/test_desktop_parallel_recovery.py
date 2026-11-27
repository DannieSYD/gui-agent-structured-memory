"""Turn-only budgets remain bounded without wall-clock or desktop-step caps."""
import io
from types import SimpleNamespace

from PIL import Image
import pytest

from examples.desktop_experiment import run_task
from examples.desktop_parallel_recovery import ConcurrentPacer, TurnLimitedTransport
from examples.osworld import DesktopCapability
from openvlharness.contracts import VirtualCall
from openvlharness.memory.store import MemoryStore


def screenshot():
    image = Image.new("RGB", (80, 60), "white")
    image.paste("black", (0, 0, 40, 60))
    data = io.BytesIO()
    image.save(data, "PNG")
    return data.getvalue()


def test_no_desktop_step_cap_still_records_observations(tmp_path):
    env = SimpleNamespace(step=lambda *_, **__: ({"screenshot": screenshot()}, 0, False, {}))
    capability = DesktopCapability(env, tmp_path, max_steps=None)
    memory = MemoryStore(modules=("image",))
    capability.steps = [{}] * 50
    result = capability.invoke(VirtualCall("51", capability.name, {"command": "WAIT"}), memory)
    assert result.ok and result.data["step"] == 51
    assert "51/None" not in result.evidence[0]["text"]


def test_transport_refuses_hidden_76th_logical_request(tmp_path, monkeypatch):
    adapter = SimpleNamespace()
    transport = TurnLimitedTransport(adapter, tmp_path, None, pacer=None)
    transport.requests = 75
    monkeypatch.setattr("examples.desktop_rate_limit.requests.post", lambda *_a, **_k: pytest.fail("No 76th request"))
    with pytest.raises(RuntimeError, match="Reached max_iterations"):
        transport({})
    assert transport.requests == 75


@pytest.mark.parametrize("extra_retries", [None, 10])
def test_runner_disables_deadline_and_extra_final_request_but_keeps_retry_and_output_caps(tmp_path, monkeypatch, extra_retries):
    captured = {}

    class Agent:
        adapter = SimpleNamespace(profile={"extra_final_request": True})

        def generate(self, messages, **kwargs):
            captured["messages"] = messages
            assert self.adapter.profile["extra_final_request"] is False
            return {"prediction": "fixture", "extra_records": {"usage": {}, "trajectory": {}}}

    def build(config, desktop, **options):
        captured.update(config=config, desktop=desktop, options=options)
        return Agent()

    monkeypatch.setattr("examples.desktop_experiment.build_desktop_agent", build)
    monkeypatch.setattr("examples.desktop_experiment.evaluate_components", lambda *_a, **_k: 0)
    env = SimpleNamespace(reset=lambda **_: {"screenshot": screenshot()})
    args = SimpleNamespace(task_timeout=None, max_steps=None, max_iterations=75,
                           strict_turn_limit=True, base_url="https://fixture.invalid/v1")
    if extra_retries is not None:
        args.api_retries = extra_retries
    result = run_task(env, {"id": "fixture", "instruction": "fixture"}, "fixture", "control", args,
                      "fixture", {"development_tasks": []}, tmp_path / "task",
                      transport_factory=lambda *_: SimpleNamespace(summary=lambda: {}))
    assert result["status"] == "completed"
    assert captured["desktop"].deadline is None and captured["desktop"].max_steps is None
    assert captured["config"]["retry"] == (5 if extra_retries is None else extra_retries)
    assert captured["config"]["max_tokens"] == 4096
    assert captured["config"]["timeout"] == 180
    assert captured["options"]["max_iterations"] == 75
    assert "Model turn budget: 75" in captured["messages"][1]["value"]


def test_parallel_workers_share_retry_after_cooldown():
    from threading import Lock
    import time
    shared = SimpleNamespace(cooldown_until=0)
    first, second = ConcurrentPacer(shared, Lock()), ConcurrentPacer(shared, Lock())
    before = time.monotonic()
    first.cool_down(30)
    assert second.shared.cooldown_until >= before + 30


def test_parallel_request_admission_reserves_a_global_start_slot():
    from threading import Lock
    import time
    shared = SimpleNamespace(cooldown_until=0, next_start=0, next_ticket=0, issued_tickets=0)
    pacer = ConcurrentPacer(shared, Lock(), interval=20)
    before = time.monotonic()
    pacer.wait()
    assert shared.next_ticket == shared.issued_tickets == 1
    assert shared.next_start >= before + 20
