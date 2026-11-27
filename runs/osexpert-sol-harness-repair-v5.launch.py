"""Retest the Writer-specific GUI repair against the completed v3 controls."""
from decimal import Decimal
import getpass
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

RUNS = Path(__file__).resolve().parent
PROJECT = RUNS.parent
NATIVE = Path('/xuanwu-tank/center/dannie/projects/26summer/projects/self-evolving-agents/harness-repro/benchmarks/OSWorld')
OUTPUT = RUNS/'osexpert-sol-harness-repair-v5'
ANALYSIS = OUTPUT.with_name(OUTPUT.name+'-analysis')
REFERENCE = RUNS/'osexpert-sol-harness-repair-v3'
TASK = 'libreoffice_writer/libreoffice_writer_T4'


def read(path):
    return json.loads(path.read_text())


def write(path, data):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')
    temporary.replace(path)


def main():
    preflight_only = sys.argv[1:] == ['--preflight-only']
    if sys.argv[1:] not in ([], ['--preflight-only']):
        raise SystemExit('Use --preflight-only or no arguments')
    if OUTPUT.exists() or read(REFERENCE/'progress.json')['state'] != 'finished':
        raise RuntimeError('The v3 control run must finish and the output path must be fresh')
    used = 0
    for path in RUNS.glob('osexpert-sol-*/budget.json'):
        data = read(path)
        if read(path.parent/'progress.json')['state'] not in {'finished', 'stopped'}:
            raise RuntimeError('Prior Sol run is active: '+path.parent.name)
        if any(row['state'] == 'reserved' for row in data['attempts']):
            raise RuntimeError('A prior request is still in flight')
        used += sum(row['exposure_nanos'] for row in data['attempts'])
    limit = Decimal(100)-Decimal(used)/1_000_000_000
    if limit < Decimal('5.4'):
        raise RuntimeError('Cumulative cap cannot reserve a request')
    original = read(REFERENCE/'manifest.json')
    runtime = read(RUNS/'osexpert-sol-v7_1-pilot-analysis-v1/runtime_environment.json')
    for name, expected in runtime['native_sources_sha256'].items():
        if hashlib.sha256((NATIVE/name).read_bytes()).hexdigest() != expected:
            raise RuntimeError('Native runtime differs from the control: '+name)
    previous = read(RUNS/'osexpert-sol-harness-reliability-v1-analysis/comparison.json')
    for name in ['desktop_docx_audit.py','desktop_transfer_audit.py']:
        current=PROJECT/'OpenVLHarness/examples'/name
        if hashlib.sha256(current.read_bytes()).hexdigest() != previous['independent_audit_protocol']['source_sha256'][name]:
            raise RuntimeError('Independent check changed: '+name)
    smoke = read(RUNS/'osexpert-sol-harness-repair-v4-analysis'/'writer_regex_smoke.json')
    if not smoke['source_tokens_preserved'] or not smoke['all_paragraphs_split_after_three_words']:
        raise RuntimeError('The GUI regex operation was not independently validated')
    env = os.environ.copy()
    key = env.pop('OPENAI_API_KEY','')
    env.pop('FLASHFLAME_API_KEY',None)
    env.update(PYTHONDONTWRITEBYTECODE='1',PYTHONPATH=str(PROJECT/'OpenVLHarness')+':/tmp/vlm-osworld-deps')
    commands=[]
    for repeat in [1,2,3]:
        command=[str(NATIVE/'.venv/bin/python'),'-u','-m','examples.desktop_sol_pilot',
                 '--prepared',str(PROJECT/'benchmarks/osexpert-long-horizon'),
                 '--osworld-repo',str(NATIVE),'--vm',str(NATIVE/'docker_vm_data/Ubuntu.qcow2'),
                 '--output-dir',str(OUTPUT/f'repeat_{repeat}'/'new'),
                 '--analysis-dir',str(ANALYSIS/f'repeat_{repeat}'),
                 '--task',TASK,'--memory-version','v7.2-compact-repair-writer',
                 '--experience-version','writer-regex-v4','--max-cost-usd',str(limit),
                 '--budget-ledger',str(OUTPUT/'budget.json')]
        subprocess.run(command+['--preflight-only'],cwd=PROJECT/'OpenVLHarness',env=env,check=True,capture_output=True,timeout=120)
        pre=read(ANALYSIS/f'repeat_{repeat}'/'preflight.json')
        if pre['task_definitions'][TASK] != original['tasks'][TASK] or pre['setup_repairs'][TASK] != original['setup_repairs'][TASK]:
            raise RuntimeError('Task differs from the control')
        commands.append(command)
    print('Preflight passed: Writer new-arm 3 repeats, unchanged native and independent checks, existing v3 old controls.',flush=True)
    if preflight_only:
        return
    if not Path('/dev/kvm').exists():
        raise RuntimeError('CPU/KVM runtime access required')
    subprocess.run(['docker','info','--format','{{.ServerVersion}}'],check=True,timeout=20)
    key=key or getpass.getpass('Previously supplied OpenAI project key (hidden): ')
    access=json.loads((RUNS/'osexpert-sol-v7_1-pilot-analysis-v1/model_access_history.jsonl').read_text().splitlines()[-1])
    if hashlib.sha256(key.encode()).hexdigest() != access['credential_fingerprint']:
        raise RuntimeError('Credential differs from the authorized project')
    env['OPENAI_API_KEY']=key
    OUTPUT.mkdir()
    snapshot=OUTPUT/'source_snapshot'
    snapshot.mkdir()
    for path in (PROJECT/'OpenVLHarness/examples').glob('desktop_*.py'):
        shutil.copyfile(path,snapshot/path.name)
    for path in [PROJECT/'OpenVLHarness/examples/osworld.py',PROJECT/'OpenVLHarness/examples/osexpert.py',
                 PROJECT/'OpenVLHarness/openvlharness/agent/agent.py']:
        shutil.copyfile(path,snapshot/path.name)
    sys.path.insert(0,str(PROJECT/'OpenVLHarness'))
    from examples.desktop_gui_policies import POLICIES
    manifest={**original,'tasks':{TASK:original['tasks'][TASK]},'schedule':[['new',r,TASK] for r in [1,2,3]],
              'arms':{**original['arms'],'new':['v7.2-compact-repair-writer','writer-regex-v4']},
              'experience':POLICIES['writer-regex-v4'],
              'input_assets':[a for a in original['input_assets'] if a['task']==TASK],
              'setup_repairs':{TASK:original['setup_repairs'][TASK]},
              'source_sha256':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in snapshot.iterdir()},
              'old_control_reference':str(REFERENCE),'application_scope':'Writer-specific verified shortcuts and edit sequence; Calc remains v3',
              'settings':{**original['settings'],'maximum_parallel_tasks':1},
              'prior_exposure_usd':used/1e9,'budget_limit_usd':float(limit),'started_at_epoch':time.time(),
              'commands':commands}
    write(OUTPUT/'manifest.json',manifest)
    results=[]
    started=time.monotonic()
    for repeat, command in enumerate(commands,1):
        write(OUTPUT/'progress.json',{'state':'running','processed':len(results),'planned':3,'active_repeat':repeat})
        with OUTPUT.with_suffix('.log').open('ab') as stream:
            child=subprocess.run(command,cwd=PROJECT/'OpenVLHarness',env=env,stdin=subprocess.DEVNULL,
                                 stdout=stream,stderr=subprocess.STDOUT)
        case=OUTPUT/f'repeat_{repeat}'/'new/cases'/TASK
        if child.returncode or not (case/'summary.json').is_file():
            write(OUTPUT/'progress.json',{'state':'stopped','processed':len(results),'planned':3,'stop_reason':'writer_child_process_error'})
            raise RuntimeError('Writer retest process failed; see saved log')
        row=read(case/'summary.json')
        events=[json.loads(line) for line in (case/'memory/events.jsonl').read_text().splitlines()]
        row.update(arm='new',repeat=repeat,memory_version='v7.2-compact-repair-writer',experience_version='writer-regex-v4',
                   task_memory_turns=sum(e['event']=='model_output' and any(c['name']=='Task_Memory' for c in e['data']['calls']) for e in events))
        write(case/'summary.json',row)
        results.append(row)
        write(OUTPUT/'results.json',results)
        print(f"Writer repeat {repeat} finished, native score {row['score']}, {row['model_requests']} rounds",flush=True)
        if row.get('fatal_api_error') or row['status']=='cost_budget_exhausted':
            break
    report={'state':'finished' if len(results)==3 else 'stopped','processed':len(results),'planned':3,
            'wall_seconds':time.monotonic()-started,'results':results,'old_control_reference':str(REFERENCE)}
    write(OUTPUT/'summary.json',report)
    write(OUTPUT/'progress.json',{k:v for k,v in report.items() if k!='results'})


if __name__=='__main__':
    main()
