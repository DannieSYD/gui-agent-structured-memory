"""Resume the user-authorized, capped Sol pilot; credentials stay in memory.

--check-only reads model metadata. --start additionally verifies host readiness
and starts the fixed five-task pilot, without any model/setting substitutions.
"""
import argparse
import fcntl
import getpass
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time

import requests


PROJECT = Path('/xuanwu-tank/center/dannie/projects/vlm-flywheel')
NATIVE = Path('/xuanwu-tank/center/dannie/projects/26summer/projects/self-evolving-agents/harness-repro/benchmarks/OSWorld')
ANALYSIS = Path(__file__).resolve().parent
OUTPUT = PROJECT/'runs/osexpert-sol-v7_1-pilot-v1'
FINGERPRINT = 'bef251a0b8e6d94a2cd721bf50addd495c84c302ffa9207b6e29de68bc079679'


def record_access(key):
    row = {'kind': 'read_only_model_access_check', 'model': 'gpt-6.1-sol',
           'time': time.time(), 'credential_fingerprint': FINGERPRINT, 'inference_requests': 0}
    try:
        response = requests.get('https://api.openai.com/v1/models/gpt-6.1-sol',
            headers={'Authorization': 'Bearer '+key}, timeout=20, allow_redirects=False)
        row.update(status=response.status_code, request_id=response.headers.get('x-request-id'))
        body = response.json()
        row['model_id'] = body.get('id')
        row['accessible'] = response.status_code == 200 and row['model_id'] == 'gpt-6.1-sol'
        if not row['accessible']:
            row['error'] = str(body.get('error')).replace(key, '[REDACTED]')
    except (requests.RequestException, ValueError) as exc:
        row.update(accessible=False, network_error=str(exc).replace(key, '[REDACTED]'))
    with (ANALYSIS/'model_access_history.jsonl').open('a') as stream:
        stream.write(json.dumps(row)+'\n')
    print(json.dumps(row), flush=True)
    return row['accessible']


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument('--check-only', action='store_true')
    choice.add_argument('--start', action='store_true')
    args = parser.parse_args()
    with (ANALYSIS/'launch.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.start:
            if OUTPUT.exists() or OUTPUT.with_suffix('.job.json').exists() or OUTPUT.with_suffix('.log').exists():
                raise RuntimeError('Existing pilot artifacts found; inspect them instead of restarting')
            if socket.gethostname() != 'scai6':
                raise RuntimeError('This pilot is prepared for scai6')
            validation = json.loads((ANALYSIS/'validation.json').read_text())
            for name, checksum in validation['source_sha256'].items():
                if hashlib.sha256((PROJECT/name).read_bytes()).hexdigest() != checksum:
                    raise RuntimeError('Validated source changed: '+name)
        key = getpass.getpass('Previously supplied OpenAI project key (hidden): ')
        if hashlib.sha256(key.encode()).hexdigest() != FINGERPRINT:
            raise RuntimeError('Credential does not match the authorized project')
        if not record_access(key):
            return 2
        if args.check_only:
            return 0
        # The Docker daemon opens the passed-through device. The host user's
        # direct read/write permission is not the provider's access check.
        if not Path('/dev/kvm').exists():
            raise RuntimeError('Host KVM device is required; no slow emulation fallback')
        docker = subprocess.run(['docker', 'info', '--format', '{{.ServerVersion}}'],
                                capture_output=True, text=True, timeout=20)
        if docker.returncode:
            raise RuntimeError('Host Docker daemon is unavailable')
        env = dict(os.environ)
        env.update(PYTHONDONTWRITEBYTECODE='1',
                   PYTHONPATH=str(PROJECT/'OpenVLHarness')+':/tmp/vlm-osworld-deps',
                   TIKTOKEN_CACHE_DIR='/tmp/vlm-tokenizer-cache')
        command = [str(NATIVE/'.venv/bin/python'), '-u', '-m', 'examples.desktop_sol_pilot',
            '--prepared', str(PROJECT/'benchmarks/osexpert-long-horizon'),
            '--osworld-repo', str(NATIVE), '--vm', str(NATIVE/'docker_vm_data/Ubuntu.qcow2'),
            '--output-dir', str(OUTPUT), '--analysis-dir', str(ANALYSIS), '--max-cost-usd', '100']
        # No credential is passed to this offline readiness check.
        check_env = {k: v for k, v in env.items() if k not in {'OPENAI_API_KEY', 'FLASHFLAME_API_KEY'}}
        check = subprocess.run(command+['--preflight-only'], cwd=PROJECT/'OpenVLHarness',
                               env=check_env, capture_output=True, text=True, timeout=120)
        if check.returncode:
            (ANALYSIS/'host_preflight_error.txt').write_text((check.stdout+check.stderr).replace(key, '[REDACTED]'))
            raise RuntimeError('Host Python/preflight is unavailable; see host_preflight_error.txt')
        env['OPENAI_API_KEY'] = key
        with OUTPUT.with_suffix('.log').open('xb') as stream:
            child = subprocess.Popen(command, cwd=PROJECT/'OpenVLHarness', env=env,
                stdin=subprocess.DEVNULL, stdout=stream, stderr=subprocess.STDOUT, start_new_session=True)
        job = {'pid': child.pid, 'launched_at': time.time(), 'command': command,
               'output_dir': str(OUTPUT), 'uses_local_gpu': False, 'model': 'gpt-6.1-sol',
               'max_cost_usd': 100, 'max_primary_requests_per_task': 75, 'additional_retries': 10,
               'maximum_parallel_tasks': 1, 'task_wall_deadline': None,
               'api_key_source': 'user-provided key via hidden input, child environment only'}
        OUTPUT.with_suffix('.job.json').write_text(json.dumps(job, indent=2))
        print(json.dumps({'event': 'capped_sol_pilot_launched', **job}), flush=True)
        return 0


if __name__ == '__main__':
    sys.exit(main())
