"""Regression tests for operation ownership and a real explicit terminal turn."""
import copy
import json

import pytest

from examples import desktop_task_graph_v7_1 as v
from examples import desktop_task_graph_v7_2 as revised
from examples.desktop_event_log import replay
from examples.osworld import build_desktop_agent
from openvlharness.contracts import VirtualCall
from test_desktop_task_graph import Counter, GOAL, REGION, ANCHOR, claim, scene, url
from test_desktop_task_graph_v7 import desktop, requirements, presented


def call(memory, op, **kwargs):
    args = {'op': op, 'node': 'task', 'expect': 'Receive the requested original-scope evidence', **kwargs}
    return v.TaskMemoryCapability().invoke(VirtualCall('m', 'Task_Memory', args), memory)


@pytest.fixture
def memory(tmp_path):
    m = v.protocol(maximum_primary_requests=75, context_options={'counter': Counter()}).StructuredMemory(tmp_path/'memory')
    m.start([{'type': 'text', 'value': GOAL}, {'type': 'image', 'value': url(scene('orange'))}])
    assert call(m, 'decompose', nodes=requirements()).ok
    yield m
    m.close()


def action(cap, memory, node, scope):
    return cap.invoke(VirtualCall('a', 'Desktop_Action', {'node': node,
        'expect': 'The selected original resource changes as requested',
        'steps': [{'op': 'click', 'x': 35, 'y': 45}], 'write_scope': scope}), memory)


def facts(memory):
    # Refusal audit records are appended; goal/claim/plan facts must not change.
    return {k: {field: copy.deepcopy(value) for field, value in n.items() if field != 'io_refs'}
            for k, n in memory.nodes.items()}


def test_missing_node_does_not_execute_or_change_graph(memory, tmp_path):
    env, old = desktop(memory, tmp_path)
    cap = v.RecordedCapability(old.inner)
    before = facts(memory)
    result = cap.invoke(VirtualCall('a', 'Desktop_Action', {'expect': 'The indicator changes',
        'steps': [{'op': 'click', 'x': 35, 'y': 45}], 'write_scope': ['indicator']}), memory)
    assert not result.ok and not env.commands and before == facts(memory)
    assert 'node' in result.error['message']


def test_cross_resource_owner_is_rejected_and_explicit_switch_is_recorded(memory, tmp_path):
    env, old = desktop(memory, tmp_path)
    cap = v.RecordedCapability(old.inner)
    assert call(memory, 'inspect', graph={'nodes': [
        {'id': 'first', 'parent': 'task', 'goal': 'Original indicator is blue',
         'source_requirements': ['task/r'], 'scope': ['indicator']},
        {'id': 'second', 'parent': 'task', 'goal': 'Other declared resource is checked',
         'source_requirements': ['task/r'], 'scope': ['other']}]}).ok
    assert action(cap, memory, 'first', ['indicator']).ok
    presented(memory)
    before = facts(memory)
    bad = action(cap, memory, 'first', ['other'])
    assert not bad.ok and len(env.commands) == 1 and facts(memory) == before
    assert 'outside node' in bad.error['message']
    assert action(cap, memory, 'second', ['other']).ok
    records = [r for r in replay(memory.journal.path)['records'].values() if r['tool'] == 'Desktop_Action']
    assert [r['node'] for r in records] == ['first', 'second']
    assert not memory.nodes['task']['verified']


def test_unverified_done_is_rejected_with_usable_qualified_finish(memory, tmp_path):
    env, old = desktop(memory, tmp_path)
    cap = v.RecordedCapability(old.inner)
    result = cap.invoke(VirtualCall('end', 'Desktop_Action', {'node': 'task', 'expect': 'Finish the complete task',
        'control': 'DONE', 'finish_review': {'summary': 'Claiming completion without proof',
        'acknowledge_unverified': True, 'stop_reason': 'complete'}}), memory)
    assert not result.ok and result.error['code'] == 'finish_review_rejected'
    ready = result.error['details']['finish_readiness']
    assert not ready['complete_allowed'] and ready['unverified_requirements']
    assert ready['example_qualified_finish']['control'] == 'FAIL'
    assert not env.commands and memory.finish_receipt is None


@pytest.mark.parametrize('complete', [True, False])
@pytest.mark.parametrize('protocol_module', [v, revised])
def test_real_agent_last_request_finishes_without_extra_request(tmp_path, complete, protocol_module):
    maximum = 6 if complete else 2
    selected = protocol_module.protocol(maximum_primary_requests=maximum, context_options={'counter': Counter()})
    m = selected.StructuredMemory(tmp_path/'agent-memory')
    env, old = desktop(m, tmp_path/'desktop')
    cap = selected.RecordedCapability(old.inner)
    agent = build_desktop_agent({'alias': 'kimi-k3', 'base': 'http://fixture.invalid'},
                                cap.inner, max_iterations=maximum)
    agent.memory_factory = lambda: m
    agent.capabilities = {'Desktop_Action': cap, 'Task_Memory': selected.TaskMemoryCapability()}
    agent.json_schema = [c.public_schema() for c in agent.capabilities.values()]
    agent.adapter.profile = {**agent.adapter.profile, 'extra_final_request': False}
    bodies = []
    finish_control = 'DONE' if complete or protocol_module is revised else 'FAIL'

    def request(payload):
        n = len(bodies)+1
        m.note_model_request(payload, n)
        bodies.append(copy.deepcopy(payload))
        name = 'Task_Memory'
        args = {'node': 'task', 'expect': 'Receive the requested original-scope evidence'}
        if n == maximum:
            name = 'Desktop_Action'
            args.update(control=finish_control, finish_review={
                'summary': 'The bounded check passed' if complete else 'Remaining original obligations are unverified at the request limit',
                'acknowledge_unverified': True, 'stop_reason': 'complete' if complete else 'budget_limit'})
        elif n == 1:
            args.update(op='decompose', nodes=requirements())
        elif n == 2:
            name = 'Desktop_Action'
            args.update(steps=[{'op': 'click', 'x': 35, 'y': 45}], write_scope=['indicator'])
        elif n == 3:
            args.update(op='bind_target', requirement_id='r', source_image_id=list(m.image_versions)[-1],
                        region=REGION, anchors=[ANCHOR], description='Entire indicator', coverage_rationale='The complete original indicator')
        elif n == 4:
            args.update(op='recall', missing_information=['Need current complete fixed target pixels'],
                        refs=[{'kind': 'image', 'source_image_id': m.bindings['task/r/main']['source_image_id'],
                               'coords': REGION, 'padding': 0}])
        else:
            args.update(op='verify', claims=[claim(list(m.evidence)[-1], 'r', REGION)],
                        coverage_review='All original visible indicator requirements are covered')
        return {'choices': [{'message': {'content': '', 'tool_calls': [{'id': str(n), 'type': 'function',
                'function': {'name': name, 'arguments': json.dumps(args)}}]}}]}

    agent.adapter.requester = request
    try:
        result = agent.generate([{'type': 'text', 'value': GOAL}, {'type': 'image', 'value': url(scene('orange'))}])
        history = result['extra_records']['trajectory']['chat_history']
        assert len(bodies) == maximum
        assert all(r['ok'] for t in history for r in t['tool_responses']), history
        assert bodies[-1]['tool_choice'] == {'type': 'function', 'name': 'Desktop_Action'}
        properties = bodies[-1]['tools'][0]['function']['parameters']['properties']
        assert properties['node']['enum'] == ['task']
        controls = ['DONE'] if protocol_module is revised else (['DONE', 'FAIL'] if complete else ['FAIL'])
        assert properties['control']['enum'] == controls
        assert history[-1]['memory_termination'] and m.desktop_episode_ended
        assert m.nodes['task']['verified'] is complete
        assert env.commands[-1] == finish_control
        assert bool(m.final_state()['unverified_requirements']) is not complete
    finally:
        m.close()


def test_save_and_sheet_navigation_preserve_claims_but_content_edits_do_not(tmp_path):
    m = revised.StructuredMemory(tmp_path/'memory', maximum_primary_requests=75,
                                 context_options={'counter': Counter()})
    env, old = desktop(m, tmp_path/'desktop')
    cap = revised.RecordedCapability(old.inner)
    try:
        m.start([{'type': 'text', 'value': GOAL}, {'type': 'image', 'value': url(scene('orange'))}])
        assert call(m, 'decompose', nodes=requirements()).ok
        assert action(cap, m, 'task', ['indicator']).ok
        presented(m)
        frame = list(m.image_versions)[-1]
        assert call(m, 'bind_target', requirement_id='r', source_image_id=frame, region=REGION,
                    anchors=[ANCHOR], description='Entire indicator',
                    coverage_rationale='The complete original indicator is visible').ok
        assert call(m, 'recall', missing_information=['Need the current indicator pixels'],
                    refs=[{'kind': 'image', 'source_image_id': frame, 'coords': REGION, 'padding': 0}]).ok
        assert call(m, 'verify', claims=[claim(list(m.evidence)[-1], 'r', REGION)],
                    coverage_review='The full original indicator is covered').ok
        assert m.final_state()['status'] == 'bounded_checks_passed'
        versions = m.resource_versions.copy()
        last_edit = m.nodes['task']['last_edit_version']
        save = {'op': 'hotkey', 'keys': ['ctrl', 's']}
        tab = {'op': 'click', 'x': 35, 'y': 100}
        base = {'node': 'task', 'expect': 'The workbook shows the requested view'}
        assert cap.invoke(VirtualCall('save', 'Desktop_Action', {
            **base, 'steps': [save], 'write_scope': ['*']}), m).ok
        presented(m)
        assert cap.invoke(VirtualCall('tab', 'Desktop_Action', {
            **base, 'steps': [tab, save], 'sheet_navigation': True}), m).ok
        presented(m)
        assert m.resource_versions == versions and m.nodes['task']['last_edit_version'] == last_edit
        assert m.nodes['task']['verification']['claims'][0]['verified']
        bad = cap.invoke(VirtualCall('mixed', 'Desktop_Action', {
            **base, 'steps': [tab, {'op': 'type', 'text': 'edit'}], 'sheet_navigation': True,
            'write_scope': ['indicator']}), m)
        assert not bad.ok and len(env.commands) == 3
        assert m.resource_versions == versions
        assert action(cap, m, 'task', ['indicator']).ok
        assert not m.nodes['task']['verification']['claims'][0]['verified']
    finally:
        m.close()


def test_view_navigation_does_not_require_ready_leaf_or_qualify_as_an_edit(tmp_path):
    from examples import desktop_task_graph_v7_2_nav as navigation

    selected = navigation.protocol(maximum_primary_requests=75, context_options={'counter': Counter()})
    m = selected.StructuredMemory(tmp_path/'memory')
    env, old = desktop(m, tmp_path/'desktop')
    cap = selected.RecordedCapability(old.inner)
    base = {'node': 'task', 'expect': 'Inspect the menu without changing the document'}
    click = {'op': 'click', 'x': 35, 'y': 45}
    try:
        m.start([{'type': 'text', 'value': GOAL}, {'type': 'image', 'value': url(scene('orange'))}])
        assert call(m, 'decompose', nodes=requirements()).ok
        assert call(m, 'inspect', graph={'nodes': [
            {'id': 'child', 'parent': 'task', 'goal': 'Make the indicator blue',
             'source_requirements': ['task/r'], 'scope': ['indicator']}]}).ok

        versions = m.resource_versions.copy()
        observe = {**base, 'steps': [{'op': 'hotkey', 'keys': ['ctrl', 'home']}]}
        assert cap.invoke(VirtualCall('cursor', 'Desktop_Action', observe), m).ok
        assert m.resource_versions == versions
        assert m.nodes['task']['last_edit_version'] is None
        presented(m)

        assert not action(cap, m, 'task', ['indicator']).ok
        before = m.state_version
        assert cap.invoke(VirtualCall('menu', 'Desktop_Action',
                          {**base, 'steps': [click], 'view_navigation': True}), m).ok
        assert m.state_version > before
        assert m.nodes['task']['effects'] == ['*']
        assert m.nodes['task']['last_edit_version'] is None
        assert not m.nodes['child']['verified']
        presented(m)

        mixed = {**base, 'steps': [click, {'op': 'type', 'text': 'edit'}],
                 'view_navigation': True, 'write_scope': ['indicator']}
        refusal = cap.invoke(VirtualCall('mixed', 'Desktop_Action', mixed), m)
        assert not refusal.ok and 'view_navigation' in refusal.error['message']
        assert len(env.commands) == 2
        assert action(cap, m, 'child', ['indicator']).ok
        assert m.nodes['child']['last_edit_version'] is not None
    finally:
        m.close()
