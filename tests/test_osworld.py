"""Exercise the desktop bridge offline without importing or launching OSWorld."""
import io
import json

from PIL import Image
import pytest

from examples.osworld import (
    DesktopCapability, build_desktop_agent, image_url, validate_command, wait_for_desktop,
)
from openvlharness.contracts import VirtualCall
from openvlharness.memory.store import MemoryStore


class FakeDesktop:
    def __init__(self):
        output = io.BytesIO()
        Image.new("RGB", (100, 60), "blue").save(output, format="PNG")
        self.screenshot = output.getvalue()
        self.actions = []

    def step(self, command, pause):
        self.actions.append(command)
        return {"screenshot": self.screenshot}, 0, command in {"DONE", "FAIL"}, {}


@pytest.mark.parametrize("command", [
    "import os; os.system('echo bad')",
    "pyautogui.click(__import__('os').getuid(), 0)",
    "pyautogui.screenshot().save('/tmp/host.png')",
    "from pyautogui import click",
    "import pyautogui as os",
])
def test_non_gui_code_is_rejected(command):
    with pytest.raises(ValueError):
        validate_command(command)


def test_gui_sequence_and_terminal_action_are_accepted():
    validate_command("import pyautogui; import time; pyautogui.click(10, 20); time.sleep(0.1)")
    validate_command("DONE")


def test_finished_episode_cannot_be_modified(tmp_path):
    env = FakeDesktop()
    desktop = DesktopCapability(env, tmp_path)
    memory = MemoryStore(modules=("image",))
    result = desktop.invoke(VirtualCall("1", desktop.name, {"command": "DONE"}), memory)
    assert result.ok and result.data["done"]
    assert memory.resolve_image(result.data["image_id"])[0] == image_url(env.screenshot)
    rejected = desktop.invoke(VirtualCall("2", desktop.name, {"command": "pyautogui.click(1, 2)"}), memory)
    assert not rejected.ok
    assert env.actions == ["DONE"]


def test_action_budget_stops_execution(tmp_path):
    env = FakeDesktop()
    desktop = DesktopCapability(env, tmp_path, max_steps=1)
    memory = MemoryStore(modules=("image",))
    desktop.invoke(VirtualCall("1", desktop.name, {"command": "WAIT"}), memory)
    with pytest.raises(RuntimeError, match="budget"):
        desktop.invoke(VirtualCall("2", desktop.name, {"command": "WAIT"}), memory)
    assert env.actions == ["WAIT"]


def test_blank_boot_frame_is_not_sent_to_model(monkeypatch):
    black = io.BytesIO()
    Image.new("RGB", (100, 60), "black").save(black, format="PNG")
    visible = io.BytesIO()
    image = Image.new("RGB", (100, 60), "white")
    image.paste("black", (0, 0, 50, 60))
    image.save(visible, format="PNG")

    class BootingDesktop:
        def _get_obs(self):
            return {"screenshot": visible.getvalue()}

    monkeypatch.setattr("examples.osworld.time.sleep", lambda _: None)
    ready = wait_for_desktop(BootingDesktop(), {"screenshot": black.getvalue()})
    assert ready["screenshot"] == visible.getvalue()


def test_native_agent_receives_latest_screenshot_and_finishes(tmp_path):
    env = FakeDesktop()
    desktop = DesktopCapability(env, tmp_path)
    agent = build_desktop_agent({"alias": "kimi-k3", "base": "https://fixture.invalid/v1"},
                                desktop, max_iterations=3)
    requests = []

    def request(payload):
        requests.append(payload)
        if len(requests) == 1:
            message = {"content": "", "tool_calls": [{"id": "call_desktop", "type": "function",
                "function": {"name": "Desktop_Action", "arguments": json.dumps({"command": "DONE"})}}]}
        else:
            evidence = [m for m in payload["messages"] if m["role"] == "user"
                        and isinstance(m.get("content"), list)]
            assert any(p.get("type") == "image_url" for m in evidence for p in m["content"])
            assert any(m["role"] == "tool" and m["tool_call_id"] == "call_desktop"
                       for m in payload["messages"])
            message = {"content": "<answer>Done</answer>"}
        return {"choices": [{"message": message}]}

    agent.adapter.requester = request
    result = agent.generate("Complete the desktop task")
    assert result["prediction"] == "Done"
    assert env.actions == ["DONE"]
    assert (tmp_path / "0001.png").exists()


def test_resume_rejects_changed_inference_budget(tmp_path):
    from examples.osworld import resume_report
    saved = {"max_steps": 75, "task_names": ["os/one"], "tasks": []}
    (tmp_path / "summary.json").write_text(json.dumps(saved))
    with pytest.raises(ValueError, match="max_steps"):
        resume_report(tmp_path, {**saved, "max_steps": 100})


def test_resume_rejects_duplicate_finished_records(tmp_path):
    from examples.osworld import resume_report
    saved = {"task_names": ["os/one"], "tasks": [{"task": "os/one"}, {"task": "os/one"}]}
    (tmp_path / "summary.json").write_text(json.dumps(saved))
    with pytest.raises(ValueError, match="duplicate"):
        resume_report(tmp_path, saved)


def test_resume_runs_only_pending_task_and_preserves_old_artifacts(tmp_path, monkeypatch):
    import hashlib
    import sys
    from types import ModuleType, SimpleNamespace
    from examples import osworld

    native = tmp_path / "native"
    definitions = native / "evaluation_examples/examples/os"
    definitions.mkdir(parents=True)
    for name in ["first", "second"]:
        (definitions / (name + ".json")).write_text(json.dumps({"instruction": name}))
    output = tmp_path / "run"
    first = output / "os/first"
    first.mkdir(parents=True)
    (first / "trajectory.json").write_text("original trajectory")
    second = output / "os/second"
    second.mkdir()
    (second / "partial.txt").write_text("interrupted attempt")
    saved_row = {"task": "os/first", "status": "completed", "score": 0.0}
    saved = {"model": "kimi-k3", "base_url": "https://fixture.invalid/v1",
        "benchmark": "OSWorld-Verified", "benchmark_commit": "fixture",
        "observation": "screenshot", "action_space": "pyautogui",
        "capabilities": ["Desktop_Action", "Zoom_In_Tool"],
        "max_steps": 75, "max_iterations": 75, "max_tokens": 4096,
        "api_retries": 10, "task_timeout": 0, "pause": 2,
        "task_names": ["os/first", "os/second"], "tasks": [saved_row],
        "system_prompt_sha256": hashlib.sha256(osworld.SYSTEM_PROMPT.encode()).hexdigest()}
    (output / "summary.json").write_text(json.dumps(saved))
    original_manifest = json.dumps(saved).encode()
    (output / "run_manifest.json").write_bytes(original_manifest)
    resets = []

    class ResumeDesktop(FakeDesktop):
        def __init__(self, **kwargs):
            super().__init__()

        def reset(self, task_config):
            resets.append(task_config["instruction"])
            return {"screenshot": self.screenshot}

        def evaluate(self):
            return 1.0

        def close(self):
            pass

    package = ModuleType("desktop_env")
    package.__path__ = []
    module = ModuleType("desktop_env.desktop_env")
    module.DesktopEnv = ResumeDesktop
    monkeypatch.setitem(sys.modules, "desktop_env", package)
    monkeypatch.setitem(sys.modules, "desktop_env.desktop_env", module)
    monkeypatch.setattr(osworld.subprocess, "check_output", lambda *args, **kwargs: "fixture\n")
    monkeypatch.setattr(osworld, "wait_for_desktop", lambda env, obs: obs)
    monkeypatch.setattr(osworld, "build_desktop_agent", lambda *args, **kwargs: SimpleNamespace(
        adapter=SimpleNamespace(), generate=lambda *args, **kwargs: {
            "prediction": "Done", "extra_records": {"trajectory": {"error": None}}}))
    monkeypatch.setenv("FLASHFLAME_API_KEY", "offline-fixture")
    monkeypatch.setattr(sys, "argv", ["osworld.py", "--osworld-repo", str(native),
        "--vm", str(tmp_path / "vm"), "--output-dir", str(output), "--resume",
        "--task", "os/first", "--task", "os/second", "--base-url", "https://fixture.invalid/v1",
        "--max-steps", "75", "--max-iterations", "75", "--api-retries", "10"])
    assert osworld.main() == 0
    assert resets == ["second"]
    report = json.loads((output / "summary.json").read_text())
    assert report["tasks"][0] == saved_row
    assert len(report["tasks"]) == 2
    assert (first / "trajectory.json").read_text() == "original trajectory"
    assert (output / "run_manifest.json").read_bytes() == original_manifest
    assert next((output / "interrupted_attempts").rglob("partial.txt")).read_text() == "interrupted attempt"
