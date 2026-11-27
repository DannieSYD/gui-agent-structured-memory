"""Launch the matched plain desktop Sol control on the original CPU/KVM host."""
import getpass
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import time


RUNS = Path(__file__).resolve().parent
PROJECT = RUNS.parent
NATIVE = Path('/xuanwu-tank/center/dannie/projects/26summer/projects/self-evolving-agents/harness-repro/benchmarks/OSWorld')
OUTPUT = RUNS/'osexpert-sol-plain-control-v1'
ANALYSIS = RUNS/'osexpert-sol-plain-control-analysis-v1'
REFERENCE = RUNS/'osexpert-sol-v7_1-pilot-v1'
REFERENCE_ANALYSIS = RUNS/'osexpert-sol-v7_1-pilot-analysis-v1'


def main():
    log = OUTPUT.with_suffix('.log')
    job_path = OUTPUT.with_suffix('.job.json')
    if any(path.exists() for path in (OUTPUT, log, job_path)):
        raise RuntimeError('Existing control run found')
    if socket.gethostname() != 'scai6' or not Path('/dev/kvm').exists():
        raise RuntimeError('The original scai6 CPU/KVM runtime is required')
    subprocess.run(['docker', 'info', '--format', '{{.ServerVersion}}'], check=True, timeout=20)
    reference_environment = json.loads((REFERENCE_ANALYSIS/'runtime_environment.json').read_text())
    for name, checksum in reference_environment['native_sources_sha256'].items():
        if hashlib.sha256((NATIVE/name).read_bytes()).hexdigest() != checksum:
            raise RuntimeError('Native runtime differs from the reference: '+name)
    ANALYSIS.mkdir(exist_ok=True)
    shutil.copyfile(REFERENCE_ANALYSIS/'new_raw_integrity_after.json', ANALYSIS/'reference.integrity-before.json')
    command = [str(NATIVE/'.venv/bin/python'), '-u', '-m', 'examples.desktop_sol_pilot',
               '--prepared', str(PROJECT/'benchmarks/osexpert-long-horizon'),
               '--osworld-repo', str(NATIVE), '--vm', str(NATIVE/'docker_vm_data/Ubuntu.qcow2'),
               '--output-dir', str(OUTPUT), '--analysis-dir', str(ANALYSIS),
               '--control-reference', str(REFERENCE), '--max-cost-usd', '100']
    env = {name: value for name, value in os.environ.items()
           if name not in {'OPENAI_API_KEY', 'FLASHFLAME_API_KEY'}}
    env.update(PYTHONDONTWRITEBYTECODE='1', PYTHONPATH=str(PROJECT/'OpenVLHarness')+':/tmp/vlm-osworld-deps')
    subprocess.run(command+['--preflight-only'], cwd=PROJECT/'OpenVLHarness', env=env, check=True, timeout=120)
    key = getpass.getpass('Previously supplied OpenAI project key (hidden): ')
    access = json.loads((REFERENCE_ANALYSIS/'model_access_history.jsonl').read_text().splitlines()[-1])
    if hashlib.sha256(key.encode()).hexdigest() != access['credential_fingerprint']:
        raise RuntimeError('Credential does not match the original pilot project')
    env['OPENAI_API_KEY'] = key
    with log.open('xb') as stream:
        child = subprocess.Popen(command, cwd=PROJECT/'OpenVLHarness', env=env, stdin=subprocess.DEVNULL,
                                 stdout=stream, stderr=subprocess.STDOUT, start_new_session=True)
    job = {'pid': child.pid, 'launched_at': time.time(), 'command': command, 'uses_local_gpu': False,
           'model': 'gpt-6.1-sol', 'combined_budget_limit_usd': 100, 'max_primary_requests_per_task': 75}
    job_path.write_text(json.dumps(job, indent=2))
    print(json.dumps({'event': 'plain_control_launched', **job}), flush=True)


if __name__ == '__main__':
    main()
