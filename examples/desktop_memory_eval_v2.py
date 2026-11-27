"""Fresh evaluation of the generic v2 memory protocol, retaining v1 untouched."""
import argparse
import hashlib
import json
import logging
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time

from examples import desktop_structured_memory_v2 as protocol
from examples.desktop_memory_eval import SETTINGS, TASK, run_arm, write
from examples.desktop_rate_limit import ProjectPacer
from examples.desktop_recovery import prepare_task
from examples.osexpert import asset_references, exported_names


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def verify_previous(path):
    receipt = json.loads(Path(path).read_text())
    root = Path(receipt['root'])
    actual = {str(p.relative_to(root)) for p in root.rglob('*') if p.is_file()}
    assert actual == set(receipt['files']), 'v1 file inventory changed'
    for name, value in receipt['files'].items():
        assert sha(root / name) == value['sha256'], f'v1 changed: {name}'
    return {'receipt': str(Path(path).resolve()), 'receipt_sha256': sha(path), 'files_verified': len(actual),
            'all_unchanged': True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prepared', type=Path, required=True)
    parser.add_argument('--osworld-repo', type=Path, required=True)
    parser.add_argument('--vm', type=Path, required=True)
    parser.add_argument('--output-dir', type=Path, required=True)
    parser.add_argument('--v1-receipt', type=Path, required=True)
    parser.add_argument('--with-control', action='store_true')
    parser.add_argument('--memory-version', choices=['v2', 'v2.1', 'v2.2', 'v3', 'v4'], default='v2')
    parser.add_argument('--conservative-quota', action='store_true')
    parser.add_argument('--prior-attempt-receipt', type=Path)
    parser.add_argument('--preserve-receipt', type=Path, action='append', default=[])
    parser.add_argument('--base-url', default='https://api-staging.flashflame.ai/v1')
    args = parser.parse_args()
    if not os.environ.get('FLASHFLAME_API_KEY'):
        parser.error('Set FLASHFLAME_API_KEY')
    previous = verify_previous(args.v1_receipt)
    prior_attempt = verify_previous(args.prior_attempt_receipt) if args.prior_attempt_receipt else None
    additional_previous = [verify_previous(path) for path in args.preserve_receipt]
    selected_protocol = protocol
    if args.memory_version == 'v2.1':
        from examples import desktop_structured_memory_v2_1 as selected_protocol
    elif args.memory_version == 'v2.2':
        from examples import desktop_structured_memory_v2_2 as selected_protocol
    elif args.memory_version == 'v3':
        from examples import desktop_structured_memory_v3 as selected_protocol
    elif args.memory_version == 'v4':
        from examples import desktop_structured_memory_v4 as selected_protocol
    args.settings = {**SETTINGS, 'minimum_request_start_interval_seconds': 60 if args.conservative_quota else 20}
    args.output_dir = args.output_dir.resolve()
    args.output_dir.mkdir(parents=True, exist_ok=False)
    args.osworld_repo, args.vm = args.osworld_repo.resolve(), args.vm.resolve()
    sys.path.insert(0, str(args.osworld_repo))
    logging.basicConfig(filename=str(args.output_dir / 'environment.log'), level=logging.INFO)
    source_task = json.loads((args.prepared / 'tasks' / (TASK + '.json')).read_text())
    task, repairs = prepare_task(source_task, exported_names(args.osworld_repo / 'desktop_env/evaluators/metrics/__init__.py'), synchronous_cleanup=True)
    assert not task['_preflight_errors']
    assert task['evaluator'] == source_task['evaluator']
    write(args.output_dir / 'task.json', task)
    snapshot = args.output_dir / 'source_snapshot'; snapshot.mkdir()
    hashes = {}
    for filename in ['desktop_memory_eval_v2.py', 'desktop_structured_memory_v2.py', 'desktop_structured_memory_v2_1.py',
                     'desktop_structured_memory_v2_2.py', 'desktop_structured_memory_v3.py', 'desktop_structured_memory_v4.py',
                     'desktop_quota_queue.py', 'desktop_memory_eval.py',
                     'desktop_structured_memory.py', 'osworld.py', 'desktop_eval.py', 'desktop_rate_limit.py',
                     'desktop_parallel_recovery.py', 'desktop_recovery.py', 'desktop_experiment.py',
                     'desktop_grading_repairs.py', 'desktop_missing_graders.py', 'desktop_evolve.py']:
        path = Path(__file__).with_name(filename)
        shutil.copyfile(path, snapshot / filename)
        hashes[filename] = sha(path)
    arms = ['memory', 'control'] if args.with_control else ['memory']
    assets = []
    for arm in arms:
        cache = args.output_dir / 'cache' / arm / task['id']; cache.mkdir(parents=True)
        for asset in asset_references(task):
            source = args.prepared / 'cache' / task['id'] / asset['cache_name']
            shutil.copyfile(source, cache / asset['cache_name'])
            if arm == 'memory':
                assets.append({**asset, 'sha256': sha(source)})
    report = {'task': TASK, 'model': 'kimi-k3', 'host': socket.gethostname(), 'base_url': args.base_url,
        'settings': args.settings, 'tasks': [], 'arms': arms, 'protocol': selected_protocol.StructuredMemory.PROTOCOL_VERSION,
        'source_sha256': hashes, 'task_sha256': sha(args.output_dir / 'task.json'), 'input_assets': assets,
        'setup_repairs': repairs, 'v1_integrity_before': previous, 'native_grader_changed': False,
        'prior_attempt_integrity_before': prior_attempt,
        'additional_prior_integrity_before': additional_previous,
        'refinement_from_first_v2': (
            'Outcome-based readiness permits legitimate leaf roots; precise protocol field paths; declared-but-unread refs explicit; observation-only effects and root coverage review; generic prompt/schema changes'
            if args.memory_version == 'v2.2' else
            'Generic exact-quote offset diagnostics only; identical model prompt; slower RPM queue separately recorded' if args.memory_version == 'v2.1' else None),
        'runtime_git_commit': subprocess.check_output(['git', '-C', str(Path(__file__).resolve().parents[1]), 'rev-parse', 'HEAD'], text=True).strip(),
        'osworld_git_commit': subprocess.check_output(['git', '-C', str(args.osworld_repo), 'rev-parse', 'HEAD'], text=True).strip(),
        'changes_from_v1': ['generic original-requirement provenance and outcome/preservation criteria',
            'model-declared alternative interpretations and final-state comparison',
            'per-claim evidence/object/region/version coverage, explicit unknowns and deduplicated observations',
            'retryable protocol errors separate from uncertain execution; recovery children optional',
            'scope/version proof invalidation and independent immutable image capture identities',
            'model views omit prior proof histories; exact views and hashes saved'],
        'inference_exclusions': ['no reference/grader feedback', 'no prior answers or task-specific lessons',
            'no application-specific success detector', 'no weight training'],
        'limits': ['semantic relevance and effect boundaries are model judgments',
            'natural-language ambiguity may persist', 'model checkmarks are not external verification']}
    write(args.output_dir / 'manifest.json', report)
    if args.memory_version == 'v3':
        report['changes_from_v2_2'] = [
            'Semantic resource labels never contribute to machine coverage, including on first declaration',
            'Exact per-frame rectangle-union footprint checks and optional initial/current RGBA comparisons',
            'Resource completeness and preservation beyond observed pixels remain unknown',
            'verify records bounded assessments without setting semantic verification true',
            'finish_review and DONE permit an explicitly qualified rollout end without clearing unknowns',
            'Dependency focus is planning rather than a semantic-verification gate']
        report['capability_changes_from_v2_2'] = {
            'desktop_and_zoom_tools_changed': False, 'new_file_or_state_reading_tool': False,
            'new_inference_grader_access': False, 'memory_schema_prompt_changed': True,
            'termination_gate_changed': 'finish_review acknowledges unresolved obligations; ending does not certify them',
            'pixel_comparison': 'on already recalled images only; no additional environment observability',
            'pure_same_policy_comparison': False}
        report['limits'] = [
            'Runtime certifies source, captured pixel extent and optional exact pixel equality only',
            'Resource identity, requirement completeness, correspondence and semantic support remain model judgments',
            'No general global no-deletion/no-modification proof is available with GUI observations alone',
            'A qualified rollout may finish with unverified requirements; independent native grade is separate']
        write(args.output_dir / 'manifest.json', report)
    if args.memory_version=='v4':
        report['changes_from_v3']=[
            'Immutable original propositions/modes/view slots, append-only pixel target bindings',
            'Unique exact context-anchor pixel tracking plus same-frame rectangle-union coverage',
            'Positive M model visual and P bounded pixel equality paths; global preservation needs appropriate evidence',
            'Claim-level effect/version invalidation with explicitly conditional model-declared persistence',
            'Qualified ending and deterministic honest user-visible conclusion; raw model final answer retained',
            'Native grading never rewrites model-verification state']
        report['capability_changes_from_v3']={
            'desktop_and_zoom_tools_changed':False,'new_environment_observability':False,
            'new_file_or_state_reading_tool':False,'new_inference_grader_access':False,
            'new_memory_computation':'fixed view contracts, unique exact RGB anchor tracking and bounded pixel comparisons on existing captures',
            'prompt_schema_proof_and_end_policy_changed':True,
            'user_visible_final_renderer_changed':True,'pure_memory_storage_only_comparison':False}
        report['limits']=[
            'M semantics, target interpretation, resource identity and goal completeness remain model judgments',
            'P proves specified captured pixels only, not resource-wide/hidden-state preservation',
            'Scope-based persistence depends on explicitly model-declared action effects',
            'No inference-time external semantic oracle; native N scoring is after inference only']
        write(args.output_dir/'manifest.json',report)
    started = time.monotonic()
    transport = None
    if args.conservative_quota:
        from examples.desktop_quota_queue import QuotaWindowPacer, QuotaAwareTurnTransport
        from examples.desktop_structured_memory import append_json
        pacer = QuotaWindowPacer(event_sink=lambda event: append_json(args.output_dir / 'quota_queue.jsonl', event))
        transport = QuotaAwareTurnTransport
        report['rate_queue_policy'] = {'minimum_start_interval': 60, 'initial_cooldown': 120,
            '429_window_floor': 65, 'exponential_cap': 300, 'additional_retries': 10,
            'server_Retry_After_is_a_minimum': True, 'controls_own_stream_only': True}
        write(args.output_dir / 'manifest.json', report)
    else:
        pacer = ProjectPacer(min_interval=20)
    for arm in arms:
        write(args.output_dir / 'progress.json', {'state': 'running', 'arm': arm, 'finished': len(report['tasks']), 'total': len(arms)})
        row = run_arm(arm, args, task, pacer, memory_protocol=selected_protocol, transport_base=transport)
        report['tasks'].append(row)
        write(args.output_dir / 'summary.json', report)
        if arm == 'memory' and row['status'] in {'inference_error', 'setup_or_evaluation_error'}:
            if args.with_control:
                report['control_skipped_reason'] = f"Memory arm ended with {row['status']}; optional control not started"
            break
    report['wall_seconds'] = round(time.monotonic() - started, 2)
    report['v1_integrity_after'] = verify_previous(args.v1_receipt)
    report['prior_attempt_integrity_after'] = verify_previous(args.prior_attempt_receipt) if args.prior_attempt_receipt else None
    report['additional_prior_integrity_after'] = [verify_previous(path) for path in args.preserve_receipt]
    write(args.output_dir / 'summary.json', report)
    write(args.output_dir / 'progress.json', {'state': 'finished', 'finished': len(report['tasks']), 'total': len(arms), 'wall_seconds': report['wall_seconds']})
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
