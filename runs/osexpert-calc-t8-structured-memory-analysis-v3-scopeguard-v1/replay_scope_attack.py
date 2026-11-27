"""Offline replay of old declarations against v3; not another inference/eval."""
import base64
import copy
import json
from pathlib import Path
import tempfile

from examples.desktop_structured_memory_v3 import StructuredMemory

HERE=Path(__file__).resolve().parent
OLD=HERE.parent/'osexpert-calc-t8-structured-memory-v2_2-v1/memory/libreoffice_calc/libreoffice_calc_T8/memory'
records=[json.loads(x) for x in (OLD/'records.jsonl').read_text().splitlines()]
rows=[]
for record in records:
    if record['tool']=='Task_Memory' and record['ok']:
        args=json.loads(record['input']['text'])
        if args.get('op')=='verify' and args.get('node_id')=='task' and args.get('claims'):
            rows.append((record,args))
assert len(rows)>=2
original=[]
for record,args in rows[-2:]:
    snapshot=json.loads((OLD/(record['input']['mermaid']+'.json')).read_text())
    with tempfile.TemporaryDirectory(prefix='v3-scope-replay-') as directory:
        memory=StructuredMemory(directory)
        memory.nodes=copy.deepcopy(snapshot['nodes']);memory.state_version=snapshot['state_version']
        for line in (OLD/'evidence_reads.jsonl').read_text().splitlines():
            for item in json.loads(line)['resolved']:
                memory.evidence[item['evidence_id']]=copy.deepcopy(item['provenance'])
                e=item['provenance']
                if e['kind']=='image':
                    data='data:image/png;base64,'+base64.b64encode((OLD/e['file']).read_bytes()).decode()
                    memory.state.images.registry[e['image_id']]={'data_url':data}
        proof=memory.verify('task',args['claims'],coverage_review=args.get('coverage_review',''))
        result={'source_record':record['id'],'source_snapshot':snapshot['id'],'state_version':snapshot['state_version'],
            'semantic_verification':proof['semantic_verification'],'node_verified':memory.nodes['task']['verified'],
            'claims':{c['requirement_id']:{'footprints':c['observation_footprints'],'resource_coverage':c['resource_coverage'],
                'preservation_status':c['preservation_status'],'issues':c['runtime_issues'],
                'proposed_link_scopes':[x.get('scope',[]) for x in c['evidence']]} for c in proof['claims']}}
        assert not result['semantic_verification'] and not result['node_verified']
        assert all(c['resource_coverage']=='unknown' for c in result['claims'].values())
        original.append(result)
result={'offline_counterfactual_only':True,'new_model_requests':0,'native_grade_changed':False,'raw_v2_2_files_modified':False,
        'description':'Both old pre-relabel and post-relabel root declarations retain unknown resource coverage under v3; real image bytes supplied from frozen observations. This does not re-evaluate native task outcome.',
        'replays':original}
(HERE/'scope_attack_replay.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
print(json.dumps({'replayed_records':[x['source_record'] for x in original],'semantic_verifications':0,'resource_coverage':'unknown','new_model_requests':0}))
