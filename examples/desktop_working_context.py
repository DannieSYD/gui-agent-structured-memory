"""Deterministic request-side working context; the source history stays archived.

This module changes serialization only. It never reads a reference answer or
environment file, rewrites requirements, evaluates semantics, or calls a model.
"""
import copy
import gzip
import hashlib
import json
import re
import time
from pathlib import Path

from examples.desktop_structured_memory import append_json

SNAPSHOT = re.compile(r'<structured-memory snapshot="(snapshot_\d+)">.*?</structured-memory>', re.S)


def digest(value):
    return hashlib.sha256(value).hexdigest()


def dumps(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def without_images(value):
    if isinstance(value, dict):
        if value.get('type') == 'image_url':
            return {'type': 'image_url', 'image_url': '[image, tokens excluded from text estimate]'}
        return {k: without_images(v) for k, v in value.items()}
    if isinstance(value, list):
        return [without_images(v) for v in value]
    return value


class TextCounter:
    """Local cl100k estimate, never represented as Kimi/billed token usage."""
    def __init__(self):
        import tiktoken
        self.encoding = tiktoken.get_encoding('cl100k_base')

    def count(self, payload):
        return len(self.encoding.encode(dumps(without_images(payload)), disallowed_special=()))


def image_parts(messages):
    for index, message in enumerate(messages):
        content = message.get('content')
        if isinstance(content, list):
            for part_index, part in enumerate(content):
                if part.get('type') == 'image_url':
                    yield index, part_index, part['image_url']['url']


def text_parts(message):
    content = message.get('content')
    return [content] if isinstance(content, str) else [p.get('text', '') for p in content or []]


def strip_environment(message):
    """Remove obsolete environment views, retaining exact tool/evidence text."""
    if message.get('role') != 'user':
        return copy.deepcopy(message)
    parts = message.get('content')
    if not isinstance(parts, list):
        parts = [{'type': 'text', 'text': parts or ''}]
    kept = []
    for part in parts:
        if part.get('type') == 'text':
            text = part['text']
            if text.startswith('Environment Update (not a new question):'):
                continue
            text = SNAPSHOT.sub('', text).strip()
            if text:
                kept.append({**part, 'text': text})
        else:
            kept.append(copy.deepcopy(part))
    return {'role': 'user', 'content': kept} if kept else None


def grouped_history(messages):
    """Assistant calls, all tool acknowledgements and evidence form one group."""
    groups, prefix = [], []
    for index, message in enumerate(messages):
        if message['role'] == 'assistant':
            groups.append([])
        if groups:
            groups[-1].append((index, message))
        else:
            prefix.append((index, message))
    for group in groups:
        calls = {c['id'] for _, m in group for c in m.get('tool_calls', [])}
        replies = {m['tool_call_id'] for _, m in group if m['role'] == 'tool'}
        if calls != replies:
            raise ValueError('Working context requires complete assistant/tool groups')
    return prefix, groups


def relevant_nodes(store):
    selected, queue = {'task'}, [store.focus]
    while queue:
        key = queue.pop()
        if key in selected and key != store.focus:
            continue
        selected.add(key)
        node = store.nodes[key]
        for other in [node.get('parent'), *node.get('depends_on', [])]:
            if other and other not in selected:
                queue.append(other)
    return selected


def current_view(store):
    selected, nodes = relevant_nodes(store), {}
    for key, node in store.nodes.items():
        # Every node's obligations/ambiguities remain explicit; detailed current
        # proof is needed only for the focus, ancestors and dependencies.
        compact = {k: copy.deepcopy(v) for k, v in node.items()
                   if k not in {'verification', 'verification_history'}}
        proof = node.get('verification', {})
        compact['claims'] = [{k: copy.deepcopy(v) for k, v in claim.items()
                              if k in {'requirement_id', 'verified', 'verification_level', 'runtime_issues',
                                       'unknowns', 'verdict', 'coverage', 'check_status', 'evidence'}}
                             for claim in proof.get('claims', [])]
        compact['review_issues'] = copy.deepcopy(proof.get('issues', []))
        compact['current_coverage_review'] = proof.get('coverage_review')
        compact['uncovered_requirements'] = copy.deepcopy(proof.get('uncovered_requirements', []))
        compact['detail'] = 'focus/ancestor/dependency' if key in selected else 'other node current summary'
        nodes[key] = compact
    failures = [{'record_id': record['id'], 'node_id': record.get('node'),
                 'tool': record['tool'], 'error_kind': record.get('error_kind'),
                 'retryable': record.get('retryable'), 'exact_error': record['output']['text']}
                for record in store.records.values() if not record['ok']]
    # Keep immutable contracts and all unresolved final-state conditions. History
    # and full pixel/claim receipts remain available through existing exact refs.
    return {'id': store.last_snapshot, 'protocol': store.PROTOCOL_VERSION,
            'focus': store.focus, 'state_version': store.state_version,
            'unknown_epoch': store.unknown_epoch, 'nodes': nodes,
            'proof_bindings': copy.deepcopy(store.bindings),
            'resource_versions': copy.deepcopy(store.resource_versions),
            'original_obligations': copy.deepcopy(store.original_obligations),
            'current_obligations': (store.final_state() if store.original_obligations else
                                    {'status': 'original_goals_not_yet_declared', 'verified': False}),
            'prior_failures': failures,
            'archive': {'original_record': 'record_0000', 'last_record': store.last_event,
                        'last_snapshot': store.last_snapshot,
                        'recall': 'Use existing Task_Memory recall exact text/Mermaid/image refs; no auxiliary model.'}}


class WorkingContext:
    def __init__(self, store, directory, *, mode, max_text_tokens=24000,
                 max_text_bytes=120000, max_images=4, max_recent_groups=2, counter=None):
        if mode not in {'full', 'bounded'}:
            raise ValueError('mode must be full or bounded')
        self.store, self.directory, self.mode = store, Path(directory), mode
        self.directory.mkdir(parents=True, exist_ok=True)
        self.max_text_tokens, self.max_text_bytes = max_text_tokens, max_text_bytes
        self.max_images, self.max_recent_groups = max_images, max_recent_groups
        self.counter = counter or TextCounter()

    def view(self):
        """Override for a graph-derived projection without changing the compiler."""
        return current_view(self.store)

    def environment_note(self):
        return 'Only current state is shown; past failures above are historical, not newly unresolved facts.'

    def environment_parts(self, text, url):
        return [{'type': 'text', 'text': text}, {'type': 'image_url', 'image_url': {'url': url}}]

    def archive(self, messages):
        """Lossless external source archive, including messages no longer sent."""
        root = self.directory / 'source_history'
        root.mkdir(exist_ok=True)
        receipt = []
        for index, message in enumerate(messages):
            archived = copy.deepcopy(message)
            for _, part_index, url in image_parts([archived]):
                key = digest(url.encode())
                path = root / (key + '.url.gz')
                if not path.exists():
                    path.write_bytes(gzip.compress(url.encode(), mtime=0))
                archived['content'][part_index]['image_url']['url'] = {'archive_url_file': path.name, 'url_sha256': key}
            data = dumps(archived).encode()
            path = root / f'message-{index:04d}-{digest(data)}.json.gz'
            if not path.exists():
                path.write_bytes(gzip.compress(data, mtime=0))
            receipt.append({'index': index, 'file': path.name, 'sha256': digest(data),
                            'original_message_sha256': digest(dumps(message).encode())})
        return receipt

    def compile(self, payload, request_number):
        started = time.monotonic()
        messages = payload['messages']
        receipt = {'request': request_number, 'mode': self.mode, 'source_message_count': len(messages),
                   'auxiliary_model_requests': 0, 'omitted_groups': [], 'recall_items': []}
        receipt['source_archive'] = self.archive(messages)
        output = copy.deepcopy(payload)
        if self.mode == 'bounded':
            prefix, groups = grouped_history(messages)
            # The first task message is preserved byte-for-byte in text, including
            # its constraints; its image is replaced by the current capture below.
            core, task_seen = [], False
            for _, message in prefix:
                if message['role'] == 'user' and not task_seen:
                    clean, task_seen = copy.deepcopy(message), True
                else:
                    clean = strip_environment(message)
                if clean:
                    if isinstance(clean.get('content'), list):
                        clean['content'] = [p for p in clean['content'] if p.get('type') != 'image_url']
                    core.append(clean)
            roots = [key for key, meta in self.store.image_versions.items()
                     if meta['root_image_id'] == key and meta.get('origin') in {'initial', 'Desktop_Action'}]
            if not roots:
                raise ValueError('No actual current desktop capture')
            latest = roots[-1]
            url = self.store.state.images.registry[latest]['data_url']
            view = self.view()
            context_text = (f'<structured-memory snapshot="{self.store.last_snapshot}">\n'
                            + dumps({'working_context': view}) + '\n</structured-memory>\n'
                            + f'Current desktop image: {latest}. Older images and observations remain in the exact-ref archive.\n'
                            + self.environment_note())
            environment = {'role': 'user', 'content': self.environment_parts(context_text, url)}
            selected = groups[-self.max_recent_groups:]
            receipt['omitted_groups'] = [group[0][0] for group in groups[:-self.max_recent_groups]]
            # Keep text and complete call/ack chains. Images are temporary:
            # current capture plus recalled/zoom crops in the selected window.
            def assemble(chosen):
                seen, recent, recalled = {digest(url.encode())}, [], []
                for group in chosen:
                    recall_images = False
                    for _, item in group:
                        for call in item.get('tool_calls', []):
                            function = call.get('function', {})
                            try:
                                args = json.loads(function.get('arguments', '{}'))
                            except (ValueError, TypeError):
                                args = {}
                            if not isinstance(args, dict):
                                args = {}
                            if function.get('name') == 'Zoom_In_Tool' or (function.get('name') == 'Task_Memory' and args.get('op') == 'recall'):
                                recall_images = True
                    for index, message in group:
                        clean = strip_environment(message)
                        if clean is None:
                            continue
                        if isinstance(clean.get('content'), list):
                            parts = []
                            for part in clean['content']:
                                if part.get('type') == 'image_url':
                                    image_url = part['image_url']['url']; key = digest(image_url.encode())
                                    if not recall_images or key in seen:
                                        continue
                                    seen.add(key)
                                    recalled.append({'source_message_index': index, 'image_sha256': key})
                                parts.append(part)
                            clean['content'] = parts
                        recent.append(clean)
                return [*core, environment, *recent], recalled
            while True:
                output['messages'], receipt['recall_items'] = assemble(selected)
                count = self.counter.count(output)
                byte_count = len(dumps(without_images(output)).encode())
                images = len(list(image_parts(output['messages'])))
                if count <= self.max_text_tokens and byte_count <= self.max_text_bytes and images <= self.max_images:
                    break
                if len(selected) > 1:
                    receipt['omitted_groups'].append(selected.pop(0)[0][0])
                    continue
                # Never silently drop a constraint, failure or incomplete tool
                # group to make a request fit. This explicit failure is measurable.
                receipt.update(budget_satisfied=False, estimated_text_tokens=count,
                               text_bytes=byte_count, image_count=images)
                append_json(self.directory / 'context_compilations.jsonl', receipt)
                raise RuntimeError('Required working context exceeds fixed budget; no constraint was truncated')
            receipt.update(recent_group_count=len(selected), recent_group_source_indices=[g[0][0] for g in selected],
                           current_image_id=latest, current_view=store_view_path(self.directory, request_number, view),
                           budget_satisfied=True)
        receipt.update(estimated_text_tokens=self.counter.count(output),
                       text_bytes=len(dumps(without_images(output)).encode()),
                       image_count=len(list(image_parts(output['messages']))),
                       compiled_message_count=len(output['messages']),
                       snapshot_markers=[m for message in output['messages'] for text in text_parts(message)
                                         for m in re.findall(r'<structured-memory snapshot="(snapshot_\d+)"', text)],
                       seconds=time.monotonic() - started,
                       token_estimator='cl100k_base over JSON with image URLs replaced; not Kimi/provider usage',
                       budgets={'estimated_text_tokens': self.max_text_tokens, 'text_bytes': self.max_text_bytes,
                                'images': self.max_images, 'recent_groups': self.max_recent_groups})
        append_json(self.directory / 'context_compilations.jsonl', receipt)
        return output, receipt


def store_view_path(directory, number, view):
    path = directory / f'working-view-request-{number:04d}.json'
    path.write_text(dumps(view))
    return {'file': path.name, 'sha256': digest(path.read_bytes())}


def restore_source_message(directory, receipt):
    """Offline archive check; this does not introduce an agent-facing tool."""
    root = Path(directory) / 'source_history'
    raw = gzip.decompress((root / receipt['file']).read_bytes())
    if digest(raw) != receipt['sha256']:
        raise ValueError('Archived message hash mismatch')
    message = json.loads(raw)
    for _, index, ref in image_parts([message]):
        url = gzip.decompress((root / ref['archive_url_file']).read_bytes()).decode()
        if digest(url.encode()) != ref['url_sha256']:
            raise ValueError('Archived image URL hash mismatch')
        message['content'][index]['image_url']['url'] = url
    if digest(dumps(message).encode()) != receipt['original_message_sha256']:
        raise ValueError('Original source message reconstruction hash mismatch')
    return message
