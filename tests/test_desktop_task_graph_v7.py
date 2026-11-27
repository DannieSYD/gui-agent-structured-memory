"""Event-state round trips and a real offline agent loop with typed GUI calls."""
import copy
import json

import pytest
import requests

from examples.desktop_event_log import replay
from examples.desktop_graph_v7_context import GraphWorkingContext
from examples.desktop_task_graph_v7 import StructuredMemory, RecordedCapability, TaskMemoryCapability
from examples.osworld import DesktopCapability, build_desktop_agent
from openvlharness.contracts import VirtualCall
from test_desktop_task_graph import scene, url, GOAL, REGION, LEFT, ANCHOR, claim, Counter


def requirements():
    return [{"id": "task", "requirements": [{"id": "r", "kind": "outcome",
             "source": {"kind": "text", "record_id": "record_0000", "field": "input.text"},
             "quote": GOAL, "expectation": "The entire indicator is blue", "scope": ["indicator"]}]}]


def memory_call(memory, op, **kwargs):
    args = {"op": op, "expect": "Receive the requested original-scope evidence or state", **kwargs}
    return TaskMemoryCapability().invoke(VirtualCall("m", "Task_Memory", args), memory)


def presented(memory):
    pending = [n["pending_io"] for n in memory.nodes.values() if n["pending_io"]]
    memory.mark_input(memory.last_model_request + 1, list(memory.image_versions), pending)


@pytest.fixture
def memory(tmp_path):
    m = StructuredMemory(tmp_path / "memory", context_options={"counter": Counter()})
    m.start([{"type": "text", "value": GOAL}, {"type": "image", "value": url(scene("orange"))}])
    result = memory_call(m, "decompose", nodes=requirements())
    assert result.ok, result.error
    yield m
    m.close()


def desktop(memory, tmp_path):
    class Env:
        def __init__(self):
            self.commands = []
        def step(self, command, *, pause):
            # The intent and accepted plan must be durable before external effects.
            state = replay(memory.journal.path)
            assert state["pending_action"]["expect"]
            assert state["nodes"]["task"]["plan"]["expected_observation"]
            self.commands.append(command)
            import base64
            return {"screenshot": base64.b64decode(url(scene("blue")).split(",", 1)[1])}, 0, command == "DONE", {}
    env = Env()
    return env, RecordedCapability(DesktopCapability(env, tmp_path / "desktop", max_steps=None, pause=0))


def edit(cap, memory, **kwargs):
    args = {"steps": [{"op": "click", "x": 35, "y": 45}],
            "expect": "The entire original indicator becomes blue", "write_scope": ["indicator"], **kwargs}
    return cap.invoke(VirtualCall("a", "Desktop_Action", args), memory)


def test_full_state_restores_from_log_without_checkpoint_or_derived_files(memory):
    directory = memory.journal.directory
    old = copy.deepcopy(memory.journal.state)
    snapshot = memory.last_snapshot
    memory.close()
    (directory / "graph.json").unlink()
    import shutil
    shutil.rmtree(directory / "derived")
    restored = StructuredMemory(directory)
    try:
        assert restored.journal.state == old
        assert restored.nodes == memory.nodes and restored.records == memory.records
        assert restored.state.images.registry == memory.state.images.registry
        assert restored.snapshots[snapshot]["nodes"] == memory.nodes
        assert '"data_url"' not in restored.journal.path.read_text()
        assert url(scene("orange")) not in restored.journal.path.read_text()
        with pytest.raises(ValueError, match="already exists"):
            restored.start([])
    finally:
        restored.close()


def test_regular_steps_need_no_explicit_review_and_do_not_certify_success(memory, tmp_path):
    env, cap = desktop(memory, tmp_path)
    assert edit(cap, memory).ok
    assert not memory.nodes["task"]["verified"]
    presented(memory)
    assert edit(cap, memory, expect="The blue indicator stays blue after selecting it").ok
    assert len(env.commands) == 2 and not memory.nodes["task"]["verified"]
    assert not memory.nodes["task"]["public_notes"]


def test_action_result_must_reach_actual_input_before_next_edit(memory, tmp_path):
    env, cap = desktop(memory, tmp_path)
    assert edit(cap, memory).ok
    result = edit(cap, memory)
    assert not result.ok and len(env.commands) == 1
    assert "model input" in result.error["message"]


@pytest.mark.parametrize("field", ["expect", "write_scope"])
def test_missing_fresh_expect_or_write_scope_prevents_execution(memory, tmp_path, field):
    env, cap = desktop(memory, tmp_path)
    args = {"steps": [{"op": "click", "x": 20, "y": 40}], "expect": "The requested indicator changes", "write_scope": ["indicator"]}
    del args[field]
    before = copy.deepcopy(memory.nodes)
    result = cap.invoke(VirtualCall("a", cap.name, args), memory)
    assert not result.ok and not env.commands and memory.nodes["task"]["plan"] == before["task"]["plan"]


def test_original_spec_cannot_be_changed(memory):
    nodes = requirements()
    nodes[0]["requirements"][0]["scope"] = ["smaller"]
    before = copy.deepcopy(memory.original_obligations)
    assert not memory_call(memory, "decompose", nodes=nodes).ok
    assert memory.original_obligations == before


def test_actual_wire_contains_prior_expectation_and_only_bounded_history(memory, tmp_path):
    _, cap = desktop(memory, tmp_path)
    assert edit(cap, memory).ok
    payload = {"model": "fixture", "messages": [{"role": "system", "content": "policy"},
               {"role": "user", "content": [{"type": "text", "text": GOAL}]}]}
    context = GraphWorkingContext(memory, tmp_path / "context", counter=Counter())
    for i in range(7):
        payload["messages"].extend([
            {"role": "assistant", "content": "old prose", "tool_calls": [{"id": str(i), "type": "function", "function": {"name": "Task_Memory", "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": str(i), "content": "older result"}])
    compiled, receipt = context.compile(payload, 8)
    wire = json.loads(requests.Request("POST", "https://fixture.invalid", json=compiled).prepare().body)
    assert receipt["recent_group_count"] == 2
    view = json.loads(wire["messages"][2]["content"][0]["text"].split("\n", 1)[1].split("\n</", 1)[0])["working_context"]
    previous = view["active_nodes"]["task"]["previous_expect_and_result"]
    assert previous["expect"] == "The entire original indicator becomes blue"
    assert previous["actual_result"]["images"]
    assert view["state_authority"] == "events.jsonl"
    assert previous["record_id"] in memory.last_input_review_records


def test_inflight_action_is_not_reexecuted_on_restore(memory, tmp_path):
    directory = memory.journal.directory
    memory.begin_action("Desktop_Action", {"expect": "The real desktop may change"})
    memory.close()
    restored = StructuredMemory(directory)
    try:
        env, cap = desktop(restored, tmp_path)
        result = edit(cap, restored)
        assert not result.ok and not env.commands and restored.pending_action
        restored.reconcile_interrupted_action(url(scene("blue")), "Inspected the real desktop after reconnecting")
        assert restored.pending_action is None and restored.nodes["task"]["error_unresolved"]
        assert not restored.nodes["task"]["verified"]
    finally:
        restored.close()


def test_unchanged_pixels_do_not_revive_stale_claim(memory):
    image = memory.register_image(url(scene("blue")), provenance="actual blue capture")
    memory.capture_image(image, "Desktop_Action")
    memory.bind_target("task", "r", image, REGION, [ANCHOR], "Entire indicator", "Full original visible target")
    refs = [{"kind": "image", "source_image_id": image, "coords": REGION, "padding": 0}]
    evidence = memory.resolve_refs(refs)[0][0]["evidence_id"]
    memory.verify("task", [claim(evidence, "r", REGION)], coverage_review="The complete original goal is covered")
    assert memory.nodes["task"]["verified"]
    memory._run("intent", {}, lambda m: m.nodes["task"].update(effects=["indicator"]))
    memory.action_changed()
    fresh = memory.register_image(url(scene("blue")), provenance="identical new screenshot after edit")
    memory.capture_image(fresh, "Desktop_Action")
    assert not memory.nodes["task"]["verification"]["claims"][0]["verified"]


def test_real_agent_completes_without_extra_review_or_final_request(memory, tmp_path):
    env, cap = desktop(memory, tmp_path)
    agent = build_desktop_agent({"alias": "kimi-k3", "base": "http://fixture.invalid"}, cap.inner, max_iterations=6)
    # Use a fresh episode: generate owns start().
    fresh = StructuredMemory(tmp_path / "agent-memory", context_options={"counter": Counter()})
    fresh.maximum_primary_requests = 6
    agent.memory_factory = lambda: fresh
    _, fresh_cap = desktop(fresh, tmp_path / "agent")
    agent.capabilities = {"Desktop_Action": fresh_cap, "Task_Memory": TaskMemoryCapability()}
    agent.json_schema = [c.public_schema() for c in agent.capabilities.values()]
    agent.adapter.profile = {**agent.adapter.profile, "extra_final_request": False}
    bodies = []
    def request(payload):
        fresh.note_model_request(payload, len(bodies) + 1)
        bodies.append(copy.deepcopy(payload))
        number = len(bodies)
        name = "Task_Memory"
        args = {"expect": "Receive the original-scope task evidence"}
        if number == 1:
            args.update(op="decompose", nodes=requirements())
        elif number == 2:
            name = "Desktop_Action"
            args.update(steps=[{"op": "click", "x": 35, "y": 45}], write_scope=["indicator"])
        elif number == 3:
            args.update(op="bind_target", requirement_id="r", source_image_id=list(fresh.image_versions)[-1],
                        region=REGION, anchors=[ANCHOR], description="The entire indicator", coverage_rationale="All original indicator pixels are included")
        elif number == 4:
            args.update(op="recall", missing_information=["Need the complete current fixed target"], refs=[{
                "kind": "image", "source_image_id": fresh.bindings["task/r/main"]["source_image_id"], "coords": REGION, "padding": 0}])
        elif number == 5:
            args.update(op="verify", claims=[claim(list(fresh.evidence)[-1], "r", REGION)], coverage_review="All original visible indicator requirements are covered")
        elif number == 6:
            name = "Desktop_Action"
            args.update(control="DONE", finish_review={"summary": "The full original indicator has passed its bounded visual check", "acknowledge_unverified": True, "stop_reason": "complete"})
        else:
            raise AssertionError("Unexpected maintenance/final model request")
        return {"choices": [{"message": {"content": "", "tool_calls": [{"id": str(number), "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}}],
                "usage": {"prompt_tokens": 20, "completion_tokens": 3}}
    agent.adapter.requester = request
    try:
        result = agent.generate([{"type": "text", "value": GOAL}, {"type": "image", "value": url(scene("orange"))}])
        history = result["extra_records"]["trajectory"]["chat_history"]
        assert all(r["ok"] for turn in history for r in turn["tool_responses"]), history
        assert len(bodies) == 6 and all(b["parallel_tool_calls"] is False for b in bodies)
        assert fresh.desktop_episode_ended and fresh.nodes["task"]["verified"]
        assert history[-1]["memory_termination"]
    finally:
        fresh.close()


def test_finding_survives_replay_and_requires_real_corrective_action(memory, tmp_path):
    presented(memory)
    finding = {"id": "repair", "parent": "task", "goal": "The entire original indicator is blue",
               "source_requirements": ["task/r"], "scope": ["indicator"],
               "summary": "The observed indicator remains orange", "image_ids": ["input_image_1"]}
    result = memory_call(memory, "inspect", node="repair", graph={"findings": [finding]})
    assert result.ok, result.error
    assert memory.nodes["repair"]["kind"] == "repair"
    assert memory.final_state()["open_repair_nodes"] == ["repair"]
    assert replay(memory.journal.path)["nodes"]["repair"]["observed_failure"]["summary"] == finding["summary"]
    memory.bind_target("repair", "goal", "input_image_1", REGION, [ANCHOR], "Entire indicator", "The whole original visible target")
    evidence = memory.resolve_refs([{"kind": "image", "source_image_id": "input_image_1", "coords": REGION, "padding": 0}])[0][0]["evidence_id"]
    with pytest.raises(ValueError, match="post-discovery"):
        memory.verify("repair", [claim(evidence, "goal", REGION)])
    _, cap = desktop(memory, tmp_path)
    # A wait with a declared scope is still not a corrective edit.
    assert cap.invoke(VirtualCall("wait", cap.name, {"steps": [{"op": "wait", "seconds": 0}],
                      "node": "repair", "write_scope": ["indicator"], "expect": "Receive another desktop screenshot"}), memory).ok
    with pytest.raises(ValueError, match="post-discovery"):
        memory.verify("repair", [claim(evidence, "goal", REGION)])


def test_unseen_finding_is_rejected_without_committing_a_repair(memory):
    finding = {"id": "repair", "parent": "task", "goal": "The original indicator is blue",
               "source_requirements": ["task/r"], "scope": ["indicator"],
               "summary": "A discrepancy needs a real supplied observation", "image_ids": ["invented_image"]}
    result = memory_call(memory, "inspect", graph={"findings": [finding]})
    assert not result.ok and "repair" not in memory.nodes


def test_child_proof_never_fills_missing_full_parent_proof(memory):
    child = {"id": "part", "parent": "task", "goal": "The left indicator region is blue",
             "source_requirements": ["task/r"], "scope": ["indicator"]}
    assert memory_call(memory, "inspect", graph={"nodes": [child]}).ok
    memory.bind_target("task", "r", "input_image_1", REGION, [ANCHOR], "Entire indicator", "Full original visible target")
    memory.bind_target("part", "goal", "input_image_1", LEFT, [ANCHOR], "Left indicator", "Full declared child target")
    evidence = memory.resolve_refs([{"kind": "image", "source_image_id": "input_image_1", "coords": LEFT, "padding": 0}])[0][0]["evidence_id"]
    memory.verify("part", [claim(evidence, "goal", LEFT)])
    assert memory.nodes["part"]["verified"] and not memory.nodes["task"]["verified"]
    proof = memory.verify("task", [claim(evidence, "r", LEFT)], coverage_review="Check the full original scope")
    assert not proof["claims"][0]["verified"]


def test_repeated_failed_evidence_is_blocked_but_full_new_evidence_can_pass(memory):
    memory.bind_target("task", "r", "input_image_1", REGION, [ANCHOR], "Entire indicator", "Full original visible target")
    small = memory.resolve_refs([{"kind": "image", "source_image_id": "input_image_1", "coords": LEFT, "padding": 0}])[0][0]["evidence_id"]
    args = {"claims": [claim(small, "r", LEFT)], "coverage_review": "The entire original indicator needs evidence"}
    result = memory_call(memory, "verify", **args)
    assert result.ok and not result.data["verification_result"]["assessed_requirements"]["r"]
    args["claims"][0]["assertion"] = "More confident wording provides no new pixels"
    repeat = memory_call(memory, "verify", **args)
    assert not repeat.ok and repeat.error["code"] == "verification_retry_requires_change"
    full = memory.resolve_refs([{"kind": "image", "source_image_id": "input_image_1", "coords": REGION, "padding": 0}])[0][0]["evidence_id"]
    assert memory_call(memory, "verify", claims=[claim(full, "r", REGION)], coverage_review=args["coverage_review"]).ok
    assert memory.nodes["task"]["verified"]


def test_done_requires_proof_or_an_explicit_qualified_finish(memory, tmp_path):
    env, cap = desktop(memory, tmp_path)
    args = {"control": "DONE", "expect": "End with the declared verification status",
            "finish_review": {"summary": "The original task still lacks sufficient evidence", "acknowledge_unverified": True, "stop_reason": "complete"}}
    result = cap.invoke(VirtualCall("done", cap.name, args), memory)
    assert not result.ok and not env.commands and not memory.desktop_episode_ended
    args["finish_review"]["stop_reason"] = "evidence_limit"
    result = cap.invoke(VirtualCall("done", cap.name, args), memory)
    assert result.ok and env.commands == ["DONE"] and memory.desktop_episode_ended
    state = memory.final_state()
    assert state["unverified_requirements"] and state["status"] == "ended_with_unverified_requirements"


def test_multiple_functions_cannot_partially_execute(memory, tmp_path):
    env, cap = desktop(memory, tmp_path)
    args = {"steps": [{"op": "click", "x": 20, "y": 30}], "expect": "The indicator changes", "write_scope": ["indicator"]}
    rejected = memory.preflight_tool_turn([{"id": str(i), "name": cap.name, "args": args} for i in range(2)], {cap.name: cap})
    assert len(rejected) == 2 and not env.commands
    assert all(r.error["code"] == "multiple_tool_calls_not_allowed" for r in rejected.values())


def test_corrupt_screenshot_is_detected_and_failed_restore_releases_writer(memory):
    directory = memory.journal.directory
    file = next(iter(memory.journal.state["images"]["registry"].values()))["artifact"]["file"]
    memory.close()
    original = (directory / file).read_bytes()
    (directory / file).write_bytes(b"corrupted screenshot")
    with pytest.raises(ValueError, match="artifact hash mismatch"):
        StructuredMemory(directory)
    (directory / file).write_bytes(original)
    restored = StructuredMemory(directory)
    restored.close()


def test_historical_mermaid_and_text_recall_do_not_require_saved_snapshots(memory):
    snapshot = memory.last_snapshot
    result = memory_call(memory, "recall", missing_information=["Need the original instruction and prior graph"], refs=[
        {"kind": "text", "record_id": "record_0000", "field": "input.text"},
        {"kind": "mermaid", "snapshot_id": snapshot, "node_id": "task"}])
    assert result.ok, result.error
    assert result.data["resolved_refs"][0]["text"] == GOAL
    assert result.data["resolved_refs"][1]["node"]["requirements"]


def test_live_commits_do_not_replay_historical_events(memory, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("Live updates must apply only the new event")
    monkeypatch.setattr("examples.desktop_task_graph_v7.replay", forbidden)
    for _ in range(3):
        assert memory_call(memory, "inspect").ok


def test_unjournaled_projection_edits_are_not_adopted_as_beliefs(memory):
    memory.nodes["task"]["verified"] = True
    assert memory_call(memory, "inspect").ok
    assert not memory.nodes["task"]["verified"]


def test_verified_evidence_and_bindings_survive_restart_without_derived_files(memory):
    image = memory.register_image(url(scene("blue")), provenance="Actual blue observation")
    memory.capture_image(image, "Desktop_Action")
    memory.bind_target("task", "r", image, REGION, [ANCHOR], "Entire indicator", "The full original target")
    evidence = memory.resolve_refs([{"kind": "image", "source_image_id": image, "coords": REGION, "padding": 0}])[0][0]["evidence_id"]
    memory.verify("task", [claim(evidence, "r", REGION)], coverage_review="The complete original outcome is covered")
    assert memory.nodes["task"]["verified"]
    directory = memory.journal.directory
    expected = copy.deepcopy(memory.journal.state)
    memory.close()
    import shutil
    shutil.rmtree(directory / "derived")
    (directory / "graph.json").unlink()
    restored = StructuredMemory(directory)
    try:
        assert restored.journal.state == expected and restored.nodes["task"]["verified"]
        assert restored.bindings == memory.bindings and restored.evidence == memory.evidence
        assert restored.image_slice(evidence, REGION).size == (REGION[2]-REGION[0], REGION[3]-REGION[1])
    finally:
        restored.close()


def test_global_preservation_remains_unverified_without_losing_local_proof(memory):
    nodes = requirements()
    nodes[0]["requirements"].append({"id": "global", "kind": "preservation", "source": {
        "kind": "text", "record_id": "record_0000", "field": "input.text"}, "quote": GOAL,
        "expectation": "The complete hidden resource is preserved", "scope": ["document"]})
    assert memory_call(memory, "decompose", nodes=nodes).ok
    memory.bind_target("task", "r", "input_image_1", REGION, [ANCHOR], "Entire indicator", "The full original target")
    evidence = memory.resolve_refs([{"kind": "image", "source_image_id": "input_image_1", "coords": REGION, "padding": 0}])[0][0]["evidence_id"]
    assert memory_call(memory, "verify", claims=[claim(evidence, "r", REGION)], coverage_review="Assess both declared obligations").ok
    global_claim = claim(evidence, "global", REGION)
    global_claim["scope"] = ["document"]
    result = memory_call(memory, "verify", claims=[global_claim])
    assert result.ok and not memory.nodes["task"]["verified"]
    assert memory.remaining_obligations("task")["already_supported_requirements"] == ["r"]
    assert any(n["reason_code"] == "global_capability" for n in result.data["evidence_recovery"])


def test_pixel_preservation_uses_original_baseline_and_real_new_pixels(tmp_path):
    text = "Keep the visible indicator pixels unchanged."
    memory = StructuredMemory(tmp_path / "pixel-memory")
    try:
        memory.start([{"type": "text", "value": text}, {"type": "image", "value": url(scene("orange"))}])
        memory.decompose([{"id": "task", "requirements": [{"id": "r", "kind": "preservation", "source": {
            "kind": "text", "record_id": "record_0000", "field": "input.text"}, "quote": text, "expectation": text,
            "scope": ["indicator"], "verification_mode": "visible_pixels_equal"}]}])
        memory.bind_target("task", "r", "input_image_1", REGION, [ANCHOR], "Entire indicator", "The full original pixel target")
        memory._run("intent", {}, lambda m: m.nodes["task"].update(effects=["indicator"]))
        memory.action_changed()
        changed = memory.register_image(url(scene("blue")), provenance="Actual edited screenshot")
        memory.capture_image(changed, "Desktop_Action")
        evidence = memory.resolve_refs([{"kind": "image", "source_image_id": changed, "coords": REGION, "padding": 0}])[0][0]["evidence_id"]
        failed = memory_call(memory, "verify", claims=[claim(evidence, "r", REGION)], coverage_review="Check the original fixed pixels")
        assert failed.ok and not memory.nodes["task"]["verified"]
        memory.action_changed()
        restored = memory.register_image(url(scene("orange")), provenance="Actual new screenshot after corrective edit")
        memory.capture_image(restored, "Desktop_Action")
        fresh = memory.resolve_refs([{"kind": "image", "source_image_id": restored, "coords": REGION, "padding": 0}])[0][0]["evidence_id"]
        passed = memory_call(memory, "verify", claims=[claim(fresh, "r", REGION)], coverage_review="The complete original pixel predicate was checked")
        assert passed.ok and memory.nodes["task"]["verified"]
        assert passed.data["verification"]["claims"][0]["verification_level"] == "P"
        assert memory.bindings["task/r/main"]["source_image_id"] == "input_image_1"
    finally:
        memory.close()


def test_runner_protocol_requires_and_preserves_explicit_budget(tmp_path):
    from examples.desktop_task_graph_v7 import protocol
    configured = protocol(maximum_primary_requests=12, context_options={"counter": Counter(), "max_recent_groups": 1})
    memory = configured.StructuredMemory(tmp_path / "configured")
    memory.start([{"type": "text", "value": GOAL}, {"type": "image", "value": url(scene("orange"))}])
    memory.close()
    restored = configured.StructuredMemory(tmp_path / "configured")
    assert restored.maximum_primary_requests == 12 and restored.context_options["max_recent_groups"] == 1
    restored.close()
    with pytest.raises(ValueError, match="different primary request budget"):
        protocol(maximum_primary_requests=13).StructuredMemory(tmp_path / "configured")
