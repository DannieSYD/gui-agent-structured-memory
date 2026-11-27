"""Adversarial scope relabels, pixel unions and honest incomplete termination."""
import base64
import copy
import io
import json
import random

from PIL import Image
import pytest

from examples.desktop_structured_memory_v3 import (
    RecordedCapability, StructuredMemory, TaskMemoryCapability, covered_rectangle)
from openvlharness.contracts import CapabilityResult, VirtualCall

GOAL = 'Activate the indicator. Preserve the caption and all other document content.'


def image_url(color='navy'):
    stream = io.BytesIO(); Image.new('RGB', (96, 64), color).save(stream, 'PNG')
    return 'data:image/png;base64,' + base64.b64encode(stream.getvalue()).decode()


def invoke(store, op, **kwargs):
    return TaskMemoryCapability().invoke(VirtualCall('memory', 'Task_Memory', {'op': op, **kwargs}), store)


def requirement(kind='outcome', scope='document'):
    return {'id': 'criterion', 'kind': kind,
        'source': {'kind': 'text', 'record_id': 'record_0000', 'field': 'input.text'},
        'quote': GOAL, 'expectation': 'The requested outcome and constraints hold', 'scope': [scope]}


@pytest.fixture
def memory(tmp_path):
    store = StructuredMemory(tmp_path)
    store.start([{'type': 'text', 'value': GOAL}, {'type': 'image', 'value': image_url()}])
    assert invoke(store, 'decompose', nodes=[{'id': 'task', 'requirements': [requirement()], 'effects': ['document']}]).ok
    return store


def recall(store, region=(0, 0, 48, 64), image='input_image_1'):
    result = invoke(store, 'recall', refs=[{'kind': 'image', 'source_image_id': image, 'coords': list(region), 'padding': 0}])
    assert result.ok, result
    return result.data['resolved_refs'][0]['evidence_id']


def claim(evidence, scope='document#panel', region=(0, 0, 48, 64)):
    return {'requirement_id': 'criterion', 'assertion': 'All document content is unchanged',
        'verdict': 'supported', 'coverage': 'full', 'basis': 'model_visual', 'scope': ['document'], 'unknowns': [],
        'evidence': [{'evidence_id': evidence, 'observation': 'Observed the displayed region', 'scope': [scope], 'region': list(region)}]}


def verify(store, item):
    result = invoke(store, 'verify', node_id='task', claims=[item], coverage_review='Reviewed original outcome and preservation limits')
    assert result.ok, result
    return result.data['verification']['claims'][0]


def test_scope_relabel_cannot_clear_unknowns_or_expand_actual_coverage(memory):
    evidence = recall(memory);item = claim(evidence)
    first = verify(memory, item)
    item['evidence'][0]['scope'] = ['document']
    item['assertion'] += ' everywhere, including invisible parts'
    second = verify(memory, item)
    assert first['observation_footprints'] == second['observation_footprints']
    assert first['runtime_issues'] == second['runtime_issues']
    assert second['resource_coverage'] == 'unknown' and not memory.nodes['task']['verified']
    assert not second['scope_labels_used_for_coverage']


def test_first_self_reported_global_tag_is_also_untrusted(memory):
    result = verify(memory, claim(recall(memory), scope='document'))
    assert result['resource_coverage'] == 'unknown'
    assert any('scope labels cannot establish' in x for x in result['runtime_issues'])
    assert not memory.nodes['task']['verified']


def test_final_local_crop_is_not_global_preservation_evidence(memory):
    invoke(memory, 'decompose', nodes=[{'id': 'task', 'requirements': [requirement('preservation')]}])
    result = verify(memory, claim(recall(memory)))
    assert result['preservation_status'] == 'unknown'
    assert any('lacks baseline/current comparison' in x for x in result['runtime_issues'])


def test_duplicate_and_overlapping_crops_cannot_fill_an_unobserved_gap(memory):
    evidence = recall(memory, (0, 0, 40, 64));item = claim(evidence, region=(0, 0, 40, 64))
    item['evidence'] *= 4
    item['targets'] = [{'root_image_id': 'input_image_1', 'region': [0, 0, 96, 64]}]
    result = verify(memory, item)
    assert not result['pixel_targets'][0]['covered']
    assert len(result['observation_footprints']) == 1 and result['unique_source_frames'] == 1


def test_real_new_region_can_expand_union_coverage_without_promoting_semantics(memory):
    left = recall(memory);item = claim(left)
    item['targets'] = [{'root_image_id': 'input_image_1', 'region': [0, 0, 96, 64]}]
    assert not verify(memory, item)['pixel_targets'][0]['covered']
    right = recall(memory, (48, 0, 96, 64))
    item['evidence'].append(claim(right, region=(48, 0, 96, 64))['evidence'][0])
    result = verify(memory, item)
    assert result['pixel_targets'][0]['covered'] and len(result['observation_footprints']) == 2
    assert result['resource_coverage'] == 'unknown' and not memory.nodes['task']['verified']


def test_rectangle_union_matches_raster_oracle_with_overlaps_and_gaps():
    rng = random.Random(137)
    for _ in range(200):
        rectangles = []
        for _ in range(rng.randrange(12)):
            a,c = sorted(rng.sample(range(-2, 9), 2));b,d = sorted(rng.sample(range(-2, 9), 2))
            rectangles.append([a,b,c,d])
        expected = all(any(a <= x < c and b <= y < d for a,b,c,d in rectangles) for x in range(6) for y in range(6))
        assert covered_rectangle([0,0,6,6], rectangles) == expected


def test_different_frame_with_same_scope_does_not_cover_the_target_frame(memory):
    evidence = recall(memory);other = memory.register_image(image_url(), provenance='synthetic second capture')
    memory.capture_image(other, 'synthetic')
    item = claim(evidence);item['targets'] = [{'root_image_id': other, 'region': [0, 0, 48, 64]}]
    assert not verify(memory, item)['pixel_targets'][0]['covered']


def pair(memory, same=True):
    before = recall(memory)
    memory.action_changed()
    image = memory.register_image(image_url('navy' if same else 'orange'), provenance='synthetic')
    memory.capture_image(image, 'synthetic action')
    after = recall(memory, image=image)
    comparison = {'before_evidence_id': before, 'after_evidence_id': after,
                  'before_region': [0,0,48,64], 'after_region': [0,0,48,64]}
    return before,after,comparison


def test_checked_before_after_equality_has_only_a_pixel_guarantee(memory):
    invoke(memory,'decompose',nodes=[{'id':'task','requirements':[requirement('preservation')]}])
    _,after,comparison = pair(memory)
    item=claim(after);item['comparisons']=[comparison]
    result=verify(memory,item)
    assert result['pixel_comparisons'][0]['equal']
    assert result['pixel_comparisons'][0]['changed_pixels']==0
    assert result['preservation_status']=='unknown' and not memory.nodes['task']['verified']
    assert not any('lacks baseline/current comparison' in x for x in result['runtime_issues'])


def test_pixel_comparison_reports_real_changes_and_does_not_hide_them(memory):
    _,after,comparison=pair(memory,same=False)
    item=claim(after);item['comparisons']=[comparison]
    result=verify(memory,item)
    assert result['pixel_comparisons'][0]['changed_pixels']==48*64
    assert not result['pixel_comparisons'][0]['equal']


def test_same_source_recall_is_not_before_after_and_failure_is_atomic(memory):
    evidence=recall(memory);item=claim(evidence)
    item['comparisons']=[{'before_evidence_id':evidence,'after_evidence_id':evidence,
        'before_region':[0,0,48,64],'after_region':[0,0,48,64]}]
    nodes=copy.deepcopy(memory.nodes);focus=memory.focus;version=memory.state_version
    result=invoke(memory,'verify',node_id='task',claims=[item])
    assert not result.ok and 'not before/after' in result.error['message']
    assert memory.nodes==nodes and memory.focus==focus and memory.state_version==version
    assert len(memory.nodes)==1


def test_late_bad_claim_does_not_commit_earlier_assessments(memory):
    item=claim(recall(memory));bad=copy.deepcopy(item);bad['requirement_id']='unknown'
    nodes=copy.deepcopy(memory.nodes)
    result=invoke(memory,'verify',node_id='task',claims=[item,bad])
    assert not result.ok and memory.nodes==nodes
    assert not (memory.directory/'claim_verifications.jsonl').exists()


def test_outside_pixels_rejected_without_recursive_recovery(memory):
    item=claim(recall(memory));item['evidence'][0]['region']=[0,0,96,64]
    nodes=copy.deepcopy(memory.nodes)
    for _ in range(3):
        result=invoke(memory,'verify',node_id='task',claims=[item])
        assert not result.ok and result.error['details']['recovery_child_required'] is False
        assert memory.nodes==nodes and len(memory.nodes)==1


def test_historical_observation_cannot_be_relabelled_current(memory):
    item=claim(recall(memory));memory.action_changed()
    result=verify(memory,item)
    assert any('historical' in x for x in result['runtime_issues'])
    item['evidence'][0]['scope']=['*','document']
    assert any('historical' in x for x in verify(memory,item)['runtime_issues'])


def test_finish_review_preserves_unassessed_unknowns_without_marking_done(memory):
    result=invoke(memory,'finish_review',summary='Ending with explicitly unverified resource preservation',acknowledge_unverified=True)
    assert result.ok and memory.finish_current()
    obligation=result.data['finish_review']['all_obligations'][0]
    assert obligation['model_verdict']=='unassessed' and not obligation['verified']
    assert not memory.nodes['task']['verified'] and memory.nodes['task']['status']=='unconfirmed'
    memory.action_changed();assert not memory.finish_current()


def test_scope_or_goal_revision_requires_a_new_finish_review(memory):
    invoke(memory,'finish_review',summary='Ending with clearly retained unknown constraints',acknowledge_unverified=True)
    assert memory.finish_current()
    assert invoke(memory,'decompose',nodes=[{'id':'task','requirements':[requirement(scope='different-resource')],
        'effects':['different-resource']}]).ok
    assert not memory.finish_current()


def test_no_acknowledgement_cannot_end_or_mutate_facts(memory):
    nodes=copy.deepcopy(memory.nodes)
    result=invoke(memory,'finish_review',summary='Pretend everything has been proved')
    assert not result.ok and memory.finish_receipt is None and memory.nodes==nodes


def test_real_agent_can_finish_with_retained_unknowns_without_network(tmp_path):
    from examples.osworld import DesktopCapability,build_desktop_agent
    class Env:
        def step(self,command,pause=2):
            return {'screenshot':base64.b64decode(image_url('orange').split(',')[1])},0,command=='DONE',{}
    store=StructuredMemory(tmp_path/'memory');desktop=DesktopCapability(Env(),tmp_path/'desktop',max_steps=None)
    agent=build_desktop_agent({'alias':'kimi-k3','base':'https://example.invalid/v1','key':'offline-test'},desktop,max_iterations=10)
    agent.memory_factory=lambda:store
    agent.capabilities={name:RecordedCapability(cap) for name,cap in agent.capabilities.items()}
    agent.capabilities['Task_Memory']=TaskMemoryCapability();agent.json_schema=[cap.public_schema() for cap in agent.capabilities.values()]
    agent.adapter.profile={**agent.adapter.profile,'extra_final_request':False};requests=[]
    def respond(payload):
        n=len(requests);requests.append(payload);store.note_model_request(payload,n+1)
        if n==0:name,args='Task_Memory',{'op':'decompose','nodes':[{'id':'task','requirements':[requirement('preservation'),{**requirement(),'id':'outcome'}],'effects':['document']}]}
        elif n==1:name,args='Task_Memory',{'op':'recall','refs':[
            {'kind':'text','record_id':'record_0000','field':'input.text'},
            {'kind':'mermaid','snapshot_id':'snapshot_0001','node_id':'task'},
            {'kind':'image','source_image_id':'input_image_1','coords':[0,0,48,64],'padding':0}]}
        elif n==2:name,args='Desktop_Action',{'command':'WAIT'}
        elif n==3:name,args='Task_Memory',{'op':'recall','refs':[{'kind':'image','source_image_id':desktop.steps[-1]['image_id'],'coords':[0,0,48,64],'padding':0}]}
        elif n==4:
            item=claim(list(store.evidence)[-1]);name,args='Task_Memory',{'op':'verify','node_id':'task','claims':[item],'coverage_review':'Some preservation constraints cannot be verified through these pixels'}
        elif n==5:name,args='Task_Memory',{'op':'finish_review','summary':'Requested actions performed; global preservation remains unverified','acknowledge_unverified':True}
        elif n==6:name,args='Desktop_Action',{'command':'DONE'}
        else:return {'choices':[{'message':{'role':'assistant','content':'<answer>Done, with global preservation unverified</answer>'},'finish_reason':'stop'}]}
        return {'choices':[{'message':{'role':'assistant','content':'','tool_calls':[{'id':str(n),'type':'function','function':{'name':name,'arguments':json.dumps(args)}}]},'finish_reason':'tool_calls'}]}
    agent.adapter.requester=respond
    result=agent.generate([{'type':'text','value':GOAL},{'type':'image','value':image_url()}])
    assert len(requests)==8 and len(desktop.steps)==2 and 'unverified' in result['prediction']
    assert not store.nodes['task']['verified'] and store.finish_receipt['all_obligations']
    assert not any(not r['ok'] for t in result['extra_records']['trajectory']['chat_history'] for r in t['tool_responses'])
