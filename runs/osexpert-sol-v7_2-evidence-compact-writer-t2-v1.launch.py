"""Run the Writer T2 compact context retest under the cumulative Sol cap."""
from decimal import Decimal
import getpass
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time


RUNS = Path(__file__).resolve().parent
PROJECT = RUNS.parent
NATIVE = Path('/xuanwu-tank/center/dannie/projects/26summer/projects/self-evolving-agents/harness-repro/benchmarks/OSWorld')
OUTPUT = RUNS/'osexpert-sol-v7_2-evidence-compact-writer-t2-v1'
ANALYSIS = RUNS/'osexpert-sol-v7_2-evidence-compact-writer-t2-analysis-v1'
VIEWS = RUNS/'osexpert-sol-v7_2-evidence-views-writer-t2-v1'
EVIDENCE = RUNS/'osexpert-sol-v7_2-evidence-writer-t2-v1'
NAVIGATION = RUNS/'osexpert-sol-v7_2-nav-writer-t2-v1'
REFERENCE = RUNS/'osexpert-sol-v7_1-pilot-v1'
REFERENCE_ANALYSIS = RUNS/'osexpert-sol-v7_1-pilot-analysis-v1'
FULL = RUNS/'osexpert-sol-full-v1'
TASK = 'libreoffice_writer/libreoffice_writer_T2'


def read(path):
    return json.loads(path.read_text())


def main():
    log = OUTPUT.with_suffix('.log')
    job_path = OUTPUT.with_suffix('.job.json')
    if any(path.exists() for path in (OUTPUT, log, job_path)):
        raise RuntimeError('Existing Writer T2 retest found')
    if not Path('/dev/kvm').exists():
        raise RuntimeError('The original CPU/KVM runtime is required')
    subprocess.run(['docker', 'info', '--format', '{{.ServerVersion}}'], check=True, timeout=20)
    runtime = read(REFERENCE_ANALYSIS/'runtime_environment.json')
    for name, checksum in runtime['native_sources_sha256'].items():
        if hashlib.sha256((NATIVE/name).read_bytes()).hexdigest() != checksum:
            raise RuntimeError('Native runtime differs from the reference: '+name)
    nanos_used = 0
    for root in (REFERENCE, RUNS/'osexpert-sol-plain-control-v1', RUNS/'osexpert-sol-v7_2-calc-t4-v1', FULL, NAVIGATION, EVIDENCE, VIEWS):
        if read(root/'progress.json')['state'] != 'finished':
            raise RuntimeError('Prior Sol run is active')
        nanos_used += sum(row['exposure_nanos'] for row in read(root/'budget.json')['attempts'])
    remaining = Decimal(100_000_000_000-nanos_used)/1_000_000_000
    ANALYSIS.mkdir(exist_ok=True)
    command = [str(NATIVE/'.venv/bin/python'), '-u', '-m', 'examples.desktop_sol_pilot',
               '--prepared', str(PROJECT/'benchmarks/osexpert-long-horizon'),
               '--osworld-repo', str(NATIVE), '--vm', str(NATIVE/'docker_vm_data/Ubuntu.qcow2'),
               '--output-dir', str(OUTPUT), '--analysis-dir', str(ANALYSIS),
               '--task', TASK, '--memory-version', 'v7.2-evidence-compact', '--max-cost-usd', str(remaining)]
    env = {name: value for name, value in os.environ.items()
           if name not in {'OPENAI_API_KEY', 'FLASHFLAME_API_KEY'}}
    env.update(PYTHONDONTWRITEBYTECODE='1', PYTHONPATH=str(PROJECT/'OpenVLHarness')+':/tmp/vlm-osworld-deps')
    subprocess.run(command+['--preflight-only'], cwd=PROJECT/'OpenVLHarness', env=env, check=True, timeout=120)
    preflight = read(ANALYSIS/'preflight.json')
    previous = read(FULL/'manifest.json')
    original = read(FULL/'prepared_tasks'/(TASK+'.json'))
    if (preflight['settings'] != {**previous['settings'], 'maximum_parallel_tasks': 1}
            or preflight['task_definitions'][TASK] != original['task']
            or preflight['setup_repairs'][TASK] != original['setup_repairs']
            or preflight['assets'] != [asset for asset in previous['input_assets'] if asset['task'] == TASK]):
        raise RuntimeError('Writer T2 preflight differs from the reference')
    nav = read(NAVIGATION/'manifest.json')
    if (preflight['settings'] != nav['settings'] or preflight['assets'] != nav['input_assets']
            or original != read(NAVIGATION/'prepared_tasks'/(TASK+'.json'))):
        raise RuntimeError('Writer T2 preflight differs from the navigation retest')
    evidence = read(EVIDENCE/'manifest.json')
    if (preflight['settings'] != evidence['settings'] or preflight['assets'] != evidence['input_assets']
            or original != read(EVIDENCE/'prepared_tasks'/(TASK+'.json'))):
        raise RuntimeError('Writer T2 preflight differs from the evidence retest')
    views = read(VIEWS/'manifest.json')
    if (preflight['settings'] != views['settings'] or preflight['assets'] != views['input_assets']
            or original != read(VIEWS/'prepared_tasks'/(TASK+'.json'))):
        raise RuntimeError('Writer T2 preflight differs from the verified navigation retest')
    key = getpass.getpass('Previously supplied OpenAI project key (hidden): ')
    access = json.loads((REFERENCE_ANALYSIS/'model_access_history.jsonl').read_text().splitlines()[-1])
    if hashlib.sha256(key.encode()).hexdigest() != access['credential_fingerprint']:
        raise RuntimeError('Credential does not match the original pilot project')
    env['OPENAI_API_KEY'] = key
    with log.open('xb') as stream:
        child = subprocess.Popen(command, cwd=PROJECT/'OpenVLHarness', env=env, stdin=subprocess.DEVNULL,
                                 stdout=stream, stderr=subprocess.STDOUT, start_new_session=True)
    job = {'pid': child.pid, 'launched_at': time.time(), 'command': command, 'uses_local_gpu': False,
           'prior_exposure_usd': nanos_used/1_000_000_000, 'combined_budget_limit_usd': 100}
    job_path.write_text(json.dumps(job, indent=2))
    print(json.dumps({'event': 'writer_t2_evidence_compact_retest_launched', **job}), flush=True)


if __name__ == '__main__':
    main()
