import base64
import collections
import copy
import hashlib
import io
import json
from pathlib import Path
from PIL import Image

HERE=Path(__file__).resolve().parent
PROJECT=HERE.parents[1]
RUN=PROJECT/'runs/osexpert-calc-t8-event-belief-v7-v1'
CASE=RUN/'memory/libreoffice_calc/libreoffice_calc_T8'
from metrics import lines,read,sha
from examples.desktop_payload_audit import PayloadAudit
from examples.desktop_event_log import checked_event, GENESIS

def actual_views():
    receipts=lines(CASE/'memory/context_audit/context_compilations.jsonl')
    by_request={r['request']:r for r in receipts if r.get('budget_satisfied')}
    audit=PayloadAudit(CASE/'payload_audit',counter=object()); result={}
    for row in lines(CASE/'payload_audit/http_payloads.jsonl'):
        request=row['request']
        if request in result:continue
        body=json.loads(audit.restore(row['payload_manifest']))
        text=body['messages'][2]['content'][0]['text']
        parsed=json.loads(text.split('>\n',1)[1].split('\n</structured-memory>',1)[0])['working_context']
        receipt=by_request[request]; saved=read(CASE/'memory/context_audit'/receipt['current_view']['file'])
        assert parsed==saved,'Working view file differs from actual HTTP input'
        result[request]={'view':parsed,'recent':body['messages'][3:],
                         'recent_group_source_indices':receipt['recent_group_source_indices'],
                         'omitted_groups':receipt['omitted_groups'],'wire_sha256':row['wire_sha256']}
    return result


def audit_graph(views):
    events=lines(CASE/'memory/events.jsonl')
    transitions=[]
    state={};seq=0;head=GENESIS;snapshots={}
    for line in (CASE/'memory/events.jsonl').read_bytes().splitlines(keepends=True):
        event=checked_event(line,seq,head,state);seq=event['seq'];head=event['sha256']
        transitions.extend({'model_request':state['last_model_request'],
                            'state_version':state['state_version'],'journal_sequence':seq,**d}
                           for d in event['data'].get('decisions',[]))
        identity=f'snapshot_{seq:04d}'
        snapshots[identity]={'id':identity,'nodes':copy.deepcopy(state['nodes']),'focus':state['focus'],'state_version':state['state_version']}
    records=list(state['records'].values())
    final=snapshots[sorted(snapshots)[-1]]
    # Validate the real pre-tool graph snapshot, not a decorative plan counter.
    execution=[];before=None
    for record in records:
        if record['tool']=='Graph_Update':
            before=snapshots[record['output']['mermaid']]
        if record['tool']!='Desktop_Action' or not record['ok']:continue
        args=json.loads(record['input']['text'])
        if args.get('command',args.get('control'))in {'DONE','FAIL'}:continue
        assert before is not None
        focus=record['node'];node=before['nodes'][focus]
        unfinished_children=[k for k,n in before['nodes'].items()if n['parent']==focus and not n['verified']]
        unverified_dependencies=[k for k in node['depends_on']if not before['nodes'][k]['verified']]
        assert not unfinished_children and not unverified_dependencies
        execution.append({'record_id':record['id'],'node':focus,'actual_pre_tool_snapshot':before['id'],
                          'ready_leaf':True,'plan':node['plan'],'original_requirement_refs':node['source_requirements']})
    failure_rows=[]
    for event in transitions:
        if event['event']!='semantic_failure_committed':continue
        key=event['node'];finding=event['finding'];persisted=[];lost=[];evicted=[]
        superseding=[e['model_request']for e in transitions if e['event']=='semantic_failure_committed'
                     and e['node']==key and e['model_request']>event['model_request']]
        next_discovery=min(superseding)if superseding else None
        for number,entry in views.items():
            if number<=event['model_request']:continue
            if next_discovery is not None and number>next_discovery:continue
            state=next((n for n in entry['view']['goal_frontier']if n['id']==key),None)
            if not state or state['verified']:continue
            detail=entry['view']['active_nodes'].get(key,{})
            exact=(detail.get('finding')or{}).get('summary')==finding['summary']
            (persisted if exact else lost).append(number)
            source_texts=[p['text']for p in finding['source_public_notes']]
            recent=json.dumps(entry['recent'],ensure_ascii=False)
            if exact and number>event['model_request']+2 and source_texts and all(t not in recent for t in source_texts):
                evicted.append({'request':number,'wire_sha256':entry['wire_sha256'],
                                'source_public_texts_absent_from_recent_groups':True,
                                'exact_discovery_present_in_authoritative_view':True})
        failure_rows.append({'node':key,'parent':event['parent'],'discovered_request':event['model_request'],
                             'finding':finding,'persisted_in_actual_inputs':persisted,
                             'superseded_by_request':next_discovery,
                             'missing_from_required_actual_inputs':lost,'history_eviction_witnesses':evicted,
                             'final_node':final['nodes'].get(key)})
    public_rows=[]
    for event in transitions:
        if event['event']!='public_observation_pinned':continue
        note=event['note'];seen=[];evicted=[]
        for number,entry in views.items():
            if number<=event['model_request']:continue
            notes=[p for n in entry['view']['active_nodes'].values()for p in n.get('pending_public_observations',[])]
            if any(p['id']==note['id'] and p['text']==note['text']for p in notes):
                seen.append(number)
                if number>event['model_request']+2 and note['text']not in json.dumps(entry['recent'],ensure_ascii=False):
                    evicted.append(number)
        public_rows.append({'node':event['node'],'note':note,'actual_input_requests':seen,
                            'survived_without_original_recent_text':evicted})
    closures=[]
    proofs=lines(CASE/'memory/derived/claim_verifications.jsonl')
    for proof in proofs:
        assert any(e['event']=='goal_verification' and e['node']==proof['node']
                   and e['state_version']==proof['state_version']
                   and all(c in e['claims'] for c in proof['claims'])
                   for e in transitions),'Compatibility proof is absent from committed journal'
    for event in transitions:
        if event['event']!='repair_verified_in_scope':continue
        key=event['node'];node=final['nodes'][key]
        matching=[p for p in proofs if p['node']==key and p['state_version']==event['state_version']]
        assert matching
        closures.append({'event':event,'proofs':matching,'original_failure':node['observed_failure'],
                         'local_scope_only':True,'parent_scope_not_inferred_from_child':True,
                         'semantic_mapping_remains_model_judged':True})
    return {'state_authority':'events.jsonl','event_counts':dict(collections.Counter(e['event']for e in transitions)),
            'execution_ready_leaf_audit':execution,'semantic_failure_updates':failure_rows,
            'pinned_public_observations':public_rows,'actual_repair_closures':closures,
            'recall_links':[e for e in transitions if e['event']=='recall_attached_to_goal'],
            'final_nodes':final['nodes'],'final_snapshot':final['id'],
            'runtime_semantic_oracle':False,'environment_restoration_claimed':False,
            'event_count':len(events),'journal_hash_chain_verified':True,
            'derived_claim_proofs_crosschecked_against_journal':len(proofs),
            'working_view_footer':'Prior expectation and actual result are supplied; no finding submitted does not verify a claim.'}


def file_receipt(root):
    return {'root':str(root),'files':{str(p.relative_to(root)):{'sha256':sha(p),'bytes':p.stat().st_size}
            for p in sorted(root.rglob('*'))if p.is_file()}}


def closure_input_audit(graph):
    from PIL import Image
    receipts=lines(CASE/'payload_audit/http_payloads.jsonl')
    evidence={e['evidence_id']:e['provenance']for r in lines(CASE/'memory/evidence_reads.jsonl')for e in r['resolved']}
    snapshots=[read(p)for p in sorted((CASE/'memory').glob('snapshot_*.json'))]
    audit=PayloadAudit(CASE/'payload_audit',counter=object());checks=[]
    for item in graph['actual_repair_closures']:
        event=item['event'];request=event['model_request'];key=event['node']
        snapshot=next(s for s in snapshots if s['nodes'].get(key,{}).get('resolved_by')and s['nodes'][key]['resolved_by']['request']==request)
        node=snapshot['nodes'][key];floor=node['last_edit_version'];failure=node['observed_failure']['state_version']
        assert floor>failure
        payload=next(p for p in receipts if p['request']==request)
        body=json.loads(audit.restore(payload['payload_manifest']))
        actual_images=[]
        for message in body['messages']:
            for part in message.get('content',[])if isinstance(message.get('content'),list)else[]:
                if part.get('type')=='image_url':
                    with Image.open(io.BytesIO(base64.b64decode(part['image_url']['url'].split(',',1)[1])))as im:
                        actual_images.append(im.convert('RGB').copy())
        for proof in item['proofs']:
            for claim in proof['claims']:
                for foot in claim['observation_footprints']:
                    assert foot['state_version']>=floor
                    ev=evidence[foot['evidence_id']]
                    with Image.open(CASE/'memory'/ev['file'])as im:
                        pixels=hashlib.sha256(im.convert('RGB').tobytes()).hexdigest()
                    method=None
                    for im in actual_images:
                        if hashlib.sha256(im.tobytes()).hexdigest()==pixels:
                            method='exact_crop_pixels';break
                    if method is None:
                        action=next(a for a in lines(CASE/'actions.jsonl')if a['image_id']==foot['root_image_id'])
                        with Image.open(CASE/f"{action['step']:04d}.png")as source:
                            source=source.convert('RGB')
                            root_pixels=hashlib.sha256(source.tobytes()).hexdigest()
                            for im in actual_images:
                                if im.size==source.size and hashlib.sha256(im.tobytes()).hexdigest()==root_pixels:
                                    if hashlib.sha256(im.crop(tuple(foot['region'])).tobytes()).hexdigest()==pixels:
                                        method='full_original_frame_with_exact_same_fixed_subregion';break
                    assert method,'Actual closure input lacks the scoped evidence pixels'
                    checks.append({'node':key,'request':request,'failure_version':failure,'post_discovery_action_version':floor,
                        'evidence_version':foot['state_version'],'evidence_id':foot['evidence_id'],
                        'actual_provider_input_covers_same_scoped_RGB':True,'input_evidence_form':method,
                        'wire_sha256':payload['wire_sha256'],
                        'local_M_only':True,'parent_or_global_completion_inferred':False})
    return checks


def artifact_styles():
    import openpyxl
    from desktop_env.evaluators.metrics.utils import load_xlsx_styles
    task=read(RUN/'task.json');cache=RUN/'cache/memory'/task['id']
    result=cache/task['evaluator']['result']['dest'];gold=cache/task['evaluator']['expected']['dest']
    if not result.exists()or not gold.exists():return {'available':False}
    rule=next(r for r in task['evaluator']['options']['rules']if r['type']=='style')
    # Use exactly the same effective-style extractor as the unchanged native
    # rule, including conditional formatting and blank-region extents.
    sheet=rule['sheet_idx0'][2:]
    if rule['sheet_idx0'].startswith('RI'):
        sheet=openpyxl.load_workbook(result).sheetnames[int(rule['sheet_idx0'][2:])]
    actual=load_xlsx_styles(openpyxl.load_workbook(result),sheet,str(result),**rule)
    expected=load_xlsx_styles(openpyxl.load_workbook(gold),sheet,str(gold),**rule)
    changes=[{'cell':key,'actual':actual.get(key),'expected':expected.get(key)}for key in sorted(set(actual)|set(expected))
             if actual.get(key)!=expected.get(key)]
    return {'available':True,'after_inference_only':True,'effective_style_differences_count':len(changes),
            'effective_style_differences':changes,
            'missing_effective_red':[k for k in expected if expected[k]==['FFFF0000']and actual.get(k)!=['FFFF0000']],
            'extra_effective_red':[k for k in actual if actual[k]==['FFFF0000']and expected.get(k)!=['FFFF0000']],
            'actual_effective_red_count':sum(v==['FFFF0000']for v in actual.values()),
            'method':'unchanged native load_xlsx_styles, including conditional formats; strict scope remains unchanged'}

