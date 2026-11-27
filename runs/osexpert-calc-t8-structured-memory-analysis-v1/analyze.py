"""Offline evidence audit; no model requests, VM commands or result rewrites."""
import argparse
import collections
import hashlib
import json
from pathlib import Path

import numpy as np
import openpyxl
from PIL import Image

PROJECT = Path(__file__).resolve().parents[2]
OUTPUT = Path(__file__).resolve().parent
RUN = PROJECT / 'runs/osexpert-calc-t8-structured-memory-v1'
TASK = 'libreoffice_calc/libreoffice_calc_T8'


def read(path):
    return json.loads(Path(path).read_text())


def lines(path):
    return [json.loads(line) for line in Path(path).read_text().splitlines()] if Path(path).exists() else []


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def data_audit(cache, definition):
    source = cache / next(a['cache_name'] for a in read(RUN / 'manifest.json')['input_assets'] if a['role'] == 'input')
    result = cache / definition['evaluator']['result']['dest']
    if not result.exists(): return {'available': False}
    original = openpyxl.load_workbook(source)
    actual = openpyxl.load_workbook(result)
    cached_original = openpyxl.load_workbook(source, data_only=True)
    cached_actual = openpyxl.load_workbook(result, data_only=True)
    changes = []
    for name in original.sheetnames:
        if name not in actual:
            changes.append({'sheet': name, 'missing': True}); continue
        for row, column in sorted(set(original[name]._cells) | set(actual[name]._cells)):
            a, b = original[name].cell(row, column), actual[name].cell(row, column)
            if a.value != b.value: changes.append({'sheet': name, 'cell': a.coordinate, 'input': a.value, 'output': b.value})
    errors = []
    for row in cached_original['Sheet1']:
        for cell in row:
            if cell.value == '#N/A':
                target = actual['Sheet1'][cell.coordinate]
                errors.append({'cell': cell.coordinate, 'formula_retained': target.value == original['Sheet1'][cell.coordinate].value,
                    'formula': target.value, 'cached_output': cached_actual['Sheet1'][cell.coordinate].value,
                    'number_format': target.number_format,
                    'font_color': target.font.color.rgb if target.font.color and target.font.color.type == 'rgb' else str(target.font.color),
                    'row_hidden': actual['Sheet1'].row_dimensions[target.row].hidden})
    return {'available': True, 'source_sha256': sha(source), 'result_sha256': sha(result),
            'cache_directory': str(cache.relative_to(PROJECT)),
            'value_or_formula_changes': len(changes), 'changes': changes,
            'NA_cells': errors, 'NA_white_font_count': sum(e['font_color'] == 'FFFFFFFF' for e in errors),
            'hidden_rows': {name: [index for index, value in actual[name].row_dimensions.items() if value.hidden]
                            for name in actual.sheetnames},
            'autofilter': {name: actual[name].auto_filter.ref for name in actual.sheetnames}}


def audit_memory(directory):
    root = directory / 'memory'
    records = {row['id']: row for row in lines(root / 'records.jsonl')}
    snapshots = {path.stem: read(path) for path in sorted(root.glob('snapshot_*.json'))}
    receipts = lines(root / 'model_input_reads.jsonl')
    ref_reads = lines(root / 'reference_reads.jsonl')
    first = next(iter(snapshots.values()))
    image_map = {first['image_ids'][0]: directory / '0000.png'}
    for action in lines(directory / 'actions.jsonl'):
        image_map[action['image_id']] = directory / f"{action['step']:04d}.png"
    proof, kinds = [], collections.Counter()
    for operation in ref_reads:
        for value in operation['refs']:
            ref = value['ref']; kinds[ref['kind']] += 1
            if ref['kind'] == 'text':
                side = ref.get('field', 'output.text').split('.')[0]
                text = records[ref['record_id']][side]['text']
                assert value['text'] == text[ref.get('start', 0):ref.get('end', len(text))]
            elif ref['kind'] == 'mermaid':
                snapshot = snapshots[ref['snapshot_id']]
                assert value['node'] == snapshot['nodes'][ref['node_id']]
                assert value['mermaid'] == snapshot['mermaid']
            else:
                source, crop = image_map[ref['source_image_id']], root / value['file']
                assert sha(crop) == value['sha256']
                with Image.open(source) as full, Image.open(crop) as actual:
                    expected = full.crop(tuple(value['crop_box_pixels'])).convert('RGBA')
                    assert np.array_equal(np.array(expected), np.array(actual.convert('RGBA')))
                image_map[value['image_id']] = crop
                proof.append({'ref': ref, 'crop_file': str(crop.relative_to(PROJECT)),
                    'source_file': str(source.relative_to(PROJECT)), 'crop_box_pixels': value['crop_box_pixels'],
                    'pixel_identical': True, 'sha256': value['sha256']})
    for receipt in receipts:
        key = receipt['latest_snapshot_in_model_input']
        assert key in snapshots and sha(root / (key + '.json')) == receipt['latest_snapshot_sha256']
    errors = [row for row in records.values() if not row['ok']]
    usage = collections.Counter()
    for row in records.values():
        if row['tool'] == 'Task_Memory': usage[json.loads(row['input']['text'])['op']] += 1
    last = list(snapshots.values())[-1]
    def depth(node):
        parent = last['nodes'][node]['parent']
        return 0 if parent is None else 1 + depth(parent)
    for row in records.values():
        assert all(key in row['input'] and key in row['output'] for key in ['text', 'images', 'mermaid', 'refs'])
        if row['input']['mermaid']: assert row['input']['mermaid'] in snapshots
        assert row['output']['mermaid'] in snapshots
    model_snapshot_ids = {key for receipt in receipts for key in receipt['snapshot_ids']}
    native_records = [row for row in records.values() if row['tool'] == 'Native_Grader_after_inference']
    assert all(row['output']['mermaid'] not in model_snapshot_ids for row in native_records)
    return {'record_count': len(records), 'snapshot_count': len(snapshots), 'actual_model_input_receipts': len(receipts),
        'tool_record_counts': dict(collections.Counter(row['tool'] for row in records.values())),
        'all_receipt_hashes_verified': True, 'native_grade_not_sent_back_to_agent': True,
        'reference_kinds': dict(kinds), 'explicit_reference_read_operations': len(ref_reads),
        'crop_pixel_proof': proof, 'memory_operation_counts': dict(usage),
        'protocol_error_count': len(errors), 'protocol_error_messages': dict(collections.Counter(row['output']['text'] for row in errors)),
        'max_subtask_depth': max(map(depth, last['nodes'])), 'node_count': len(last['nodes']),
        'final_snapshot': last['id'], 'final_root': last['nodes']['task'],
        'completion_scope': 'Model visual verification during inference; native root reconciliation afterwards. No independent subtask oracle.',
        'explicit_text_reference_fields': [value['ref'].get('field', 'output.text') for op in ref_reads for value in op['refs'] if value['ref']['kind'] == 'text']}


def episode(row, arm, definition):
    directory = RUN / arm / TASK
    diagnostics = read(directory / 'artifact_diagnostics.json') if (directory / 'artifact_diagnostics.json').exists() else {}
    events = lines(directory / 'api_requests.jsonl')
    responses = [e for e in events if e['event'] == 'model_response']
    attempts = [e for e in events if e['event'] == 'api_attempt']
    result = {**row, 'directory': str(directory.relative_to(PROJECT)),
        'actual_api_parameters': read(directory / 'api_parameters.json'),
        'native_rule_scores': [{'rule': value['rule'], 'score': value['score']} for value in diagnostics.get('native_rules', [])],
        'artifact_audit': data_audit(RUN / 'cache' / arm / definition['id'], definition),
        'HTTP': dict(collections.Counter(str(e.get('status_code')) for e in attempts)),
        'model_responses': len(responses),
        'reasoning_only_length_truncations': sum(e.get('finish_reason') == 'length' and not e.get('content_characters') and not e.get('tool_calls') for e in responses),
        'maximum_attempts': max((e['attempt'] for e in attempts), default=0),
        'minimum_actual_HTTP_start_interval_seconds': min((b['started_at_epoch'] - a['started_at_epoch'] for a, b in zip(attempts, attempts[1:])), default=None),
        'non_background_style_difference_count': diagnostics.get('non_background_style_difference_count'),
        'native_style_scope': diagnostics.get('style_scope'),
        'effective_strategy_score': row.get('score') if row['status'] in {'completed', 'budget_exhausted'} else None,
        'strategy_outcome_defined': row['status'] in {'completed', 'budget_exhausted'}}
    assert row.get('api', {}).get('requests', 0) <= 75 and result['maximum_attempts'] <= 11
    if arm == 'memory': result['memory_audit'] = audit_memory(directory)
    return result


def main():
    parser = argparse.ArgumentParser(); parser.add_argument('--allow-partial', action='store_true'); args = parser.parse_args()
    progress, summary, definition = read(RUN / 'progress.json'), read(RUN / 'summary.json'), read(RUN / 'task.json')
    assert args.allow_partial or progress['state'] == 'finished'
    manifest = read(RUN / 'manifest.json')
    assert sha(RUN / 'task.json') == manifest['task_sha256']
    prepared = read(PROJECT / 'benchmarks/osexpert-long-horizon/tasks' / (TASK + '.json'))
    assert definition['evaluator'] == prepared['evaluator']
    for filename, checksum in manifest['source_sha256'].items(): assert sha(RUN / 'source_snapshot' / filename) == checksum
    for arm in manifest['arms']:
        cache = RUN / 'cache' / arm / definition['id']
        for asset in manifest['input_assets']: assert sha(cache / asset['cache_name']) == asset['sha256']
    rows = {row['arm']: episode(row, row['arm'], definition) for row in summary['tasks']}
    originals = {}
    for label, folder in [('original_900s', 'osexpert-long-horizon-kimi-baseline-v1'), ('previous_75turn_no_new_memory', 'osexpert-turns75-retry10-p4-v1')]:
        root = PROJECT / 'runs' / folder
        row = read(root / TASK / 'summary.json')
        trace = read(root / TASK / 'trajectory.json')
        originals[label] = {key: row.get(key) for key in ['status', 'score', 'seconds', 'steps', 'agent_error', 'api']}
        cache = root / 'cache' / definition['id']
        if label == 'original_900s':
            cache = PROJECT / 'runs/osexpert-error-analysis-v1/frozen_cache' / definition['id']
            frozen_manifest = read(PROJECT / 'runs/osexpert-error-analysis-v1/cache_manifest.json')
            for path in cache.iterdir():
                entry = frozen_manifest.get(str(path.relative_to(cache.parent)))
                if entry: assert sha(path) == entry['sha256']
        originals[label].update(not_a_new_evaluation=True, source_run=folder,
            recorded_model_turns=len(trace['extra_records']['trajectory']['chat_history']),
            artifact_audit=data_audit(cache, definition))
    originals['previous_75turn_no_new_memory']['native_rule_scores'] = read(OUTPUT / 'offline_native_diagnostic_smoke.json')['diagnostics']['native_rules']
    report = {'complete': progress['state'] == 'finished', 'run': RUN.name, 'settings': summary['settings'],
        'task_instruction': definition['instruction'], 'host': summary['host'], 'cases': rows, 'historical_context': originals,
        'all_frozen_source_and_input_hashes_verified': True, 'native_grader_unchanged': True,
        'native_evaluator_definition_equals_original': True,
        'control_started': 'control' in rows, 'control_completed': rows.get('control', {}).get('status') == 'completed',
        'paired_strategy_comparison_valid': all(arm in rows and rows[arm]['strategy_outcome_defined'] for arm in ('memory', 'control')),
        'raw_metadata_correction': 'Raw summary control_skipped_reason is a reporting bug: control DID start and failed with project RPM 429. Frozen raw summary retained; future runner fixed after run. Neither API failure nor raw grader zero counts as a model failure.',
        'budget_difference_from_original': 'Original 900-second/50-desktop-step limits versus new strict75 logical requests/no wall deadline/no desktop-step cap; output4096 and HTTP180 retained, retries now10 additional.',
        'intervention_scope': 'Extra Task_Memory tool, task-DAG/ref prompt, memory/precondition checks and pixel-crop refs. Control retains ordinary image/tool-context memory; not zero memory.',
        'interpretation_limit': 'One task, one fresh rollout per arm; model-verified task states are not an external oracle. No pure storage-only causal ablation; API failures are classified separately.'}
    (OUTPUT / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str))
    print(json.dumps({'complete': report['complete'], 'cases': {arm: {'score': row['score'], 'status': row['status'], 'steps': row['steps'], 'seconds': row['seconds']} for arm, row in rows.items()},
        'memory_crop_checks': len(rows.get('memory', {}).get('memory_audit', {}).get('crop_pixel_proof', [])), 'sources_and_inputs_unchanged': True}))


if __name__ == '__main__': main()
