"""Post-inference evidence audit. Never changes run artifacts or calls a model."""
import collections
import hashlib
import importlib.util
import json
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
RUN = PROJECT / 'runs/osexpert-calc-t8-structured-memory-v2'
V1 = PROJECT / 'runs/osexpert-calc-t8-structured-memory-v1'
TASK = 'libreoffice_calc/libreoffice_calc_T8'


def read(path):
    return json.loads(Path(path).read_text())


def lines(path):
    return [json.loads(s) for s in path.read_text().splitlines()] if path.is_file() else []


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def turn_metrics(directory):
    turns = read(directory / 'trajectory.json')['extra_records']['trajectory']['chat_history']
    requests = {row['request']: row for row in lines(directory / 'api_requests.jsonl') if row['event'] == 'model_request'}
    responses = {row['request']: row for row in lines(directory / 'api_requests.jsonl') if row['event'] == 'model_response'}
    memory, failed, blocks, current = [], [], [], []
    for turn in turns:
        calls = turn['assistant'].get('tool_calls', [])
        if len(calls) == 1 and calls[0]['name'] == 'Task_Memory':
            entry = {'turn': turn['turn'], 'op': calls[0].get('args', {}).get('op'),
                'API_seconds': requests.get(turn['turn'], {}).get('seconds', 0),
                'completion_tokens': (responses.get(turn['turn'], {}).get('usage') or {}).get('completion_tokens', 0),
                'ok': all(response['ok'] for response in turn.get('tool_responses', []))}
            memory.append(entry)
            current.append(entry)
            if not entry['ok']:
                failed.append(entry)
        else:
            if current:
                blocks.append(current)
                current = []
    if current:
        blocks.append(current)
    summaries = [{'first_turn': block[0]['turn'], 'last_turn': block[-1]['turn'], 'calls': len(block),
                  'failed_calls': sum(not row['ok'] for row in block),
                  'API_seconds': round(sum(row['API_seconds'] for row in block), 4)} for block in blocks]
    return {'recorded_turns': len(turns), 'memory_calls': len(memory),
        'memory_operations': dict(collections.Counter(row['op'] for row in memory)),
        'memory_call_API_seconds': round(sum(row['API_seconds'] for row in memory), 4),
        'failed_memory_calls': len(failed), 'failed_memory_call_API_seconds': round(sum(row['API_seconds'] for row in failed), 4),
        'failed_memory_completion_tokens': sum(row['completion_tokens'] for row in failed),
        'longest_consecutive_memory_block': max(summaries, key=lambda b: b['calls'], default=None),
        'memory_blocks_with_protocol_errors': [block for block in summaries if block['failed_calls']],
        'interpretation': 'Failed protocol CALL COUNT provides a lower bound on bookkeeping budget use. Associated elapsed API time includes quota waits/retries and is not the counterfactual time saving. Other memory calls may be useful; memory-only streaks are not automatically pure overhead.'}


def audit_v2(directory):
    root = directory / 'memory'
    records = {row['id']: row for row in lines(root / 'records.jsonl')}
    snapshots = {p.stem: read(p) for p in sorted(root.glob('snapshot_*.json'))}
    for record in records.values():
        assert all(field in record[side] for side in ('input', 'output') for field in ('text', 'images', 'mermaid', 'refs'))
    protocol = [row for row in records.values() if row.get('error_kind') == 'protocol']
    for record in protocol:
        prior, after = snapshots[record['input']['mermaid']], snapshots[record['output']['mermaid']]
        assert prior['nodes'] == after['nodes'], record['id']
        assert prior['focus'] == after['focus'] and prior['state_version'] == after['state_version']
    frames = {'input_image_1': directory / '0000.png'}
    for action in lines(directory / 'actions.jsonl'):
        frames[action['image_id']] = directory / f"{action['step']:04d}.png"
    evidence, crops = {}, []
    for operation in lines(root / 'evidence_reads.jsonl'):
        for item in operation['resolved']:
            meta = item['provenance']
            evidence.setdefault(item['evidence_id'], meta)
            if item['ref']['kind'] != 'image':
                continue
            crop, source = root / item['file'], frames[meta['root_image_id']]
            assert sha(crop) == item['sha256']
            with Image.open(source) as full, Image.open(crop) as actual:
                expected = full.crop(tuple(meta['region'])).convert('RGBA')
                assert np.array_equal(np.array(expected), np.array(actual.convert('RGBA')))
            crops.append({'crop': str(crop.relative_to(PROJECT)), 'root_source': str(source.relative_to(PROJECT)),
                'root_region': meta['region'], 'evidence_id': item['evidence_id'], 'pixel_identical': True,
                'source_state_version': meta['state_version'], 'source_capture_epoch': meta['captured_at_epoch']})
    receipts = lines(root / 'model_view_reads.jsonl')
    accepted = {row['request'] for row in lines(directory / 'api_requests.jsonl') if row['event'] == 'model_response'}
    model_snapshots = set()
    for receipt in receipts:
        key = receipt['latest_snapshot_in_model_input']
        assert key and sha(root / (key + '.json')) == receipt['latest_snapshot_sha256']
        assert sha(root / f'model-view-{key}.json') == receipt['model_view_sha256']
        assert read(root / f'model-view-{key}.json')['snapshot']['id'] == key
        model_snapshots.update(receipt['snapshot_ids'])
    native = [row for row in records.values() if row['tool'] == 'Native_Grader_after_inference']
    assert all(row['output']['mermaid'] not in model_snapshots for row in native)
    proofs = lines(root / 'claim_verifications.jsonl')
    positive = [p for p in proofs if not p['issues']]
    for proof in positive:
        for claim in proof['claims']:
            assert not claim['runtime_issues'] and not claim['unknowns']
            assert claim['verdict'] == 'supported' and claim['coverage'] == 'full' and claim['basis'] == 'model_visual'
            unique = set()
            for link in claim['evidence']:
                meta = evidence[link['evidence_id']]
                assert meta['unknown_epoch'] == proof['unknown_epoch']
                assert all(meta['resources'].get(scope, 0) == proof['resources'].get(scope, 0) for scope in link['scope'])
                x0, y0, x1, y1 = meta['region']; a, b, c, d = link['region']
                assert x0 <= a < c <= x1 and y0 <= b < d <= y1
                unique.add(meta['independence_key'])
            assert len(unique) == claim['unique_observations']
    last = list(snapshots.values())[-1]
    current_model_proofs = []
    for key, node in last['nodes'].items():
        if not node['verified']:
            continue
        if node.get('native_verification', {}).get('score') == 1:
            continue
        proof = node['verification']
        assert not proof['issues'] and not node['error_unresolved'] and node['status'] == 'done'
        requirements = {r['id']: r for r in node['requirements']}
        for claim in proof['claims']:
            for link in claim['evidence']:
                meta = evidence[link['evidence_id']]
                assert meta['unknown_epoch'] == last['unknown_epoch']
                assert all(meta['resources'].get(scope, 0) == last['resource_versions'].get(scope, 0)
                           for scope in requirements[claim['requirement_id']]['scope'])
        assert all(n['verified'] for n in last['nodes'].values() if n['parent'] == key)
        current_model_proofs.append(key)
    def depth(key):
        parent = last['nodes'][key]['parent']
        return 0 if parent is None else depth(parent) + 1
    return {'records': len(records), 'snapshots': len(snapshots), 'model_request_view_receipts': len(receipts),
        'accepted_model_requests_with_view': sum(receipt['request'] in accepted for receipt in receipts),
        'receipt_scope': 'Client payload preparation/observed snapshot markers; only successful model_response requests count as accepted model inputs. Does not measure internal attention.',
        'all_snapshot_and_view_hashes_verified': True, 'native_grade_not_returned_to_model': True,
        'all_protocol_errors_preserved_task_facts': True, 'protocol_error_count': len(protocol),
        'protocol_errors_by_tool': dict(collections.Counter(row['tool'] for row in protocol)),
        'uncertain_execution_errors': sum(row.get('error_kind') == 'execution_uncertain' for row in records.values()),
        'node_count': len(last['nodes']), 'max_depth': max(map(depth, last['nodes'])),
        'reference_operations': len(lines(root / 'evidence_reads.jsonl')), 'unique_evidence_count': len(evidence),
        'reference_kinds': dict(collections.Counter(meta['kind'] for meta in evidence.values())),
        'crop_checks': crops, 'claim_verifications': len(proofs), 'current_supported_proof_events': len(positive),
        'incomplete_proof_events': len(proofs) - len(positive),
        'proof_issue_counts': dict(collections.Counter(issue for proof in proofs for issue in proof['issues'])),
        'invalidation_events': len(lines(root / 'invalidations.jsonl')), 'final_root': last['nodes']['task'],
        'final_completed_model_proofs_current_for_required_scopes': current_model_proofs,
        'final_nodes': last['nodes'],
        'semantic_limit': 'No runtime semantic oracle. ROI containment/scope/version consistency checked, observation relevance and effect boundaries remain model judgments.'}


def main():
    progress = read(RUN / 'progress.json')
    assert progress['state'] == 'finished', 'Post-inference audit only'
    manifest, summary, task = read(RUN / 'manifest.json'), read(RUN / 'summary.json'), read(RUN / 'task.json')
    assert sha(RUN / 'task.json') == manifest['task_sha256']
    assert task['evaluator'] == read(PROJECT / 'benchmarks/osexpert-long-horizon/tasks' / (TASK + '.json'))['evaluator']
    for name, checksum in manifest['source_sha256'].items():
        assert sha(RUN / 'source_snapshot' / name) == checksum
    receipt = read(PROJECT / 'runs/osexpert-calc-t8-structured-memory-analysis-v1/v1_before_v2_manifest.json')
    assert set(receipt['files']) == {str(p.relative_to(V1)) for p in V1.rglob('*') if p.is_file()}
    for name, value in receipt['files'].items():
        assert sha(V1 / name) == value['sha256']
    spec = importlib.util.spec_from_file_location('v1_artifact_auditor', HERE.parent / 'osexpert-calc-t8-structured-memory-analysis-v1/analyze.py')
    base = importlib.util.module_from_spec(spec); spec.loader.exec_module(base)
    base.RUN, base.audit_memory = RUN, audit_v2
    rows = {}
    for row in summary['tasks']:
        arm = row['arm']
        cache = RUN / 'cache' / arm / task['id']
        for asset in manifest['input_assets']:
            assert sha(cache / asset['cache_name']) == asset['sha256']
        rows[arm] = base.episode(row, arm, task)
        rows[arm]['turn_analysis'] = turn_metrics(RUN / arm / TASK)
    v1 = read(HERE.parent / 'osexpert-calc-t8-structured-memory-analysis-v1/report.json')
    v1['cases']['memory']['turn_analysis'] = turn_metrics(V1 / 'memory' / TASK)
    report = {'complete': True, 'run': RUN.name, 'settings': manifest['settings'], 'changes_from_v1': manifest['changes_from_v1'],
        'protocol': manifest['protocol'], 'rate_queue_policy': manifest.get('rate_queue_policy'),
        'refinement_from_first_v2': manifest.get('refinement_from_first_v2'),
        'prior_attempt_integrity_after': summary.get('prior_attempt_integrity_after'),
        'v1_integrity_verified_files': len(receipt['files']), 'native_grader_unchanged': True,
        'executed_sources_and_input_hashes_verified': True, 'cases': rows,
        'v1_memory': v1['cases']['memory'], 'v1_control': v1['cases']['control'],
        'valid_v2_paired_comparison': set(rows) == {'memory', 'control'} and all(row['strategy_outcome_defined'] for row in rows.values()),
        'wall_seconds': summary['wall_seconds'],
        'limits': manifest['limits'] + ['one rollout per arm', 'memory prompt/schema/verification/view policy changed together',
            'no task-specific correctness detector', 'API-interrupted controls are not strategy failures']}
    if manifest.get('prior_attempt_integrity_before'):
        report['first_v2_attempt'] = read(HERE.parent / 'osexpert-calc-t8-structured-memory-analysis-v2/report.json')['cases']['memory']
    if manifest['protocol'] == 'goal-claim-evidence-v2.2':
        report['readiness_guard_trial'] = read(HERE.parent / 'osexpert-calc-t8-structured-memory-v2-rpm-recovery-v1/summary.json')['tasks'][0]
        report['additional_prior_integrity_after'] = summary.get('additional_prior_integrity_after')
    (HERE / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str))
    print(json.dumps({'complete': True, 'cases': {arm: {'status': row['status'], 'native': row['score'], 'effective': row['effective_strategy_score']} for arm, row in rows.items()},
                      'v1_unchanged': len(receipt['files'])}))


if __name__ == '__main__':
    main()
