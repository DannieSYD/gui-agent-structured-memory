"""Project live obligations and evidence handles instead of duplicating the journal."""
import json

from examples.desktop_graph_v7_1_context import GraphWorkingContext


def fields(record, *names):
    return {name: record[name] for name in names if name in record}


def remaining_view(remaining):
    compact = {k: v for k, v in remaining.items() if k != 'own_requirements'}
    compact['own_requirements'] = {r['requirement_id']: r['reason'] for r in remaining['own_requirements']}
    return compact


def claim_view(claim):
    compact = fields(claim, 'requirement_id', 'assertion', 'verified', 'verification_level', 'runtime_issues')
    compact['evidence'] = [fields(link, 'evidence_id', 'view_id', 'region') for link in claim['evidence']]
    if claim.get('checked_views'):
        compact['checked_views'] = [
            fields(view, 'view_id', 'root_image_id', 'target_region') for view in claim['checked_views']
        ]
    return compact


def binding_view(binding):
    compact = fields(binding, 'id', 'node_id', 'requirement_id', 'view_id', 'source_image_id', 'region',
                     'description', 'coverage_rationale', 'original_baseline_assumption')
    compact['anchors'] = [a['region'] for a in binding['anchors']]
    tracking = binding.get('tracking_sets', [])
    if tracking:
        compact['tracking_sets'] = [
            {'id': s['id'], 'anchors': [a['region'] for a in s['anchors']]} for s in tracking[-2:]
        ]
        compact['tracking_set_count'] = len(tracking)
    return compact


def pending_view(pending):
    compact = fields(pending, 'expect', 'record_id', 'operation_ok')
    result = pending['actual_result']
    if pending['operation_ok']:
        try:
            action = json.loads(result['text'])
        except (TypeError, ValueError):
            action = None
        if isinstance(action, dict) and {'image_id', 'screenshot', 'command', 'done'} <= action.keys():
            compact['actual_result'] = fields(action, 'image_id', 'done', 'info')
            return compact
    compact['actual_result'] = result
    return compact


def compact_view(view):
    compact = fields(view, 'id', 'protocol', 'state_authority', 'checkpoint_is_disposable', 'focus',
                     'ancestor_chain', 'original_requirements', 'goal_frontier', 'pending_result_records',
                     'interrupted_action', 'budget')
    compact['active_nodes'] = {}
    for identity, node in view['active_nodes'].items():
        active = fields(node, 'finding', 'evidence_recovery')
        active['evidence_refs'] = node['evidence_refs'][-4:]
        if identity != 'task':
            active['requirements'] = [
                fields(r, 'id', 'kind', 'source', 'quote', 'expectation', 'scope', 'verification_mode', 'views')
                for r in node['requirements']
            ]
        active['claims'] = [claim_view(c) for c in node['claims']]
        active['remaining_obligations'] = remaining_view(node['remaining_obligations'])
        if node['attempts']:
            active['last_attempt'] = node['attempts'][-1]
        if 'previous_expect_and_result' in node:
            active['previous_expect_and_result'] = pending_view(node['previous_expect_and_result'])
        compact['active_nodes'][identity] = active
    compact['execution_frontier'] = [fields(item, 'node_id', 'execution_allowed')
                                     for item in view['execution_frontier']]
    compact['unverified_requirements'] = [fields(r, 'node_id', 'requirement_id', 'issues')
                                          for r in view['unverified_requirements']]
    compact['target_contracts'] = {k: binding_view(v) for k, v in view['target_contracts'].items()}
    compact['finish_readiness'] = fields(view['finish_readiness'], 'complete_allowed', 'terminal_node',
                                        'legal_stop_reasons', 'verification_phase', 'open_repair_nodes')
    return compact


def memory_result_view(data):
    op = data['op']
    if op not in {'verify', 'recover', 'bind_target', 'inspect'}:
        return data
    compact = fields(data, 'op', 'focus', 'state_version', 'evidence_recovery')
    if 'verification_result' in data:
        verification = data['verification_result']
        compact['verification_result'] = {
            **fields(verification, 'operation_ok', 'assessed_requirements', 'node_complete'),
            'remaining': remaining_view(verification['remaining']),
        }
    if 'binding' in data:
        compact['binding'] = binding_view(data['binding'])
    if 'node' in data:
        node = data['node']
        compact['node'] = fields(node, 'id', 'requirements', 'known_failure', 'evidence_recovery')
        compact['node']['remaining'] = remaining_view(node['remaining'])
        compact['bindings'] = {k: binding_view(v) for k, v in data.get('bindings', {}).items()}
    return compact


class CompactGraphWorkingContext(GraphWorkingContext):
    def view(self):
        return compact_view(super().view())

    def environment_parts(self, text, url):
        # Keep unchanged full frames in the common prefix ahead of volatile graph text.
        text_part, image_part = super().environment_parts(text, url)
        return [image_part, text_part]

    def environment_note(self):
        return 'Compare the current pixels with the prior expectation. Continuing is not verification.'
