"""Launch the 60-case Sol comparison with one cumulative cost cap."""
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
OUTPUT = RUNS/'osexpert-sol-full-v1'
REFERENCE = RUNS/'osexpert-sol-v7_1-pilot-v1'
REFERENCE_ANALYSIS = RUNS/'osexpert-sol-v7_1-pilot-analysis-v1'


def read(path):
    return json.loads(path.read_text())


def main():
    recover_unicode = sys.argv[1:] == ['--recover-unicode']
    resume = sys.argv[1:] == ['--resume'] or recover_unicode
    log = OUTPUT.with_suffix('.unicode-recovery.log' if recover_unicode else '.resume.log' if resume else '.log')
    job_path = OUTPUT.with_suffix('.job.json')
    old_job = read(job_path) if resume else None
    if log.exists() or (not resume and (OUTPUT.exists() or job_path.exists())):
        raise RuntimeError('Existing full run found')
    receipt = 'unicode_recovery.json' if recover_unicode else 'resume.json'
    if resume and (OUTPUT/receipt).exists():
        raise RuntimeError('The full run has already been resumed')
    if not Path('/dev/kvm').exists():
        raise RuntimeError('The original CPU/KVM runtime is required')
    subprocess.run(['docker', 'info', '--format', '{{.ServerVersion}}'], check=True, timeout=20)
    runtime = read(REFERENCE_ANALYSIS/'runtime_environment.json')
    for name, checksum in runtime['native_sources_sha256'].items():
        if hashlib.sha256((NATIVE/name).read_bytes()).hexdigest() != checksum:
            raise RuntimeError('Native runtime differs from the reference: '+name)
    nanos_used = 0
    for root in (REFERENCE, RUNS/'osexpert-sol-plain-control-v1', RUNS/'osexpert-sol-v7_2-calc-t4-v1'):
        if read(root/'progress.json')['state'] != 'finished':
            raise RuntimeError('Prior Sol run is active')
        nanos_used += sum(row['exposure_nanos'] for row in read(root/'budget.json')['attempts'])
    command = [str(NATIVE/'.venv/bin/python'), '-u', '-m', 'examples.desktop_sol_full_eval',
               '--prepared', str(PROJECT/'benchmarks/osexpert-long-horizon'),
               '--osworld-repo', str(NATIVE), '--vm', str(NATIVE/'docker_vm_data/Ubuntu.qcow2'),
               '--output-dir', str(OUTPUT), '--prior-exposure-nanos', str(nanos_used)]
    env = {name: value for name, value in os.environ.items()
           if name not in {'OPENAI_API_KEY', 'FLASHFLAME_API_KEY'}}
    env.update(PYTHONDONTWRITEBYTECODE='1', PYTHONPATH=str(PROJECT/'OpenVLHarness')+':/tmp/vlm-osworld-deps')
    subprocess.run(command+['--preflight-only'], cwd=PROJECT/'OpenVLHarness', env=env, check=True, timeout=120)
    key = getpass.getpass('Previously supplied OpenAI project key (hidden): ')
    access = json.loads((REFERENCE_ANALYSIS/'model_access_history.jsonl').read_text().splitlines()[-1])
    if hashlib.sha256(key.encode()).hexdigest() != access['credential_fingerprint']:
        raise RuntimeError('Credential does not match the original pilot project')
    if resume:
        pid = old_job['pid']
        cmdline = Path(f'/proc/{pid}/cmdline')
        expected_root = os.fsencode(OUTPUT)
        print('Waiting for the original workers to finish their active cases.', flush=True)
        while cmdline.exists():
            try:
                argv = cmdline.read_bytes().split(b'\0')
            except FileNotFoundError:
                break
            if b'examples.desktop_sol_full_eval' not in argv or expected_root not in argv:
                break
            time.sleep(5)
        old_receipt = OUTPUT/('job_before_unicode_recovery.json' if recover_unicode else 'initial_job.json')
        old_receipt.write_text(json.dumps(old_job, indent=2))
        command.append('--recover-unicode' if recover_unicode else '--resume')
    env['OPENAI_API_KEY'] = key
    with log.open('xb') as stream:
        child = subprocess.Popen(command, cwd=PROJECT/'OpenVLHarness', env=env, stdin=subprocess.DEVNULL,
                                 stdout=stream, stderr=subprocess.STDOUT, start_new_session=True)
    job = {'pid': child.pid, 'launched_at': time.time(), 'command': command, 'uses_local_gpu': False,
           'prior_exposure_usd': nanos_used/1_000_000_000, 'combined_budget_limit_usd': 100, 'resumed': resume}
    job_path.write_text(json.dumps(job, indent=2))
    print(json.dumps({'event': 'full_comparison_launched', **job}), flush=True)


if __name__ == '__main__':
    main()
