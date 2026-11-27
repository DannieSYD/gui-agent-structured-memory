"""Generic leaf/aggregate readiness and observation-only proof regressions."""
import base64
import copy
import io
import json

from PIL import Image
import pytest

from examples.desktop_structured_memory_v2_2 import StructuredMemory, TaskMemoryCapability, RecordedCapability
from openvlharness.contracts import CapabilityResult, VirtualCall


GOAL = 'Activate the indicator. Preserve the caption.'


def image_url(color='navy'):
    stream = io.BytesIO(); Image.new('RGB', (100, 80), color).save(stream, 'PNG')
    return 'data:image/png;base64,' + base64.b64encode(stream.getvalue()).decode()


def invoke(store, op, **kwargs):
    return TaskMemoryCapability().invoke(VirtualCall('memory', 'Task_Memory', {'op': op, **kwargs}), store)


def requirement(scope='asset', kind='outcome'):
    return {'id': 'criterion', 'kind': kind, 'source': {'kind': 'text', 'record_id': 'record_0000', 'field': 'input.text'},
        'quote': GOAL, 'expectation': 'The original requested state is observable', 'scope': [scope]}


@pytest.fixture
def memory(tmp_path):
    store = StructuredMemory(tmp_path)
    store.start([{'type': 'text', 'value': GOAL}, {'type': 'image', 'value': image_url()}])
    assert invoke(store, 'decompose', nodes=[{'id': 'task', 'requirements': [requirement()], 'effects': ['asset']}]).ok
    refs = [{'kind': 'text', 'record_id': 'record_0000', 'field': 'input.text'},
            {'kind': 'mermaid', 'snapshot_id': 'snapshot_0001', 'node_id': 'task'},
            {'kind': 'image', 'source_image_id': 'input_image_1', 'coords': [0, 0, 30, 30]}]
    assert invoke(store, 'recall', refs=refs).ok
    return store


class Desktop:
    name = 'Desktop_Action'
    def __init__(self): self.calls = 0
    def invoke(self, call, store):
        self.calls += 1
        image = store.register_image(image_url('orange'), provenance='synthetic observation')
        return CapabilityResult(ok=True, data={'step': self.calls}, prepared={'image_refs': [image]})


def claim(evidence, scope='asset'):
    return {'requirement_id': 'criterion', 'assertion': 'The inspected indicator has the requested state',
        'verdict': 'supported', 'coverage': 'full', 'basis': 'model_visual', 'scope': [scope], 'unknowns': [],
        'evidence': [{'evidence_id': evidence, 'observation': 'Observed this region', 'scope': [scope], 'region': [0, 0, 30, 30]}]}


def test_declared_leaf_root_executes_without_an_artificial_child(memory):
    desktop = Desktop()
    assert invoke(memory, 'focus', node_id='task').ok
    result = RecordedCapability(desktop).invoke(VirtualCall('action', 'Desktop_Action', {'command': 'WAIT'}), memory)
    assert result.ok and desktop.calls == 1 and len(memory.nodes) == 1
    assert memory.state_version == 1 and not memory.nodes['task']['verified']


def test_readiness_message_identifies_missing_ref_kind_without_false_decomposition_error(memory):
    memory.ref_kinds_read = {'text', 'image'}
    before = copy.deepcopy(memory.nodes)
    desktop = Desktop()
    result = RecordedCapability(desktop).invoke(VirtualCall('action', 'Desktop_Action', {'command': 'WAIT'}), memory)
    assert not result.ok and 'missing reference kinds: mermaid' in result.error['message']
    assert memory.nodes == before and desktop.calls == 0


def test_preservation_alone_does_not_define_an_action_outcome(memory):
    assert invoke(memory, 'decompose', nodes=[{'id': 'task', 'requirements': [requirement(kind='preservation')]}]).ok
    desktop = Desktop()
    result = RecordedCapability(desktop).invoke(VirtualCall('action', 'Desktop_Action', {'command': 'WAIT'}), memory)
    assert not result.ok and 'observable outcome' in result.error['message'] and desktop.calls == 0


def test_conditional_ref_schema_reports_exact_path_and_preserves_facts(memory):
    before = copy.deepcopy(memory.nodes)
    result = invoke(memory, 'recall', refs=[{'kind': 'mermaid', 'node_id': 'task'}])
    assert not result.ok and 'refs.0' in result.error['message'] and 'snapshot_id' in result.error['message']
    assert memory.nodes == before


def test_planning_refs_are_explicitly_unread_until_recall(memory):
    before = len(memory.evidence)
    result = invoke(memory, 'decompose', nodes=[{'id': 'task', 'label': 'Declared outcome'}],
        refs=[{'kind': 'image', 'source_image_id': 'input_image_1', 'coords': [20, 20, 40, 40]}])
    assert result.ok and not result.data['refs_read'] and result.data['declared_but_unread_refs']
    assert len(memory.evidence) == before


def test_root_leaf_verification_requires_original_goal_coverage_review(memory):
    evidence = next(key for key, value in memory.evidence.items() if value['kind'] == 'image')
    result = invoke(memory, 'verify', node_id='task', claims=[claim(evidence)])
    assert result.ok and not memory.nodes['task']['verified']
    assert 'original-goal coverage review is missing or has uncovered requirements' in result.data['verification']['issues']
    result = invoke(memory, 'verify', node_id='task', claims=[claim(evidence)],
        coverage_review='Reviewed the original request and preservation obligations', uncovered_requirements=[])
    assert result.ok and memory.nodes['task']['verified']


def test_observation_only_keeps_narrow_proofs_but_unknown_effects_invalidate_them(memory):
    evidence = next(key for key, value in memory.evidence.items() if value['kind'] == 'image')
    assert invoke(memory, 'decompose', nodes=[{'id': 'task', 'effects': []}]).ok
    invoke(memory, 'verify', node_id='task', claims=[claim(evidence)],
        coverage_review='Reviewed the original goal', uncovered_requirements=[])
    assert memory.nodes['task']['verified']
    result = RecordedCapability(Desktop()).invoke(VirtualCall('observe', 'Desktop_Action', {'command': 'WAIT'}), memory)
    assert result.ok and memory.nodes['task']['verified'] and memory.state_version == 1
    assert memory.evidence_current(memory.evidence[evidence], ['asset'])
    assert invoke(memory, 'decompose', nodes=[{'id': 'task', 'effects': ['*']}]).ok
    memory.action_changed()
    assert not memory.evidence_current(memory.evidence[evidence], ['asset'])


def test_observation_only_still_invalidates_wildcard_global_state_proofs(memory):
    assert invoke(memory, 'decompose', nodes=[{'id': 'task', 'requirements': [requirement('*')], 'effects': []}]).ok
    evidence = next(key for key, value in memory.evidence.items() if value['kind'] == 'image')
    invoke(memory, 'verify', node_id='task', claims=[claim(evidence, '*')],
        coverage_review='Reviewed all original goals', uncovered_requirements=[])
    assert memory.nodes['task']['verified']
    memory.action_changed()
    assert not memory.nodes['task']['verified']


def test_nested_goal_graph_remains_supported_and_dependency_gates_focus(memory):
    result = invoke(memory, 'decompose', nodes=[
        {'id': 'phase', 'parent': 'task', 'requirements': [requirement()]},
        {'id': 'phase.inspect', 'parent': 'phase', 'requirements': [requirement()], 'effects': []},
        {'id': 'later', 'parent': 'task', 'requirements': [requirement()], 'depends_on': ['phase']}])
    assert result.ok
    assert invoke(memory, 'focus', node_id='phase.inspect').ok
    assert not invoke(memory, 'focus', node_id='later').ok
    assert memory.focus == 'phase.inspect'


def test_native_agent_loop_can_act_verify_and_finish_a_leaf_root_without_network(tmp_path):
    from examples.osworld import DesktopCapability, build_desktop_agent

    class Env:
        def step(self, command, pause=2):
            return {'screenshot': base64.b64decode(image_url('orange').split(',')[1])}, 0, command == 'DONE', {}

    store = StructuredMemory(tmp_path / 'memory')
    desktop = DesktopCapability(Env(), tmp_path / 'desktop', max_steps=None)
    agent = build_desktop_agent({'alias': 'kimi-k3', 'base': 'https://example.invalid/v1', 'key': 'offline-test'}, desktop, max_iterations=10)
    agent.memory_factory = lambda: store
    agent.capabilities = {name: RecordedCapability(cap) for name, cap in agent.capabilities.items()}
    agent.capabilities['Task_Memory'] = TaskMemoryCapability()
    agent.json_schema = [cap.public_schema() for cap in agent.capabilities.values()]
    agent.adapter.profile = {**agent.adapter.profile, 'extra_final_request': False}
    requests = []

    def respond(payload):
        n = len(requests); requests.append(payload); store.note_model_request(payload, n + 1)
        if n == 0:
            name, args = 'Task_Memory', {'op': 'decompose', 'nodes': [{'id': 'task', 'requirements': [requirement()], 'effects': ['asset']}]}
        elif n == 1:
            name, args = 'Task_Memory', {'op': 'recall', 'refs': [
                {'kind': 'text', 'record_id': 'record_0000', 'field': 'input.text'},
                {'kind': 'mermaid', 'snapshot_id': 'snapshot_0001', 'node_id': 'task'},
                {'kind': 'image', 'source_image_id': 'input_image_1', 'coords': [0, 0, 30, 30]}]}
        elif n == 2:
            name, args = 'Desktop_Action', {'command': 'WAIT'}
        elif n == 3:
            name, args = 'Task_Memory', {'op': 'recall', 'refs': [{'kind': 'image', 'source_image_id': desktop.steps[-1]['image_id'], 'coords': [0, 0, 30, 30]}]}
        elif n == 4:
            evidence = list(store.evidence)[-1]
            name, args = 'Task_Memory', {'op': 'verify', 'node_id': 'task', 'claims': [claim(evidence)],
                'coverage_review': 'Reviewed every original outcome and preservation requirement', 'uncovered_requirements': []}
        elif n == 5:
            name, args = 'Desktop_Action', {'command': 'DONE'}
        else:
            return {'choices': [{'message': {'role': 'assistant', 'content': '<answer>Done</answer>'}, 'finish_reason': 'stop'}]}
        return {'choices': [{'message': {'role': 'assistant', 'content': '', 'tool_calls': [
            {'id': str(n), 'type': 'function', 'function': {'name': name, 'arguments': json.dumps(args)}}]}, 'finish_reason': 'tool_calls'}]}

    agent.adapter.requester = respond
    result = agent.generate([{'type': 'text', 'value': GOAL}, {'type': 'image', 'value': image_url()}])
    assert result['prediction'] == 'Done' and len(requests) == 7, result
    assert len(desktop.steps) == 2 and len(store.nodes) == 1 and store.nodes['task']['verified']
    assert not any(not response['ok'] for turn in result['extra_records']['trajectory']['chat_history'] for response in turn['tool_responses'])
