"""Independent finite-pixel checks, after inference; no semantic oracle."""
import hashlib
import json
from pathlib import Path

import numpy as np
from PIL import Image


def lines(path):
    return [json.loads(x)for x in path.read_text().splitlines()]if path.exists()else[]


def audit(directory):
    directory=Path(directory);memory=directory/'memory/derived'
    image_map={'input_image_1':directory/'0000.png'}
    for action in lines(directory/'actions.jsonl'):
        image_map[action['image_id']]=directory/f"{action['step']:04d}.png"
    frames={}
    def frame(key):
        if key not in frames:
            with Image.open(image_map[key])as image:frames[key]=np.array(image.convert('RGB'))
        return frames[key]
    evidence={e['evidence_id']:e['provenance']for row in lines(memory/'evidence_reads.jsonl')for e in row['resolved']}
    crop_checks=[]
    for key,item in evidence.items():
        if item['kind']!='image':continue
        path=memory/item['file'];assert hashlib.sha256(path.read_bytes()).hexdigest()==item['sha256']
        a,b,c,d=item['region']
        with Image.open(path)as image:actual=np.array(image.convert('RGB'))
        assert np.array_equal(actual,frame(item['root_image_id'])[b:d,a:c])
        crop_checks.append({'evidence_id':key,'exact_root_pixels_match':True})
    bindings={b['id']:b for b in lines(memory/'target_bindings.jsonl')}
    checks=[]
    proofs=lines(memory/'claim_verifications.jsonl')
    for proof in proofs:
        assert proof['external_verification']is False
        for claim in proof['claims']:
            assert not claim['scope_labels_used_for_coverage']
            if claim['verified']:assert claim['verification_level']in{'M','P'}and not claim['runtime_issues']
            for view in claim['checked_views']:
                binding=bindings[view['binding_id']];source,current=frame(binding['source_image_id']),frame(view['root_image_id'])
                assert hashlib.sha256(source.tobytes()).hexdigest()==binding['source_frame_RGB_sha256']
                dx,dy=view['tracking']['translation']
                for anchor in view['tracking'].get('selected_anchors',binding['anchors']):
                    a,b,c,d=anchor['region'];patch=source[b:d,a:c]
                    assert hashlib.sha256(patch.tobytes()).hexdigest()==anchor['RGB_sha256']
                    assert np.array_equal(patch,current[b+dy:d+dy,a+dx:c+dx])
                a,b,c,d=binding['region'];x,y,z,t=view['target_region']
                assert [a+dx,b+dy,c+dx,d+dy]==[x,y,z,t]
                mask=np.zeros((t-y,z-x),dtype=bool)
                for footprint in claim['observation_footprints']:
                    if footprint['root_image_id']!=view['root_image_id']:continue
                    ev=evidence[footprint['evidence_id']]
                    assert ev['sha256']==footprint['crop_sha256']
                    aa,bb,cc,dd=footprint['region'];aa,bb,cc,dd=max(aa,x),max(bb,y),min(cc,z),min(dd,t)
                    if aa<cc and bb<dd:mask[bb-y:dd-y,aa-x:cc-x]=True
                if claim['verified']:assert mask.all()
                if view.get('comparison'):
                    changed=int(np.count_nonzero(np.any(source[b:d,a:c]!=current[y:t,x:z],axis=2)))
                    assert changed==view['comparison']['changed_pixels']
                    if claim['verified']:assert changed==0
                checks.append({'binding_id':binding['id'],'root_image_id':view['root_image_id'],
                               'actual_context_pixels_match':True,'independent_pixel_coverage':bool(mask.all()),
                               'bounded_P_equality_checked':bool(view.get('comparison'))})
    rechecks=lines(memory/'view_rechecks.jsonl')
    for recheck in rechecks:
        for comparison in recheck['comparisons']:
            before,after=frame(comparison['reference_image_id']),frame(comparison['current_image_id'])
            a,b,c,d=comparison['reference_region'];x,y,z,t=comparison['current_region']
            changed=int(np.count_nonzero(np.any(before[b:d,a:c]!=after[y:t,x:z],axis=2)))
            assert changed==comparison['changed_pixels']
        assert recheck['equal']==all(c['changed_pixels']==0 for c in recheck['comparisons'])
    return {'crop_checks':crop_checks,'checked_views':checks,'pixel_rechecks_checked':len(rechecks),
            'positive_claim_events':{level:sum(c['verified']and c['verification_level']==level for p in proofs for c in p['claims'])for level in ['M','P']},
            'semantic_mapping_remains_model_judged':True,'native_grade_is_separate':True}
