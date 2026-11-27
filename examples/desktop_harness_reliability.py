"""Repeated paired transfer checks with frozen Sol weights and harness versions."""
import argparse
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from decimal import Decimal
import json
import logging
import multiprocessing
import os
from pathlib import Path
import random
import shutil
import signal
import sys
import time

from examples.desktop_evolve import DEVELOPMENT_TASKS
from examples.desktop_gui_policies import POLICIES
from examples.desktop_memory_eval import write
from examples.desktop_openai_budget import ATTEMPT_RESERVATION, NANOS, BudgetLedger
from examples.desktop_sol_pilot import BOUNDS, MEMORY_PROTOCOLS, SETTINGS, preflight, run_case, sha
from examples.osexpert import asset_references


TASKS = ['libreoffice_calc/libreoffice_calc_T3', 'libreoffice_impress/libreoffice_impress_T3',
         'libreoffice_writer/libreoffice_writer_T4']
ARMS = {'old': ('v7.2-evidence-views', 'baseline'),
        'new': ('v7.2-evidence-compact-projection', 'writer-footer-v1')}


def read(path):
    return json.loads(Path(path).read_text())


def case_worker(root, arm, repeat, name, task, args, limit):
    sys.path.insert(0, str(args.osworld_repo))
    args.output_dir = root/f'repeat_{repeat}'/arm
    args.control_reference = None
    memory_version, experience_version = args.arms[arm]
    args.memory_protocol = MEMORY_PROTOCOLS[memory_version]
    cache = args.output_dir/'cache'/task['id']
    cache.mkdir(parents=True, exist_ok=True)
    for asset in asset_references(task):
        shutil.copyfile(args.prepared/'cache'/task['id']/asset['cache_name'], cache/asset['cache_name'])
    directory = args.output_dir/'cases'/name
    log = args.output_dir/'logs'/(name.replace('/', '_')+'.log')
    log.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=str(log), level=logging.INFO, force=True)
    ledger = BudgetLedger(root/'budget.json', limit_usd=limit)
    row = run_case(name, task, args, ledger, None, full_set=True, policy_version=experience_version)
    row.update(arm=arm, repeat=repeat, memory_version=memory_version, experience_version=experience_version)
    events = directory/'memory/events.jsonl'
    rows = [json.loads(line) for line in events.read_text().splitlines()] if events.exists() else []
    row['task_memory_turns'] = sum(e['event'] == 'model_output' and any(
        call['name'] == 'Task_Memory' for call in e['data']['calls']) for e in rows)
    write(directory/'summary.json', row)
    return row


def paired_results(rows):
    valid = {(r['task'], r['repeat'], r['arm']): r for r in rows
             if r['status'] in {'completed', 'turn_budget_exhausted'} and r.get('score') is not None}
    pairs = []
    for name, repeat in sorted({(r['task'], r['repeat']) for r in rows}):
        if all((name, repeat, arm) in valid for arm in ARMS):
            old, new = (valid[name, repeat, arm] for arm in ARMS)
            pairs.append({'task': name, 'repeat': repeat, 'old_score': old['score'], 'new_score': new['score'],
                          'new_pass': old['score'] != 1 and new['score'] == 1,
                          'regression': old['score'] == 1 and new['score'] != 1})
    return {'valid_pairs': len(pairs), 'new_passes': sum(p['new_pass'] for p in pairs),
            'regressions': sum(p['regression'] for p in pairs), 'pairs': pairs}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ['prepared', 'osworld-repo', 'vm', 'output-dir']:
        parser.add_argument('--'+name, type=Path, required=True)
    parser.add_argument('--prior-exposure-nanos', type=int, required=True)
    parser.add_argument('--repeats', type=int, choices=(3,), default=3)
    parser.add_argument('--workers', type=int, choices=(2, 4), default=4)
    parser.add_argument('--task', action='append', choices=TASKS)
    parser.add_argument('--new-memory-version', choices=MEMORY_PROTOCOLS, default=ARMS['new'][0])
    parser.add_argument('--new-experience-version', choices=POLICIES, default=ARMS['new'][1])
    parser.add_argument('--development-retest', action='store_true')
    parser.add_argument('--preflight-only', action='store_true')
    args = parser.parse_args()
    args.selected_tasks = list(dict.fromkeys(args.task or TASKS))
    args.arms = {**ARMS, 'new': (args.new_memory_version, args.new_experience_version)}
    args.prepared, args.osworld_repo, args.output_dir = args.prepared.resolve(), args.osworld_repo.resolve(), args.output_dir.resolve()
    budget_config = args.output_dir.parent/'osexpert-sol-budget.json'
    cumulative_limit = Decimal(100)
    if budget_config.exists():
        configured_limit = read(budget_config)['cumulative_limit_usd']
        if type(configured_limit) is not int or configured_limit <= 0:
            parser.error(f'{budget_config} must specify a positive integer cumulative_limit_usd')
        cumulative_limit = Decimal(configured_limit)
    limit = cumulative_limit-Decimal(args.prior_exposure_nanos)/NANOS
    if args.prior_exposure_nanos < 0 or limit < Decimal(args.workers*ATTEMPT_RESERVATION)/NANOS:
        parser.error(f'Cumulative ${cumulative_limit} cap cannot reserve one request per active arm')
    excluded = set(DEVELOPMENT_TASKS) | {'libreoffice_writer/libreoffice_writer_T2'}
    if args.new_experience_version == 'desktop-precision-v2':
        excluded.update({'libreoffice_calc/libreoffice_calc_T3', 'libreoffice_writer/libreoffice_writer_T4'})
    if set(args.selected_tasks) & excluded and not args.development_retest:
        parser.error('Transfer tasks overlap experience development tasks')
    tasks, repairs, assets = preflight(args.prepared, args.osworld_repo, args.selected_tasks)
    if not args.vm.is_file():
        parser.error('The original VM image is required')
    pairs = [(name, repeat) for repeat in range(1, args.repeats+1) for name in args.selected_tasks]
    rng = random.Random(20261110)
    rng.shuffle(pairs)
    schedule = []
    for name, repeat in pairs:
        arms = list(ARMS)
        rng.shuffle(arms)
        schedule.extend((arm, repeat, name) for arm in arms)
    manifest = {'settings': {**SETTINGS, 'maximum_parallel_tasks': args.workers}, 'context_bounds': BOUNDS,
                'tasks': tasks, 'setup_repairs': repairs, 'input_assets': assets, 'schedule': schedule,
                'arms': args.arms, 'experience': POLICIES[args.new_experience_version],
                'development_retest': args.development_retest,
                'experience_source_exclusions': sorted(excluded),
                'selection': 'explicit development retest' if args.development_retest else 'one task per LibreOffice application with cached inputs and native metrics',
                'transfer_not_untouched_external_test': True, 'repeats': args.repeats,
                'combined_budget_limit_usd': int(cumulative_limit),
                'prior_exposure_usd': args.prior_exposure_nanos/NANOS, 'budget_limit_usd': float(limit),
                'reliability_criteria': 'Compare paired native passes, regressions and costs across all three tasks; no selection from these outcomes',
                'local_gpu': False}
    if args.preflight_only:
        print(json.dumps(manifest, ensure_ascii=False, indent=2))
        return
    if not os.environ.get('OPENAI_API_KEY'):
        parser.error('Set OPENAI_API_KEY in process memory')
    args.output_dir.mkdir(parents=True, exist_ok=False)
    snapshot = args.output_dir/'source_snapshot'
    snapshot.mkdir()
    for path in Path(__file__).parent.glob('desktop_*.py'):
        shutil.copyfile(path, snapshot/path.name)
    for path in [Path(__file__).with_name('osworld.py'), Path(__file__).with_name('osexpert.py'),
                 Path(__file__).resolve().parents[1]/'openvlharness/agent/agent.py']:
        shutil.copyfile(path, snapshot/path.name)
    manifest['source_sha256'] = {p.name: sha(p) for p in snapshot.iterdir()}
    manifest['started_at_epoch'] = time.time()
    write(args.output_dir/'manifest.json', manifest)
    ledger = BudgetLedger(args.output_dir/'budget.json', limit_usd=limit)
    rows, active = [], {}
    queue = schedule.copy()
    stop_reason = None
    started = time.monotonic()

    def drain(signum, frame):
        nonlocal stop_reason
        stop_reason = 'drained_for_harness_revision'

    signal.signal(signal.SIGUSR1, drain)

    def publish():
        running = []
        for arm, repeat, name in active.values():
            path = args.output_dir/f'repeat_{repeat}'/arm/'cases'/name/'progress.json'
            running.append({'arm': arm, 'repeat': repeat, 'task': name,
                            **(read(path) if path.exists() else {'state': 'initializing'})})
        report = {'state': 'running' if active or queue else 'finished', 'processed': len(rows),
                  'planned': len(schedule), 'queued': len(queue), 'active': running,
                  'wall_seconds': round(time.monotonic()-started, 1), 'budget': ledger.summary(),
                  'stop_reason': stop_reason, 'paired': paired_results(rows)}
        write(args.output_dir/'progress.json', report)
        return report

    with ProcessPoolExecutor(max_workers=args.workers, mp_context=multiprocessing.get_context('spawn')) as pool:
        while queue or active:
            while queue and len(active) < args.workers and stop_reason is None:
                if ledger.summary()['unreserved_remaining_usd'] < ATTEMPT_RESERVATION/NANOS:
                    if not active:
                        stop_reason = 'hard_cost_limit'
                    break
                arm, repeat, name = queue.pop(0)
                future = pool.submit(case_worker, args.output_dir, arm, repeat, name, tasks[name], args, limit)
                active[future] = (arm, repeat, name)
            publish()
            if not active:
                break
            finished, _ = wait(active, timeout=5, return_when=FIRST_COMPLETED)
            for future in finished:
                arm, repeat, name = active.pop(future)
                try:
                    row = future.result()
                except Exception as exc:
                    row = {'task': name, 'repeat': repeat, 'arm': arm, 'status': 'worker_error', 'score': None,
                           'error': str(exc).replace(os.environ['OPENAI_API_KEY'], '[REDACTED]')}
                    stop_reason = 'worker_error'
                rows.append(row)
                write(args.output_dir/'results.json', rows)
                if row.get('fatal_api_error') or row['status'] == 'cost_budget_exhausted':
                    stop_reason = 'api_or_budget_limit'
    report = publish()
    report.update(state='finished' if not queue and stop_reason is None else 'stopped',
                  stop_reason=stop_reason or 'planned_tasks_finished', results=rows)
    write(args.output_dir/'summary.json', report)
    write(args.output_dir/'progress.json', {k: v for k, v in report.items() if k != 'results'})


if __name__ == '__main__':
    main()
