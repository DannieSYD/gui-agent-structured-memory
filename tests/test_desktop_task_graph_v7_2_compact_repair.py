import json

from examples import desktop_task_graph_v7_2_compact_repair as repaired
from examples import desktop_task_graph_v7_2_evidence_views as views
from test_desktop_task_graph import ANCHOR, Counter, GOAL, REGION, claim, scene, url
from test_desktop_task_graph_v7 import desktop, edit, requirements
from test_desktop_task_graph_v7_2_evidence import memory_call, present


def test_compact_support_references_survive_focus_changes_without_certifying_root(tmp_path):
    selected = repaired.protocol(maximum_primary_requests=75, context_options={'counter': Counter()})
    memory = selected.StructuredMemory(tmp_path/'memory')
    cap = selected.TaskMemoryCapability()
    try:
        memory.start([{'type': 'text', 'value': GOAL}, {'type': 'image', 'value': url(scene('orange'))}])
        assert memory_call(cap, memory, 'decompose', nodes=requirements(), graph={'nodes': [
            {'id': 'child', 'parent': 'task', 'goal': GOAL, 'source_requirements': ['task/r'], 'scope': ['indicator']}
        ]}).ok
        _, inner = desktop(memory, tmp_path/'desktop')
        assert edit(selected.RecordedCapability(inner.inner), memory, node='child').ok
        frame = list(memory.image_versions)[-1]
        present(memory, 1)
        result = memory_call(cap, memory, 'verify', node='child', claims=[claim(frame, 'goal', REGION)],
            binding={'requirement_id': 'goal', 'source_image_id': frame, 'region': REGION, 'anchors': [ANCHOR],
                     'description': 'Complete visible indicator', 'coverage_rationale': 'Entire indicator is visible'})
        assert result.ok and memory.nodes['child']['verified']
        shown = json.loads(result.evidence[0]['text'])
        assert shown['verification']['claims'][0]['evidence'][0]['evidence_id'] == frame
        inspected = memory_call(cap, memory, 'inspect', node='child')
        assert json.loads(inspected.evidence[0]['text'])['node']['claims'][0]['verified']
        assert memory_call(cap, memory, 'inspect', node='task').ok
        view = memory.working_context().view()
        assert view['supported_goals'][0]['node'] == 'child'
        assert view['supported_goals'][0]['source_requirements'] == ['task/r']
        assert view['supported_goals'][0]['claims'][0]['evidence'][0]['evidence_id'] == frame
        assert view['finish_readiness']['root_coverage_review_needed']
        assert 'coverage_review' in view['finish_readiness']['next_step']
        assert not memory.nodes['task']['verified']
    finally:
        memory.close()


def test_existing_verification_and_execution_guards_are_reused():
    selected = repaired.protocol(maximum_primary_requests=75)
    baseline = views.protocol(maximum_primary_requests=75)
    new, old = selected.StructuredMemory.func, baseline.StructuredMemory.func
    assert new.verify is old.verify
    assert new.finish_review is old.finish_review
    assert new.preflight_tool_turn is old.preflight_tool_turn
    assert selected.RecordedCapability is baseline.RecordedCapability
    assert selected.TaskMemoryCapability().public_schema() == baseline.TaskMemoryCapability().public_schema()
