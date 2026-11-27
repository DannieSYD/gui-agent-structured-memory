"""Presented pixels use the existing verifier, including freshness and bounds."""
import json

from examples.desktop_event_log import replay
from examples.desktop_sol_responses import SolAdapter
from examples.desktop_task_graph_v7_2_evidence import protocol
from openvlharness.contracts import VirtualCall
from test_desktop_task_graph import ANCHOR, Counter, GOAL, REGION, claim, scene, url
from test_desktop_task_graph_v7 import desktop, edit, requirements


def memory_call(capability, memory, op, **args):
    return capability.invoke(VirtualCall('memory', 'Task_Memory', {
        'op': op, 'node': 'task', 'expect': 'Assess the original fixed view', **args,
    }), memory)


def present(memory, number):
    payload = {'model': 'offline-fixture', 'max_tokens': 4096, 'tools': [],
               'messages': [{'role': 'system', 'content': 'Use the tool'},
                            {'role': 'user', 'content': GOAL}]}
    memory.note_model_request(payload, number)
    return SolAdapter('fixture-key').native_payload(payload)


def test_one_call_binds_and_verifies_the_actual_presented_frame(tmp_path):
    selected = protocol(maximum_primary_requests=75, context_options={'counter': Counter()})
    m = selected.StructuredMemory(tmp_path/'memory')
    cap = selected.TaskMemoryCapability()
    env, old = desktop(m, tmp_path/'desktop')
    desktop_cap = selected.RecordedCapability(old.inner)
    try:
        m.start([{'type': 'text', 'value': GOAL}, {'type': 'image', 'value': url(scene('orange'))}])
        assert memory_call(cap, m, 'decompose', nodes=requirements()).ok
        initial = list(m.image_versions)[-1]
        present(m, 1)
        assert edit(desktop_cap, m, node='task').ok
        frame = list(m.image_versions)[-1]
        binding = {'requirement_id': 'r', 'source_image_id': frame, 'region': REGION,
                   'anchors': [ANCHOR], 'description': 'Full fixed indicator',
                   'coverage_rationale': 'Covers the whole original visible indicator'}
        assessment = claim(frame, 'r', REGION)

        stale_binding = memory_call(cap, m, 'verify', claims=[claim(initial, 'r', REGION)],
                                    binding={**binding, 'source_image_id': initial})
        assert not stale_binding.ok and 'after relevant changes' in stale_binding.error['message']
        refused = memory_call(cap, m, 'verify', claims=[assessment], binding=binding)
        assert not refused.ok and not m.bindings and frame not in m.evidence
        wire = present(m, 2)
        assert any(part.get('image_url') == m.state.images.registry[frame]['data_url']
                   for item in wire['input'] for part in item['content'])
        before = m.journal.seq
        result = memory_call(cap, m, 'verify', claims=[assessment], binding=binding)
        assert result.ok and m.journal.seq == before+1
        assert result.data['verification_result']['assessed_requirements'] == {'r': True}
        assert m.evidence[frame]['evidence_source'] == 'presented_full_frame'
        assert m.nodes['task']['verification']['claims'][0]['verification_level'] == 'M'
        assert replay(m.journal.path)['evidence'][frame] == m.evidence[frame]
        assert len(env.commands) == 1

        # The same reference remains bound to its old state even when the next
        # guest capture has identical bytes.
        assert edit(desktop_cap, m, node='task').ok
        present(m, 3)
        stale = memory_call(cap, m, 'verify', claims=[assessment])
        assert stale.ok and not stale.data['verification_result']['assessed_requirements']['r']
        assert 'stale resource observation' in json.dumps(stale.data['verification']['issues'])
    finally:
        m.close()


def test_inline_binding_cannot_replace_fixed_target_or_use_out_of_bounds_pixels(tmp_path):
    selected = protocol(maximum_primary_requests=75, context_options={'counter': Counter()})
    m = selected.StructuredMemory(tmp_path/'memory')
    cap = selected.TaskMemoryCapability()
    try:
        m.start([{'type': 'text', 'value': GOAL}, {'type': 'image', 'value': url(scene('blue'))}])
        assert memory_call(cap, m, 'decompose', nodes=requirements()).ok
        frame = list(m.image_versions)[-1]
        present(m, 1)
        base = {'requirement_id': 'r', 'source_image_id': frame, 'region': REGION,
                'anchors': [ANCHOR], 'description': 'Full fixed indicator',
                'coverage_rationale': 'Covers the whole original visible indicator'}
        proof = claim(frame, 'r', REGION)
        assert memory_call(cap, m, 'verify', claims=[proof], binding=base).ok

        changed = {**base, 'region': [REGION[0]+1, *REGION[1:]]}
        assert not memory_call(cap, m, 'verify', claims=[proof], binding=changed).ok
        assert m.bindings['task/r/main']['region'] == REGION
        oversized = claim(frame, 'r', [0, 0, 10000, 10000])
        result = memory_call(cap, m, 'verify', claims=[oversized])
        assert not result.ok and 'inside' in result.error['message']
    finally:
        m.close()
