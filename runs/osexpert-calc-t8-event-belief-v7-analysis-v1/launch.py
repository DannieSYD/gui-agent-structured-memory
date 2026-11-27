"""Fresh graph-authority B authorized in the ongoing experiment; same project."""
import getpass
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import time

project=Path('/xuanwu-tank/center/dannie/projects/vlm-flywheel')
native=Path('/xuanwu-tank/center/dannie/projects/26summer/projects/self-evolving-agents/harness-repro/benchmarks/OSWorld')
analysis=project/'runs/osexpert-calc-t8-event-belief-v7-analysis-v1'
output=project/'runs/osexpert-calc-t8-event-belief-v7-v1'
assert socket.gethostname()=='scai6'
assert not output.exists() and not output.with_suffix('.job.json').exists()
validation=json.loads((analysis/'validation.json').read_text())
for name,checksum in validation['source_sha256'].items():
    assert hashlib.sha256((project/name).read_bytes()).hexdigest()==checksum
key=getpass.getpass('Previously supplied key for the same project (hidden): ')
assert hashlib.sha256(key.encode()).hexdigest()=='382b7cbfd8e3d94cdfeb4ab6eba4885172a8d6fbcdf2ce710664b6b5a46bea13'
command=[str(native/'.venv/bin/python'),'-u','-m','examples.desktop_graph_v7_eval',
    '--prepared',str(project/'benchmarks/osexpert-long-horizon'),
    '--osworld-repo',str(native),'--vm',str(native/'docker_vm_data/Ubuntu.qcow2'),
    '--old-ab',str(project/'runs/osexpert-calc-t8-context-ab-v1'),
    '--previous-b',str(project/'runs/osexpert-calc-t8-graph-usability-b-v2'),
    '--output-dir',str(output)]
for receipt in sorted(analysis.glob('*.integrity-before.json')):command+=['--preserve-receipt',str(receipt)]
env=dict(os.environ)
env.update(FLASHFLAME_API_KEY=key,PYTHONDONTWRITEBYTECODE='1',
           PYTHONPATH=str(project/'OpenVLHarness')+':/tmp/vlm-osworld-deps',
           TIKTOKEN_CACHE_DIR='/tmp/vlm-tokenizer-cache')
log=output.with_suffix('.log')
with log.open('xb')as stream:
    child=subprocess.Popen(command,cwd=project/'OpenVLHarness',env=env,stdout=stream,
                           stderr=subprocess.STDOUT,stdin=subprocess.DEVNULL,start_new_session=True)
job={'pid':child.pid,'launched_at':time.time(),'command':command,'output_dir':str(output),'log':str(log),
     'uses_local_gpu':False,'api_key_source':'same user-provided project via hidden stdin, child env only',
     'maximum_parallel_tasks':1,'additional_retries':10,'maximum_attempts_per_request':11,
     'max_logical_requests':75,'task_wall_deadline':None,
     'minimum_request_start_interval_seconds':60,'native_grader_changed':False}
output.with_suffix('.job.json').write_text(json.dumps(job,indent=2))
print(json.dumps({'event':'event_belief_v7_launched','pid':child.pid,'same_project':True,
                  'parallel':1,'max_turns':75,'additional_retries':10,'local_GPU':False}))
