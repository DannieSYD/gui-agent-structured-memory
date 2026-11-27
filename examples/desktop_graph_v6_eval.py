"""Fresh single graph-authority B; old A/B and v4 remain immutable controls."""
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
from types import SimpleNamespace

from examples import desktop_task_graph_v6 as protocol
from examples.desktop_context_eval import read_json
from examples.desktop_graph_context_v6 import GraphWorkingContext
from examples.desktop_memory_eval import TASK, SETTINGS, run_arm, write
from examples.desktop_memory_eval_v2 import sha, verify_previous
from examples.desktop_payload_audit import AuditedQuotaTransport
from examples.desktop_quota_queue import QuotaWindowPacer
from examples.desktop_structured_memory import StructuredMemory as ReceiptMemory, append_json
from examples.desktop_working_context import TextCounter
from examples.osexpert import asset_references


def instrumented_protocol(holder, counter, budgets):
    class GraphMemory(protocol.StructuredMemory):
        def __init__(self, directory):
            super().__init__(directory)
            holder['store'] = self
            self.maximum_primary_requests=SETTINGS['max_iterations']
            self.context = GraphWorkingContext(self, self.directory.parent/'context_audit', counter=counter, **budgets)

        def note_model_request(self, payload, number):
            self.last_model_request = number
            payload['parallel_tool_calls']=False
            compiled, receipt = self.context.compile(payload, number)
            payload.clear(); payload.update(compiled)
            ReceiptMemory.note_model_request(self, payload, number)
            append_json(self.directory/'model_view_reads.jsonl', {
                **self.model_reads[-1], 'model_view_file': receipt['current_view']['file'],
                'model_view_sha256': receipt['current_view']['sha256'], 'actual_compiled_input': True,
                'context_mode': 'graph-v6-bounded', 'context_request': number})

    return SimpleNamespace(StructuredMemory=GraphMemory, RecordedCapability=protocol.RecordedCapability,
                           TaskMemoryCapability=protocol.TaskMemoryCapability, MEMORY_PROMPT=protocol.MEMORY_PROMPT, SYSTEM_PROMPT=protocol.SYSTEM_PROMPT)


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
    names=set(old['source_sha256'])|{'desktop_task_graph.py','desktop_graph_context.py','desktop_graph_eval.py','desktop_actions.py','desktop_evidence_recovery.py','desktop_task_graph_v6.py','desktop_graph_context_v6.py','desktop_graph_v6_eval.py'}
    for name in sorted(names):shutil.copyfile(Path(__file__).with_name(name),snapshot/name)
    core=Path(__file__).resolve().parents[1]/'openvlharness/agent/agent.py'
    shutil.copyfile(core,snapshot/'core_agent.py')
    old_core=subprocess.check_output(['git','-C',str(core.parents[2]),'show','HEAD:openvlharness/agent/agent.py'])
    (snapshot/'core_agent_before_graph_hooks.py').write_bytes(old_core)
    shutil.copyfile(args.previous_b/'source_snapshot/core_agent.py',snapshot/'core_agent_previous_B.py')
    args.settings={**SETTINGS,'minimum_request_start_interval_seconds':60}
    budgets={'max_text_tokens':24000,'max_text_bytes':120000,'max_images':4,'max_recent_groups':2}
    report={'experiment':'new B with structured GUI, graph reconciliation and evidence recovery','task':TASK,'model':'kimi-k3',
            'protocol':protocol.StructuredMemory.PROTOCOL_VERSION,'settings':args.settings,'budgets_B':budgets,
            'old_AB':str(args.old_ab.resolve()),'old_B':'B-bounded','previous_B_graph':str(args.previous_b.resolve()),'prior_integrity_before':before,
            'source_sha256':{p.name:sha(p)for p in snapshot.iterdir()},'input_assets':old['input_assets'],
            'native_metric_sha256':sha(native_metric),'native_grader_changed':False,
            'task_sha256':sha(args.output_dir/'task.json'),'tasks':[], 'auxiliary_model':None,
            'changes_from_old_B':[
                'Typed explicit GUI steps replace model-authored restricted code; at most 128 declared gestures per single function',
                'parallel_tool_calls=false requested and the entire unexpected multi-function batch rejected at entry',
                'Field preflight precedes graph commit; graph transaction versus operation commit is reported explicitly',
                'Graph-derived remaining obligations/frontier; unchanged own proofs retained when child aggregates change',
                'Evidence refusals produce specific recovery needs; unchanged rejected inputs cannot be retried as new proof',
                'Alternate original-frame anchors may be appended without changing fixed target, baseline, scope or scale',
                'Explicit terminal control includes finish review in one declared operation; no extra final model call',
                'Short replacement system/memory prompt; underlying native GUI bridge, evaluator and inference budgets remain unchanged'],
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
    write(args.output_dir/'progress.json',{'state':'running','arm':'B-graph-v6','finished':0,'total':1})
    started=time.monotonic()
    row=run_arm('memory',args,task,pacer,memory_protocol=selected,transport_base=Transport)
    row['context_arm']='B-graph-v6';report['tasks'].append(row)
    report['wall_seconds']=round(time.monotonic()-started,2)
    report['prior_integrity_after']=[verify_previous(p)for p in args.preserve_receipt]
    assert sha(native_metric)==old['native_metric_sha256']
    write(args.output_dir/'summary.json',report)
    write(args.output_dir/'progress.json',{'state':'finished','finished':1,'total':1,'wall_seconds':report['wall_seconds']})
    return 0


if __name__=='__main__':raise SystemExit(main())
