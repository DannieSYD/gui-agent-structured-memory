"""Summarize all frozen paired repetitions, with actual physical API usage."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import statistics

from examples.desktop_harness_reliability import paired_results
from examples.desktop_memory_eval import write
from examples.desktop_transfer_audit import audit_transfer_task


def read(path):
    return json.loads(path.read_text())


def usage_row(root, row):
    directory = root/f"repeat_{row['repeat']}"/row['arm']/'cases'/row['task']
    path = directory/'api_requests.jsonl'
    events = [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
    attempts = [e for e in events if e['event'] == 'api_attempt']
    usage = [e['usage'] for e in attempts if isinstance(e.get('usage'), dict)]
    input_tokens = sum(u['input_tokens'] for u in usage)
    output_tokens = sum(u['output_tokens'] for u in usage)
    cached = sum(u.get('input_tokens_details', {}).get('cached_tokens', 0) for u in usage)
    if 'budget_delta' in row:
        assert (input_tokens, output_tokens) == (row['budget_delta']['input_tokens_known'],
                                                row['budget_delta']['output_tokens_known'])
    manifest = read(root/'manifest.json')
    task = manifest['tasks'][row['task']]
    result = task['evaluator']['result']
    if isinstance(result, list):
        result = result[0]
    cache = root/f"repeat_{row['repeat']}"/row['arm']/'cache'/task['id']
    saved = cache/result['dest']
    try:
        source = next(cache.glob('*_'+saved.name))
        audit = audit_transfer_task(row['task'], saved, source)
    except Exception as exc:
        audit = {'status': 'error', 'passed': None, 'error': str(exc)}
    return {**row, 'input_tokens': input_tokens, 'output_tokens': output_tokens,
            'independent_artifact_audit': audit,
            'cached_input_tokens': cached, 'cache_hit_rate': cached/input_tokens if input_tokens else None,
            'http_statuses': dict(Counter(str(e.get('status_code')) for e in attempts)),
            'cost_usd': row.get('budget_delta', {}).get('known_usage_cost_upper_usd', 0)}


def aggregate(rows):
    valid = [r for r in rows if r['status'] in {'completed', 'turn_budget_exhausted'} and r.get('score') is not None]
    return {'completed': len(rows), 'valid_native': len(valid), 'passed': sum(r['score'] == 1 for r in valid),
            'scores': [r['score'] for r in sorted(valid, key=lambda r: r['repeat'])],
            'mean_native_score': statistics.mean(r['score'] for r in valid) if valid else None,
            'independent_audit_passed': sum(r['independent_artifact_audit']['passed'] is True for r in rows),
            'independent_audit_failed': sum(r['independent_artifact_audit']['passed'] is False for r in rows),
            'input_tokens': sum(r['input_tokens'] for r in rows),
            'output_tokens': sum(r['output_tokens'] for r in rows),
            'task_memory_turns': [r.get('task_memory_turns') for r in sorted(rows, key=lambda r: (r['task'], r['repeat']))],
            'total_turns': sum(r.get('model_requests', 0) for r in rows),
            'cost_usd': sum(r['cost_usd'] for r in rows)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    args = parser.parse_args()
    root = args.root.resolve()
    summary, manifest = read(root/'summary.json'), read(root/'manifest.json')
    arms, tasks = manifest['arms'], manifest['tasks']
    if summary['state'] != 'finished' or summary['processed'] != len(manifest['schedule']):
        raise ValueError('All prespecified comparisons must finish before producing the final report')
    rows = [usage_row(root, row) for row in summary['results']]
    paired = paired_results(rows)
    paired['native_score_decreases'] = sum(p['new_score'] < p['old_score'] for p in paired['pairs'])
    audits = {(r['task'], r['repeat'], r['arm']): r['independent_artifact_audit']['passed'] for r in rows}
    artifact_pairs = []
    for task in tasks:
        for repeat in range(1, manifest['repeats']+1):
            old, new = (audits.get((task, repeat, arm)) for arm in arms)
            if old is not None and new is not None:
                artifact_pairs.append({'task': task, 'repeat': repeat, 'old_passed': old, 'new_passed': new})
    report = {'state': 'finished', 'model_weights_fixed': True, 'settings': manifest['settings'],
              'independent_audit_protocol': {
                  'status': 'diagnostic checks implemented during collection, applied equally to every completed artifact',
                  'writer_t4_right_margin_tolerance_pt': 1,
                  'source_sha256': {name: hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()
                                    for name in ['desktop_docx_audit.py', 'desktop_transfer_audit.py',
                                                 'desktop_harness_reliability_report.py']}},
              'experience_sources_excluded': manifest['experience_source_exclusions'],
              'previously_evaluated_transfer_tasks': True, 'repetitions_per_task_per_arm': manifest['repeats'],
              'development_retest': manifest.get('development_retest', False), 'harnesses': arms,
              'native_grader_unchanged': True, 'paired': paired,
              'independent_paired': {'valid_pairs': len(artifact_pairs),
                                     'regressions': sum(p['old_passed'] and not p['new_passed'] for p in artifact_pairs),
                                     'new_passes': sum(not p['old_passed'] and p['new_passed'] for p in artifact_pairs),
                                     'pairs': artifact_pairs},
              'by_arm': {arm: aggregate([r for r in rows if r['arm'] == arm]) for arm in arms},
              'by_task': {task: {arm: aggregate([r for r in rows if r['arm'] == arm and r['task'] == task])
                                 for arm in arms} for task in tasks},
              'total_actual_cost_usd': sum(r['cost_usd'] for r in rows),
              'wall_seconds': summary['wall_seconds'], 'rows': rows}
    analysis = root.with_name(root.name+'-analysis')
    write(analysis/'comparison.json', report)
    print(json.dumps({k: v for k, v in report.items() if k != 'rows'}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
