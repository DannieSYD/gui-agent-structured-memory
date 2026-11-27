"""Fresh event-belief v7 B; preserve prior raw runs and all comparison conditions."""
import argparse
import hashlib
import json
import logging
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

from examples import desktop_task_graph_v7 as implementation
from examples.desktop_context_eval import read_json
from examples.desktop_memory_eval import TASK, SETTINGS, run_arm, write
from examples.desktop_memory_eval_v2 import sha, verify_previous
from examples.desktop_payload_audit import AuditedQuotaTransport
from examples.desktop_quota_queue import QuotaWindowPacer
from examples.desktop_structured_memory import append_json
from examples.desktop_working_context import TextCounter
from examples.osexpert import asset_references


def instrumented_protocol(holder, counter, budgets):
    selected = implementation.protocol(
        maximum_primary_requests=SETTINGS['max_iterations'],
        context_options={'counter': counter, **budgets})
    configured = selected.StructuredMemory

    class EventMemory(configured):
        def __init__(self, directory):
            super().__init__(directory)
            holder['store'] = self

    selected.StructuredMemory = EventMemory
    return selected


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prepared',type=Path,required=True)
    parser.add_argument('--osworld-repo',type=Path,required=True)
    parser.add_argument('--vm',type=Path,required=True)
    parser.add_argument('--old-ab',type=Path,required=True)
    parser.add_argument('--previous-b',type=Path,required=True)
    parser.add_argument('--preserve-receipt',type=Path,action='append',required=True)
    parser.add_argument('--output-dir',type=Path,required=True)
    parser.add_argument('--base-url',default='https://api-staging.flashflame.ai/v1')
    args=parser.parse_args()
    if not os.environ.get('FLASHFLAME_API_KEY'):parser.error('Set FLASHFLAME_API_KEY')
    before=[verify_previous(p)for p in args.preserve_receipt]
    assert read_json(args.old_ab/'progress.json')['state']=='finished'
    assert read_json(args.previous_b/'progress.json')['state']=='finished'
    old=read_json(args.old_ab/'manifest.json')
    args.output_dir=args.output_dir.resolve();args.output_dir.mkdir(parents=True,exist_ok=False)
    args.osworld_repo,args.vm=args.osworld_repo.resolve(),args.vm.resolve()
    native_metric=args.osworld_repo/'desktop_env/evaluators/metrics/table.py'
    assert sha(native_metric)==old['native_metric_sha256']
    sys.path.insert(0,str(args.osworld_repo))
    logging.basicConfig(filename=str(args.output_dir/'environment.log'),level=logging.INFO)
    task=read_json(args.old_ab/'task.json');source_task=read_json(args.prepared/'tasks'/(TASK+'.json'))
    assert task['instruction']==source_task['instruction']and task['evaluator']==source_task['evaluator']
    write(args.output_dir/'task.json',task)
    cache=args.output_dir/'cache/memory'/task['id'];cache.mkdir(parents=True)
    for asset in asset_references(task):
        source=args.prepared/'cache'/task['id']/asset['cache_name']
        expected=next(a['sha256']for a in old['input_assets']if a['cache_name']==asset['cache_name'])
        assert sha(source)==expected;shutil.copyfile(source,cache/asset['cache_name'])
    snapshot=args.output_dir/'source_snapshot';snapshot.mkdir()
    names=set(old['source_sha256'])|{'desktop_task_graph.py','desktop_graph_context.py','desktop_graph_eval.py','desktop_actions.py','desktop_evidence_recovery.py','desktop_task_graph_v6.py','desktop_graph_context_v6.py','desktop_graph_v6_eval.py','desktop_graph_v7_eval.py','desktop_task_graph_v7.py','desktop_graph_v7_context.py','desktop_event_log.py'}
    for name in sorted(names):shutil.copyfile(Path(__file__).with_name(name),snapshot/name)
    core=Path(__file__).resolve().parents[1]/'openvlharness/agent/agent.py'
    shutil.copyfile(core,snapshot/'core_agent.py')
    old_core=subprocess.check_output(['git','-C',str(core.parents[2]),'show','HEAD:openvlharness/agent/agent.py'])
    (snapshot/'core_agent_before_graph_hooks.py').write_bytes(old_core)
    shutil.copyfile(args.previous_b/'source_snapshot/core_agent.py',snapshot/'core_agent_previous_B.py')
    args.settings={**SETTINGS,'minimum_request_start_interval_seconds':60}
    budgets={'max_text_tokens':24000,'max_text_bytes':120000,'max_images':4,'max_recent_groups':2}
    report={'experiment':'fresh event-sourced exception-only belief graph v7 B','task':TASK,'model':'kimi-k3',
            'protocol':implementation.StructuredMemory.PROTOCOL_VERSION,'settings':args.settings,'budgets_B':budgets,
            'old_AB':str(args.old_ab.resolve()),'old_B':'B-bounded','previous_B_v6':str(args.previous_b.resolve()),'prior_integrity_before':before,
            'source_sha256':{p.name:sha(p)for p in snapshot.iterdir()},'input_assets':old['input_assets'],
            'native_metric_sha256':sha(native_metric),'native_grader_changed':False,
            'task_sha256':sha(args.output_dir/'task.json'),'tasks':[], 'auxiliary_model':None,
            'changes_from_old_B':[
                'Select the existing v7 protocol without modifying its inference semantics',
                'Durable incremental event journal with rebuildable checkpoint and action intents',
                'Every call declares a fresh expect; exception-only findings replace routine reviews',
                'Potentially mutating gestures explicitly declare write_scope; matching claims become stale',
                'Bounded event-derived context with the prior expectation beside actual result',
                'Same primary model, native GUI bridge, task/evaluator, budgets, pacing and retry settings'],
            'comparison_limitations':['One repeated development case; no generalization or single-cause efficacy claim',
                'Prompt, planning/schema and termination policy change together: not pure context compression ablation',
                'Model judgments still supply semantic observation/goal correspondence; M/P guarantees stay bounded',
                'Same remote project is shared; provider load and stochastic generation remain confounds'],
            'rate_queue_policy':{'minimum_start_interval':60,'initial_cooldown':120,'additional_retries':10,
                'server_Retry_After_is_minimum':True,'controls_own_stream_only':True}}
    write(args.output_dir/'manifest.json',report)
    holder={};counter=TextCounter();selected=instrumented_protocol(holder,counter,budgets)
    class Transport(AuditedQuotaTransport):
        audit_counter=counter
        def __call__(self,payload):
            self.audit.store=holder.get('store')
            return super().__call__(payload)
    pacer=QuotaWindowPacer(event_sink=lambda e:append_json(args.output_dir/'quota_queue.jsonl',e))
    write(args.output_dir/'progress.json',{'state':'running','arm':'B-event-belief-v7','finished':0,'total':1})
    started=time.monotonic()
    try:
        row=run_arm('memory',args,task,pacer,memory_protocol=selected,transport_base=Transport)
    finally:
        if holder.get('store') is not None:
            holder['store'].close()
    row['context_arm']='B-event-belief-v7';report['tasks'].append(row)
    report['wall_seconds']=round(time.monotonic()-started,2)
    report['prior_integrity_after']=[verify_previous(p)for p in args.preserve_receipt]
    assert sha(native_metric)==old['native_metric_sha256']
    write(args.output_dir/'summary.json',report)
    write(args.output_dir/'progress.json',{'state':'finished','finished':1,'total':1,'wall_seconds':report['wall_seconds']})
    return 0


if __name__=='__main__':raise SystemExit(main())
