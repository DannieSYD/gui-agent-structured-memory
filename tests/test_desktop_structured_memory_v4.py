"""Bidirectional synthetic evidence checks; no task/application fixtures or network."""
import base64
import copy
import io
import json

import numpy as np
from PIL import Image, ImageDraw
import pytest

from examples.desktop_structured_memory_v4 import StructuredMemory, TaskMemoryCapability, RecordedCapability, unique_translation
from openvlharness.contracts import VirtualCall

GOAL='Set the indicator blue. Preserve the visible caption. Keep all document data unchanged.'
A=[15,40,70,90];B=[90,50,155,110];ANCHOR=[110,5,126,21]


def scene(color='blue',caption='caption',seed=73):
    image=Image.new('RGB',(170,125),'white');draw=ImageDraw.Draw(image)
    draw.rectangle([15,40,69,89],fill=color);draw.text((92,70),caption,fill='black')
    rng=np.random.default_rng(seed)
    image.paste(Image.fromarray(rng.integers(0,255,(16,16,3),dtype=np.uint8)),(110,5))
    return image


def url(image):
    stream=io.BytesIO();image.save(stream,'PNG')
    return 'data:image/png;base64,'+base64.b64encode(stream.getvalue()).decode()


def req(key='r',scope='A',kind='outcome',mode=None):
    item={'id':key,'kind':kind,'source':{'kind':'text','record_id':'record_0000','field':'input.text'},
        'quote':GOAL,'expectation':'The indicator is visibly blue' if kind=='outcome' else 'The specified captured caption pixels remain equal to baseline','scope':[scope]}
    if mode:item['verification_mode']=mode
    return item


def invoke(m,op,**args):
    return TaskMemoryCapability().invoke(VirtualCall('call','Task_Memory',{'op':op,**args}),m)


@pytest.fixture
def memory(tmp_path):
    m=StructuredMemory(tmp_path);m.start([{'type':'text','value':GOAL},{'type':'image','value':url(scene())}])
    assert invoke(m,'decompose',nodes=[{'id':'task','requirements':[req()],'effects':['A']}]).ok
    return m


def extend(m,*requirements):
    assert invoke(m,'decompose',nodes=[{'id':'task','requirements':copy.deepcopy(m.nodes['task']['requirements'])+list(requirements)}]).ok


def bind(m,requirement='r',region=A,image='input_image_1',view='main'):
    result=invoke(m,'bind_target',node_id='task',requirement_id=requirement,source_image_id=image,view_id=view,
        region=region,anchors=[ANCHOR],description='The complete declared visible target',
        coverage_rationale='The fixed region contains the entire declared visible proposition; semantics remain model judged')
    assert result.ok,result.error
    return result.data['binding']


def recall(m,region=A,image='input_image_1'):
    result=invoke(m,'recall',refs=[{'kind':'image','source_image_id':image,'coords':region,'padding':0}])
    assert result.ok,result.error
    return result.data['resolved_refs'][0]['evidence_id']


def claim(evidence,key='r',region=A,view='main'):
    return {'requirement_id':key,'assertion':'The original visible proposition is supported','verdict':'supported',
        'coverage':'full','basis':'model_visual','scope':['untrusted-label'],'unknowns':[],
        'evidence':[{'evidence_id':evidence,'view_id':view,'observation':'Observed these actual pixels','region':region}]}


def verify(m,claims):
    result=invoke(m,'verify',node_id='task',claims=claims,coverage_review='Checked all original outcomes and explicit remaining limits')
    assert result.ok,result.error
    return result.data['verification']


def capture(m,image):
    ref=m.register_image(url(image),provenance='synthetic capture');m.capture_image(ref,'synthetic');return ref


def test_actual_local_state_passes_at_model_level(memory):
    bind(memory);proof=verify(memory,[claim(recall(memory))])
    assert proof['claims'][0]['verified'] and proof['claims'][0]['verification_level']=='M'
    assert memory.nodes['task']['verified'] and proof['external_verification'] is False
    assert np.all(np.asarray(scene())[40:90,15:70]==[0,0,255])
    assert 'model-proposed' in proof['claims'][0]['checked_views'][0]['semantic_mapping']


def test_insufficient_then_new_real_crop_passes_same_fixed_target(memory):
    bind(memory);left=[15,40,40,90];right=[40,40,70,90];item=claim(recall(memory,left),region=left)
    assert not verify(memory,[item])['claims'][0]['verified']
    item['evidence'].append(claim(recall(memory,right),region=right)['evidence'][0])
    assert verify(memory,[item])['claims'][0]['verified']


def test_scope_relabel_cannot_fill_the_unobserved_gap(memory):
    bind(memory);small=[15,40,35,90];item=claim(recall(memory,small),region=small)
    before=verify(memory,[item])['claims'][0]
    item['evidence'][0]['scope']=['whole-document'];item['scope']=['whole-document']
    after=verify(memory,[item])['claims'][0]
    assert not after['verified'] and after['runtime_issues']==before['runtime_issues']
    assert after['observation_footprints']==before['observation_footprints']
    assert after['scope_labels_used_for_coverage'] is False


def test_target_cannot_be_shrunk_after_failed_proof(memory):
    bind(memory);before=copy.deepcopy(memory.bindings)
    result=invoke(memory,'bind_target',node_id='task',requirement_id='r',source_image_id='input_image_1',
        region=[15,40,25,50],anchors=[ANCHOR],description='An easy fragment',coverage_rationale='Inspect only a smaller easy fragment instead')
    assert not result.ok and memory.bindings==before


@pytest.mark.parametrize('field,value',[('scope',['smaller']),('expectation','Only a tiny fragment'),('verification_mode','visible_pixels_equal'),('kind','preservation')])
def test_original_proposition_mode_and_extent_cannot_be_rewritten(memory,field,value):
    item=copy.deepcopy(memory.nodes['task']['requirements'][0]);item[field]=value
    before=copy.deepcopy(memory.nodes);registry=copy.deepcopy(memory.original_obligations)
    result=invoke(memory,'decompose',nodes=[{'id':'task','requirements':[item],'effects':['smaller'] if field=='scope' else ['A']}])
    assert not result.ok and memory.nodes==before and memory.original_obligations==registry


def test_original_requirement_cannot_be_dropped(memory):
    before=copy.deepcopy(memory.nodes)
    assert not invoke(memory,'decompose',nodes=[{'id':'task','requirements':[]}]).ok
    assert memory.nodes==before


def test_duplicate_and_nested_same_source_do_not_become_independent(memory):
    bind(memory);evidence=recall(memory);crop=memory.evidence[evidence]['image_id']
    assert recall(memory,[0,0,55,50],crop)==evidence
    item=claim(evidence);item['evidence']*=3;checked=verify(memory,[item])['claims'][0]
    assert checked['verified'] and checked['unique_source_frames']==1 and len(checked['observation_footprints'])==1


def test_context_tracking_accepts_a_real_translated_view(memory):
    bind(memory);memory.action_changed();shifted=Image.new('RGB',(190,145),'gray');shifted.paste(scene(),(7,9))
    image=capture(memory,shifted);region=[22,49,77,99]
    checked=verify(memory,[claim(recall(memory,region,image),region=region)])['claims'][0]
    assert checked['verified'] and checked['checked_views'][0]['tracking']['translation']==[7,9]


def test_scope_label_cannot_identify_a_different_real_context(memory):
    bind(memory);memory.action_changed();image=capture(memory,scene(seed=91))
    checked=verify(memory,[claim(recall(memory,image=image))])['claims'][0]
    assert not checked['verified'] and any('anchor is absent' in x for x in checked['runtime_issues'])


def test_real_bounded_preservation_passes_P_but_not_global(memory):
    extend(memory,req('local','B','preservation','visible_pixels_equal'),req('global','world','preservation'))
    bind(memory,'local',B);memory.action_changed();image=capture(memory,scene('red'));evidence=recall(memory,B,image)
    proof=verify(memory,[claim(evidence,'local',B),claim(evidence,'global',B)]);local,global_=proof['claims']
    assert np.array_equal(np.asarray(scene('red'))[50:110,90:155],np.asarray(scene('blue'))[50:110,90:155])
    assert local['verified'] and local['verification_level']=='P'
    assert local['checked_views'][0]['comparison']['changed_pixels']==0
    assert not global_['verified'] and any('resource-global preservation' in x for x in global_['runtime_issues'])
    assert not memory.nodes['task']['verified']


def test_real_changed_pixels_reject_P(memory):
    extend(memory,req('local','B','preservation','visible_pixels_equal'));bind(memory,'local',B)
    memory.action_changed();image=capture(memory,scene(caption='changed'))
    checked=verify(memory,[claim(recall(memory,B,image),'local',B)])['claims'][0]
    assert not checked['verified'] and any('pixels changed' in x for x in checked['runtime_issues'])


def test_one_frame_cannot_fake_before_after(memory):
    extend(memory,req('local','B','preservation','visible_pixels_equal'));bind(memory,'local',B)
    checked=verify(memory,[claim(recall(memory,B),'local',B)])['claims'][0]
    assert not checked['verified'] and any('one captured frame' in x for x in checked['runtime_issues'])


def test_required_view_slots_cannot_be_omitted(memory):
    item=req('multi');item['views']=[{'id':'left','description':'Full left component'},{'id':'right','description':'Full right component'}]
    extend(memory,item);bind(memory,'multi',A,view='left')
    checked=verify(memory,[claim(recall(memory),'multi',view='left')])['claims'][0]
    assert not checked['verified'] and any('fixed view right' in x for x in checked['runtime_issues'])


def test_local_change_stales_relevant_claim_and_preserves_unrelated_claim(memory):
    extend(memory,req('other','B'));bind(memory);bind(memory,'other',B)
    verify(memory,[claim(recall(memory)),claim(recall(memory,B),'other',B)])
    assert memory.nodes['task']['verified'];memory.action_changed()
    claims=memory.nodes['task']['verification']['claims']
    assert not claims[0]['verified'] and claims[1]['verified']
    image=capture(memory,scene())
    assert all(c['verified'] for c in verify(memory,[claim(recall(memory,image=image)),claim(recall(memory,B,image),'other',B)])['claims'])


def test_unknown_effects_stale_all_and_reobservation_revalidates(memory):
    bind(memory);evidence=recall(memory);verify(memory,[claim(evidence)])
    memory.nodes['task']['effects']=['*'];memory.action_changed()
    assert not memory.nodes['task']['verified']
    assert not verify(memory,[claim(evidence)])['claims'][0]['verified']
    image=capture(memory,scene());assert verify(memory,[claim(recall(memory,image=image))])['claims'][0]['verified']


def test_invalid_parameters_are_atomic_without_recovery_recursion(memory):
    bind(memory);verify(memory,[claim(recall(memory))]);before=copy.deepcopy(memory.nodes)
    bindings=copy.deepcopy(memory.bindings);focus=memory.focus;version=memory.state_version
    for _ in range(3):
        invalid=claim(next(iter(memory.evidence)));invalid['evidence'][0]['region']=[0,0,170,125]
        result=invoke(memory,'verify',node_id='task',claims=[invalid])
        assert not result.ok and result.error['details']['recovery_child_required'] is False
        assert memory.nodes==before and memory.bindings==bindings and memory.focus==focus and memory.state_version==version
    assert len(memory.nodes)==1


def test_flat_or_ambiguous_context_is_not_a_trusted_binding(memory):
    before=copy.deepcopy(memory.bindings)
    result=invoke(memory,'bind_target',node_id='task',requirement_id='r',source_image_id='input_image_1',region=A,
        anchors=[[0,0,8,8]],description='A target',coverage_rationale='Observe the complete original visible target')
    assert not result.ok and memory.bindings==before
    patch=np.asarray(scene())[5:21,110:126]
    with pytest.raises(ValueError,match='multiple locations'):unique_translation(np.tile(patch,(2,2,1)),patch)


def test_late_bad_claim_never_commits_an_earlier_good_claim(memory):
    bind(memory);good=claim(recall(memory));bad=copy.deepcopy(good);bad['requirement_id']='missing'
    before=copy.deepcopy(memory.nodes)
    assert not invoke(memory,'verify',node_id='task',claims=[good,bad]).ok
    assert memory.nodes==before and not (memory.directory/'claim_verifications.jsonl').exists()


def test_user_visible_conclusion_discloses_unknowns_even_when_raw_is_done(memory):
    extend(memory,req('global','world','preservation'));bind(memory);verify(memory,[claim(recall(memory))])
    result=invoke(memory,'finish_review',summary='Actions ended with a global preservation limitation',acknowledge_unverified=True)
    assert result.ok and memory.finish_current()
    output=memory.user_conclusion('Done',0,None)
    assert output['raw_model_prediction']=='Done' and output['status']=='ended_with_unverified_requirements'
    assert 'global' in output['user_visible_text'] and 'unverified' in output['user_visible_text']
    assert len(output['unverified_requirements'])==1
    memory.action_changed();assert not memory.finish_current()


def test_fully_supported_final_output_names_qualified_assurance(memory):
    bind(memory);verify(memory,[claim(recall(memory))]);output=memory.user_conclusion('Done',1,None)
    assert output['status']=='bounded_checks_passed' and not output['unverified_requirements']
    assert 'M is model visual' in output['user_visible_text'] and output['external_verification'] is False


def test_real_agent_loop_has_positive_verification_and_honest_finish(tmp_path):
    from examples.osworld import DesktopCapability,build_desktop_agent
    class Env:
        def step(self,command,pause=2):return {'screenshot':base64.b64decode(url(scene()).split(',')[1])},0,command=='DONE',{}
    m=StructuredMemory(tmp_path/'memory');desktop=DesktopCapability(Env(),tmp_path/'desktop',max_steps=None)
    agent=build_desktop_agent({'alias':'kimi-k3','base':'https://example.invalid/v1','key':'offline'},desktop,max_iterations=12)
    agent.memory_factory=lambda:m;agent.capabilities={n:RecordedCapability(c) for n,c in agent.capabilities.items()}
    agent.capabilities['Task_Memory']=TaskMemoryCapability();agent.json_schema=[c.public_schema() for c in agent.capabilities.values()]
    agent.adapter.profile={**agent.adapter.profile,'extra_final_request':False};requests=[]
    def respond(payload):
        n=len(requests);requests.append(payload);m.note_model_request(payload,n+1)
        if n==0:name,args='Task_Memory',{'op':'decompose','nodes':[{'id':'task','requirements':[req()],'effects':['A']}]}
        elif n==1:name,args='Task_Memory',{'op':'recall','refs':[{'kind':'text','record_id':'record_0000','field':'input.text'},{'kind':'mermaid','snapshot_id':'snapshot_0002','node_id':'task'},{'kind':'image','source_image_id':'input_image_1','coords':A,'padding':0}]}
        elif n==2:name,args='Desktop_Action',{'command':'WAIT'}
        elif n==3:name,args='Task_Memory',{'op':'bind_target','node_id':'task','requirement_id':'r','source_image_id':desktop.steps[-1]['image_id'],'region':A,'anchors':[ANCHOR],'description':'Complete visible indicator','coverage_rationale':'This bound contains the entire originally requested visible indicator'}
        elif n==4:name,args='Task_Memory',{'op':'recall','refs':[{'kind':'image','source_image_id':desktop.steps[-1]['image_id'],'coords':A,'padding':0}]}
        elif n==5:name,args='Task_Memory',{'op':'verify','node_id':'task','claims':[claim(list(m.evidence)[-1])],'coverage_review':'All declared visual outcomes have complete current fixed-view evidence'}
        elif n==6:name,args='Task_Memory',{'op':'finish_review','summary':'Bounded visual check passed at M; no external semantic guarantee','acknowledge_unverified':True}
        elif n==7:name,args='Desktop_Action',{'command':'DONE'}
        else:return {'choices':[{'message':{'role':'assistant','content':'<answer>Bounded visual check passed at M; not external scoring.</answer>'},'finish_reason':'stop'}]}
        return {'choices':[{'message':{'role':'assistant','content':'','tool_calls':[{'id':str(n),'type':'function','function':{'name':name,'arguments':json.dumps(args)}}]},'finish_reason':'tool_calls'}]}
    agent.adapter.requester=respond
    result=agent.generate([{'type':'text','value':GOAL},{'type':'image','value':url(scene())}])
    assert len(requests)==9 and len(desktop.steps)==2 and m.nodes['task']['verified']
    assert not any(not r['ok'] for t in result['extra_records']['trajectory']['chat_history'] for r in t['tool_responses'])


def test_pixel_equality_cannot_substitute_for_an_arbitrary_outcome(memory):
    before=copy.deepcopy(memory.nodes)
    result=invoke(memory,'decompose',nodes=[{'id':'new','requirements':[req('outcome',mode='visible_pixels_equal')]}])
    assert not result.ok and memory.nodes==before


def test_observed_change_overrides_a_false_readonly_declaration(memory):
    bind(memory);verify(memory,[claim(recall(memory))]);assert memory.nodes['task']['verified']
    memory.nodes['task']['effects']=[];memory.action_changed();capture(memory,scene('red'))
    checked=memory.nodes['task']['verification']['claims'][0]
    assert not checked['verified'] and checked['check_status']=='observed_pixels_changed'
    assert checked['latest_pixel_derivation']['comparisons'][0]['changed_pixels']>0


def test_unrelated_visible_change_revalidates_by_actual_pixel_derivation(memory):
    bind(memory);verify(memory,[claim(recall(memory))])
    memory.nodes['task']['effects']=['*'];memory.action_changed();assert not memory.nodes['task']['verified']
    image=capture(memory,scene(caption='new caption outside target'))
    checked=memory.nodes['task']['verification']['claims'][0]
    assert checked['verified'] and memory.nodes['task']['verified']
    assert checked['check_status']=='verified_by_recorded_pixel_derivation'
    derived=checked['latest_pixel_derivation'];assert derived['equal']
    assert derived['comparisons'][0]['current_image_id']==image


def test_missing_goal_review_cannot_be_rendered_as_complete(memory):
    bind(memory);evidence=recall(memory)
    result=invoke(memory,'verify',node_id='task',claims=[claim(evidence)])
    assert result.ok and result.data['verification']['claims'][0]['verified']
    assert not memory.nodes['task']['verified']
    output=memory.user_conclusion('Done',1,None)
    assert output['status']=='ended_with_unverified_requirements' and output['unresolved_reviews']
    assert 'Unresolved goal review' in output['user_visible_text']
