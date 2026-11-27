"""Minimal fresh full-history vs bounded-context Calc T8 comparison.

Both arms use the identical frozen v4 tools, verification/ending rules, task,
native evaluator, 75 turns, 4096 output tokens and conservative retry queue.
Only request-side context serialization varies. No auxiliary model is used.
"""
import argparse
import json
import logging
import os
from pathlib import Path
import shutil
import sys
import time
from types import SimpleNamespace

from examples import desktop_structured_memory_v4 as protocol
from examples.desktop_memory_eval import SETTINGS, TASK, run_arm, write
from examples.desktop_memory_eval_v2 import sha, verify_previous
from examples.desktop_payload_audit import AuditedQuotaTransport
from examples.desktop_quota_queue import QuotaWindowPacer
from examples.desktop_structured_memory import StructuredMemory as ReceiptMemory, append_json
from examples.desktop_working_context import TextCounter, WorkingContext
from examples.osexpert import asset_references


def instrumented_protocol(mode, holder, counter, budgets):
    class ContextMemory(protocol.StructuredMemory):
        def __init__(self, directory):
            super().__init__(directory)
            holder['store'] = self
            self.context = WorkingContext(self, self.directory.parent / 'context_audit',
                                          mode=mode, counter=counter, **budgets)

        def note_model_request(self, payload, number):
            compiled, receipt = self.context.compile(payload, number)
            payload.clear()
            payload.update(compiled)
            # Receipts refer to actual compiled input. The inherited v2 helper
            # would hash an uncompiled full view, which is unsuitable for B.
            ReceiptMemory.note_model_request(self, payload, number)
            read = dict(self.model_reads[-1])
            view = receipt.get('current_view')
            if view:
                read.update(model_view_sha256=view['sha256'], model_view_file=view['file'])
            elif read['latest_snapshot_in_model_input']:
                path = self.directory / ('model-view-' + read['latest_snapshot_in_model_input'] + '.json')
                read.update(model_view_sha256=sha(path), model_view_file=path.name)
            read.update(context_mode=mode, actual_compiled_input=True, context_request=number)
            append_json(self.directory / 'model_view_reads.jsonl', read)

    return SimpleNamespace(StructuredMemory=ContextMemory, MEMORY_PROMPT=protocol.MEMORY_PROMPT,
                           RecordedCapability=protocol.RecordedCapability,
                           TaskMemoryCapability=protocol.TaskMemoryCapability)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prepared', type=Path, required=True)
    parser.add_argument('--osworld-repo', type=Path, required=True)
    parser.add_argument('--vm', type=Path, required=True)
    parser.add_argument('--frozen-v4', type=Path, required=True)
    parser.add_argument('--native-grader-receipt', type=Path, required=True)
    parser.add_argument('--output-dir', type=Path, required=True)
    parser.add_argument('--base-url', default='https://api-staging.flashflame.ai/v1')
    args = parser.parse_args()
    if not os.environ.get('FLASHFLAME_API_KEY'):
        parser.error('Set FLASHFLAME_API_KEY')
    # No overlap with the independent v4 sufficiency test.
    progress = json.loads((args.frozen_v4 / 'progress.json').read_text())
    if progress['state'] != 'finished':
        parser.error('Independent v4 run is still active; do not interrupt or overlap it')
    frozen = json.loads((args.frozen_v4 / 'manifest.json').read_text())
    for name, value in frozen['source_sha256'].items():
        assert sha(Path(__file__).with_name(name)) == value, f'Frozen v4 source changed: {name}'
    counter = TextCounter()
    budgets = {'max_text_tokens': 24000, 'max_text_bytes': 120000, 'max_images': 4, 'max_recent_groups': 2}
    args.output_dir = args.output_dir.resolve()
    args.output_dir.mkdir(parents=True, exist_ok=False)
    args.osworld_repo, args.vm = args.osworld_repo.resolve(), args.vm.resolve()
    native_metric = args.osworld_repo / 'desktop_env/evaluators/metrics/table.py'
    native_metric_sha = read_json(args.native_grader_receipt)['native_metric_sha256']
    assert sha(native_metric) == native_metric_sha, 'Native grader differs from independent v4'
    sys.path.insert(0, str(args.osworld_repo))
    logging.basicConfig(filename=str(args.output_dir / 'environment.log'), level=logging.INFO)
    task = json.loads((args.frozen_v4 / 'task.json').read_text())
    source_task = json.loads((args.prepared / 'tasks' / (TASK + '.json')).read_text())
    assert task['instruction'] == source_task['instruction'] and task['evaluator'] == source_task['evaluator']
    write(args.output_dir / 'task.json', task)
    snapshot = args.output_dir / 'source_snapshot'; snapshot.mkdir()
    for name in frozen['source_sha256']:
        shutil.copyfile(args.frozen_v4 / 'source_snapshot' / name, snapshot / name)
    for name in ['desktop_context_eval.py', 'desktop_working_context.py', 'desktop_payload_audit.py']:
        shutil.copyfile(Path(__file__).with_name(name), snapshot / name)
    settings = {**SETTINGS, 'minimum_request_start_interval_seconds': 60}
    report = {'experiment': 'minimal Calc T8 full-history vs bounded working context', 'task': TASK,
              'arms': ['A-full', 'B-bounded'], 'tasks': [], 'settings': settings, 'budgets_B': budgets,
              'frozen_v4_run': str(args.frozen_v4.resolve()), 'frozen_v4_manifest_sha256': sha(args.frozen_v4 / 'manifest.json'),
              'input_assets': frozen['input_assets'],
              'frozen_v4_integrity_before': None, 'source_sha256': {p.name: sha(p) for p in snapshot.iterdir()},
              'system_and_tools_identical': True, 'native_grader_changed': False, 'auxiliary_model': None,
              'common_transport_changes_from_independent_v4': [
                  'Actual prepared HTTP body and per-attempt usage audit for both arms',
                  'ChunkedEncodingError/ContentDecodingError retry as transient in both arms; unchanged maximum 10 additional retries'],
              'native_metric_sha256': native_metric_sha,
              'comparison_limitations': ['Single case, one fresh rollout per arm; no statistical or unseen-task generalization claim',
                                       'Sequential execution can be confounded by provider load and stochastic inference',
                                       'Text token estimate uses cl100k, provider actual prompt tokens also include images',
                                       'Failed attempts with no provider usage remain unknown, never imputed as zero'],
              'additional_retries': 10, 'max_logical_requests': 75, 'maximum_parallel_tasks': 1}
    # Preserve the entire independent v4 result, including failure or timeout.
    receipt = {'root': str(args.frozen_v4.resolve()), 'files': {str(p.relative_to(args.frozen_v4)):
               {'sha256': sha(p), 'bytes': p.stat().st_size} for p in args.frozen_v4.rglob('*') if p.is_file()}}
    receipt_path = args.output_dir / 'independent_v4_integrity_before.json'; write(receipt_path, receipt)
    report['frozen_v4_integrity_before'] = verify_previous(receipt_path)
    write(args.output_dir / 'manifest.json', report)
    started = time.monotonic()
    for label, mode in [('A-full', 'full'), ('B-bounded', 'bounded')]:
        pacer = QuotaWindowPacer(event_sink=lambda event: append_json(args.output_dir / 'quota_queue.jsonl', {**event, 'arm': label}))
        write(args.output_dir / 'progress.json', {'state': 'running', 'arm': label, 'finished': len(report['tasks']), 'total': 2})
        arm_dir = args.output_dir / label
        cache = arm_dir / 'cache' / 'memory' / task['id']; cache.mkdir(parents=True)
        for asset in asset_references(task):
            source = args.prepared / 'cache' / task['id'] / asset['cache_name']
            expected_sha = next(a['sha256'] for a in frozen['input_assets'] if a['cache_name'] == asset['cache_name'])
            assert sha(source) == expected_sha, 'Original input/reference asset changed'
            shutil.copyfile(source, cache / asset['cache_name'])
            assert sha(cache / asset['cache_name']) == expected_sha
        holder = {}
        selected = instrumented_protocol(mode, holder, counter, budgets)

        class Transport(AuditedQuotaTransport):
            audit_counter = counter

            def __call__(self, payload):
                self.audit.store = holder.get('store')
                return super().__call__(payload)

        arm_args = SimpleNamespace(**{**vars(args), 'output_dir': arm_dir, 'settings': settings})
        row = run_arm('memory', arm_args, task, pacer, memory_protocol=selected, transport_base=Transport)
        row['context_arm'] = label
        row['context_serialization_failure'] = 'Required working context exceeds' in str(row.get('agent_error', row.get('error', '')))
        report['tasks'].append(row)
        write(args.output_dir / 'summary.json', report)
        # Both explicitly authorized arms get their own bounded attempt. Preserve
        # infrastructure failures as results; never quietly replace/repeat them.
    report['wall_seconds'] = round(time.monotonic() - started, 2)
    assert sha(native_metric) == native_metric_sha
    report['frozen_v4_integrity_after'] = verify_previous(receipt_path)
    if len(report['tasks']) == 2:
        a, b = report['tasks']
        assert a.get('system_prompt_sha256') == b.get('system_prompt_sha256')
        assert sha(args.output_dir/'A-full/memory'/TASK/'agent_policy.json') == sha(args.output_dir/'B-bounded/memory'/TASK/'agent_policy.json')
    write(args.output_dir / 'summary.json', report)
    write(args.output_dir / 'progress.json', {'state': 'finished', 'finished': len(report['tasks']), 'total': 2,
                                           'wall_seconds': report['wall_seconds']})
    return 0


def read_json(path):
    return json.loads(Path(path).read_text())


if __name__ == '__main__':
    raise SystemExit(main())
