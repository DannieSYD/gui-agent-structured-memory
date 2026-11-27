"""Stateless Responses transport behind the existing bounded desktop projection.

The compiler keeps its chat-style history internally. Only this bridge reaches
the provider: it replays the complete native output items of retained groups,
including encrypted reasoning and assistant phase, and audits the exact body.
"""
import copy
import gzip
import hashlib
import json
from pathlib import Path
import time

import requests

from examples.desktop_openai_budget import MODEL, MAX_OUTPUT
from examples.desktop_rate_limit import retry_after_seconds
from examples.desktop_structured_memory import append_json
from openvlharness.services.models import ModelAdapter


def wire_schema(value):
    """Advertise API-compatible best-effort fields; runtime keeps full validation."""
    if isinstance(value, list):
        return [wire_schema(v) for v in value]
    if isinstance(value, dict):
        return {('anyOf' if k == 'oneOf' else k): wire_schema(v) for k, v in value.items()
                if k not in {'allOf', 'if', 'then', 'else', 'not', 'uniqueItems'}}
    return value


class SolAdapter(ModelAdapter):
    def __init__(self, key, *, max_tokens=4096, timeout=180, retries=10):
        super().__init__({'alias': MODEL, 'base': 'https://api.openai.com/v1', 'key': key,
            'max_tokens': max_tokens, 'timeout': timeout, 'retry': retries,
            'reasoning_effort': 'medium', 'service_tier': 'default'})
        if max_tokens != MAX_OUTPUT:
            raise ValueError('The cost reservation is pinned to the 4096 output limit')
        self.profile = {**self.profile, 'continue_empty_answer': True, 'extra_final_request': False}
        self.outputs = {}
        self.last_response_key = None

    def encode_message(self, message):
        message = copy.deepcopy(message)
        if message['role'] == 'assistant' and self.last_response_key:
            message['_response_key'] = self.last_response_key
        return message

    def payload(self, messages, tools=None, tool_choice='auto', **kwargs):
        return {'model': self.model, 'messages': copy.deepcopy(messages),
                'tools': copy.deepcopy(tools or []), 'tool_choice': tool_choice,
                'max_tokens': self.max_tokens, 'parallel_tool_calls': False}

    def parse(self, response, turn_idx, *, phase='main'):
        text, calls, original = super().parse(response, turn_idx, phase=phase)
        key = response.get('id') or f'local_response_{turn_idx}'
        self.outputs[key] = copy.deepcopy(response['output'])
        self.last_response_key = key
        return text, calls, original

    def append_assistant_calls(self, messages, text, calls, original):
        messages.append({'role': 'assistant', 'content': text, '_response_key': self.last_response_key,
            'tool_calls': [{'id': c['id'], 'type': 'function', 'function': {
                'name': c['name'], 'arguments': c['raw_arguments']}} for c in calls]})

    def result_messages(self, call, result):
        evidence = result.evidence
        content = evidence[0]['text'] if len(evidence) == 1 and evidence[0].get('type') == 'text' else evidence
        ack = {'role': 'tool', 'tool_call_id': call['id'], 'name': call['name'],
               'content': 'ok' if result.ok else json.dumps(result.payload, ensure_ascii=False)}
        return [ack], [{'role': 'user', 'content': content}] if result.ok else []

    def native_payload(self, payload):
        items = []
        for message in payload['messages']:
            role = message['role']
            if role == 'assistant' and message.get('_response_key'):
                output = copy.deepcopy(self.outputs[message['_response_key']])
                assert {i['call_id'] for i in output if i['type'] == 'function_call'} == {
                    c['id'] for c in message.get('tool_calls', [])}
                items.extend(output)
                continue
            if role == 'tool':
                items.append({'type': 'function_call_output', 'call_id': message['tool_call_id'],
                              'output': message['content']})
                continue
            content = message.get('content') or ''
            if isinstance(content, str):
                content = [{'type': 'text', 'text': content}]
            parts = []
            for part in content:
                if part['type'] == 'image_url':
                    parts.append({'type': 'input_image', 'image_url': part['image_url']['url'], 'detail': 'original'})
                elif part['type'] == 'text':
                    parts.append({'type': 'output_text' if role == 'assistant' else 'input_text', 'text': part['text']})
                else:
                    raise ValueError('Unsupported bounded message part')
            if parts:
                items.append({'role': role, 'content': parts})
        tools = []
        for entry in payload['tools']:
            function = copy.deepcopy(entry['function'])
            strict = function.get('strict', False)
            function['parameters'] = function['parameters'] if strict else wire_schema(function['parameters'])
            tools.append({'type': 'function', **function, 'strict': strict})
        return native_request(items, tools, tool_choice=payload.get('tool_choice', 'auto'))


def native_request(items, tools, *, tool_choice='auto'):
    return {'model': MODEL, 'input': items, 'tools': tools, 'tool_choice': tool_choice,
            'store': False, 'max_output_tokens': MAX_OUTPUT,
            'reasoning': {'effort': 'medium', 'context': 'current_turn'},
            'service_tier': 'default', 'parallel_tool_calls': False, 'truncation': 'disabled',
            'prompt_cache_options': {'ttl': '30m'}}



class SolTransport:
    def __init__(self, adapter, store, directory, ledger, *, max_requests=75, clock=time, event_sink=None):
        self.adapter, self.store = adapter, store
        self.directory, self.ledger = Path(directory), ledger
        self.directory.mkdir(parents=True, exist_ok=True)
        self.requests, self.attempts, self.max_requests = 0, 0, max_requests
        self.clock = clock
        self.fatal_error = None
        self.event_sink = event_sink or (lambda event: None)

    def log(self, event):
        append_json(self.directory/'api_requests.jsonl', event)
        self.event_sink(event)

    def __call__(self, payload):
        if self.requests >= self.max_requests:
            raise RuntimeError('Reached max_iterations logical request limit')
        self.requests += 1
        request = self.requests
        if self.store is not None:
            self.store.note_model_request(payload, request)
        native = self.adapter.native_payload(payload)
        wire = json.dumps(native, ensure_ascii=False, separators=(',', ':')).encode()
        digest = hashlib.sha256(wire).hexdigest()
        audit = self.directory/'payload_audit'
        audit.mkdir(exist_ok=True)
        path = audit/(digest+'.json.gz')
        if not path.exists():
            path.write_bytes(gzip.compress(wire, mtime=0))
        headers = {'Authorization': 'Bearer '+self.adapter.key, 'Content-Type': 'application/json'}
        for attempt in range(1, self.adapter.retry+2):
            identity = self.ledger.reserve(task=str(self.directory), request=request, attempt=attempt)
            self.attempts += 1
            started = self.clock.monotonic()
            event = {'event': 'api_attempt', 'request': request, 'attempt': attempt,
                     'reservation_id': identity, 'wire_sha256': digest, 'payload_file': str(path.relative_to(self.directory)),
                     'sent_at': self.clock.time(), 'usage_known': False}
            response, body, error = None, None, None
            try:
                response = requests.post('https://api.openai.com/v1/responses', data=wire, headers=headers,
                                         timeout=self.adapter.timeout, allow_redirects=False)
                event.update(status_code=response.status_code, request_id=response.headers.get('x-request-id'))
                response_file = f'response-{request:04d}-{attempt:02d}.json.gz'
                raw = response.content.replace(self.adapter.key.encode(), b'[REDACTED]')
                (audit/response_file).write_bytes(gzip.compress(raw, mtime=0))
                event['response_file'] = 'payload_audit/'+response_file
                body = response.json()
                if not isinstance(body, dict):
                    raise ValueError('Responses body must be an object')
                event.update(status_code=response.status_code, request_id=response.headers.get('x-request-id'),
                             usage=body.get('usage'), usage_known=isinstance(body.get('usage'), dict))
                if response.status_code != 200:
                    detail = body.get('error') or {}
                    raise RuntimeError(str(detail.get('code'))+': '+str(detail.get('message')))
                if not isinstance(body.get('output'), list) or body.get('status') not in {'completed', 'incomplete'}:
                    raise RuntimeError('Unexpected Responses output/status')
            except (requests.RequestException, ValueError, RuntimeError) as exc:
                error = str(exc).replace(self.adapter.key, '[REDACTED]')
                event['error'] = error
            finally:
                event['seconds'] = round(self.clock.monotonic()-started, 4)
                usage = body.get('usage') if isinstance(body, dict) else None
                try:
                    self.ledger.settle(identity, usage=usage, status=event.get('status_code'), error=error)
                except ValueError as accounting_error:
                    error = 'Invalid provider usage; full reservation retained: '+str(accounting_error)
                    event['billing_error'] = error
                    self.ledger.settle(identity, status=event.get('status_code'), error=error)
                    self.fatal_error = error
                self.log(event)
            if self.fatal_error:
                raise RuntimeError(self.fatal_error)
            if not error:
                self.log({'event': 'model_response', 'request': request, 'response_id': body.get('id'),
                          'status': body['status'], 'usage': body.get('usage'),
                          'output_types': [x['type'] for x in body['output']], 'wire_sha256': digest})
                return body
            code = response.status_code if response is not None else None
            quota = isinstance(body, dict) and (body.get('error') or {}).get('code') == 'insufficient_quota'
            transient = code is None or code in {408, 429, 500, 502, 503, 504}
            if quota or not transient:
                self.fatal_error = error
                raise RuntimeError('OpenAI request rejected without retry: '+error)
            if attempt == self.adapter.retry+1:
                raise RuntimeError('OpenAI retries exhausted: '+error)
            delay = retry_after_seconds(response.headers.get('Retry-After')) if response is not None else None
            delay = max(delay or 0, min(60, 2**min(attempt, 6)))
            self.log({'event': 'retry_wait', 'request': request, 'attempt': attempt, 'seconds': delay})
            self.clock.sleep(delay)
        raise AssertionError('Unreachable retry boundary')
