"""Launch the authorized 12-rollout development repair retest."""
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
OUTPUT = RUNS/'osexpert-sol-harness-repair-v3'
ANALYSIS = OUTPUT.with_name(OUTPUT.name+'-analysis')
REFERENCE = RUNS/'osexpert-sol-v7_1-pilot-analysis-v1'


def read(path):
    return json.loads(path.read_text())


def main():
    preflight_only = sys.argv[1:] == ['--preflight-only']
    if sys.argv[1:] not in ([], ['--preflight-only']):
        raise SystemExit('Use --preflight-only or no arguments')
    if OUTPUT.exists():
        raise RuntimeError('Existing reliability run must be preserved')
    for name, checksum in read(REFERENCE/'runtime_environment.json')['native_sources_sha256'].items():
        if hashlib.sha256((NATIVE/name).read_bytes()).hexdigest() != checksum:
            raise RuntimeError('Native runtime differs from the reference: '+name)
    used = 0
    for path in RUNS.glob('osexpert-sol-*/budget.json'):
        attempts = read(path)['attempts']
        if attempts and read(path.parent/'progress.json')['state'] not in {'finished', 'stopped'}:
            raise RuntimeError('Prior Sol run is active: '+path.parent.name)
        if any(row['state'] == 'reserved' for row in attempts):
            raise RuntimeError('A prior request is still in flight')
        used += sum(row['exposure_nanos'] for row in attempts)
    env = os.environ.copy()
    key = env.pop('OPENAI_API_KEY', '')
    env.pop('FLASHFLAME_API_KEY', None)
    env.update(PYTHONDONTWRITEBYTECODE='1', PYTHONPATH=str(PROJECT/'OpenVLHarness')+':/tmp/vlm-osworld-deps')
    command = [str(NATIVE/'.venv/bin/python'), '-u', '-m', 'examples.desktop_harness_reliability',
               '--prepared', str(PROJECT/'benchmarks/osexpert-long-horizon'), '--osworld-repo', str(NATIVE),
               '--vm', str(NATIVE/'docker_vm_data/Ubuntu.qcow2'), '--output-dir', str(OUTPUT),
               '--prior-exposure-nanos', str(used), '--repeats', '3', '--workers', '2',
               '--task', 'libreoffice_calc/libreoffice_calc_T3', '--task', 'libreoffice_writer/libreoffice_writer_T4',
               '--new-memory-version', 'v7.2-compact-repair-calc', '--new-experience-version', 'desktop-precision-v2',
               '--development-retest']
    result = subprocess.run(command+['--preflight-only'], cwd=PROJECT/'OpenVLHarness', env=env,
                            check=True, timeout=120, capture_output=True, text=True)
    report = json.loads(result.stdout)
    for name, task in report['tasks'].items():
        old = read(RUNS/'osexpert-sol-full-v1/prepared_tasks'/(name+'.json'))
        if old != {'task': task, 'setup_repairs': report['setup_repairs'][name]}:
            raise RuntimeError('Task differs from original baseline: '+name)
    ANALYSIS.mkdir(exist_ok=True)
    (ANALYSIS/'preflight.json').write_text(json.dumps(report,indent=2)+'\n')
    previous = read(RUNS/'osexpert-sol-harness-reliability-v1-analysis/comparison.json')
    for name in ['desktop_docx_audit.py', 'desktop_transfer_audit.py']:
        current = PROJECT/'OpenVLHarness/examples'/name
        expected = previous['independent_audit_protocol']['source_sha256'][name]
        if hashlib.sha256(current.read_bytes()).hexdigest() != expected:
            raise RuntimeError('Independent artifact checks changed: '+name)
    print('Preflight passed: 2 development tasks, 3 repeats, 2 frozen harnesses, unchanged independent checks.', flush=True)
    smoke = read(ANALYSIS/'calc_navigation_smoke.json')
    if len(smoke) != 9 or not all(row['observed'] == row['expected'] for row in smoke):
        raise RuntimeError('Calc navigation observer did not pass the live offline probe')
    if preflight_only:
        return
    if not Path('/dev/kvm').exists():
        raise RuntimeError('CPU/KVM runtime access is required')
    subprocess.run(['docker','info','--format','{{.ServerVersion}}'],check=True,timeout=20)
    key = key or getpass.getpass('Previously supplied OpenAI project key (hidden): ')
    fingerprint = json.loads((REFERENCE/'model_access_history.jsonl').read_text().splitlines()[-1])['credential_fingerprint']
    if hashlib.sha256(key.encode()).hexdigest() != fingerprint:
        raise RuntimeError('Credential differs from the authorized OpenAI project')
    env['OPENAI_API_KEY'] = key
    with OUTPUT.with_suffix('.log').open('xb') as log:
        child = subprocess.Popen(command,cwd=PROJECT/'OpenVLHarness',env=env,stdin=subprocess.DEVNULL,
                                 stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
    job = {'pid':child.pid,'launched_at':time.time(),'command':command,'uses_local_gpu':False,
           'prior_exposure_usd':used/1e9,'combined_budget_limit_usd':100}
    OUTPUT.with_suffix('.job.json').write_text(json.dumps(job,indent=2)+'\n')
    print(json.dumps(job),flush=True)


if __name__ == '__main__':
    main()
