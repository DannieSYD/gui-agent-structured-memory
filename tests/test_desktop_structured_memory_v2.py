"""Synthetic task regressions; no benchmark answers, applications or network."""
import base64
import copy
import io
import json

from PIL import Image
import pytest

from examples.desktop_structured_memory_v2 import StructuredMemory, TaskMemoryCapability, RecordedCapability
from openvlharness.contracts import CapabilityResult, VirtualCall


GOAL = 'Set panel A to amber. Keep panel B unchanged.'


def image_url(color='navy'):
    stream = io.BytesIO()
    Image.new('RGB', (100, 80), color).save(stream, 'PNG')
    return 'data:image/png;base64,' + base64.b64encode(stream.getvalue()).decode()


def requirement(key='a', scope='A', kind='outcome'):
    return {'id': key, 'kind': kind, 'source': {'kind': 'text', 'record_id': 'record_0000', 'field': 'input.text'},
            'quote': GOAL, 'expectation': 'The requested observable final state', 'scope': [scope]}


def node(key='a', scope='A', **kwargs):
    return {'id': key, 'requirements': [requirement(key, scope)], 'effects': [scope], **kwargs}


def invoke(memory, op, **kwargs):
    return TaskMemoryCapability().invoke(VirtualCall('call', 'Task_Memory', {'op': op, **kwargs}), memory)


def recall(memory, source=None, box=(0, 0, 30, 30)):
    source = source or next(iter(memory.state.images.registry))
    result = invoke(memory, 'recall', refs=[{'kind': 'image', 'source_image_id': source, 'coords': list(box), 'padding': 0}])
    assert result.ok, result.error
    return result.data['resolved_refs'][0]['evidence_id']


def claim(evidence, key='a', scope='A', **kwargs):
    return {'requirement_id': key, 'assertion': 'Observed the requested final state within the inspected area',
            'verdict': 'supported', 'coverage': 'full', 'basis': 'model_visual', 'scope': [scope], 'unknowns': [],
            'evidence': [{'evidence_id': evidence, 'observation': 'Inspected the indicated area', 'scope': [scope], 'region': [0, 0, 30, 30]}], **kwargs}


@pytest.fixture
def memory(tmp_path):
    store = StructuredMemory(tmp_path)
    store.start([{'type': 'text', 'value': GOAL}, {'type': 'image', 'value': image_url()}])
    assert invoke(store, 'decompose', nodes=[node(), node('b', 'B')]).ok
    return store


def test_goals_preserve_exact_original_sources_and_reject_method_only_completion(memory):
    bad = node('new'); bad['requirements'][0]['quote'] = 'A method the user never requested'
    before = copy.deepcopy(memory.nodes)
    assert not invoke(memory, 'decompose', nodes=[bad]).ok
    assert memory.nodes == before
    evidence = recall(memory)
    # Proving only the outcome never covers an explicit preservation constraint.
    desired = node(); desired['requirements'].append(requirement('keep', 'A', 'preservation'))
    assert invoke(memory, 'decompose', nodes=[desired]).ok
    result = invoke(memory, 'verify', node_id='a', claims=[claim(evidence)])
    assert result.ok and not memory.nodes['a']['verified']
    assert any('unassessed' in issue for issue in result.data['verification']['issues'])


def test_unresolved_final_state_alternatives_block_completion(memory):
    ambiguity = {'question': 'Which final state does the original request mean?',
                 'alternatives': ['State one', 'State two'], 'status': 'unresolved'}
    assert invoke(memory, 'decompose', nodes=[{'id': 'a', 'ambiguities': [ambiguity]}]).ok
    result = invoke(memory, 'verify', node_id='a', claims=[claim(recall(memory))])
    assert result.ok and not memory.nodes['a']['verified']
    assert 'unresolved alternative interpretations' in result.data['verification']['issues']


@pytest.mark.parametrize('patch', [{'verdict': 'unknown'}, {'coverage': 'partial'},
                                  {'unknowns': ['Unseen object extent']}, {'basis': 'model_inference'}])
def test_unknown_partial_and_inferred_claims_stay_unconfirmed_without_error_children(memory, patch):
    before_count = len(memory.nodes)
    result = invoke(memory, 'verify', node_id='a', claims=[claim(recall(memory), **patch)])
    assert result.ok and memory.nodes['a']['status'] == 'unconfirmed'
    assert not memory.nodes['a']['error_unresolved'] and len(memory.nodes) == before_count


def test_image_does_not_cover_unseen_geometry_or_unmapped_objects(memory):
    evidence = recall(memory)
    unsupported = claim(evidence)
    unsupported['evidence'][0]['region'] = [0, 0, 90, 70]
    before = copy.deepcopy(memory.nodes)
    result = invoke(memory, 'verify', node_id='a', claims=[unsupported])
    assert not result.ok and memory.nodes == before
    unsupported = claim(evidence); unsupported['evidence'][0]['scope'] = ['B']
    result = invoke(memory, 'verify', node_id='a', claims=[unsupported])
    assert result.ok and not memory.nodes['a']['verified']


def test_repeated_and_nested_refs_are_one_observation_not_extra_validation(memory):
    first = recall(memory)
    second = recall(memory)
    assert first == second
    crop = memory.evidence[first]['image_id']
    nested = recall(memory, crop)
    assert nested == first
    assertion = claim(first)
    assertion['evidence'] *= 3
    result = invoke(memory, 'verify', node_id='a', claims=[assertion])
    assert result.data['verification']['claims'][0]['unique_observations'] == 1
    assert result.data['verification']['external_verification'] is False


def test_protocol_error_targets_requested_node_preserves_focus_and_verified_facts(memory):
    evidence = recall(memory)
    assert invoke(memory, 'verify', node_id='a', claims=[claim(evidence)]).ok
    assert invoke(memory, 'focus', node_id='b').ok
    before = copy.deepcopy(memory.nodes)
    result = invoke(memory, 'recover', node_id='a')
    assert not result.ok and memory.nodes == before and memory.focus == 'b'
    record = memory.records[memory.last_event]
    assert record['node'] == 'a' and record['error_kind'] == 'protocol' and record['retryable']
    assert result.error['details']['recovery_child_required'] is False


def test_failed_multinode_goal_transaction_never_partially_writes(memory):
    before = copy.deepcopy(memory.nodes)
    result = invoke(memory, 'decompose', nodes=[node('new'), {'id': 'b', 'parent': 'missing'}])
    assert not result.ok and memory.nodes == before
    # Completion requirements and dependency edges can form a cycle even if
    # the parent-only and dependency-only graphs are each acyclic.
    result = invoke(memory, 'decompose', nodes=[{'id': 'a', 'depends_on': ['task']}])
    assert not result.ok and memory.nodes == before


def test_scoped_mutation_stales_shared_proofs_ancestors_and_dependents_only(memory):
    assert invoke(memory, 'decompose', nodes=[node('same', 'A'), node('dependent', 'C', depends_on=['a'])]).ok
    evidence = recall(memory)
    for key, scope in [('a', 'A'), ('b', 'B'), ('same', 'A'), ('dependent', 'C')]:
        assert invoke(memory, 'verify', node_id=key, claims=[claim(evidence, key, scope)]).ok
    assert invoke(memory, 'verify', node_id='task', claims=[], coverage_review='Reviewed every original goal and constraint', uncovered_requirements=[]).ok
    assert memory.nodes['task']['verified']
    memory.focus = 'a'; memory.action_changed()
    assert memory.nodes['b']['verified']  # Explicit, model-declared independent resource.
    assert all(not memory.nodes[key]['verified'] for key in ['a', 'same', 'dependent', 'task'])
    assert memory.nodes['a']['verification_history']
    result = invoke(memory, 'verify', node_id='a', claims=[claim(evidence)])
    assert result.ok and not memory.nodes['a']['verified']
    assert any('stale' in issue for issue in result.data['verification']['issues'])


def test_unknown_execution_invalidates_all_and_recovery_needs_no_child(memory):
    evidence = recall(memory)
    for key, scope in [('a', 'A'), ('b', 'B')]:
        invoke(memory, 'verify', node_id=key, claims=[claim(evidence, key, scope)])
    memory.focus = 'a'; memory.action_changed(uncertain=True)
    assert not any(n['verified'] for n in memory.nodes.values())
    assert memory.nodes['a']['error_unresolved']
    image = memory.register_image(image_url('orange'), provenance='re-observed')
    memory.capture_image(image, 'synthetic current observation')
    current = recall(memory, image)
    count = len(memory.nodes)
    result = invoke(memory, 'recover', node_id='a', resolution='Inspected and resolved uncertain execution', claims=[claim(current)])
    assert result.ok and memory.nodes['a']['verified'] and not memory.nodes['a']['error_unresolved']
    assert len(memory.nodes) == count


def test_identical_pixels_do_not_refresh_old_evidence_state_versions(memory):
    source = next(iter(memory.state.images.registry))
    evidence = recall(memory, source)
    memory.focus = 'a'; memory.action_changed()
    current = memory.register_image(image_url(), provenance='later identical frame')
    memory.capture_image(current, 'later identical frame')
    assert current != source and memory.image_versions[source]['state_version'] == 0
    assert not memory.evidence_current(memory.evidence[evidence], ['A'])
    assert memory.evidence_current(memory.evidence[recall(memory, current)], ['A'])


def test_original_text_or_graph_cannot_replace_result_observation(memory):
    result = invoke(memory, 'recall', refs=[{'kind': 'text', 'record_id': 'record_0000', 'field': 'input.text'}])
    evidence = result.data['resolved_refs'][0]['evidence_id']
    result = invoke(memory, 'verify', node_id='a', claims=[claim(evidence)])
    assert result.ok and not memory.nodes['a']['verified']


def test_invalid_gui_protocol_does_not_create_execution_failure_or_change_desktop(memory):
    class Desktop:
        name = 'Desktop_Action'
        def invoke(self, *args): raise AssertionError('Invalid code must never execute')
    before = copy.deepcopy(memory.nodes)
    result = RecordedCapability(Desktop()).invoke(VirtualCall('bad', 'Desktop_Action', {'command': 'import pyautogui\npyautogui.tripleClick(1, 1)'}), memory)
    assert not result.ok and memory.nodes == before and memory.state_version == 0


def test_real_execution_timeout_is_distinct_from_retryable_memory_protocol(memory):
    class Desktop:
        name = 'Desktop_Action'
        def invoke(self, *args): raise TimeoutError('Unknown effects after execution began')
    memory.focus = 'a'
    memory.ref_kinds_read = {'text', 'mermaid', 'image'}
    with pytest.raises(TimeoutError):
        RecordedCapability(Desktop()).invoke(VirtualCall('timeout', 'Desktop_Action', {'command': 'WAIT'}), memory)
    assert memory.nodes['a']['error_unresolved'] and memory.nodes['a']['status'] == 'error'
    assert memory.records[memory.last_event]['error_kind'] == 'execution_uncertain'
    before = copy.deepcopy(memory.nodes)
    result = invoke(memory, 'recover', node_id='b', resolution='Missing claims is a protocol error')
    assert not result.ok and memory.nodes == before and memory.focus == 'a'


def test_changed_parent_goal_invalidates_descendant_proofs_without_losing_history(memory):
    evidence = recall(memory)
    invoke(memory, 'verify', node_id='a', claims=[claim(evidence)])
    assert memory.nodes['a']['verified']
    assert invoke(memory, 'decompose', nodes=[{'id': 'task', 'label': 'Revised goal interpretation'}]).ok
    assert not memory.nodes['a']['verified'] and memory.nodes['a']['verification_history']


def test_native_agent_loop_uses_goals_claims_crops_and_state_versions_offline(tmp_path):
    from examples.osworld import DesktopCapability, build_desktop_agent

    class Env:
        def step(self, command, pause=2):
            return {'screenshot': base64.b64decode(image_url('orange').split(',')[1])}, 0, command == 'DONE', {}

    store = StructuredMemory(tmp_path / 'memory')
    desktop = DesktopCapability(Env(), tmp_path / 'desktop', max_steps=None)
    agent = build_desktop_agent({'alias': 'kimi-k3', 'base': 'https://example.invalid/v1', 'key': 'offline-test'}, desktop, max_iterations=12)
    agent.memory_factory = lambda: store
    agent.capabilities = {name: RecordedCapability(cap) for name, cap in agent.capabilities.items()}
    agent.capabilities['Task_Memory'] = TaskMemoryCapability()
    agent.json_schema = [cap.public_schema() for cap in agent.capabilities.values()]
    agent.adapter.profile = {**agent.adapter.profile, 'extra_final_request': False}
    requests = []

    def respond(payload):
        number = len(requests); requests.append(payload); store.note_model_request(payload, number + 1)
        if number == 0:
            name, args = 'Task_Memory', {'op': 'decompose', 'nodes': [node()]}
        elif number == 1:
            name, args = 'Task_Memory', {'op': 'focus', 'node_id': 'a'}
        elif number == 2:
            name, args = 'Task_Memory', {'op': 'recall', 'refs': [
                {'kind': 'text', 'record_id': 'record_0000', 'field': 'input.text'},
                {'kind': 'mermaid', 'snapshot_id': 'snapshot_0001', 'node_id': 'task'},
                {'kind': 'image', 'source_image_id': 'input_image_1', 'coords': [0, 0, 30, 30]}]}
        elif number == 3:
            name, args = 'Desktop_Action', {'command': 'WAIT'}
        elif number == 4:
            image = desktop.steps[-1]['image_id']
            name, args = 'Task_Memory', {'op': 'recall', 'refs': [{'kind': 'image', 'source_image_id': image, 'coords': [0, 0, 30, 30]}]}
        elif number == 5:
            evidence = list(store.evidence)[-1]
            name, args = 'Task_Memory', {'op': 'verify', 'node_id': 'a', 'claims': [claim(evidence)]}
        elif number == 6:
            name, args = 'Task_Memory', {'op': 'verify', 'node_id': 'task', 'claims': [], 'coverage_review': 'Checked original goal and constraints via all current children', 'uncovered_requirements': []}
        elif number == 7:
            name, args = 'Desktop_Action', {'command': 'DONE'}
        else:
            return {'choices': [{'message': {'role': 'assistant', 'content': '<answer>Done</answer>'}, 'finish_reason': 'stop'}]}
        return {'choices': [{'message': {'role': 'assistant', 'content': '', 'tool_calls': [
            {'id': str(number), 'type': 'function', 'function': {'name': name, 'arguments': json.dumps(args)}}]}, 'finish_reason': 'tool_calls'}]}

    agent.adapter.requester = respond
    result = agent.generate([{'type': 'text', 'value': GOAL}, {'type': 'image', 'value': image_url()}])
    assert result['prediction'] == 'Done', result
    assert len(requests) == 9 and len(desktop.steps) == 2
    assert store.nodes['task']['verified'] and store.state_version == 1
    assert all(r.get('model_view_sha256') for r in store.model_reads)
    assert not any(not response['ok'] for turn in result['extra_records']['trajectory']['chat_history'] for response in turn['tool_responses'])
