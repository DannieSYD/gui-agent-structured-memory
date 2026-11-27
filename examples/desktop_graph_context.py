"""Bounded projection derived from the recursive graph, not a separate issue list."""
import copy
import json

from examples.desktop_structured_memory import append_json
from examples.desktop_working_context import WorkingContext, digest, image_parts


def closure(memory, seeds):
    selected, queue = set(), list(seeds)
    while queue:
        key = queue.pop()
        if key in selected:
            continue
        selected.add(key)
        node = memory.nodes[key]
        queue.extend(k for k in [node['parent'], *node['depends_on']] if k and k not in selected)
    return selected


def graph_view(memory):
    seeds = {'task', memory.focus}
    seeds.update(k for k, n in memory.nodes.items() if
                 (n['kind'] == 'repair' and not n['verified']) or n['pending_io']
                 or any(not note['settled'] for note in n['public_notes']))
    selected = closure(memory, seeds)
    detailed, frontier, review_records = {}, [], set()
    for key, node in memory.nodes.items():
        claims = [{field: copy.deepcopy(value) for field, value in c.items() if field in {
            'requirement_id', 'proposition', 'verified', 'verification_level', 'runtime_issues', 'unknowns',
            'check_status', 'evidence', 'conditional_freshness'}} for c in node.get('verification', {}).get('claims', [])]
        brief = {'id': key, 'parent': node['parent'], 'goal': node['label'], 'kind': node['kind'],
                 'work_state': node['work_state'], 'verified': node['verified'],
                 'depends_on': node['depends_on'], 'source_requirements': node['source_requirements'],
                 'claim_status': [{k: c.get(k) for k in ['requirement_id', 'verified', 'verification_level', 'runtime_issues']} for c in claims],
                 'next_step': node['plan'].get('next_step'),
                 'archive_node': {'snapshot_id': memory.last_snapshot, 'node_id': key}}
        frontier.append(brief)
        if key not in selected:
            continue
        item = {**brief, 'requirements': copy.deepcopy(node['requirements']), 'plan': copy.deepcopy(node['plan']),
                'effects': list(node['effects']), 'ambiguities': copy.deepcopy(node['ambiguities']),
                'claims': claims, 'aggregate_issues': node.get('verification', {}).get('issues', []),
                'known_failure': copy.deepcopy(node['observed_failure']) if not node['verified'] else None,
                'pending_public_observations': [copy.deepcopy(p) for p in node['public_notes'] if not p['settled']],
                'last_io_refs': node['io_refs'][-2:], 'evidence_refs': node['evidence_refs'][-4:],
                'repair_of': node['repair_of'], 'last_edit_version': node['last_edit_version'],
                'resolution': copy.deepcopy(node['resolved_by'])}
        if node['pending_io']:
            record = memory.records[node['pending_io']]
            # Current authoritative goal state is already projected above.
            # Large inspect/verification histories remain addressable, not
            # repeatedly attached as the active planning state.
            pending = {'record_id': record['id'], 'tool': record['tool'], 'execution_ok': record['ok'],
                       'error_kind': record.get('error_kind'), 'images': record['output']['images'],
                       'exact_record_ref': {'kind': 'text', 'record_id': record['id'], 'field': 'output.text'}}
            if not record['ok']:
                pending['exact_error'] = record['output']['text']
            elif record['tool'] == 'Desktop_Action':
                result = json.loads(record['output']['text'])
                pending['result'] = {k: result.get(k) for k in ['step', 'done', 'image_id', 'width', 'height']}
            else:
                pending['result_state'] = 'See current graph, node evidence refs and recent complete tool group; recall exact record if missing detail.'
            item['pending_goal_review'] = pending
            review_records.add(record['id'])
        detailed[key] = item
    memory.last_input_review_records = review_records
    return {'id': memory.last_snapshot, 'protocol': memory.PROTOCOL_VERSION, 'state_authority': 'nodes',
            'focus': memory.focus, 'active_nodes': detailed, 'goal_frontier': frontier,
            'original_requirements': {k: copy.deepcopy(v) for k, v in memory.original_obligations.items() if k.startswith('task/')},
            'unresolved_requirements': memory.final_state()['unverified_requirements'],
            'state_version': memory.state_version, 'resource_versions': copy.deepcopy(memory.resource_versions),
            'active_target_contracts': {k: copy.deepcopy(v) for k, v in memory.bindings.items() if v['node_id'] in selected},
            'graph_repair_nodes': [k for k, n in memory.nodes.items() if n['kind'] == 'repair' and not n['verified']],
            'execution_rules': 'Review goal outcome, not script success; act on a ready leaf. Required child verification and original parent scope govern completion.',
            'environment_checkpoint_available': False,
            'archive': {'original_record': 'record_0000', 'last_record': memory.last_event,
                        'snapshot': memory.last_snapshot, 'recall_surface': 'exact text/Mermaid/image refs on active goals'}}


class GraphWorkingContext(WorkingContext):
    def __init__(self, store, directory, **kwargs):
        super().__init__(store, directory, mode='bounded', **kwargs)

    def view(self):
        return graph_view(self.store)

    def compile(self, payload, request_number):
        compiled, receipt = super().compile(payload, request_number)
        images = list(image_parts(compiled['messages']))
        supplied = {digest(url.encode()) for _, _, url in images}
        seen = {key for key, value in self.store.state.images.registry.items() if digest(value['data_url'].encode()) in supplied}
        self.store.seen_image_ids.update(seen)
        path = self.directory/receipt['current_view']['file']
        view = json.loads(path.read_text())
        append_json(self.directory/'graph_input_receipts.jsonl', {
            'request': request_number, 'view_sha256': receipt['current_view']['sha256'],
            'focus': view['focus'], 'active_nodes': list(view['active_nodes']),
            'open_repair_nodes': view['graph_repair_nodes'],
            'pending_review_records': sorted(self.store.last_input_review_records),
            'unreviewed_public_notes': [p['id'] for n in view['active_nodes'].values() for p in n['pending_public_observations']],
            'known_failure_sources': {key: n['known_failure']['source_public_notes'] for key, n in view['active_nodes'].items() if n['known_failure']},
            'actual_supplied_image_ids': sorted(seen), 'source_message_count': receipt['source_message_count'],
            'compiled_message_count': receipt['compiled_message_count'], 'snapshot_markers': receipt['snapshot_markers']})
        return compiled, receipt
