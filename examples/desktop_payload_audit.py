"""Audit exact prepared HTTP bodies without persisting authorization headers."""
import base64
import gzip
import json
import random
import re
import time
from pathlib import Path

import requests

from examples.desktop_rate_limit import (PacedTransport, RateLimitCircuitOpen,
                                         response_rate_headers, retry_after_seconds)
from examples.desktop_structured_memory import append_json
from examples.desktop_working_context import TextCounter, digest, image_parts, text_parts
from openvlharness.services.http import raise_for_status_with_detail


class PayloadAudit:
    def __init__(self, directory, *, store=None, counter=None):
        self.directory, self.store = Path(directory), store
        self.directory.mkdir(parents=True, exist_ok=True)
        (self.directory / 'images').mkdir(exist_ok=True)
        self.counter = counter or TextCounter()

    def prepared(self, prepared, request, attempt):
        wire = prepared.body
        if isinstance(wire, str):
            wire = wire.encode()
        body = json.loads(wire)
        template = wire.decode()
        registry = self.store.state.images.registry if self.store is not None else {}
        by_url = {}
        for image_id, item in registry.items():
            by_url.setdefault(digest(item['data_url'].encode()), []).append(image_id)
        images, seen = [], set()
        for message, part, url in image_parts(body['messages']):
            key = digest(url.encode())
            path = self.directory / 'images' / (key + '.url.gz')
            if not path.exists():
                path.write_bytes(gzip.compress(url.encode(), mtime=0))
            placeholder = '__wire_image_sha256_' + key + '__'
            template = template.replace(json.dumps(url), json.dumps(placeholder))
            try:
                pixel_bytes = base64.b64decode(url.split(',', 1)[1]) if url.startswith('data:') else url.encode()
            except (ValueError, IndexError):
                pixel_bytes = url.encode()
            images.append({'message_index': message, 'part_index': part, 'url_sha256': key,
                           'image_bytes_sha256': digest(pixel_bytes), 'duplicate_image_bytes': digest(pixel_bytes) in seen,
                           'matching_archive_image_ids': by_url.get(key, []), 'url_file': str(path.relative_to(self.directory))})
            seen.add(digest(pixel_bytes))
        manifest = {'wire_sha256': digest(wire), 'wire_bytes': len(wire), 'wire_template': template,
                    'images': images, 'authorization_headers_saved': False}
        name = 'payload-' + digest(wire) + '.json.gz'
        path = self.directory / name
        if not path.exists():
            path.write_bytes(gzip.compress(json.dumps(manifest, ensure_ascii=False).encode(), mtime=0))
        entry = {'event': 'payload_prepared', 'request': request, 'attempt': attempt,
                 'wire_sha256': digest(wire), 'wire_bytes': len(wire), 'payload_manifest': name,
                 'estimated_text_tokens': self.counter.count(body), 'image_count': len(images),
                 'unique_image_bytes': len(seen), 'duplicate_image_blocks': len(images) - len(seen),
                 'images': images, 'snapshot_markers': [s for m in body['messages'] for t in text_parts(m)
                    for s in re.findall(r'<structured-memory snapshot="(snapshot_\d+)"', t)]}
        append_json(self.directory / 'http_payloads.jsonl', entry)
        return entry

    def restore(self, name):
        manifest = json.loads(gzip.decompress((self.directory / name).read_bytes()))
        template = manifest['wire_template']
        for image in manifest['images']:
            url = gzip.decompress((self.directory / image['url_file']).read_bytes()).decode()
            template = template.replace(json.dumps('__wire_image_sha256_' + image['url_sha256'] + '__'), json.dumps(url))
        wire = template.encode()
        if digest(wire) != manifest['wire_sha256']:
            raise ValueError('Prepared body reconstruction hash mismatch')
        return wire


class AuditedQuotaTransport(PacedTransport):
    """V4 timeout/pacing/retry cap, plus common interrupted-body retry repair.

    Compared with PacedTransport, this explicitly prepares the same requests JSON
    body, records that body's hash, captures usage even for invalid HTTP 200s, and
    resets consecutive RPM failures after a valid response. Chunked/decoding
    interruptions are transient in BOTH A/B arms, within the same 10-retry cap.
    """
    audit_store = None
    audit_counter = None

    def __init__(self, adapter, output_dir, deadline=None, *, pacer):
        super().__init__(adapter, output_dir, deadline, pacer=pacer)
        self.audit = PayloadAudit(Path(output_dir) / 'payload_audit', store=self.audit_store, counter=self.audit_counter)

    def __call__(self, payload):
        if self.requests >= 75:
            raise RuntimeError('Reached max_iterations (75) logical model requests')
        self.requests += 1
        request_id, started, attempt_count = self.requests, time.monotonic(), 0
        headers = {'Content-Type': 'application/json'}
        if self.adapter.key:
            headers['Authorization'] = 'Bearer ' + self.adapter.key
        try:
            for index in range(self.adapter.retry + 1):
                remaining = self.deadline - time.monotonic() if self.deadline is not None else self.adapter.timeout
                if remaining <= 0:
                    raise RuntimeError('Task rollout time budget exhausted')
                waited = self.pacer.wait(self.deadline)
                self.client_wait_seconds += waited
                if waited > .001:
                    self.log({'event': 'project_pacing', 'request': request_id, 'seconds': round(waited, 4)})
                remaining = self.deadline - time.monotonic() if self.deadline is not None else self.adapter.timeout
                if remaining <= 0:
                    raise RuntimeError('Task rollout time budget exhausted')
                attempt_count += 1
                self.attempts += 1
                before = time.monotonic()
                event = {'event': 'api_attempt', 'request': request_id, 'attempt': attempt_count,
                         'started_at_epoch': time.time(), 'provider_usage': None, 'usage_known': False,
                         'sent_to_provider': False}
                failure, body, response, retry_delay, rate_limited = None, None, None, None, False
                try:
                    with requests.Session() as session:
                        prepared = session.prepare_request(requests.Request('POST', self.adapter.endpoint,
                                                                            json=payload, headers=headers))
                        audit = self.audit.prepared(prepared, request_id, attempt_count)
                        event.update(wire_sha256=audit['wire_sha256'], payload_manifest=audit['payload_manifest'])
                        settings = session.merge_environment_settings(prepared.url, {}, None, None, None)
                        event['payload_prepare_audit_seconds'] = time.monotonic() - before
                        wire_started = time.monotonic()
                        event['sent_to_provider'] = True
                        response = session.send(prepared, timeout=min(self.adapter.timeout, remaining), **settings)
                        event['http_wire_seconds'] = time.monotonic() - wire_started
                    event.update(status_code=response.status_code, rate_headers=response_rate_headers(response),
                                 redirect_count=len(response.history))
                    try:
                        body = response.json()
                    except ValueError:
                        body = None
                    if isinstance(body, dict) and isinstance(body.get('usage'), dict):
                        event.update(provider_usage=body['usage'], usage_known=True)
                    event['response_body_sha256'] = digest(response.content)
                    if response.status_code == 429:
                        self.rate_limits += 1
                        rate_limited = True
                        delay = retry_after_seconds(response.headers.get('Retry-After'))
                        retry_delay = (delay if delay is not None else 65) + random.uniform(.1, 1.)
                        event.update(retry_after_seconds=delay, cooldown_seconds=retry_delay)
                    raise_for_status_with_detail(response, prefix='Model request failed')
                    choices = body.get('choices') if isinstance(body, dict) else None
                    if (not isinstance(choices, list) or not choices or not isinstance(choices[0], dict)
                            or not isinstance(choices[0].get('message'), dict)):
                        raise ValueError('Invalid chat response payload: missing choices/message')
                except Exception as exc:
                    failure = exc
                    status = getattr(exc, 'status_code', None)
                    transient = (status in {408, 429, 500, 502, 503, 504} if status is not None else
                                 isinstance(exc, (requests.Timeout, requests.ConnectionError, ValueError,
                                                  requests.exceptions.ChunkedEncodingError,
                                                  requests.exceptions.ContentDecodingError)))
                    transient = transient and event['sent_to_provider']
                    event['error_type'] = type(exc).__name__
                    event['error'] = str(exc).replace(self.adapter.key, '[REDACTED]') if self.adapter.key else str(exc)
                    if not transient:
                        raise
                    if retry_delay is None:
                        retry_delay = min(30, 2 ** (index + 1) * random.uniform(1, 2))
                finally:
                    elapsed = time.monotonic() - before
                    self.http_seconds += elapsed
                    event['seconds'] = round(elapsed, 4)
                    self.log(event)
                if failure is None:
                    first = body['choices'][0]
                    message = first['message']
                    self.log({'event': 'model_response', 'request': request_id, 'finish_reason': first.get('finish_reason'),
                              'content_characters': len(message.get('content') or ''),
                              'tool_calls': len(message.get('tool_calls') or []), 'usage': body.get('usage'),
                              'wire_sha256': event['wire_sha256'], 'payload_manifest': event['payload_manifest']})
                    self.pacer.note_success()
                    return body
                if retry_delay is not None:
                    self.pacer.cool_down(retry_delay, reason='rate_limit' if rate_limited else 'transient_error')
                if index == self.adapter.retry:
                    if rate_limited:
                        raise RateLimitCircuitOpen(f'RATE_LIMIT_CIRCUIT_OPEN: 429 persisted after {self.adapter.retry} additional retries; ' + event['error']) from failure
                    if isinstance(failure, ValueError):
                        raise RuntimeError(str(failure)) from failure
                    raise failure
        finally:
            elapsed = time.monotonic() - started
            self.seconds += elapsed
            event = {'event': 'model_request', 'request': request_id, 'attempts': attempt_count, 'seconds': round(elapsed, 4)}
            self.log(event)
            print(json.dumps(event), flush=True)
