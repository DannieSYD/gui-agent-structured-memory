"""The real evaluation selector must compile and journal v7 inputs offline."""
import json

import requests

from examples.desktop_event_log import replay
from examples.desktop_graph_v7_eval import instrumented_protocol
from test_desktop_task_graph import Counter, GOAL, scene, url


def test_eval_selector_preserves_budget_and_records_actual_event_context(tmp_path):
    holder = {}
    selected = instrumented_protocol(holder, Counter(), {
        'max_text_tokens': 24000, 'max_text_bytes': 120000,
        'max_images': 4, 'max_recent_groups': 2})
    memory = selected.StructuredMemory(tmp_path / 'memory')
    try:
        memory.start([{'type': 'text', 'value': GOAL},
                      {'type': 'image', 'value': url(scene('orange'))}])
        payload = {'model': 'offline-fixture', 'max_tokens': 4096,
                   'messages': [{'role': 'system', 'content': selected.MEMORY_PROMPT},
                                {'role': 'user', 'content': GOAL}]}
        memory.note_model_request(payload, 1)
        actual = json.loads(requests.Request('POST', 'https://fixture.invalid', json=payload).prepare().body)
        assert holder['store'] is memory
        assert actual['parallel_tool_calls'] is False and actual['max_tokens'] == 4096
        assert memory.PROTOCOL_VERSION == 'event-belief-graph-v7'
        view = json.loads((tmp_path / 'memory/context_audit/working-view-request-0001.json').read_text())
        assert view['state_authority'] == 'events.jsonl'
        assert view['budget']['maximum_primary_requests'] == 75
        assert replay(memory.journal.path)['last_model_request'] == 1
        assert memory.model_reads[-1]['request'] == 1
    finally:
        memory.close()
