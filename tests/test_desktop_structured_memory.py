import base64
import copy
import io
import json

from PIL import Image
import pytest

from examples.desktop_structured_memory import StructuredMemory, TaskMemoryCapability, RecordedCapability
from openvlharness.contracts import CapabilityResult, VirtualCall


def image_url(color="navy"):
    stream = io.BytesIO(); Image.new("RGB", (100, 80), color).save(stream, "PNG")
    return "data:image/png;base64," + base64.b64encode(stream.getvalue()).decode()


@pytest.fixture
def memory(tmp_path):
    memory = StructuredMemory(tmp_path)
    memory.start([{"type": "text", "value": "Inspect the current task."}, {"type": "image", "value": image_url()}])
    return memory


def test_recursive_graph_is_atomic_and_rejects_both_cycle_types(memory):
    memory.decompose([{"id": "a"}, {"id": "a.child", "parent": "a"}, {"id": "b", "depends_on": ["a"]}])
    original = copy.deepcopy(memory.nodes)
    for patch in [[{"id": "a", "depends_on": ["b"]}], [{"id": "a", "parent": "a.child"}]]:
        with pytest.raises(ValueError, match="cycle"):
            memory.decompose(patch)
        assert memory.nodes == original


def test_snapshots_and_text_slices_are_precise_and_immutable(memory):
    original = copy.deepcopy(memory.snapshot())
    memory.decompose([{"id": "a", "label": "First child"}])
    memory.record("Task_Memory", "plan", "Plan created")
    refs = [{"kind": "text", "record_id": "record_0000", "field": "input.text", "start": 0, "end": 7},
            {"kind": "mermaid", "snapshot_id": original["id"], "node_id": "task"}]
    result, _, _ = memory.resolve_refs(refs)
    assert result[0]["text"] == "Inspect"
    assert result[1]["node"]["status"] == "pending"
    assert json.loads((memory.directory / (original["id"] + ".json")).read_text()) == original


def test_crop_has_exact_source_pixels_padding_and_auditable_hash(memory):
    source = next(iter(memory.state.images.registry))
    before = memory.state.images.registry[source]["data_url"]
    refs = [{"kind": "image", "source_image_id": source, "coords": [10, 20, 40, 50], "padding": 5}]
    resolved, parts, ids = memory.resolve_refs(refs)
    assert resolved[0]["crop_box_pixels"] == [5, 15, 45, 55]
    assert Image.open(memory.directory / resolved[0]["file"]).size == (40, 40)
    assert ids == [resolved[0]["image_id"]] and parts[0]["type"] == "image_url"
    assert memory.state.images.registry[source]["data_url"] == before


@pytest.mark.parametrize("ref", [
    {"kind": "image", "source_image_id": "misspelled", "coords": [0, 0, 10, 10]},
    {"kind": "image", "source_image_id": None, "coords": [-1, 0, 10, 10]},
    {"kind": "image", "source_image_id": None, "coords": [0, 0, 110, 10]},
])
def test_image_refs_never_guess_or_use_single_image_fallback(memory, ref):
    if ref["source_image_id"] is None: ref["source_image_id"] = next(iter(memory.state.images.registry))
    with pytest.raises(ValueError): memory.resolve_refs([ref])


def test_unconfirmed_errors_and_timeouts_never_get_checkmarks(memory):
    memory.decompose([{"id": "a", "label": "✅ unconfirmed", "status": "timeout"}])
    assert "✅" not in memory.mermaid()
    with pytest.raises(ValueError): memory.decompose([{"id": "a", "status": "done"}])
    with pytest.raises(ValueError): memory.verify("a", "The work appears complete.", [{"kind": "image"}])


def test_parent_requires_verified_children_and_fresh_recalled_output(memory):
    memory.decompose([{"id": "a"}]); memory.focus = "a"
    source = memory.register_image(image_url("red"), provenance="post-action")
    memory.record("Desktop_Action", "click", "Observed red screen", images=[source])
    ref = {"kind": "image", "source_image_id": source, "coords": [0, 0, 20, 20], "padding": 0}
    with pytest.raises(ValueError, match="Recall"): memory.verify("a", "I inspected the red output.", [ref])
    memory.resolve_refs([ref])
    with pytest.raises(ValueError, match="children"): memory.verify("task", "All children were verified.", [ref])
    memory.verify("a", "I inspected the red output.", [ref])
    memory.verify("task", "All children were verified.", [ref])
    assert memory.mermaid().count("✅") == 2


def test_dependency_blocks_focus(memory):
    memory.decompose([{"id": "a"}, {"id": "b", "depends_on": ["a"]}])
    result = TaskMemoryCapability().invoke(VirtualCall("focus", "Task_Memory", {"op": "focus", "node_id": "b"}), memory)
    assert not result.ok and memory.focus == "task"


def test_model_read_receipt_identifies_actual_emitted_snapshot(memory):
    message = memory.build_environment_update()
    memory.note_model_request({"messages": [message, {"role": "assistant", "content": None}]}, 1)
    receipt = json.loads((memory.directory / "model_input_reads.jsonl").read_text())
    assert receipt["latest_snapshot_in_model_input"] == memory.last_snapshot
    assert len(receipt["latest_snapshot_sha256"]) == 64


def test_actual_tool_output_is_written_and_exposed_in_next_model_input(memory):
    class Desktop:
        name = "Desktop_Action"
        def public_schema(self): return {}
        def invoke(self, call, store):
            ref = store.register_image(image_url("green"), provenance="fake desktop")
            return CapabilityResult(ok=True, data={"step": 1}, prepared={"image_refs": [ref]})
    memory.decompose([{"id": "a"}]); memory.focus = "a"
    source = next(iter(memory.state.images.registry))
    memory.resolve_refs([
        {"kind": "text", "record_id": "record_0000", "field": "input.text"},
        {"kind": "mermaid", "snapshot_id": memory.last_snapshot, "node_id": "task"},
        {"kind": "image", "source_image_id": source, "coords": [0, 0, 20, 20]}])
    result = RecordedCapability(Desktop()).invoke(VirtualCall("d1", "Desktop_Action", {"command": "WAIT"}), memory)
    assert result.ok and memory.nodes["a"]["status"] == "unconfirmed"
    record = memory.records[memory.last_event]
    assert record["output"]["images"] == result.prepared["image_refs"]
    update = memory.build_environment_update(); memory.note_model_request({"messages": [update]}, 2)
    assert memory.model_reads[-1]["latest_snapshot_in_model_input"] == record["output"]["mermaid"]
    assert all(field in record["input"] and field in record["output"] for field in ["text", "images", "mermaid", "refs"])


def test_native_agent_loop_roundtrips_memory_and_crops_without_network(tmp_path):
    from examples.osworld import DesktopCapability, build_desktop_agent

    class Env:
        def step(self, command, pause=2):
            return {"screenshot": base64.b64decode(image_url("red").split(",")[1])}, 0, command == "DONE", {}

    store = StructuredMemory(tmp_path / "memory")
    desktop = DesktopCapability(Env(), tmp_path / "desktop", max_steps=None)
    agent = build_desktop_agent({"alias": "kimi-k3", "base": "https://example.invalid/v1", "key": "offline-test"},
                                desktop, max_iterations=12)
    agent.memory_factory = lambda: store
    agent.capabilities = {name: RecordedCapability(cap) for name, cap in agent.capabilities.items()}
    agent.capabilities["Task_Memory"] = TaskMemoryCapability()
    agent.json_schema = [cap.public_schema() for cap in agent.capabilities.values()]
    agent.adapter.profile = {**agent.adapter.profile, "extra_final_request": False}
    requests = []

    def respond(payload):
        number = len(requests); requests.append(payload); store.note_model_request(payload, number+1)
        source_initial = next(iter(store.state.images.registry))
        initial_refs = [{"kind": "text", "record_id": "record_0000", "field": "input.text"},
                        {"kind": "mermaid", "snapshot_id": "snapshot_0001", "node_id": "task"},
                        {"kind": "image", "source_image_id": source_initial, "coords": [0, 0, 20, 20]}]
        if number == 0:
            calls = [("Task_Memory", {"op": "decompose", "nodes": [{"id": "a"}]})]
        elif number == 1:
            calls = [("Task_Memory", {"op": "focus", "node_id": "a"})]
        elif number == 2:
            calls = [("Task_Memory", {"op": "recall", "refs": initial_refs})]
        elif number == 3:
            calls = [("Desktop_Action", {"command": "WAIT"})]
        elif number in {4, 5, 6}:
            source = next(r["output"]["images"][0] for r in reversed(list(store.records.values())) if r["tool"] == "Desktop_Action")
            refs = [{"kind": "image", "source_image_id": source, "coords": [0, 0, 20, 20]}]
            if number == 4:
                calls = [("Task_Memory", {"op": "recall", "refs": refs})]
            else:
                calls = [("Task_Memory", {"op": "verify", "node_id": "a" if number == 5 else "task",
                         "text": "I inspected the expected red output.", "refs": refs})]
        elif number == 7:
            calls = [("Desktop_Action", {"command": "DONE"})]
        else:
            return {"choices": [{"message": {"role": "assistant", "content": "<answer>Done</answer>"}, "finish_reason": "stop"}]}
        return {"choices": [{"message": {"role": "assistant", "content": "", "tool_calls": [
            {"id": f"{number}-{i}", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}
            for i, (name, args) in enumerate(calls)]}, "finish_reason": "tool_calls"}]}

    agent.adapter.requester = respond
    result = agent.generate([{"type": "text", "value": "Inspect and confirm the red output."},
                             {"type": "image", "value": image_url()}])
    assert result["prediction"] == "Done", result
    assert len(requests) == 9 and len(desktop.steps) == 2
    assert all(receipt["latest_snapshot_in_model_input"] for receipt in store.model_reads)
    assert store.nodes["task"]["verified"] and store.ref_kinds_read == {"text", "mermaid", "image"}
    assert not any(not response["ok"] for turn in result["extra_records"]["trajectory"]["chat_history"] for response in turn["tool_responses"])
