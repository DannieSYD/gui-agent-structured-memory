"""Post-inference actual-payload audit and local A/B report, no network calls."""
import collections
import hashlib
import html
import importlib.util
import json
import sys
from pathlib import Path

HERE=Path(__file__).resolve().parent
PROJECT=HERE.parents[1]
RUN=PROJECT/'runs/osexpert-calc-t8-event-belief-v7-v1'
sys.path.insert(0,str(PROJECT/'OpenVLHarness'))
from examples.desktop_payload_audit import PayloadAudit
from examples.desktop_working_context import restore_source_message, grouped_history
from proof_audit import audit as audit_proofs
from examples.desktop_event_log import replay


def read(p):return json.loads(Path(p).read_text())
def lines(p):return [json.loads(x)for x in Path(p).read_text().splitlines()] if Path(p).exists()else[]
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def episode(label,row):
    directory=RUN/'memory/libreoffice_calc/libreoffice_calc_T8'
    events=lines(directory/'api_requests.jsonl')
    attempts=[e for e in events if e['event']=='api_attempt']
    assert all(not e.get('redirect_count')for e in attempts), 'Redirect hop requires separate request-body audit'
    responses={e['request']:e for e in events if e['event']=='model_response'}
    payloads=lines(directory/'payload_audit/http_payloads.jsonl')
    context=directory/'memory/context_audit'
    state=replay(directory/'memory/events.jsonl')
    compilations=lines(context/'context_compilations.jsonl')
    restored_source=set()
    for compilation in compilations:
        for entry in compilation['source_archive']:
            if entry['file'] not in restored_source:
                restore_source_message(context,entry)
                restored_source.add(entry['file'])
    assert len(payloads)==sum(e.get('sent_to_provider',False) for e in attempts)
    # Counter is unused for restore; no dependency download/network is needed.
    audit=PayloadAudit(directory/'payload_audit',counter=object())
    policy=read(directory/'agent_policy.json')
    initial=state['records']['record_0000']['input']['text']
    restored=set();body_metrics={}
    for payload in payloads:
        if payload['wire_sha256'] not in restored:
            wire=audit.restore(payload['payload_manifest'])
            assert hashlib.sha256(wire).hexdigest()==payload['wire_sha256']
            body=json.loads(wire)
            assert body['messages'][0]['content']==policy['system_prompt']
            assert body['tools']==policy['tools']
            task_text='\n'.join(p.get('text','')for p in body['messages'][1]['content']if p.get('type')=='text')
            assert task_text==initial
            body_metrics[payload['wire_sha256']]={'message_count':len(body['messages']),
                                                 'actual_history_groups':len(grouped_history(body['messages'])[1])}
            restored.add(payload['wire_sha256'])
    by_request={}
    for payload in payloads:
        by_request.setdefault(payload['request'],[]).append(payload)
    assert all(len({p['wire_sha256']for p in group})==1 for group in by_request.values())
    trajectory=read(directory/'trajectory.json')if(directory/'trajectory.json').exists()else{}
    turns=trajectory.get('extra_records',{}).get('trajectory',{}).get('chat_history',[])
    phases={}
    for turn in turns:
        calls=turn['assistant'].get('tool_calls',[])
        phases[turn['turn']]=('+'.join((c.get('args')or{}).get('op','memory')if c['name']=='Task_Memory'else c['name']for c in calls)
                              if calls else 'answer_or_reasoning_only')
    all_errors=[{'turn':turn['turn'],**response}for turn in turns for response in turn['tool_responses']if not response.get('ok')]
    known=[e for e in attempts if e.get('usage_known')]
    def token_usage(usage):
        cached=usage.get('prompt_tokens_details',{}).get('cached_tokens',usage.get('cached_tokens'))
        prompt=usage.get('prompt_tokens')
        return {'input':prompt,'output':usage.get('completion_tokens'),'cached_input':cached,
                'uncached_input':prompt-cached if prompt is not None and cached is not None else None}
    totals={key:sum((token_usage(e['provider_usage'])[key]or 0)for e in known)for key in ['input','output','cached_input','uncached_input']}
    missing={key:sum(token_usage(e['provider_usage'])[key]is None for e in known)for key in totals}
    unknown_cache_partition=sum(token_usage(e['provider_usage'])['input']or 0 for e in known
                                if token_usage(e['provider_usage'])['cached_input']is None)
    phases_usage={}
    for e in known:
        phase=phases.get(e['request'],'failed_request_no_valid_response')
        bucket=phases_usage.setdefault(phase,{'attempts_with_usage':0,'input':0,'output':0})
        bucket['attempts_with_usage']+=1
        u=token_usage(e['provider_usage']);bucket['input']+=u['input']or 0;bucket['output']+=u['output']or 0
    curves=[]
    comp={c['request']:c for c in compilations}
    for number,group in by_request.items():
        actual=group[0]; response=responses.get(number,{})
        usage=token_usage(response.get('usage')or{})
        curves.append({'turn':number,'valid_response':number in responses,'provider_input':usage['input'],
                       'provider_output':usage['output'],'cached_input':usage['cached_input'],'uncached_input':usage['uncached_input'],
                       'estimated_text_tokens':actual['estimated_text_tokens'],'image_count':actual['image_count'],
                       'duplicate_images':actual['duplicate_image_blocks'],'snapshot_count':len(actual['snapshot_markers']),
                       'unique_snapshots':len(set(actual['snapshot_markers'])),'wire_bytes':actual['wire_bytes'],
                       'attempts':len(group),'phase':phases.get(number,'no_valid_response'),
                       'recent_groups':comp.get(number,{}).get('recent_group_count'),
                       'recall_items':comp.get(number,{}).get('recall_items'),
                       'budget_satisfied':comp.get(number,{}).get('budget_satisfied')})
        curves[-1].update(body_metrics[actual['wire_sha256']])
    if label=='B-event-belief-v7':
        for point in curves:
            assert point['image_count']<=4 and point['estimated_text_tokens']<=24000
            assert point['snapshot_count']==1 and point['recent_groups']<=2 and point['budget_satisfied']
            assert point['actual_history_groups']<=2
        assert all(c.get('text_bytes',0)<=120000 for c in compilations if c.get('budget_satisfied'))
    diagnostics=read(directory/'artifact_diagnostics.json')if(directory/'artifact_diagnostics.json').exists()else{}
    records=list(state['records'].values())
    memory=[r for r in records if r['tool']=='Task_Memory']
    spec=importlib.util.spec_from_file_location('artifact_audit',HERE.parent/'osexpert-calc-t8-structured-memory-analysis-v1/analyze.py')
    artifact_module=importlib.util.module_from_spec(spec);spec.loader.exec_module(artifact_module);artifact_module.RUN=RUN
    definition=read(RUN/'task.json')
    artifact=artifact_module.data_audit(RUN/'cache/memory'/definition['id'],definition)
    result={'label':label,'summary':row,'proof_audit':audit_proofs(directory),
            'HTTP':dict(collections.Counter(str(e.get('status_code'))for e in attempts)),
            'strategy_outcome_defined':row['status'] in {'completed','budget_exhausted'} or row.get('context_serialization_failure',False),
            'valid_responses':len(responses),'attempts':len(attempts),'provider_usage_known_attempts':len(known),
            'provider_usage_unknown_attempts':sum(not e.get('usage_known') for e in attempts),
            'known_provider_token_totals':totals,'known_usage_missing_fields':missing,
            'prompt_tokens_with_unknown_cache_partition':unknown_cache_partition,
            'successful_response_token_totals':{key:sum(token_usage(e.get('usage')or{})[key]or 0 for e in responses.values())for key in totals},
            'all_attempt_estimated_text_tokens':sum(e['estimated_text_tokens']for e in payloads),
            'all_attempt_wire_bytes':sum(e['wire_bytes']for e in payloads),
            'all_attempt_image_blocks':sum(e['image_count']for e in payloads),
            'all_attempt_snapshot_markers':sum(len(e['snapshot_markers'])for e in payloads),
            'phase_model_usage':phases_usage,'curves':curves,
            'failed_or_invalid_attempts':[e for e in attempts if e.get('error')],
            'error_recovery':[{'request':e['request'],'attempt':e['attempt'],'status':e.get('status_code'),
                               'error_type':e.get('error_type'),'valid_response_later':e['request']in responses,
                               'same_body_hash_on_retry':True}for e in attempts if e.get('error')],
            'reasoning_only_output_limit':sum(e.get('finish_reason')=='length'and not e.get('content_characters')and not e.get('tool_calls')for e in responses.values()),
            'context_compile_wall_seconds_known':sum(e.get('seconds',0)for e in compilations),
            'context_compile_missing_durations':sum('seconds'not in e for e in compilations),
            'wire_prepare_audit_wall_seconds':sum(e.get('payload_prepare_audit_seconds',0)for e in attempts),
            'http_wire_seconds_known':sum(e.get('http_wire_seconds',0)for e in attempts),
            'http_wire_missing_durations':sum(e.get('sent_to_provider')and'http_wire_seconds'not in e for e in attempts),
            'HTTP_and_response_processing_wall_seconds':max(0,row.get('api',{}).get('http_seconds',0)-sum(e.get('payload_prepare_audit_seconds',0)for e in attempts)),
            'pacing_seconds':row.get('api',{}).get('client_wait_seconds'),
            'minimum_observed_attempt_start_interval':min((b['started_at_epoch']-a['started_at_epoch']for a,b in zip(attempts,attempts[1:])),default=None),
            'memory_calls':len(memory),'memory_failed_calls':sum(not r['ok']for r in memory),
            'all_tool_response_errors':all_errors,
            'all_tool_response_error_counts':dict(collections.Counter((e.get('tool_name','unknown')+':'+e.get('error',{}).get('code','unknown'))for e in all_errors)),
            'truncated_tool_call_turns':[e['request']for e in responses.values()if e.get('finish_reason')=='length'and e.get('tool_calls')],
            'memory_operations':dict(collections.Counter(json.loads(r['input']['text']).get('op')for r in memory)),
            'failed_tool_records':[{'record_id':r['id'],'tool':r['tool'],'error_kind':r.get('error_kind'),
                                    'exact_error':r['output']['text']}for r in records if not r['ok']],
            'tool_error_counts':dict(collections.Counter(r['tool']for r in records if not r['ok'])),
            'auxiliary_model_requests':0,'artifact_diagnostics':diagnostics,'artifact_value_audit':artifact,
            'native_rule_scores':[r['score']for r in diagnostics.get('native_rules',[])],
            'all_prepared_bodies_reconstructed_and_hash_verified':True,
            'source_archive_messages_reconstructed_and_hash_verified':len(restored_source),
            'same_request_retries_have_identical_body':True,'unique_prepared_bodies':len(restored)}
    reference_reads=lines(directory/'memory/derived/reference_reads.jsonl')
    kinds=sorted({item['ref']['kind']for entry in reference_reads for item in entry['refs']})
    result['actual_event_memory_storage']={
        'authoritative_journal_bytes':(directory/'memory/events.jsonl').stat().st_size,
        'checkpoint_files':int((directory/'memory/graph.json').exists()),
        'reference_read_operations':len(reference_reads),'reference_kinds_actually_read':kinds,
        'crop_files':len(list((directory/'memory/derived').glob('ref-*.png'))),
        'legacy_runner_reference_counters_use_old_paths':True,
        'note':'Raw runner summary is preserved; actual v7 reference counts are derived here from its real derived/ paths. Snapshot count denotes historical event states, not stored full snapshot files.'}
    return result

