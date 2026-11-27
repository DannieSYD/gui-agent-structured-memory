"""The compact wire view retains original constraints and reuses the evidence guards."""
import copy
import json

from examples.desktop_graph_v7_compact_context import compact_view
from examples.desktop_graph_v7_1_context import GraphWorkingContext
from examples import desktop_task_graph_v7_2_evidence_views as views
from examples.desktop_task_graph_v7_2_evidence_compact import PROJECTION_ONLY, protocol
from test_desktop_task_graph import ANCHOR, Counter, GOAL, REGION, claim, scene, url
from test_desktop_task_graph_v7 import desktop, edit, requirements
from test_desktop_task_graph_v7_2_evidence import memory_call, present


def test_projection_only_keeps_views_prompt_tools_and_guards():
    baseline = views.protocol(maximum_primary_requests=75)
    compact = PROJECTION_ONLY.protocol(maximum_primary_requests=75)
    assert (compact.SYSTEM_PROMPT, compact.MEMORY_PROMPT) == (baseline.SYSTEM_PROMPT, baseline.MEMORY_PROMPT)
    assert compact.RecordedCapability is baseline.RecordedCapability
    assert not getattr(compact, 'disabled_tools', ())
    assert compact.TaskMemoryCapability().public_schema() == baseline.TaskMemoryCapability().public_schema()
    compact_memory, baseline_memory = compact.StructuredMemory.func, baseline.StructuredMemory.func
    assert compact_memory.preflight_tool_turn is baseline_memory.preflight_tool_turn
    assert compact_memory.finish_review is baseline_memory.finish_review
    assert compact_memory.observed_navigation_preserves_content is baseline_memory.observed_navigation_preserves_content
    assert compact_memory.working_context is not baseline_memory.working_context


def test_compact_input_keeps_frame_and_pending_result_with_bounded_attempt_history(tmp_path):
    selected = protocol(maximum_primary_requests=75, context_options={'counter': Counter()})
    m = selected.StructuredMemory(tmp_path/'memory')
    capability = selected.TaskMemoryCapability()
    env, inner = desktop(m, tmp_path/'desktop')
    try:
        m.start([{'type': 'text', 'value': GOAL}, {'type': 'image', 'value': url(scene('orange'))}])
        assert memory_call(capability, m, 'decompose', nodes=requirements()).ok
        assert edit(selected.RecordedCapability(inner.inner), m, node='task').ok
        frame = list(m.image_versions)[-1]
        old_view = GraphWorkingContext(m, tmp_path/'old', counter=Counter()).view()
        projected = compact_view(old_view)
        repeated = copy.deepcopy(old_view)
        repeated['active_nodes']['task']['attempts'] = old_view['active_nodes']['task']['attempts'] * 100
        assert compact_view(repeated) == projected
        assert projected['original_requirements'] == old_view['original_requirements']
        repeated['active_nodes']['task']['evidence_refs'] = [f'ref_{n}' for n in range(20)]
        assert compact_view(repeated)['active_nodes']['task']['evidence_refs'] == [
            'ref_16', 'ref_17', 'ref_18', 'ref_19',
        ]
        pending = projected['active_nodes']['task']['previous_expect_and_result']
        assert pending['actual_result']['image_id'] == frame
        assert pending['record_id'] in projected['pending_result_records']

        wire = present(m, 1)
        content = wire['input'][-1]['content']
        assert content[0]['image_url'] == m.state.images.registry[frame]['data_url']
        assert content[1]['text'].startswith('<structured-memory')
        result = memory_call(
            capability, m, 'verify', claims=[claim(frame, 'r', REGION)],
            coverage_review='The fixed view covers the complete indicator requested by the user.',
            binding={'requirement_id': 'r', 'source_image_id': frame, 'region': REGION, 'anchors': [ANCHOR],
                     'description': 'Full indicator', 'coverage_rationale': 'Covers the entire fixed indicator'},
        )
        assert result.ok and m.nodes['task']['verified']
        shown = json.loads(result.evidence[0]['text'])
        assert shown['verification_result']['assessed_requirements'] == {'r': True}
        assert result.data['verification']['claims'][0]['checked_views']
        assert len(result.evidence[0]['text']) < len(json.dumps(result.data))
        assert len(env.commands) == 1
    finally:
        m.close()
