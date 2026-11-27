"""Preflight and start the four Writer T2 development arms under one Sol ledger."""
from decimal import Decimal
import getpass
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time


RUNS = Path(__file__).resolve().parent
PROJECT = RUNS.parent
NATIVE = Path('/xuanwu-tank/center/dannie/projects/26summer/projects/self-evolving-agents/harness-repro/benchmarks/OSWorld')
OUTPUT = RUNS/'osexpert-sol-writer-t2-factorial-v1'
PILOT = RUNS/'osexpert-sol-v7_1-pilot-analysis-v1'
FULL = RUNS/'osexpert-sol-full-v1'
TASK = 'libreoffice_writer/libreoffice_writer_T2'
HARNESSES = ('v7.2-evidence-views', 'v7.2-evidence-compact-projection')
POLICIES = ('baseline', 'writer-footer-v1')
NANOS = 1_000_000_000


def read(path):
    return json.loads(path.read_text())


def main():
    if sys.argv[1:] not in ([], ['--preflight-only']):
        raise SystemExit('Use --preflight-only or run with no arguments to launch.')
    preflight_only = sys.argv[1:] == ['--preflight-only']
    if not preflight_only and (OUTPUT.exists() or not Path('/dev/kvm').exists()):
        raise RuntimeError('Live evaluation requires a fresh output path and CPU/KVM access')
    if not preflight_only:
        subprocess.run(['docker', 'info', '--format', '{{.ServerVersion}}'], check=True, timeout=20)
    runtime = read(PILOT/'runtime_environment.json')
    for name, checksum in runtime['native_sources_sha256'].items():
        if hashlib.sha256((NATIVE/name).read_bytes()).hexdigest() != checksum:
            raise RuntimeError('Native runtime differs from the reference: '+name)
    ledgers = sorted(RUNS.glob('osexpert-sol-*/budget.json'))
    used = 0
    for path in ledgers:
        attempts = read(path)['attempts']
        if attempts and read(path.parent/'progress.json')['state'] != 'finished':
            raise RuntimeError('Prior Sol run is active: '+path.parent.name)
        used += sum(row['exposure_nanos'] for row in attempts)
    cap = Decimal(100*NANOS-used)/NANOS
    if cap < Decimal('21.6'):
        raise RuntimeError('The cumulative cap cannot reserve one request per arm')

    env = os.environ.copy()
    existing_key = env.pop('OPENAI_API_KEY', '')
    env.pop('FLASHFLAME_API_KEY', None)
    env.update(PYTHONDONTWRITEBYTECODE='1', PYTHONPATH=str(PROJECT/'OpenVLHarness')+':/tmp/vlm-osworld-deps')
    full = read(FULL/'manifest.json')
    original = read(FULL/'prepared_tasks'/(TASK+'.json'))
    analysis = OUTPUT.with_name(OUTPUT.name+'-analysis')
    commands = {}
    for h, harness in enumerate(HARNESSES):
        for p, policy in enumerate(POLICIES):
            arm = f'H{h}P{p}'
            command = [str(NATIVE/'.venv/bin/python'), '-u', '-m', 'examples.desktop_sol_pilot',
                       '--prepared', str(PROJECT/'benchmarks/osexpert-long-horizon'),
                       '--osworld-repo', str(NATIVE), '--vm', str(NATIVE/'docker_vm_data/Ubuntu.qcow2'),
                       '--output-dir', str(OUTPUT/arm), '--analysis-dir', str(analysis/arm),
                       '--task', TASK, '--memory-version', harness, '--policy-version', policy,
                       '--max-cost-usd', str(cap), '--budget-ledger', str(OUTPUT/'budget.json')]
            subprocess.run(command+['--preflight-only'], cwd=PROJECT/'OpenVLHarness', env=env, check=True, timeout=120)
            report = read(analysis/arm/'preflight.json')
            if (report['settings'] != {**full['settings'], 'maximum_parallel_tasks': 1}
                    or report['task_definitions'][TASK] != original['task']
                    or report['setup_repairs'][TASK] != original['setup_repairs']
                    or report['assets'] != [row for row in full['input_assets'] if row['task'] == TASK]):
                raise RuntimeError('Writer T2 preflight differs from the original: '+arm)
            commands[arm] = command
    if preflight_only:
        return

    key = existing_key or getpass.getpass('Previously supplied OpenAI project key (hidden): ')
    access = json.loads((PILOT/'model_access_history.jsonl').read_text().splitlines()[-1])
    if hashlib.sha256(key.encode()).hexdigest() != access['credential_fingerprint']:
        raise RuntimeError('Credential does not match the original pilot project')
    env['OPENAI_API_KEY'] = key
    OUTPUT.mkdir()
    job = {'launched_at': time.time(), 'uses_local_gpu': False, 'parallel_arms': 4,
           'prior_exposure_usd': used/NANOS, 'combined_budget_limit_usd': 100, 'arms': {}}
    for arm, command in commands.items():
        with (OUTPUT/(arm+'.log')).open('xb') as stream:
            child = subprocess.Popen(command, cwd=PROJECT/'OpenVLHarness', env=env, stdin=subprocess.DEVNULL,
                                     stdout=stream, stderr=subprocess.STDOUT, start_new_session=True)
        job['arms'][arm] = {'pid': child.pid, 'command': command}
        (OUTPUT/'job.json').write_text(json.dumps(job, indent=2)+'\n')
        print(f'{arm} launched (PID {child.pid})', flush=True)


if __name__ == '__main__':
    main()
