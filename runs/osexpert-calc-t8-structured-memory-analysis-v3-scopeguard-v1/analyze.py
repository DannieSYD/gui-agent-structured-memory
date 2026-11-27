"""Post-inference v3 audit; never writes raw episodes or calls a model/VM."""
import collections
import copy
import hashlib
import importlib.util
import json
from pathlib import Path

import numpy as np
from PIL import Image

HERE=Path(__file__).resolve().parent
PROJECT=HERE.parents[1]
RUN=PROJECT/'runs/osexpert-calc-t8-structured-memory-v3-scopeguard-v1'
TASK='libreoffice_calc/libreoffice_calc_T8'


def read(p):return json.loads(Path(p).read_text())
def lines(p):return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def module(name,path):
    spec=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m


old=module('previous_audit',HERE.parent/'osexpert-calc-t8-structured-memory-analysis-v2/analyze.py')
base=module('artifact_audit',HERE.parent/'osexpert-calc-t8-structured-memory-analysis-v1/analyze.py')


def audit_memory(directory):
    result=old.audit_v2(directory)
    root=directory/'memory'
    proofs=lines(root/'claim_verifications.jsonl')
    evidence={item['evidence_id']:item['provenance'] for row in lines(root/'evidence_reads.jsonl') for item in row['resolved']}
    records=lines(root/'records.jsonl');snapshots={p.stem:read(p) for p in sorted(root.glob('snapshot_*.json'))}
    def crop(evidence_id,region):
        e=evidence[evidence_id];a,b,c,d=region;x,y=e['region'][:2]
        assert x<=a<c<=e['region'][2] and y<=b<d<=e['region'][3]
        with Image.open(root/e['file']) as image:return np.array(image.convert('RGBA').crop((a-x,b-y,c-x,d-y)))
    seen={};relabels=[];comparisons=[];target_checks=[]
    for proof in proofs:
        assert proof['kind']=='bounded_observation_assessment'
        assert proof['semantic_verification'] is False and proof['external_verification'] is False
        assert proof['scope_labels_used_for_coverage'] is False
        for claim in proof['claims']:
            assert claim['resource_coverage']=='unknown' and claim['scope_labels_used_for_coverage'] is False
            assert any('scope labels cannot establish' in x for x in claim['runtime_issues'])
            physical=[]
            for footprint in claim['observation_footprints']:
                e=evidence[footprint['evidence_id']]
                assert footprint['root_image_id']==e['root_image_id'] and footprint['state_version']==e['state_version']
                assert footprint['crop_sha256']==e['sha256']
                crop(footprint['evidence_id'],footprint['region'])
                physical.append((footprint['root_image_id'],tuple(footprint['region'])))
            fingerprint=(proof['node'],claim['requirement_id'],tuple(sorted(physical)))
            labels=json.dumps([l.get('scope',[]) for l in claim['evidence']],sort_keys=True)
            if fingerprint in seen and seen[fingerprint]!=labels:
                relabels.append({'node':proof['node'],'requirement':claim['requirement_id'],'state_version':proof['state_version'],
                    'resource_coverage_after':'unknown','unknowns_retained':claim['runtime_issues']})
            seen[fingerprint]=labels
            for target in claim.get('pixel_targets',[]):
                x0,y0,x1,y1=target['region'];assert x0<x1 and y0<y1
                # Independent finite-pixel oracle; target rectangles are screenshots, not resource labels.
                assert (x1-x0)*(y1-y0)<=20_000_000
                mask=np.zeros((y1-y0,x1-x0),dtype=bool)
                for source,rect in physical:
                    if source!=target['root_image_id']:continue
                    a,b,c,d=rect;a,b,c,d=max(a,x0),max(b,y0),min(c,x1),min(d,y1)
                    if a<c and b<d:mask[b-y0:d-y0,a-x0:c-x0]=True
                actual=bool(mask.all());assert actual==target['covered'];target_checks.append({**target,'independent_raster_agrees':True})
            for comparison in claim.get('pixel_comparisons',[]):
                before=evidence[comparison['before_evidence_id']];after=evidence[comparison['after_evidence_id']]
                assert before['root_image_id']!=after['root_image_id'] and before['state_version']==0
                assert after['state_version']==proof['state_version']
                a=crop(comparison['before_evidence_id'],comparison['before_region'])
                b=crop(comparison['after_evidence_id'],comparison['after_region'])
                assert a.shape==b.shape
                changed=int(np.count_nonzero(np.any(a!=b,axis=2)))
                assert changed==comparison['changed_pixels'] and comparison['equal']==(changed==0)
                comparisons.append({**comparison,'independent_pixels_agree':True})
    for snapshot in snapshots.values():
        for node in snapshot['nodes'].values():
            if node['verified']:
                assert node.get('native_verification',{}).get('after_inference_only') is True
                assert node['native_verification']['score']==1
    finish=lines(root/'finish_reviews.jsonl')
    for record in records:
        if record['tool']=='Task_Memory' and record['ok']:
            args=json.loads(record['input']['text'])
            if args['op']=='finish_review':
                data=json.loads(record['output']['text'])['finish_review'];prior=snapshots[record['input']['mermaid']]
                digest=hashlib.sha256(json.dumps({'nodes':prior['nodes'],'state_version':prior['state_version']},sort_keys=True).encode()).hexdigest()
                assert digest==data['facts_digest']
                expected={(key,requirement['id']) for key,node in prior['nodes'].items() for requirement in node['requirements']}
                assert expected=={(x['node_id'],x['requirement_id']) for x in data['all_obligations']}
                assert all(x['verified'] is False for x in data['all_obligations'])
    result.update(scope_labels_ever_used_for_coverage=False,scope_relabel_events=relabels,
        checked_pixel_targets=target_checks,checked_pixel_comparisons=comparisons,
        semantic_verifications_during_inference=0,finish_reviews=finish,
        no_model_snapshot_marked_semantically_verified=True,
        semantic_limit='Only captured pixel extent and optional exact RGBA equality are checked. Resources, correspondence and natural-language meaning remain model judgments. Qualified ending does not certify them.')
    return result


def verify_receipt(path):
    receipt=read(path);root=Path(receipt['root'])
    actual={str(p.relative_to(root)) for p in root.rglob('*') if p.is_file()}
    assert actual==set(receipt['files'])
    for name,item in receipt['files'].items():assert sha(root/name)==item['sha256']
    return {'receipt':str(path),'files':len(actual),'all_unchanged':True,'receipt_sha256':sha(path)}


def main():
    assert read(RUN/'progress.json')['state']=='finished'
    manifest,summary,task=read(RUN/'manifest.json'),read(RUN/'summary.json'),read(RUN/'task.json')
    assert sha(RUN/'task.json')==manifest['task_sha256']
    assert task['evaluator']==read(PROJECT/'benchmarks/osexpert-long-horizon/tasks'/(TASK+'.json'))['evaluator']
    for name,checksum in manifest['source_sha256'].items():assert sha(RUN/'source_snapshot'/name)==checksum
    preserved=[verify_receipt(HERE/(v+'_integrity_before.json')) for v in ['v1','v2_2']]
    base.RUN=RUN;base.audit_memory=audit_memory
    cases={}
    for row in summary['tasks']:
        arm=row['arm'];cache=RUN/'cache'/arm/task['id']
        for asset in manifest['input_assets']:assert sha(cache/asset['cache_name'])==asset['sha256']
        cases[arm]=base.episode(row,arm,task)
        cases[arm]['turn_analysis']=old.turn_metrics(RUN/arm/TASK)
        diagnostics=read(RUN/arm/TASK/'artifact_diagnostics.json')
        cases[arm]['direct_solid_fills']=diagnostics.get('direct_solid_fills')
        if arm=='memory':
            cases[arm]['raw_memory_evidence']=copy.deepcopy(cases[arm]['memory_evidence'])
            cases[arm]['memory_evidence']={**cases[arm]['memory_evidence'],
                'subtask_completion_is_model_verified':False,
                'semantic_verifications_during_inference':0,
                'model_assessments_are_independent_validation':False}
    report={'complete':True,'run':RUN.name,'protocol':manifest['protocol'],'settings':manifest['settings'],
        'rate_queue_policy':manifest.get('rate_queue_policy'),'changes_from_v2_2':manifest['changes_from_v2_2'],
        'capability_changes_from_v2_2':manifest['capability_changes_from_v2_2'],'cases':cases,'preserved':preserved,
        'v2_2_memory':read(HERE.parent/'osexpert-calc-t8-structured-memory-analysis-v2_2-v1/report.json')['cases']['memory'],
        'v1_memory':read(HERE.parent/'osexpert-calc-t8-structured-memory-analysis-v2_2-v1/report.json')['v1_memory'],
        'wall_seconds':summary['wall_seconds'],'native_grader_unchanged':True,'executed_sources_and_inputs_verified':True,
        'limits':manifest['limits']+['One development task; no paired control or generalization claim','Same model budget/tools but changed memory policy and termination; not pure storage ablation'],
        'metadata_correction':read(HERE/'metadata_correction.json'),
        'v3_raw_integrity':verify_receipt(HERE/'v3_integrity_after.json'),
        'scope_attack_replay':read(HERE/'scope_attack_replay.json'),
        'offline_validation':read(HERE/'validation.json')}
    (HERE/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({'complete':True,'native':cases['memory']['score'],'status':cases['memory']['status'],
        'preserved_files':[x['files'] for x in preserved],'semantic_verifications':0}))


if __name__=='__main__':main()
