"""Five native OSExpert development tasks with a capped Sol pilot or control."""
import argparse
from decimal import Decimal
import hashlib
import io
import json
import logging
import os
from pathlib import Path
import shutil
import socket
import sys
import time

from PIL import Image

from examples.desktop_eval import evaluate_components
from examples.desktop_gui_policies import POLICIES
from examples.desktop_memory_eval import write
from examples.desktop_memory_eval_v2 import verify_previous
from examples.desktop_openai_budget import ATTEMPT_RESERVATION, NANOS, BudgetLedger, MODEL
from examples.desktop_recovery import prepare_task
from examples.desktop_sol_responses import SolAdapter, SolTransport
from examples import desktop_task_graph_v7_1 as protocol
from examples import desktop_task_graph_v7_2 as revised_protocol
from examples import desktop_task_graph_v7_2_nav as navigation_protocol
from examples import desktop_task_graph_v7_2_evidence as evidence_protocol
from examples import desktop_task_graph_v7_2_evidence_views as view_protocol
from examples import desktop_task_graph_v7_2_evidence_compact as compact_protocol
from examples import desktop_task_graph_v7_2_compact_repair as repair_protocol
from examples import desktop_task_graph_v7_2_compact_calc as calc_repair_protocol
from examples import desktop_task_graph_v7_2_compact_writer as writer_repair_protocol
from examples.desktop_working_context import TextCounter
from examples.osexpert import asset_references, exported_names
from examples.osworld import SYSTEM_PROMPT, DesktopCapability, build_desktop_agent, image_url, wait_for_desktop


TASKS = ['gimp/gimp_T2', 'libreoffice_calc/libreoffice_calc_T8',
         'libreoffice_impress/libreoffice_impress_T2',
         'libreoffice_writer/libreoffice_writer_T4', 'libreoffice_calc/libreoffice_calc_T4']
MEMORY_PROTOCOLS = {'v7.1': protocol, 'v7.2': revised_protocol, 'v7.2-nav': navigation_protocol,
                    'v7.2-evidence': evidence_protocol, 'v7.2-evidence-views': view_protocol,
                    'v7.2-evidence-compact': compact_protocol,
                    'v7.2-evidence-compact-projection': compact_protocol.PROJECTION_ONLY,
                    'v7.2-compact-repair': repair_protocol,
                    'v7.2-compact-repair-calc': calc_repair_protocol,
                    'v7.2-compact-repair-writer': writer_repair_protocol}
SETTINGS = {'model': MODEL, 'max_iterations': 75, 'max_output_tokens': 4096,
            'request_timeout': 180, 'additional_retries': 10, 'reasoning_effort': 'medium',
            'service_tier': 'default', 'task_wall_deadline': None, 'desktop_step_limit': None,
            'maximum_parallel_tasks': 1, 'experience_library': None}
BOUNDS = {'max_text_tokens': 24000, 'max_text_bytes': 120000, 'max_images': 4, 'max_recent_groups': 2}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def preflight(prepared, osworld_repo, selected_tasks=TASKS, *, repair_missing_graders=False):
    """Validate the fixed sample and all cached inputs without creating a VM."""
    names = exported_names(osworld_repo/'desktop_env/evaluators/metrics/__init__.py')
    tasks, repairs, assets = {}, {}, []
    for name in selected_tasks:
        original = json.loads((prepared/'tasks'/(name+'.json')).read_text())
        task, changes = prepare_task(original, names, synchronous_cleanup=True,
                                     repair_missing_graders=repair_missing_graders)
        if task['_preflight_errors']:
            raise ValueError('Task preflight failed: '+name+str(task['_preflight_errors']))
        if not repair_missing_graders and task['evaluator'] != original['evaluator']:
            raise ValueError('This pilot must preserve the original native grader')
        tasks[name], repairs[name] = task, changes
        for asset in asset_references(task):
            source = prepared/'cache'/task['id']/asset['cache_name']
            assets.append({'task': name, **asset, 'sha256': sha(source)})
    return tasks, repairs, assets


def inference_status(error, fatal_error=None):
    if error and 'max_iterations' in error:
        return 'turn_budget_exhausted'
    if error and 'budget cannot cover' in error:
        return 'cost_budget_exhausted'
    if fatal_error or (error and 'OpenAI ' in error):
        return 'api_error'
    return 'inference_error' if error else 'completed'


def run_case(name, task, args, ledger, completed, *, full_set=False, native_computer=False,
             policy_version='baseline'):
    from desktop_env.desktop_env import DesktopEnv
    directory = args.output_dir/'cases'/name
    directory.mkdir(parents=True, exist_ok=False)
    write(directory/'task.json', task)
    row = {'task': name, 'status': 'initializing', 'score': None, 'model': MODEL,
           'native_grader_changed': False, 'settings': SETTINGS}
    if full_set:
        row['settings'] = {**SETTINGS, 'maximum_parallel_tasks': args.workers}
    progress_path = directory/'progress.json' if full_set else args.output_dir/'progress.json'
    started = time.monotonic()
    cost_before = ledger.summary(task=str(directory))
    if full_set:
        write(progress_path, {'state': 'initializing', 'current_task': name, 'time': time.time()})
    env = store = transport = desktop = None
    stage = 'setup'
    try:
        if full_set:
            from desktop_env.evaluators import metrics as native_metrics
            from examples.desktop_missing_graders import register_missing_graders
            register_missing_graders(native_metrics)
        env = DesktopEnv(provider_name='docker', path_to_vm=str(args.vm), action_space='pyautogui',
                         headless=True, require_a11y_tree=False, cache_dir=str(args.output_dir/'cache'), client_password='password')
        observation = wait_for_desktop(env, env.reset(task_config=task))
        (directory/'0000.png').write_bytes(observation['screenshot'])
        def progress(event):
            payload = {'state': 'running', 'current_task': name,
                'processed': completed, 'planned': len(args.selected_tasks), 'request': event['request'],
                'last_event': event['event'], 'time': time.time()}
            if not full_set:
                payload['budget'] = ledger.summary()
            write(progress_path, payload)

        stage = 'inference'
        if native_computer:
            from examples.desktop_sol_computer import ComputerAdapter, ComputerDesktop, run_computer
            from examples.desktop_sol_computer import SYSTEM_PROMPT as COMPUTER_PROMPT, TOOLS
            desktop = ComputerDesktop(env, directory)
            adapter = ComputerAdapter(os.environ['OPENAI_API_KEY'])
            write(directory/'agent_policy.json', {'system_prompt': COMPUTER_PROMPT, 'tools': TOOLS,
                'internal_history': 'full native Responses history', 'provider_protocol': 'responses'})
            transport = SolTransport(adapter, None, directory, ledger, event_sink=progress)
            result = run_computer(transport, desktop, task['instruction'], observation['screenshot'])
        else:
            desktop = DesktopCapability(env, directory, max_steps=None, pause=2, deadline=None)
            prompt = SYSTEM_PROMPT
            if args.control_reference is None:
                selected = args.memory_protocol.protocol(maximum_primary_requests=75,
                                                         context_options={'counter': TextCounter(), **BOUNDS})
                store = selected.StructuredMemory(directory/'memory')
                prompt = selected.SYSTEM_PROMPT+selected.MEMORY_PROMPT
            prompt += POLICIES[policy_version]['prompt']
            agent = build_desktop_agent({'alias': MODEL, 'base': 'https://api.openai.com/v1',
                'key': os.environ['OPENAI_API_KEY'], 'max_tokens': 4096}, desktop, max_iterations=75, system_prompt=prompt)
            adapter = SolAdapter(os.environ['OPENAI_API_KEY'])
            agent.adapter = adapter
            if store is not None:
                agent.memory_factory = lambda: store
                disabled = getattr(selected, 'disabled_tools', ())
                agent.capabilities = {k: selected.RecordedCapability(c) for k, c in agent.capabilities.items()
                                      if k not in disabled}
                agent.capabilities['Task_Memory'] = selected.TaskMemoryCapability()
                agent.json_schema = [c.public_schema() for c in agent.capabilities.values()]
            write(directory/'agent_policy.json', {'system_prompt': prompt, 'tools': agent.json_schema,
                'policy_version': policy_version,
                'internal_history': 'bounded chat projection' if store is not None else 'full desktop chat history',
                'provider_protocol': 'responses', 'reasoning_replay': 'complete native output of retained groups'})
            transport = SolTransport(adapter, store, directory, ledger, event_sink=progress)
            adapter.requester = transport
            width, height = Image.open(io.BytesIO(observation['screenshot'])).size
            result = agent.generate([{'type': 'image', 'value': image_url(observation['screenshot'])},
                {'type': 'text', 'value': f"Task: {task['instruction']}\nDesktop: {width}x{height} pixels. Model turn budget: 75. No separate desktop-step limit."}], task_id=name)
        write(directory/'trajectory.json', result)
        error = result['extra_records']['trajectory'].get('error')
        status = inference_status(error, transport.fatal_error)
        row.update(status=status, inference_status=status, agent_error=error, model_requests=transport.requests,
                   physical_attempts=transport.attempts, desktop_batches=len(desktop.steps),
                   fatal_api_error=transport.fatal_error, prediction=result['prediction'])
        if store is not None:
            state = store.final_state()
            row.update(model_verification=state, terminal_executed=store.desktop_episode_ended,
                       finish_receipt=store.finish_receipt,
                       claim_assurance_counts={level: sum(r['verified'] and r['level'] == level for r in state['requirements']) for level in ['M', 'P']})
            if store.desktop_episode_ended:
                row['model_stop_reason'] = store.nodes['task']['plan'].get('stop_reason')
        else:
            row['terminal_executed'] = desktop.terminal
        row['terminal_control'] = desktop.steps[-1]['command'] if desktop.terminal else None
        if native_computer:
            row['model_stop_reason'] = result['extra_records']['trajectory']['stop_reason']
        # Native grading is strictly after inference and never changes model belief.
        stage = 'evaluation'
        overrides = {}
        if full_set:
            from examples.desktop_missing_graders import task_metric_repairs
            overrides = task_metric_repairs(name, task, args.output_dir/'cache'/task['id'], directory)
            if overrides:
                row['compatibility_grader'] = next(iter(overrides.values())).grading_repair_id
        if not full_set or status in {'completed', 'turn_budget_exhausted'}:
            score = evaluate_components(env, directory, metric_overrides=overrides, strict_errors=True)
            row['compatibility_score' if overrides else 'score'] = score
            (directory/('compatibility_result.txt' if overrides else 'result.txt')).write_text(str(score))
            if name == 'libreoffice_writer/libreoffice_writer_T2':
                from examples.desktop_docx_audit import audit_writer_t2, render_saved_docx
                audit_dir = directory/'independent_audit'
                audit_dir.mkdir()
                try:
                    cache = args.output_dir/'cache'/task['id']
                    saved = cache/'Constitution_Template_With_Guidelines.docx'
                    original = next(cache.glob('*_Constitution_Template_With_Guidelines.docx'))
                    rendered = audit_dir/'saved.pdf'
                    render_saved_docx(env, saved, rendered)
                    audit = audit_writer_t2(saved, original, rendered)
                except Exception as exc:
                    audit = {'audit_version': 'writer-t2-independent-v1', 'status': 'error',
                             'passed': None, 'error': str(exc)}
                row['independent_artifact_audit'] = audit
                write(audit_dir/'result.json', audit)
    except Exception as exc:
        text = f'{type(exc).__name__}: {exc}'
        if os.environ.get('OPENAI_API_KEY'):
            text = text.replace(os.environ['OPENAI_API_KEY'], '[REDACTED]')
        row.update(status='setup_or_evaluation_error' if stage != 'inference' else 'inference_error',
                   error=text, error_stage=stage)
    finally:
        for kind, resource in [('memory', store), ('environment', env)]:
            if resource is not None:
                try:
                    resource.close()
                except Exception as exc:
                    detail = f'{type(exc).__name__}: {exc}'
                    if os.environ.get('OPENAI_API_KEY'):
                        detail = detail.replace(os.environ['OPENAI_API_KEY'], '[REDACTED]')
                    row.setdefault('cleanup_errors', []).append({'resource': kind, 'error': detail})
    row['wall_seconds'] = round(time.monotonic()-started, 3)
    row.setdefault('model_requests', transport.requests if transport else 0)
    row.setdefault('physical_attempts', transport.attempts if transport else 0)
    row.setdefault('fatal_api_error', transport.fatal_error if transport else None)
    cost_after = ledger.summary(task=str(directory))
    row['budget_delta'] = {k: cost_after[k]-cost_before[k] for k in [
        'physical_attempts', 'known_usage_cost_upper_usd', 'unknown_usage_attempts',
        'inflight_reservations', 'cost_exposure_upper_usd', 'input_tokens_known', 'output_tokens_known']}
    write(directory/'summary.json', row)
    return row


def metrics(rows, planned=len(TASKS)):
    valid = [r for r in rows if r['status'] in {'completed', 'turn_budget_exhausted'} and r['score'] is not None]
    return {'processed': len(rows), 'planned': planned, 'valid_native_tasks': len(valid),
            'passed': sum(r['score'] == 1 for r in valid),
            'success_rate': sum(r['score'] == 1 for r in valid)/len(valid) if valid else None,
            'infrastructure_or_api_errors': sum(r['status'] in {'api_error', 'inference_error', 'setup_or_evaluation_error'} for r in rows),
            'api_error_tasks': sum(r.get('inference_status', r['status']) == 'api_error' for r in rows),
            'unprocessed': planned-len(rows),
            'cost_truncated': sum(r['status'] == 'cost_budget_exhausted' for r in rows)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prepared', type=Path, required=True)
    parser.add_argument('--osworld-repo', type=Path, required=True)
    parser.add_argument('--vm', type=Path, required=True)
    parser.add_argument('--output-dir', type=Path, required=True)
    parser.add_argument('--analysis-dir', type=Path, required=True)
    parser.add_argument('--max-cost-usd', type=float, default=100)
    parser.add_argument('--control-reference', type=Path,
                        help='Run the plain desktop control, matching this finished v7.1 run within the combined cap')
    parser.add_argument('--task', action='append', choices=[*TASKS, 'libreoffice_writer/libreoffice_writer_T2'], help='Select a development task by ID')
    parser.add_argument('--memory-version', choices=MEMORY_PROTOCOLS, default='v7.1')
    parser.add_argument('--experience-version', '--policy-version', dest='policy_version', choices=POLICIES, default='baseline')
    parser.add_argument('--budget-ledger', type=Path, help='Share this ledger across arms with the same cost cap')
    parser.add_argument('--preflight-only', action='store_true', help='Offline checks only; no VM or model request')
    args = parser.parse_args()
    if not 0 < args.max_cost_usd <= 100:
        parser.error('This authorized pilot has a hard maximum of $100')
    if args.control_reference is not None and (args.task or args.memory_version != 'v7.1'
                                               or args.policy_version != 'baseline' or args.budget_ledger):
        parser.error('A matching plain desktop control uses the entire original v7.1 task list')
    args.memory_protocol = MEMORY_PROTOCOLS[args.memory_version]
    args.selected_tasks = list(dict.fromkeys(args.task)) if args.task else TASKS
    args.osworld_repo, args.vm = args.osworld_repo.resolve(), args.vm.resolve()
    tasks, repairs, assets = preflight(args.prepared, args.osworld_repo, args.selected_tasks)
    cost_limit = Decimal(str(args.max_cost_usd))
    prior_cost = Decimal(0)
    if args.control_reference is not None:
        args.control_reference = args.control_reference.resolve()
        reference = json.loads((args.control_reference/'summary.json').read_text())
        progress = json.loads((args.control_reference/'progress.json').read_text())
        if (progress['state'] != 'finished' or reference['settings'] != SETTINGS
                or reference['protocol'] != protocol.StructuredMemory.PROTOCOL_VERSION
                or reference['planned_tasks'] != TASKS or reference['input_assets'] != assets):
            parser.error('Control reference must be a finished matching v7.1 pilot')
        for name, task in tasks.items():
            original = json.loads((args.control_reference/'prepared_tasks'/(name+'.json')).read_text())
            if original != {'task': task, 'setup_repairs': repairs[name]}:
                parser.error('Control setup differs from the reference for '+name)
        prior_budget = json.loads((args.control_reference/'budget.json').read_text())
        prior_cost = Decimal(sum(row['exposure_nanos'] for row in prior_budget['attempts']))/NANOS
        cost_limit -= prior_cost
        if cost_limit < Decimal(ATTEMPT_RESERVATION)/NANOS:
            parser.error('Combined budget cannot cover another conservative request reservation')
    if not args.vm.is_file():
        parser.error('VM image is missing')
    if args.preflight_only:
        write(args.analysis_dir/'preflight.json', {'state': 'passed', 'settings': SETTINGS,
              'memory_version': args.memory_version, 'policy_version': args.policy_version,
              'tasks': list(tasks), 'task_definitions': tasks, 'assets': assets, 'setup_repairs': repairs,
              'native_graders_unchanged': True, 'inference_requests': 0,
              'runtime_devices_and_network_require_host_approval': True})
        print(f'Offline preflight passed for {len(tasks)} tasks and {len(assets)} cached inputs.')
        return 0
    if not os.environ.get('OPENAI_API_KEY'):
        parser.error('Set OPENAI_API_KEY in the process environment')
    args.output_dir = args.output_dir.resolve()
    args.output_dir.mkdir(parents=True, exist_ok=False)
    sys.path.insert(0, str(args.osworld_repo))
    logging.basicConfig(filename=str(args.output_dir/'environment.log'), level=logging.INFO)
    receipts = sorted(args.analysis_dir.glob('*.integrity-before.json'))
    preserved = [verify_previous(p) for p in receipts]
    for name, task in tasks.items():
        cache = args.output_dir/'cache'/task['id']
        cache.mkdir(parents=True)
        for asset in asset_references(task):
            source = args.prepared/'cache'/task['id']/asset['cache_name']
            shutil.copyfile(source, cache/asset['cache_name'])
        write(args.output_dir/'prepared_tasks'/(name+'.json'), {'task': task, 'setup_repairs': repairs[name]})
    snapshot = args.output_dir/'source_snapshot'
    snapshot.mkdir()
    for path in Path(__file__).parent.glob('desktop_*.py'):
        shutil.copyfile(path, snapshot/path.name)
    for path in [Path(__file__).with_name('osworld.py'), Path(__file__).with_name('osexpert.py')]:
        shutil.copyfile(path, snapshot/path.name)
    package = Path(__file__).resolve().parents[1]/'openvlharness'
    shutil.copyfile(package/'agent/agent.py', snapshot/'core_agent.py')
    shutil.copyfile(package/'services/models.py', snapshot/'core_models.py')
    shutil.copyfile(package/'services/model_registry.yaml', snapshot/'model_registry.yaml')
    control = args.control_reference is not None
    report = {'settings': SETTINGS, 'protocol': 'plain-desktop-control' if control else args.memory_protocol.StructuredMemory.PROTOCOL_VERSION,
              'memory_version': args.memory_version, 'policy_version': args.policy_version,
              'policy_source_turns': POLICIES[args.policy_version]['source_turns'],
              'policy_prompt_sha256': hashlib.sha256(POLICIES[args.policy_version]['prompt'].encode()).hexdigest(),
              'context_bounds': None if control else BOUNDS, 'planned_tasks': args.selected_tasks, 'tasks': [], 'input_assets': assets,
              'prior_integrity_before': preserved,
              'source_sha256': {p.name: sha(p) for p in snapshot.iterdir()},
              'budget_limit_usd': float(cost_limit), 'development_pilot_not_heldout': True,
              'native_grader_changed': False, 'auxiliary_model': None, 'host': socket.gethostname(),
              'started_at_epoch': time.time()}
    if control:
        report.update(control_reference=str(args.control_reference), reference_exposure_usd=float(prior_cost),
                      combined_budget_limit_usd=args.max_cost_usd)
    write(args.output_dir/'manifest.json', report)
    ledger_path = args.budget_ledger.resolve() if args.budget_ledger else args.output_dir/'budget.json'
    ledger = BudgetLedger(ledger_path, limit_usd=cost_limit)
    started = time.monotonic()
    planned = len(tasks)
    write(args.output_dir/'progress.json', {'state': 'running', 'planned': planned, 'processed': 0, 'budget': ledger.summary()})
    for name, task in tasks.items():
        if ledger.summary()['unreserved_remaining_usd'] < ATTEMPT_RESERVATION/NANOS:
            report['stop_reason'] = 'hard_cost_limit'
            break
        row = run_case(name, task, args, ledger, len(report['tasks']), policy_version=args.policy_version)
        report['tasks'].append(row)
        report.update(metrics=metrics(report['tasks'], planned), budget=ledger.summary(), wall_seconds=time.monotonic()-started)
        write(args.output_dir/'summary.json', report)
        if row['fatal_api_error'] or row['status'] == 'cost_budget_exhausted':
            report['stop_reason'] = 'api_access_or_quota_error' if row['fatal_api_error'] else 'hard_cost_limit'
            break
    report.update(metrics=metrics(report['tasks'], planned), budget=ledger.summary(), wall_seconds=time.monotonic()-started,
                  prior_integrity_after=[verify_previous(p) for p in receipts])
    write(args.output_dir/'summary.json', report)
    write(args.output_dir/'progress.json', {'state': 'finished', 'metrics': report['metrics'],
          'budget': report['budget'], 'wall_seconds': report['wall_seconds'], 'stop_reason': report.get('stop_reason', 'planned_tasks_finished')})
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
