"""Compare the final app-specific repairs with all six v3 old controls."""
from collections import Counter
import hashlib
import json
from pathlib import Path

from examples.desktop_harness_reliability import paired_results
from examples.desktop_harness_reliability_report import aggregate, usage_row
from examples.desktop_memory_eval import write

RUNS=Path(__file__).resolve().parents[1]
CONTROL=RUNS/'osexpert-sol-harness-repair-v3'
WRITER=RUNS/'osexpert-sol-harness-repair-v5'
INTERMEDIATE=RUNS/'osexpert-sol-harness-repair-v4'
CALC_TASK='libreoffice_calc/libreoffice_calc_T3'
WRITER_TASK='libreoffice_writer/libreoffice_writer_T4'


def read(path):
    return json.loads(path.read_text())


def run_cost(root):
    attempts=read(root/'budget.json')['attempts']
    assert all(row['state']=='usage_known' for row in attempts)
    return sum(row['exposure_nanos'] for row in attempts)/1e9


def writer_find_calls(root, repeat):
    case=root/f'repeat_{repeat}'/'new'/'cases'/WRITER_TASK
    memory=case/'memory'
    rejects=memory/'tool_preflights.jsonl'
    refused={e['request'] for e in map(json.loads,rejects.read_text().splitlines())} if rejects.exists() else set()
    observed=Counter()
    request=0
    for event in map(json.loads,(memory/'events.jsonl').read_text().splitlines()):
        if event['event']=='request_started':
            request=event['data']['request']
        if event['event']=='model_output':
            for call in event['data']['calls']:
                if any(s.get('keys')==['ctrl','h'] for s in call['args'].get('steps', [])):
                    observed['attempted']+=1
                    observed['tool_refused']+=request in refused
    actions=map(json.loads,(case/'actions.jsonl').read_text().splitlines())
    observed['executed']=sum("hotkey('ctrl', 'h')" in (a.get('command') or '') for a in actions)
    return dict(observed)


control,writer=read(CONTROL/'summary.json'),read(WRITER/'summary.json')
assert control['state']=='finished' and control['processed']==12
assert writer['state']=='finished' and writer['processed']==3
frozen=read(RUNS/'osexpert-sol-harness-reliability-v1-analysis/comparison.json')['independent_audit_protocol']
project=RUNS.parent/'OpenVLHarness/examples'
for name in ['desktop_docx_audit.py','desktop_transfer_audit.py']:
    assert hashlib.sha256((project/name).read_bytes()).hexdigest()==frozen['source_sha256'][name]
rows=[]
for row in control['results']:
    if row['arm']=='old' or row['task']==CALC_TASK:
        rows.append({**usage_row(CONTROL,row),'origin_run':str(CONTROL)})
for row in writer['results']:
    rows.append({**usage_row(WRITER,row),'origin_run':str(WRITER)})
assert len(rows)==12
for row in rows:
    assert row['model']=='gpt-6.1-sol' and row['settings']['max_iterations']==75
    assert row['settings']['additional_retries']==10
    policy=Path(row['origin_run'])/f"repeat_{row['repeat']}"/row['arm']/'cases'/row['task']/'agent_policy.json'
    assert read(policy)['policy_version']==row['experience_version']
paired=paired_results(rows)
assert paired['valid_pairs']==6
audits={(r['task'],r['repeat'],r['arm']):r['independent_artifact_audit']['passed'] for r in rows}
artifact_pairs=[]
for task in [CALC_TASK,WRITER_TASK]:
    for repeat in [1,2,3]:
        old,new=(audits[task,repeat,arm] for arm in ['old','new'])
        artifact_pairs.append({'task':task,'repeat':repeat,'old_passed':old,'new_passed':new})
costs={name:run_cost(RUNS/name) for name in ['osexpert-sol-harness-repair-v2','osexpert-sol-harness-repair-v3','osexpert-sol-harness-repair-v4','osexpert-sol-harness-repair-v5']}
earlier_writer=[usage_row(CONTROL,row) for row in control['results'] if row['arm']=='new' and row['task']==WRITER_TASK]
report={
    'model':'gpt-6.1-sol','max_iterations':75,'development_retest':True,
    'comparison_design':'Writer-specific workflow and verified selection/search shortcuts after v4 failures; v3 old controls reused. Calc keeps its v3 effective configuration.',
    'control_reuse':{'source':str(CONTROL),'old_controls':6,'new_calc_rollouts':3},
    'final_harness_by_application':{'calc':['v7.2-compact-repair-calc','desktop-precision-v2'],
                                    'writer':['v7.2-compact-repair-writer','writer-regex-v4']},
    'independent_checks_unchanged':True,'writer_right_margin_tolerance_pt':1,
    'concurrency':{'v3':2,'writer_followup':1},'paired_native':paired,
    'independent_pairs':artifact_pairs,
    'by_arm':{arm:aggregate([r for r in rows if r['arm']==arm]) for arm in ['old','new']},
    'by_task':{task:{arm:aggregate([r for r in rows if r['arm']==arm and r['task']==task])
                    for arm in ['old','new']} for task in [CALC_TASK,WRITER_TASK]},
    'paid_run_costs_usd':costs,'total_task_spend_usd':sum(costs.values()),
    'cumulative_session_exposure_usd':read(WRITER/'manifest.json')['prior_exposure_usd']+run_cost(WRITER),
    'http_statuses':dict(sum((Counter(r['http_statuses']) for r in rows),Counter())),
    'earlier_writer_candidate_rows':earlier_writer,
    'intermediate_writer_candidate_rows':[usage_row(INTERMEDIATE,r) for r in read(INTERMEDIATE/'summary.json')['results']],
    'writer_find_shortcut_by_repeat':{root.name:[writer_find_calls(root,r) for r in [1,2,3]]
                                     for root in [INTERMEDIATE,WRITER]},
    'rows':rows}
write(WRITER.with_name(WRITER.name+'-analysis')/'comparison_with_control.json',report)
print(json.dumps({k:v for k,v in report.items() if k not in ['rows','earlier_writer_candidate_rows','intermediate_writer_candidate_rows']},ensure_ascii=False,indent=2))
