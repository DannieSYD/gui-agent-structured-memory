"""Native Responses bodies, bounded reasoning replay and global spend guards."""
import base64
import copy
import json

import pytest

from examples.desktop_openai_budget import BudgetExceeded, BudgetLedger
from examples.desktop_sol_responses import SolAdapter, SolTransport
from examples import desktop_task_graph_v7_1 as v
from examples.osworld import DesktopCapability, build_desktop_agent
from test_desktop_task_graph import Counter, GOAL, REGION, ANCHOR, claim, scene, url
from test_desktop_task_graph_v7 import desktop, requirements


class Response:
    def __init__(self, body, status=200):
        self.body, self.status_code, self.headers = body, status, {'x-request-id': 'fixture'}
        self.content = json.dumps(body).encode()

    def json(self):
        return copy.deepcopy(self.body)


def test_provider_schema_preserves_each_typed_desktop_operation(tmp_path):
    m = v.StructuredMemory(tmp_path/'memory')
    try:
        _, cap = desktop(m, tmp_path/'desktop')
        original = v.RecordedCapability(cap.inner).public_schema()
        payload = SolAdapter('fixture-secret').native_payload({'messages': [], 'tools': [original]})
        params = payload['tools'][0]['parameters']
        variants = params['properties']['steps']['items']['anyOf']
        original_variants = original['function']['parameters']['properties']['steps']['items']['oneOf']
        assert variants == original_variants
        assert len(variants) > 5
        assert 'node' in params['required']
        assert payload['tools'][0]['strict'] is False
        assert 'oneOf' in original['function']['parameters']['properties']['steps']['items']
    finally:
        m.close()


@pytest.mark.parametrize('status,code', [(400, 'invalid_request_error'), (401, 'invalid_api_key'),
                                       (429, 'insufficient_quota')])
def test_terminal_provider_rejection_stops_without_spending_on_retries(tmp_path, monkeypatch, status, code):
    class Memory:
        def note_model_request(self, payload, number):
            pass
    count = []
    monkeypatch.setattr('examples.desktop_sol_responses.requests.post',
        lambda *a, **k: count.append(1) or Response({'error': {'code': code, 'message': 'fixture'}}, status))
    adapter = SolAdapter('fixture-secret')
    ledger = BudgetLedger(tmp_path/'budget.json', limit_usd=100)
    transport = SolTransport(adapter, Memory(), tmp_path/'case', ledger)
    with pytest.raises(RuntimeError, match='rejected without retry'):
        transport({'messages': [{'role': 'user', 'content': 'fixture'}], 'tools': []})
    assert len(count) == 1 and transport.fatal_error
    assert ledger.summary()['unknown_usage_attempts'] == 1
    assert ledger.summary()['cost_exposure_upper_usd'] == 5.4


def test_native_six_request_agent_preserves_only_retained_reasoning_and_finishes(tmp_path, monkeypatch):
    m = v.protocol(maximum_primary_requests=6, context_options={'counter': Counter()}).StructuredMemory(tmp_path/'memory')
    env, old = desktop(m, tmp_path/'desktop')
    cap = v.RecordedCapability(old.inner)
    agent = build_desktop_agent({'alias': 'kimi-k3', 'base': 'http://fixture.invalid'}, cap.inner, max_iterations=6)
    adapter = SolAdapter('fixture-secret')
    ledger = BudgetLedger(tmp_path/'budget.json', limit_usd=6)
    transport = SolTransport(adapter, m, tmp_path/'case', ledger, max_requests=6)
    agent.adapter = adapter
    agent.memory_factory = lambda: m
    agent.capabilities = {'Desktop_Action': cap, 'Task_Memory': v.TaskMemoryCapability()}
    agent.json_schema = [c.public_schema() for c in agent.capabilities.values()]
    adapter.requester = transport
    bodies = []

    def post(endpoint, **kwargs):
        assert endpoint == 'https://api.openai.com/v1/responses'
        body = json.loads(kwargs['data'])
        bodies.append(body)
        n = len(bodies)
        assert body['model'] == 'gpt-6.1-sol' and body['service_tier'] == 'default'
        assert body['max_output_tokens'] == 4096 and not body['store']
        assert body['prompt_cache_options'] == {'ttl': '30m'}
        assert not body['parallel_tool_calls'] and 'messages' not in body
        assert len([x for x in body['input'] if x.get('type') == 'function_call']) <= 2
        name, args = 'Task_Memory', {'node': 'task', 'expect': 'Receive the requested original-scope evidence'}
        if n == 1:
            args.update(op='decompose', nodes=requirements())
        elif n == 2:
            name = 'Desktop_Action'
            args.update(steps=[{'op': 'click', 'x': 35, 'y': 45}], write_scope=['indicator'])
        elif n == 3:
            args.update(op='bind_target', requirement_id='r', source_image_id=list(m.image_versions)[-1],
                region=REGION, anchors=[ANCHOR], description='Entire indicator', coverage_rationale='The complete original indicator')
        elif n == 4:
            args.update(op='recall', missing_information=['Need complete current fixed target pixels'], refs=[{
                'kind': 'image', 'source_image_id': m.bindings['task/r/main']['source_image_id'], 'coords': REGION, 'padding': 0}])
        elif n == 5:
            args.update(op='verify', claims=[claim(list(m.evidence)[-1], 'r', REGION)], coverage_review='All original visible requirements are covered')
        elif n == 6:
            name = 'Desktop_Action'
            args.update(control='DONE', finish_review={'summary': 'The complete original indicator passed its bounded check',
                'acknowledge_unverified': True, 'stop_reason': 'complete'})
            assert body['tools'][0]['strict'] is True
            assert body['tool_choice'] == {'type': 'function', 'name': 'Desktop_Action'}
        else:
            raise AssertionError('Unexpected API request')
        return Response({'id': f'resp_{n}', 'status': 'completed', 'output': [
            {'id': f'rs_{n}', 'type': 'reasoning', 'summary': [], 'encrypted_content': f'opaque_{n}'},
            {'id': f'fc_{n}', 'type': 'function_call', 'call_id': f'call_{n}', 'name': name,
             'arguments': json.dumps(args), 'status': 'completed'}],
            'usage': {'input_tokens': 200, 'output_tokens': 300, 'input_tokens_details': {
                'cached_tokens': 0, 'cache_write_tokens': 200,
                'cache_write_tokens_details': {'ttl_30m_tokens': 200, 'ttl_12h_tokens': 0}}}})

    monkeypatch.setattr('examples.desktop_sol_responses.requests.post', post)
    try:
        result = agent.generate([{'type': 'text', 'value': GOAL}, {'type': 'image', 'value': url(scene('orange'))}])
        history = result['extra_records']['trajectory']['chat_history']
        assert len(bodies) == 6 and history[-1]['memory_termination']
        assert all(r['ok'] for t in history for r in t['tool_responses']), history
        assert any(x.get('encrypted_content') == 'opaque_1' for x in bodies[1]['input'])
        assert not any(x.get('encrypted_content') == 'opaque_1' for x in bodies[-1]['input'])
        assert env.commands[-1] == 'DONE'
        assert ledger.summary()['physical_attempts'] == 6
        assert ledger.summary()['exact_priced_attempts'] == 6
        assert ledger.summary()['cost_exposure_upper_usd'] < .03
    finally:
        m.close()


def test_plain_desktop_keeps_full_history_without_structured_memory(tmp_path, monkeypatch):
    class Desktop:
        def step(self, command, *, pause):
            screenshot = base64.b64decode(url(scene('blue')).split(',', 1)[1])
            return {'screenshot': screenshot}, 0, command == 'DONE', {}

    desktop_tool = DesktopCapability(Desktop(), tmp_path/'desktop', max_steps=None, pause=0)
    agent = build_desktop_agent({'alias': 'gpt-6.1-sol', 'base': 'http://fixture.invalid', 'key': 'fixture-secret'},
                                desktop_tool, max_iterations=5)
    adapter = SolAdapter('fixture-secret')
    ledger = BudgetLedger(tmp_path/'budget.json', limit_usd=10)
    adapter.requester = SolTransport(adapter, None, tmp_path/'case', ledger, max_requests=5)
    agent.adapter = adapter
    bodies = []

    def post(endpoint, **kwargs):
        body = json.loads(kwargs['data'])
        bodies.append(body)
        number = len(bodies)
        assert {tool['name'] for tool in body['tools']} == {'Desktop_Action', 'Zoom_In_Tool'}
        assert body['tool_choice'] == 'auto'
        calls = [item['call_id'] for item in body['input'] if item.get('type') == 'function_call']
        results = [item['call_id'] for item in body['input'] if item.get('type') == 'function_call_output']
        assert calls == results == [f'call_{i}' for i in range(1, number)]
        if number < 5:
            command = 'DONE' if number == 4 else 'import pyautogui; pyautogui.click(35, 45)'
            output = [{'type': 'function_call', 'call_id': f'call_{number}', 'name': 'Desktop_Action',
                       'arguments': json.dumps({'command': command}), 'status': 'completed'}]
        else:
            output = [{'type': 'message', 'role': 'assistant', 'status': 'completed',
                       'content': [{'type': 'output_text', 'text': '<answer>Done</answer>'}]}]
        return Response({'id': f'resp_{number}', 'status': 'completed', 'output': output,
                         'usage': {'input_tokens': 200, 'output_tokens': 50}})

    monkeypatch.setattr('examples.desktop_sol_responses.requests.post', post)
    result = agent.generate([{'type': 'text', 'value': GOAL}, {'type': 'image', 'value': url(scene('orange'))}])
    assert result['prediction'] == 'Done'
    assert desktop_tool.terminal and len(bodies) == 5
    assert ledger.summary()['physical_attempts'] == 5


def test_unknown_failed_attempt_blocks_retry_before_any_second_send(tmp_path, monkeypatch):
    class Memory:
        def note_model_request(self, payload, number):
            pass
    class Clock:
        @staticmethod
        def monotonic(): return 0
        @staticmethod
        def time(): return 0
        @staticmethod
        def sleep(seconds): pass
    count = []
    monkeypatch.setattr('examples.desktop_sol_responses.requests.post',
        lambda *a, **k: count.append(1) or Response({'error': {'code': 'overloaded', 'message': 'fixture'}}, 503))
    adapter = SolAdapter('fixture-secret')
    ledger = BudgetLedger(tmp_path/'budget.json', limit_usd=10)
    transport = SolTransport(adapter, Memory(), tmp_path/'case', ledger, clock=Clock())
    with pytest.raises(BudgetExceeded):
        transport({'messages': [{'role': 'user', 'content': 'fixture'}], 'tools': []})
    assert len(count) == 1 and ledger.summary()['unknown_usage_attempts'] == 1
    assert ledger.summary()['cost_exposure_upper_usd'] <= 10
