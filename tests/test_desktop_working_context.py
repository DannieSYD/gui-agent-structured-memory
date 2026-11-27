"""Offline checks for real request reduction and protocol/source preservation."""
import copy
import base64
import gzip
import io
import json
from types import SimpleNamespace

import pytest
import requests
from PIL import Image

from examples.desktop_working_context import WorkingContext, grouped_history, image_parts, restore_source_message
from examples.desktop_payload_audit import PayloadAudit, AuditedQuotaTransport
from examples.desktop_quota_queue import QuotaWindowPacer
from examples.desktop_rate_limit import RateLimitCircuitOpen


class Counter:
    def count(self, payload):
        from examples.desktop_working_context import dumps, without_images
        return len(dumps(without_images(payload))) // 3


def store():
    return SimpleNamespace(
        last_snapshot='snapshot_0008', PROTOCOL_VERSION='test-v4', focus='task',
        nodes={'task': {'id': 'task', 'parent': None, 'requirements': [{'id': 'r', 'quote': 'Keep all data.'}],
                        'status': 'unconfirmed', 'verified': False, 'depends_on': [], 'ambiguities': ['unknown']}},
        records={'record_0000': {'id': 'record_0000', 'ok': True},
                 'record_0001': {'id': 'record_0001', 'ok': False, 'tool': 'Task_Memory',
                                 'output': {'text': 'Do not relabel the incomplete original requirement'}}},
        bindings={}, original_obligations={'task/r': {'quote': 'Keep all data.'}},
        state_version=4, unknown_epoch=0, resource_versions={}, last_event='record_0001',
        image_versions={'old': {'root_image_id': 'old', 'origin': 'initial'},
                        'current': {'root_image_id': 'current', 'origin': 'Desktop_Action'}},
        state=SimpleNamespace(images=SimpleNamespace(registry={
            'old': {'data_url': 'data:image/png;base64,b2xk'},
            'current': {'data_url': 'data:image/png;base64,bmV3'}})),
        final_state=lambda: {'unverified_requirements': [{'requirement_id': 'r', 'issues': ['still unknown']}]})


def payload(n=5):
    messages = [{'role': 'system', 'content': 'Frozen verification protocol.'},
                {'role': 'user', 'content': [{'type': 'text', 'text': 'Original task. Keep all data.'},
                                            {'type': 'image_url', 'image_url': {'url': 'data:image/png;base64,b2xk'}}]}]
    for i in range(n):
        messages += [{'role': 'assistant', 'tool_calls': [{'id': str(i), 'type': 'function',
                          'function': {'name': 'Desktop_Action', 'arguments': '{"command":"x"}'}}], 'content': 'action'},
                     {'role': 'tool', 'name': 'Desktop_Action', 'tool_call_id': str(i), 'content': 'ok'},
                     {'role': 'user', 'content': [{'type': 'text', 'text': f'desktop {i}'},
                        {'type': 'image_url', 'image_url': {'url': 'data:image/png;base64,b2xk'}}]},
                     {'role': 'user', 'content': [{'type': 'text', 'text': 'Environment Update (not a new question): inventory'},
                        {'type': 'text', 'text': f'<structured-memory snapshot="snapshot_{i:04d}">old snapshot</structured-memory>'}]}]
    return {'model': 'test', 'messages': messages, 'tools': [{'original': 'schema'}], 'max_tokens': 4096}


def test_full_is_exact_and_bounded_reduces_actual_messages_and_images(tmp_path):
    original = payload(20); preserved = copy.deepcopy(original)
    full, _ = WorkingContext(store(), tmp_path/'a', mode='full', counter=Counter()).compile(original, 1)
    bounded, receipt = WorkingContext(store(), tmp_path/'b', mode='bounded', counter=Counter()).compile(original, 1)
    assert full == preserved and original == preserved
    assert bounded['tools'] == original['tools'] and bounded['messages'][0] == original['messages'][0]
    assert bounded['messages'][1]['content'][0]['text'] == 'Original task. Keep all data.'
    assert receipt['snapshot_markers'] == ['snapshot_0008'] and receipt['recent_group_count'] == 2
    assert len(list(image_parts(bounded['messages']))) == 1
    assert len(bounded['messages']) < len(original['messages']) // 4
    text = json.dumps(bounded)
    assert 'still unknown' in text and 'Do not relabel the incomplete original requirement' in text
    assert 'old snapshot' not in text
    # No orphan calls/replies, and a lossless archive exists for discarded work.
    _, groups = grouped_history(bounded['messages'])
    assert len(groups) == 2
    old = receipt['source_archive'][3]
    data = json.loads(gzip.decompress((tmp_path/'b/source_history'/old['file']).read_bytes()))
    assert data == preserved['messages'][3]
    for entry in receipt['source_archive']:
        assert restore_source_message(tmp_path/'b', entry) == preserved['messages'][entry['index']]


def test_recent_recall_image_survives_one_following_nonvisual_call(tmp_path):
    source = payload(3)
    # Previous complete group recalled an image; the latest group is a failed
    # verification. The crop must remain usable within the two-group window.
    call = source['messages'][6]['tool_calls'][0]['function']
    call.update(name='Task_Memory', arguments='{"op":"recall","refs":[]}')
    source['messages'][7]['name'] = 'Task_Memory'
    compiled, receipt = WorkingContext(store(), tmp_path, mode='bounded', counter=Counter()).compile(source, 1)
    assert len(list(image_parts(compiled['messages']))) == 2 and len(receipt['recall_items']) == 1


def test_overflow_fails_without_silently_losing_constraints(tmp_path):
    with pytest.raises(RuntimeError, match='no constraint was truncated'):
        WorkingContext(store(), tmp_path, mode='bounded', counter=Counter(), max_text_tokens=1).compile(payload(), 1)
    receipt = json.loads((tmp_path/'context_compilations.jsonl').read_text().splitlines()[-1])
    assert not receipt['budget_satisfied']


def test_orphan_tool_chain_rejected():
    with pytest.raises(ValueError, match='complete'):
        grouped_history([{'role': 'assistant', 'tool_calls': [{'id': 'missing'}]}])


def test_prepared_wire_hash_reconstructs_exact_unicode_and_duplicate_images(tmp_path):
    body = payload(2); body['messages'][1]['content'][0]['text'] = '保留所有原始数据。'
    prepared = requests.Request('POST', 'https://example.invalid/v1', json=body,
                                headers={'Authorization': 'Bearer hidden-key'}).prepare()
    audit = PayloadAudit(tmp_path, counter=Counter())
    receipt = audit.prepared(prepared, 1, 1)
    assert audit.restore(receipt['payload_manifest']) == prepared.body
    assert receipt['image_count'] == 3 and receipt['duplicate_image_blocks'] == 2
    manifest = gzip.decompress((tmp_path/receipt['payload_manifest']).read_bytes()).decode()
    assert 'hidden-key' not in manifest and 'Authorization' not in manifest


class Clock:
    def __init__(self): self.now = 0
    def monotonic(self): return self.now
    def sleep(self, delay): self.now += delay


def test_retry_audits_invalid_200_usage_and_same_wire_without_extra_requests(tmp_path, monkeypatch):
    # An invalid 200 can still consume tokens; its usage must survive retry.
    bodies = [{'usage': {'prompt_tokens': 10, 'completion_tokens': 2}},
              {'choices': [{'message': {'content': 'done'}, 'finish_reason': 'stop'}],
               'usage': {'prompt_tokens': 11, 'completion_tokens': 3}}]
    sent = []
    def send(session, prepared, **kwargs):
        sent.append(prepared.body)
        response = requests.Response(); response.status_code = 200
        response._content = json.dumps(bodies[len(sent)-1]).encode()
        return response
    monkeypatch.setattr(requests.Session, 'send', send)
    monkeypatch.setattr(AuditedQuotaTransport, 'audit_counter', Counter())
    pacer = QuotaWindowPacer(clock=Clock(), min_interval=60, initial_cooldown=0, jitter=lambda: 1)
    adapter = SimpleNamespace(key='hidden-key', endpoint='https://example.invalid/v1', timeout=180, retry=10)
    transport = AuditedQuotaTransport(adapter, tmp_path, pacer=pacer)
    transport.audit.counter = Counter()
    result = transport(payload(0))
    assert result['choices'][0]['message']['content'] == 'done' and len(sent) == 2 and sent[0] == sent[1]
    events = [json.loads(line) for line in (tmp_path/'api_requests.jsonl').read_text().splitlines()]
    attempts = [e for e in events if e['event'] == 'api_attempt']
    assert attempts[0]['provider_usage']['prompt_tokens'] == 10 and attempts[0]['usage_known']
    assert attempts[0]['error'].startswith('Invalid chat')
    assert attempts[1]['provider_usage']['completion_tokens'] == 3 and 'error' not in attempts[1]
    assert transport.requests == 1 and transport.attempts == 2


def test_persistent_RPM_waits_and_stops_at_ten_additional_retries(tmp_path, monkeypatch):
    sent = []
    def send(session, prepared, **kwargs):
        sent.append(prepared.body)
        response = requests.Response(); response.status_code = 429; response.url = prepared.url
        response.headers['Retry-After'] = '90'
        response._content = b'{"error":{"message":"RPM exceeded"}}'
        return response
    monkeypatch.setattr(requests.Session, 'send', send)
    monkeypatch.setattr(AuditedQuotaTransport, 'audit_counter', Counter())
    clock = Clock()
    pacer = QuotaWindowPacer(clock=clock, min_interval=60, initial_cooldown=0, jitter=lambda: 1)
    adapter = SimpleNamespace(key='hidden-key', endpoint='https://example.invalid/v1', timeout=180, retry=10)
    transport = AuditedQuotaTransport(adapter, tmp_path, pacer=pacer)
    with pytest.raises(RateLimitCircuitOpen, match='10 additional retries'):
        transport(payload(0))
    assert len(sent) == 11 and transport.requests == 1 and transport.attempts == 11
    assert clock.now >= 90 + 131 + 261 + 7*301
    attempts = [json.loads(x) for x in (tmp_path/'api_requests.jsonl').read_text().splitlines()
                if json.loads(x)['event'] == 'api_attempt']
    assert all(not x['usage_known'] and x['provider_usage'] is None for x in attempts)
    assert 'hidden-key' not in (tmp_path/'api_requests.jsonl').read_text()


@pytest.mark.parametrize('error_type', [requests.exceptions.ChunkedEncodingError,
                                      requests.exceptions.ContentDecodingError])
def test_interrupted_response_retries_same_request_and_preserves_unknown_usage(tmp_path, monkeypatch, error_type):
    sent = []
    def send(session, prepared, **kwargs):
        sent.append(prepared.body)
        if len(sent)==1:
            raise error_type('Response ended prematurely')
        response=requests.Response();response.status_code=200
        response._content=b'{"choices":[{"message":{"content":"done"}}],"usage":{"prompt_tokens":12,"completion_tokens":1}}'
        return response
    monkeypatch.setattr(requests.Session,'send',send)
    monkeypatch.setattr(AuditedQuotaTransport,'audit_counter',Counter())
    pacer=QuotaWindowPacer(clock=Clock(),min_interval=60,initial_cooldown=0,jitter=lambda:1)
    adapter=SimpleNamespace(key='hidden-key',endpoint='https://example.invalid/v1',timeout=180,retry=10)
    transport=AuditedQuotaTransport(adapter,tmp_path,pacer=pacer)
    assert transport(payload(0))['choices'][0]['message']['content']=='done'
    assert len(sent)==2 and sent[0]==sent[1] and transport.requests==1
    attempts=[json.loads(x)for x in(tmp_path/'api_requests.jsonl').read_text().splitlines()if json.loads(x)['event']=='api_attempt']
    assert attempts[0]['error_type']==error_type.__name__ and not attempts[0]['usage_known']
    assert attempts[1]['provider_usage']['prompt_tokens']==12


@pytest.mark.parametrize('mode', ['full', 'bounded'])
def test_frozen_memory_hook_receipts_match_actual_compiled_input(tmp_path, mode):
    from examples.desktop_context_eval import instrumented_protocol
    stream = io.BytesIO(); Image.new('RGB', (3,3), 'blue').save(stream,'PNG')
    url = 'data:image/png;base64,' + base64.b64encode(stream.getvalue()).decode()
    holder = {}
    selected = instrumented_protocol(mode, holder, Counter(), {})
    memory = selected.StructuredMemory(tmp_path/'memory')
    update = memory.start([{'type':'text','value':'Preserve the original pixels.'}, {'type':'image','value':url}])
    body = {'model':'test','messages':[{'role':'system','content':'Frozen policy'},
            {'role':'user','content':[{'type':'text','text':'Preserve the original pixels.'},
                                     {'type':'image_url','image_url':{'url':url}}]}, update]}
    old = copy.deepcopy(body)
    memory.note_model_request(body, 1)
    assert holder['store'] is memory
    receipt = json.loads((tmp_path/'memory/model_view_reads.jsonl').read_text())
    assert receipt['actual_compiled_input'] and receipt['snapshot_ids'] == ['snapshot_0001']
    if mode == 'full':
        assert body == old
    else:
        assert body != old
        assert 'original_goals_not_yet_declared' in json.dumps(body)
        assert 'working-view-request-0001.json' == receipt['model_view_file']
