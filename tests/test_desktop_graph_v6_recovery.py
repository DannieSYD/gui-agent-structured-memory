"""Real geometric recovery and terminal flow, including guards that must stay negative."""
import io
import json

import numpy as np
from PIL import Image,ImageDraw
import pytest
import requests

from examples.desktop_task_graph_v6 import StructuredMemory, TaskMemoryCapability, RecordedCapability
from examples.desktop_graph_context_v6 import GraphWorkingContext
from examples.osworld import DesktopCapability,build_desktop_agent
from openvlharness.contracts import VirtualCall
from test_desktop_task_graph import scene,url,GOAL,REGION,LEFT,ANCHOR,recall,claim,Counter

ALT=[100,88,116,104]


def observed(color,changed_context=False):
    im=scene(color)
    im.paste(Image.fromarray(np.random.default_rng(217).integers(0,255,(16,16,3),dtype=np.uint8)),(100,88))
    if changed_context:ImageDraw.Draw(im).rectangle([100,5,115,20],fill='white')
    return im


@pytest.fixture
def memory(tmp_path):
    m=StructuredMemory(tmp_path/'memory')
    m.start([{'type':'text','value':GOAL+' Keep the rest unchanged.'},{'type':'image','value':url(observed('blue'))}])
    m.decompose([{'id':'task','requirements':[{'id':'r','kind':'outcome','source':{
        'kind':'text','record_id':'record_0000','field':'input.text'},'quote':GOAL,
        'expectation':'The entire indicator is blue','scope':['indicator']}]}])
    return m


def bind(m):m.bind_target('task','r','input_image_1',REGION,[ANCHOR],'Full indicator','These fixed bounds contain the entire declared indicator')


def invoke(m,op,**args):
    return TaskMemoryCapability().invoke(VirtualCall('x','Task_Memory',{'op':op,'node_id':'task',**args}),m)


def test_insufficient_scope_stays_negative_then_exact_missing_region_evidence_can_pass(memory):
    bind(memory);small=recall(memory,'input_image_1',LEFT)
    args={'claims':[claim(small,'r',LEFT)],'coverage_review':'Review the full original indicator, not just its left side'}
    result=invoke(memory,'verify',**args)
    assert result.ok and not result.data['verification_result']['assessed_requirements']['r']
    needs=result.data['evidence_recovery'];assert any(n['reason_code']=='scope_coverage'for n in needs)
    suggested=[o for n in needs for o in n['next_operations']if o['tool']=='Task_Memory']
    assert suggested and suggested[0]['arguments']['refs'][0]['coords']==REGION
    # Cosmetic wording is not new evidence or a new method.
    args['claims'][0]['assertion']='A more confident sentence does not add any new pixels'
    repeat=invoke(memory,'verify',**args)
    assert not repeat.ok and repeat.error['code']=='verification_retry_requires_change'
    full=recall(memory,'input_image_1',REGION)
    good=invoke(memory,'verify',claims=[claim(full,'r',REGION)],coverage_review=args['coverage_review'])
    assert good.ok and memory.nodes['task']['verified']


def test_alternate_original_frame_anchors_recover_location_without_changing_scope_or_baseline(memory):
    bind(memory);original=json.loads(json.dumps(memory.bindings['task/r/main']))
    memory.action_changed()
    image=memory.register_image(url(observed('blue',True)),provenance='current view with changed toolbar context')
    memory.capture_image(image,'Desktop_Action')
    e=recall(memory,image,REGION)
    args={'claims':[claim(e,'r',REGION)],'coverage_review':'The same full indicator in its original fixed target'}
    first=invoke(memory,'verify',**args)
    assert first.ok and not first.data['verification_result']['assessed_requirements']['r']
    assert any(n['reason_code']=='anchor_location'for n in first.data['evidence_recovery'])
    added=invoke(memory,'add_tracking_anchors',requirement_id='r',anchors=[ALT],description='Stable original-frame external resource context')
    assert added.ok
    passed=invoke(memory,'verify',**args)
    assert passed.ok and memory.nodes['task']['verified']
    contract=memory.bindings['task/r/main']
    assert contract['region']==original['region']and contract['source_image_id']==original['source_image_id']
    assert contract['source_frame_RGB_sha256']==original['source_frame_RGB_sha256']
    assert passed.data['verification']['claims'][0]['checked_views'][0]['tracking']['tracking_method']!='original'


def test_smaller_target_and_changed_baseline_are_still_refused(memory):
    bind(memory)
    result=invoke(memory,'bind_target',requirement_id='r',source_image_id='input_image_1',region=LEFT,anchors=[ANCHOR],
                  description='Smaller convenient fragment',coverage_rationale='Trying to replace the original target with only a fragment')
    assert not result.ok and result.error['details']['valid_boundary_guard']
    assert memory.bindings['task/r/main']['region']==REGION
    image=memory.register_image(url(observed('blue',True)),provenance='another baseline candidate');memory.capture_image(image,'Desktop_Action')
    result=invoke(memory,'add_tracking_anchors',requirement_id='r',source_image_id=image,anchors=[ALT],description='Attempted changed baseline')
    assert not result.ok and memory.bindings['task/r/main']['source_image_id']=='input_image_1'


def test_stale_evidence_requires_a_new_capture_even_if_pixel_content_is_identical(memory):
    bind(memory);old=recall(memory,'input_image_1',REGION)
    memory.nodes['task']['effects']=['indicator'];memory.action_changed()
    image=memory.register_image(url(observed('blue')),provenance='new capture after declared resource change');memory.capture_image(image,'Desktop_Action')
    first=invoke(memory,'verify',claims=[claim(old,'r',REGION)],coverage_review='Compare the complete original indicator after the change')
    assert first.ok and not first.data['verification_result']['assessed_requirements']['r']
    assert any(n['reason_code']=='stale_evidence'for n in first.data['evidence_recovery'])
    fresh=recall(memory,image,REGION)
    result=invoke(memory,'verify',claims=[claim(fresh,'r',REGION)],coverage_review='Fresh capture covers the whole original indicator')
    assert result.ok and memory.nodes['task']['verified']


def test_global_obligation_is_specific_capability_limit_and_does_not_erase_supported_local_claim(memory):
    first=memory.nodes['task']['requirements'][0]
    memory.decompose([{'id':'task','requirements':[first,{'id':'preserve','kind':'preservation','source':{
        'kind':'text','record_id':'record_0000','field':'input.text'},'quote':'Keep the rest unchanged.',
        'expectation':'Every hidden document region remains unchanged','scope':['document']}]}])
    bind(memory);e=recall(memory,'input_image_1',REGION)
    invoke(memory,'verify',claims=[claim(e,'r',REGION)],coverage_review='Review all original local and global requirements')
    global_claim=claim(e,'preserve',REGION);global_claim['scope']=['document']
    result=invoke(memory,'verify',claims=[global_claim])
    assert result.ok and not memory.nodes['task']['verified']
    assert memory.remaining_obligations('task')['already_supported_requirements']==['r']
    assert any(n['reason_code']=='global_capability'and n['status']=='blocked_capability'for n in result.data['evidence_recovery'])
    assert all(n['requirement_id']=='preserve'for n in result.data['evidence_recovery'])


def test_bounded_pixel_preservation_stays_contradicted_until_actual_pixels_match_original(tmp_path):
    memory=StructuredMemory(tmp_path/'memory');text='Keep the visible indicator pixels unchanged.'
    memory.start([{'type':'text','value':text},{'type':'image','value':url(observed('orange'))}])
    memory.decompose([{'id':'task','requirements':[{'id':'r','kind':'preservation','source':{
        'kind':'text','record_id':'record_0000','field':'input.text'},'quote':text,'expectation':text,
        'scope':['indicator'],'verification_mode':'visible_pixels_equal'}]}])
    bind(memory);baseline=memory.bindings['task/r/main']['source_image_id']
    memory.nodes['task']['effects']=['indicator'];memory.action_changed()
    changed=memory.register_image(url(observed('blue')),provenance='actual changed pixels');memory.capture_image(changed,'Desktop_Action')
    e=recall(memory,changed,REGION)
    result=invoke(memory,'verify',claims=[claim(e,'r',REGION)],coverage_review='The complete original bounded pixel goal')
    assert result.ok and not result.data['verification_result']['assessed_requirements']['r']
    assert any(n['reason_code']=='pixel_contradiction'for n in result.data['evidence_recovery'])
    memory.action_changed();corrected=memory.register_image(url(observed('orange')),provenance='actual new frame after corrective action')
    memory.capture_image(corrected,'Desktop_Action');fresh=recall(memory,corrected,REGION)
    result=invoke(memory,'verify',claims=[claim(fresh,'r',REGION)],coverage_review='New actual pixels match the same original fixed baseline')
    assert result.ok and result.data['verification']['claims'][0]['verification_level']=='P'
    assert memory.bindings['task/r/main']['source_image_id']==baseline
    assert memory.final_state()['environment_restoration_claimed']is False


def test_real_agent_finishes_after_one_explicit_terminal_tool_without_extra_request(tmp_path):
    memory=StructuredMemory(tmp_path/'memory');memory.maximum_primary_requests=7
    context=GraphWorkingContext(memory,tmp_path/'context',counter=Counter())
    class Env:
        def __init__(self):self.commands=[]
        def step(self,command,*,pause):
            self.commands.append(command);b=io.BytesIO();observed('blue').save(b,'PNG')
            return {'screenshot':b.getvalue()},0,command=='DONE',{}
    env=Env();desktop=DesktopCapability(env,tmp_path/'desktop',max_steps=None,pause=0)
    agent=build_desktop_agent({'alias':'kimi-k3','base':'http://fixture.invalid/v1','max_tokens':4096},desktop,max_iterations=7)
    agent.memory_factory=lambda:memory
    agent.capabilities={'Desktop_Action':RecordedCapability(desktop),'Task_Memory':TaskMemoryCapability()}
    agent.json_schema=[c.public_schema()for c in agent.capabilities.values()]
    agent.adapter.profile={**agent.adapter.profile,'extra_final_request':False}
    bodies=[]
    def request(payload):
        number=len(bodies)+1;memory.last_model_request=number
        payload['parallel_tool_calls']=False
        compiled,_=context.compile(payload,number);wire=requests.Request('POST','https://fixture.invalid',json=compiled).prepare()
        bodies.append(json.loads(wire.body))
        name='Task_Memory';args={}
        if number==1:args={'op':'decompose','nodes':[{'id':'task','requirements':[{'id':'r','kind':'outcome',
            'source':{'kind':'text','record_id':'record_0000','field':'input.text'},'quote':GOAL,
            'expectation':'The entire indicator is blue','scope':['indicator']}]}]}
        elif number==2:args={'op':'recall','refs':[{'kind':'text','record_id':'record_0000','field':'input.text'},
            {'kind':'mermaid','snapshot_id':memory.last_snapshot,'node_id':'task'},
            {'kind':'image','source_image_id':'input_image_1','coords':[0,0,150,110],'padding':0}],
            'graph':{'plan':{'next_step':'Inspect the whole original indicator before correcting it','expected_observation':'The desired indicator should be blue',
                             'missing_information':['Original instruction, graph and source pixels'],'requirement_refs':['task/r'],'effects':[]}}}
        elif number==3:
            name='Desktop_Action';args={'steps':[{'op':'click','x':40,'y':45}],
                'graph':{'plan':{'next_step':'Apply the requested blue indicator change','expected_observation':'The entire indicator becomes blue',
                                'missing_information':[],'requirement_refs':['task/r'],'effects':['indicator']}}}
        elif number==4:
            image=list(memory.image_versions)[-1]
            args={'op':'bind_target','node_id':'task','requirement_id':'r','source_image_id':image,'region':REGION,'anchors':[ALT],
                  'description':'Full original indicator','coverage_rationale':'This fixed bound includes the entire visible indicator',
                  'graph':{'review':{'assessment':'progress','explanation':'The actual screenshot shows the intended whole indicator blue'}}}
        elif number==5:
            image=memory.bindings['task/r/main']['source_image_id']
            args={'op':'recall','refs':[{'kind':'image','source_image_id':image,'coords':REGION,'padding':0}],
                  'graph':{'plan':{'next_step':'Collect complete current fixed-view evidence','expected_observation':'All original indicator pixels are visible',
                                  'missing_information':['Need the complete current indicator crop'],'requirement_refs':['task/r'],'effects':[]}}}
        elif number==6:
            e=list(memory.evidence)[-1]
            args={'op':'verify','node_id':'task','claims':[claim(e,'r',REGION)],'coverage_review':'The entire original task is covered by the fixed indicator view'}
        else:
            name='Desktop_Action';args={'control':'DONE','finish_review':{'summary':'The original bounded indicator goal has passed its declared M visual check.',
                  'acknowledge_unverified':True,'stop_reason':'complete'}}
        return {'choices':[{'message':{'content':'','tool_calls':[{'id':str(number),'type':'function','function':{'name':name,'arguments':json.dumps(args)}}]}}],
                'usage':{'prompt_tokens':20,'completion_tokens':3}}
    agent.adapter.requester=request
    result=agent.generate([{'type':'text','value':GOAL},{'type':'image','value':url(observed('orange'))}])
    assert len(bodies)==7 and len(env.commands)==2 and env.commands[-1]=='DONE'
    assert all(b['parallel_tool_calls']is False for b in bodies)
    assert memory.desktop_episode_ended and memory.nodes['task']['verified']
    assert 'error'not in result['extra_records']['trajectory']
    assert result['extra_records']['trajectory']['chat_history'][-1]['memory_termination']
    assert result['extra_records']['usage']['total']=={'prompt_tokens':140,'completion_tokens':21}


def test_real_runner_instrumentation_sets_single_call_request_and_retains_bounded_wire_view(tmp_path):
    from examples.desktop_graph_v6_eval import instrumented_protocol
    holder={};protocol=instrumented_protocol(holder,Counter(),{'max_text_tokens':24000,'max_text_bytes':120000,
                                                             'max_images':4,'max_recent_groups':2})
    memory=protocol.StructuredMemory(tmp_path/'memory')
    memory.start([{'type':'text','value':GOAL},{'type':'image','value':url(observed('orange'))}])
    payload={'model':'kimi-k3','messages':[{'role':'system','content':protocol.SYSTEM_PROMPT+protocol.MEMORY_PROMPT},
                {'role':'user','content':[{'type':'text','text':GOAL}]}]}
    memory.note_model_request(payload,1)
    actual=json.loads(requests.Request('POST','https://fixture.invalid',json=payload).prepare().body)
    assert actual['parallel_tool_calls']is False
    assert memory.maximum_primary_requests==75 and len(actual['messages'])==3
    assert 'execution_frontier'in actual['messages'][2]['content'][0]['text']
    assert 'past failures above are historical'not in actual['messages'][2]['content'][0]['text']
