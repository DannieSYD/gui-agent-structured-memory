"""Run both Sol configurations on the frozen 30-task OSExpert set."""
import argparse
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from decimal import Decimal
import json
import logging
import multiprocessing
import os
from pathlib import Path
import shutil
import signal
import sys
import time

from examples import desktop_task_graph_v7_2
from examples.desktop_experiment import AUDIT_EXCLUSIONS
from examples.desktop_memory_eval import write
from examples.desktop_openai_budget import ATTEMPT_RESERVATION, NANOS, BudgetLedger
from examples.desktop_sol_pilot import BOUNDS, SETTINGS, metrics, preflight, run_case, sha
from examples.osexpert import asset_references


ARMS = ('bare-sol', 'v7.2')
FIRST_TASK = 'gimp/gimp_T2'
EXCLUSIONS = {**AUDIT_EXCLUSIONS,
              'gimp/gimp_T1': 'native GIMP config uses a mismatched hide-docks contract',
              'gimp/gimp_T3': 'released gold fails its own native color metrics',
              'gimp/gimp_T4': 'native comparison reference needs GIMP export compatibility',
              'gimp/gimp_T5': 'upstream metric missing; supplemental author grader',
              'gimp/gimp_T6': 'upstream metric missing; local overlay compatibility grader'}


def read(path):
    return json.loads(path.read_text())


def case_path(root, arm, name):
    return root/arm/'cases'/name


def case_worker(root, arm, name, task, args, limit):
    sys.path.insert(0, str(args.osworld_repo))
    args.output_dir = root/arm
    args.memory_protocol = desktop_task_graph_v7_2
    args.control_reference = None
    logging.basicConfig(filename=case_path(root, arm, name).parent.parent.parent/'environment.log',
                        level=logging.INFO, force=True, format='%(asctime)s %(process)d %(message)s')
    ledger = BudgetLedger(root/'budget.json', limit_usd=limit)
    row = run_case(name, task, args, ledger, None, full_set=True, native_computer=(arm == 'bare-sol'))
    row.update(arm=arm, native_grader_limitation=EXCLUSIONS.get(name))
    write(case_path(root, arm, name)/'summary.json', row)
    return row


def comparable(row):
    return (row['task'] not in EXCLUSIONS and row.get('score') is not None
            and row['status'] in {'completed', 'turn_budget_exhausted'})


def results(rows, planned):
    by_arm = {arm: [r for r in rows if r['arm'] == arm] for arm in ARMS}
    native = [{r['task']: r['score'] for r in by_arm[arm] if comparable(r)} for arm in ARMS]
    pairs = sorted(native[0].keys() & native[1].keys())
    summaries = {}
    for arm, accepted in zip(ARMS, native):
        summary = metrics(by_arm[arm], planned)
        summary.update(valid_native_tasks=len(accepted), passed=sum(x == 1 for x in accepted.values()),
                       success_rate=sum(x == 1 for x in accepted.values())/len(accepted) if accepted else None,
                       known_grading_limitations=sum(r['task'] in EXCLUSIONS for r in by_arm[arm]),
                       compatibility={r['task']: {'score': r.get('compatibility_score'),
                                                  'grader': r.get('compatibility_grader'),
                                                  'status': r['status']}
                                      for r in by_arm[arm] if r['task'] in ('gimp/gimp_T5', 'gimp/gimp_T6')})
        summaries[arm] = summary
    return {'arms': summaries, 'paired': {
        'valid_native_pairs': len(pairs),
        'bare_sol_passed': sum(native[0][t] == 1 for t in pairs),
        'v7_2_passed': sum(native[1][t] == 1 for t in pairs),
        'v7_2_new_passes': [t for t in pairs if native[0][t] != 1 and native[1][t] == 1],
        'v7_2_regressions': [t for t in pairs if native[0][t] == 1 and native[1][t] != 1]}}


def resume_cases(root, tasks, *, retry_tasks=None):
    """Keep finished results and preserve original driver failures before replay."""
    rows = []
    for name in tasks:
        for arm in ARMS:
            directory = case_path(root, arm, name)
            if not directory.exists():
                continue
            receipt = directory/'summary.json'
            row = read(receipt) if receipt.exists() else None
            retry_driver = (arm == 'bare-sol' and row is not None and row['status'] == 'inference_error'
                            and (retry_tasks is None or name in retry_tasks))
            if row is None or retry_driver:
                archive = root/'initial_attempts'/arm/name
                archive.parent.mkdir(parents=True, exist_ok=True)
                directory.rename(archive)
            else:
                rows.append({**row, 'arm': arm})
    return rows


def evaluate(root, tasks, args, limit, prior_exposure, rows, started_at):
    ledger = BudgetLedger(root/'budget.json', limit_usd=limit)
    completed = {(r['arm'], r['task']) for r in rows}
    queue = [(arm, name) for name in tasks for arm in ARMS if (arm, name) not in completed]
    active = {}
    started = time.monotonic() - (time.time() - started_at)
    next_snapshot = started + 1800 * (int((time.monotonic() - started)/1800) + 1)
    state, reason = 'running', None
    ready = all((arm, FIRST_TASK) in completed for arm in ARMS)
    drain = False

    def request_drain(signum, frame):
        nonlocal drain
        drain = True

    signal.signal(signal.SIGUSR1, request_drain)

    def publish():
        budget = ledger.summary()
        current = []
        for arm, name in active.values():
            path = case_path(root, arm, name)/'progress.json'
            current.append({'arm': arm, 'task': name, **(read(path) if path.exists() else {'state': 'queued'})})
        summary = {'state': state, 'stop_reason': reason, 'wall_seconds': round(time.monotonic()-started, 1),
                   'processed': len(rows), 'planned': 2*len(tasks), 'active': current, 'queued': len(queue),
                   'four_way_ready': ready, 'budget': budget, 'combined_budget_limit_usd': 100,
                   'prior_exposure_usd': float(prior_exposure),
                   'combined_exposure_usd': float(prior_exposure)+budget['cost_exposure_upper_usd'],
                   **results(rows, len(tasks))}
        write(root/'progress.json', summary)
        return summary

    with ProcessPoolExecutor(max_workers=args.workers, mp_context=multiprocessing.get_context('spawn')) as pool:
        while queue or active:
            if drain:
                state, reason = 'draining', 'paused_for_maintenance'
            capacity = args.workers if ready else 2
            while queue and len(active) < capacity and not reason and (ready or queue[0][1] == FIRST_TASK):
                if ledger.summary()['unreserved_remaining_usd'] < ATTEMPT_RESERVATION/NANOS:
                    if not active:
                        reason = 'hard_cost_limit'
                    break
                arm, name = queue.pop(0)
                future = pool.submit(case_worker, root, arm, name, tasks[name], args, limit)
                active[future] = (arm, name)
            if not active:
                break
            progress = publish()
            if time.monotonic() >= next_snapshot:
                write(root/'snapshots'/f'{round(next_snapshot-started):05d}.json', progress)
                next_snapshot += 1800
            finished, _ = wait(active, timeout=5, return_when=FIRST_COMPLETED)
            for future in finished:
                arm, name = active.pop(future)
                try:
                    row = future.result()
                except Exception as exc:
                    row = {'arm': arm, 'task': name, 'status': 'setup_or_evaluation_error', 'score': None,
                           'error': str(exc).replace(os.environ['OPENAI_API_KEY'], '[REDACTED]')}
                    reason = 'worker_error'
                rows.append(row)
                if row.get('fatal_api_error'):
                    reason = 'api_request_rejected'
                elif row['status'] == 'cost_budget_exhausted':
                    reason = 'hard_cost_limit'
                elif name == FIRST_TASK and not ready and row['status'] not in {'completed', 'turn_budget_exhausted'}:
                    reason = 'initial_pair_failed'
            if not ready and not reason:
                # Gate on the real continuation, without spending on a separate smoke task.
                first = {row['arm'] for row in rows if row['task'] == FIRST_TASK}

                def healthy(arm):
                    if arm in first:
                        return True
                    path = case_path(root, arm, FIRST_TASK)/'api_requests.jsonl'
                    if not path.exists():
                        return False
                    return sum('"event":"model_response"' in line.replace(' ', '')
                               for line in path.read_text().splitlines()) >= 2

                ready = all(healthy(arm) for arm in ARMS)
    state = 'finished' if not queue and reason is None else 'stopped'
    reason = reason or 'planned_tasks_finished'
    write(root/'summary.json', {**publish(), 'tasks': rows})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('prepared', 'osworld-repo', 'vm', 'output-dir'):
        parser.add_argument('--'+name, required=True, type=Path)
    parser.add_argument('--prior-exposure-nanos', required=True, type=int)
    parser.add_argument('--workers', type=int, choices=(2, 4), default=4)
    parser.add_argument('--preflight-only', action='store_true')
    continuation = parser.add_mutually_exclusive_group()
    continuation.add_argument('--resume', action='store_true')
    continuation.add_argument('--recover-unicode', action='store_true')
    args = parser.parse_args()
    prior = Decimal(args.prior_exposure_nanos)/NANOS
    limit = Decimal(100)-prior
    if prior < 0 or limit < Decimal(ATTEMPT_RESERVATION)/NANOS:
        parser.error('Cumulative $100 cap cannot cover another request')
    names = read(args.prepared/'task_list.json')
    if len(names) != 30 or len(set(names)) != 30 or FIRST_TASK not in names or not args.vm.is_file():
        parser.error('Expected the 30 released OSExpert tasks and original VM image')
    args.selected_tasks = [FIRST_TASK]+[name for name in names if name != FIRST_TASK]
    tasks, repairs, assets = preflight(args.prepared, args.osworld_repo, args.selected_tasks,
                                       repair_missing_graders=True)
    if args.preflight_only:
        print(f'Offline preflight passed for {len(tasks)} tasks and {len(assets)} cached inputs.')
        return
    if not os.environ.get('OPENAI_API_KEY'):
        parser.error('Set OPENAI_API_KEY in the process environment')
    root = args.output_dir.resolve()
    if args.resume or args.recover_unicode:
        manifest = read(root/'manifest.json')
        if (manifest['input_assets'] != assets or manifest['tasks'] != list(tasks)
                or manifest['run_budget_limit_usd'] != float(limit)):
            parser.error('Resume requires the same assets, task list, and shared budget')
        retry_tasks = None
        if args.recover_unicode:
            prior_summary = read(root/'summary.json')
            if prior_summary['state'] != 'finished' or prior_summary['processed'] != 60:
                parser.error('Unicode recovery requires the original full set to finish')
            retry_tasks = {r['task'] for r in prior_summary['tasks']
                           if r['arm'] == 'bare-sol' and r['status'] == 'inference_error'
                           and 'typewrite bridge supports ASCII' in (r.get('agent_error') or '')}
            if retry_tasks != {f'libreoffice_writer/libreoffice_writer_T{i}' for i in (5, 6, 8)}:
                parser.error('Unicode recovery is limited to the three confirmed driver errors')
        snapshot = root/('source_snapshot_unicode_recovery' if args.recover_unicode else 'source_snapshot_resume1')
        snapshot.mkdir()
        if args.recover_unicode:
            shutil.copyfile(root/'summary.json', root/'summary_before_unicode_recovery.json')
        for name in ('desktop_sol_computer.py', 'desktop_sol_full_eval.py'):
            shutil.copyfile(Path(__file__).with_name(name), snapshot/name)
        receipt = 'unicode_recovery.json' if args.recover_unicode else 'resume.json'
        write(root/receipt, {'source_sha256': {p.name: sha(p) for p in snapshot.iterdir()},
                             'resumed_at_epoch': time.time(), 'retried_tasks': sorted(retry_tasks or [])})
        rows = resume_cases(root, tasks, retry_tasks=retry_tasks)
        evaluate(root, tasks, args, limit, prior, rows, manifest['started_at_epoch'])
        return
    root.mkdir(parents=True, exist_ok=False)
    for name, task in tasks.items():
        for arm in ARMS:
            cache = root/arm/'cache'/task['id']
            cache.mkdir(parents=True)
            for asset in asset_references(task):
                source = args.prepared/'cache'/task['id']/asset['cache_name']
                shutil.copyfile(source, cache/asset['cache_name'])
        write(root/'prepared_tasks'/(name+'.json'), {'task': task, 'setup_repairs': repairs[name]})
    snapshot = root/'source_snapshot'
    snapshot.mkdir()
    examples = Path(__file__).parent
    for path in [*examples.glob('desktop_*.py'), examples/'osworld.py', examples/'osexpert.py']:
        shutil.copyfile(path, snapshot/path.name)
    shutil.copyfile(examples.parent/'openvlharness/agent/agent.py', snapshot/'core_agent.py')
    write(root/'manifest.json', {
        'arms': list(ARMS), 'settings': {**SETTINGS, 'maximum_parallel_tasks': args.workers},
        'bare_tools': [{'type': 'computer'}], 'v7_2_context_bounds': BOUNDS, 'tasks': list(tasks),
        'input_assets': assets, 'native_grader_limitations': EXCLUSIONS,
        'prior_exposure_usd': float(prior), 'run_budget_limit_usd': float(limit), 'combined_budget_limit_usd': 100,
        'source_sha256': {p.name: sha(p) for p in snapshot.iterdir()}, 'started_at_epoch': time.time()})
    evaluate(root, tasks, args, limit, prior, [], time.time())


if __name__ == '__main__':
    main()
