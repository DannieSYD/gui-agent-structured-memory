"""Generic goal/repair and real bounded-payload regressions; no benchmark facts."""
import base64
import copy
import io
import json

import numpy as np
from PIL import Image, ImageDraw
import pytest
import requests

from examples.desktop_task_graph import StructuredMemory, RecordedCapability, TaskMemoryCapability
from examples.desktop_graph_context import GraphWorkingContext
from examples.desktop_payload_audit import PayloadAudit
from openvlharness.contracts import VirtualCall, CapabilityResult

GOAL = 'Make the entire indicator blue.'
REGION = [10, 35, 80, 85]
LEFT = [10, 35, 40, 85]
ANCHOR = [100, 5, 116, 21]


def scene(color):
    image = Image.new('RGB', (150, 110), 'white'); ImageDraw.Draw(image).rectangle([10,35,79,84], fill=color)
    image.paste(Image.fromarray(np.random.default_rng(83).integers(0,255,(16,16,3),dtype=np.uint8)),(100,5))
    return image


def url(image):
    f=io.BytesIO(); image.save(f,'PNG'); return 'data:image/png;base64,'+base64.b64encode(f.getvalue()).decode()


class Counter:
    def count(self, payload):
        from examples.desktop_working_context import dumps, without_images
        return len(dumps(without_images(payload)))//3


@pytest.fixture
def memory(tmp_path):
    m=StructuredMemory(tmp_path/'memory')
    m.start([{'type':'text','value':GOAL},{'type':'image','value':url(scene('orange'))}])
    m.decompose([{'id':'task','requirements':[{'id':'r','kind':'outcome',
        'source':{'kind':'text','record_id':'record_0000','field':'input.text'},'quote':GOAL,
        'expectation':'The entire visible indicator is blue','scope':['indicator']}],'effects':['indicator']}])
    m.seen_image_ids.add('input_image_1')
    return m


def graph(focus='task',assessment='progress',findings=(),nodes=(),effects=('indicator',)):
    return {'focus':focus,'review':{'record_id':'latest','assessment':assessment,
                                  'explanation':'Compared the observed result with the intended original goal'},
            'plan':{'next_step':'Inspect or correct the indicator for its declared goal',
                    'expected_observation':'The whole declared indicator is visibly blue',
                    'missing_information':[],'requirement_refs':['task/r'],'effects':list(effects)},
            'findings':list(findings),'nodes':list(nodes)}


def finding():
    return {'id':'repair_indicator','parent':'task','goal':'The observed left indicator region is blue',
            'source_requirements':['task/r'],'scope':['indicator'],
            'summary':'The tool ran successfully but the indicator still appears orange',
            'image_ids':['input_image_1']}


def add_conflict(m):
    m.observe_assistant_turn(1,'The indicator is still orange despite the successful operation.',[])
    m.apply_graph(graph('repair_indicator','contradiction',[finding()]),'Task_Memory',{'op':'inspect'})


def test_successful_execution_is_not_goal_success(memory):
    memory.record('Desktop_Action','{"command":"import time; time.sleep(0.1)"}',
                  json.dumps({'step':1,'done':False,'image_id':'input_image_1'}),ok=True,images=['input_image_1'])
    assert not memory.nodes['task']['verified']
    GraphWorkingContext(memory,memory.directory.parent/'ctx',counter=Counter()).view()
    memory.apply_graph(graph('repair_indicator','contradiction',[finding()]),'Task_Memory',{'op':'inspect'})
    assert memory.nodes['repair_indicator']['kind']=='repair'
    assert memory.nodes['task']['work_state']=='needs_repair'
    assert memory.nodes['repair_indicator']['parent']=='task'


def test_uncommitted_public_discovery_survives_history_eviction_in_actual_body(memory,tmp_path):
    text='There is an uncolored band and an unrelated patch was tinted; both remain unresolved.'
    memory.observe_assistant_turn(1,text,[])
    # A malformed next tool cannot drop the discovery or execute anything.
    result=TaskMemoryCapability().invoke(VirtualCall('bad','Task_Memory',{'op':'inspect'}),memory)
    assert not result.ok
    messages=[{'role':'system','content':'generic policy'},
              {'role':'user','content':[{'type':'text','text':GOAL}]}]
    for i in range(8):
        messages.extend([{'role':'assistant','content':text if i==0 else 'Later planning note',
                          'tool_calls':[{'id':str(i),'function':{'name':'Task_Memory','arguments':'{"op":"inspect"}'}}]},
                         {'role':'tool','tool_call_id':str(i),'name':'Task_Memory','content':'ok'}])
    compiled,receipt=GraphWorkingContext(memory,tmp_path/'context',counter=Counter()).compile({'model':'test','messages':messages},9)
    assert len(compiled['messages'])<len(messages)
    assert text not in json.dumps(compiled['messages'][3:])
    prepared=requests.Request('POST','https://example.invalid',json=compiled).prepare()
    audit=PayloadAudit(tmp_path/'audit',counter=Counter());entry=audit.prepared(prepared,9,1)
    actual=json.loads(audit.restore(entry['payload_manifest']))
    assert text in actual['messages'][2]['content'][0]['text']
    assert receipt['recent_group_count']==2 and receipt['snapshot_markers']==[memory.last_snapshot]


def test_committed_failure_is_a_required_node_and_withdraws_ancestors(memory):
    memory.nodes['task']['verified']=True
    add_conflict(memory)
    child=memory.nodes['repair_indicator']
    assert not memory.nodes['task']['verified'] and not child['verified']
    assert child['observed_failure']['source_public_notes'][0]['text'].startswith('The indicator')
    assert child['source_requirements']==['task/r']
    assert memory.final_state()['open_repair_nodes']==['repair_indicator']


def test_prose_only_conflict_cannot_proceed_or_erase_discovery(memory):
    memory.observe_assistant_turn(1,'The previous result contradicts the goal.',[])
    old=copy.deepcopy(memory.nodes)
    with pytest.raises(ValueError,match='required repair'):
        memory.apply_graph(graph(assessment='contradiction'),'Desktop_Action',{'command':'x'})
    assert memory.nodes==old and not memory.nodes['task']['public_notes'][0]['reviewed']


def recall(m, image, region):
    return m.resolve_refs([{'kind':'image','source_image_id':image,'coords':region,'padding':0}])[0][0]['evidence_id']


def claim(evidence,req,region):
    return {'requirement_id':req,'assertion':'The declared visible goal holds','verdict':'supported',
            'coverage':'full','basis':'model_visual','scope':['indicator'],'unknowns':[],
            'evidence':[{'evidence_id':evidence,'region':region,'observation':'Observed actual bounded pixels'}]}


def bind(m,node,req,region):
    m.bind_target(node,req,'input_image_1',region,[ANCHOR],
                  'Complete declared target','These bounds cover the entire declared local visual goal')


def test_fresh_local_repair_does_not_close_broader_parent_without_coverage(memory):
    bind(memory,'task','r',REGION); add_conflict(memory);bind(memory,'repair_indicator','goal',LEFT)
    old=recall(memory,'input_image_1',LEFT)
    with pytest.raises(ValueError,match='actual post-discovery'):
        memory.verify('repair_indicator',[claim(old,'goal',LEFT)])
    # Actual environment edit and a distinct real capture, not a memory rewind.
    memory.action_changed(); image=memory.register_image(url(scene('blue')),provenance='synthetic actual environment edit')
    memory.capture_image(image,'Desktop_Action')
    memory.record('Desktop_Action','{"command":"synthetic edit"}',json.dumps({'image_id':image}),images=[image])
    current=recall(memory,image,LEFT)
    child=memory.verify('repair_indicator',[claim(current,'goal',LEFT)])
    assert child['claims'][0]['verified'] and memory.nodes['repair_indicator']['resolved_by']
    assert not memory.nodes['task']['verified']
    short=memory.verify('task',[claim(current,'r',LEFT)],coverage_review='Review the original full indicator goal')
    assert not short['claims'][0]['verified']
    full=recall(memory,image,REGION)
    parent=memory.verify('task',[claim(full,'r',REGION)],coverage_review='The entire fixed original target was observed after correction')
    assert parent['claims'][0]['verified'] and memory.nodes['task']['verified']
    assert np.all(np.asarray(scene('blue'))[35:85,10:80]==[0,0,255])


def test_memory_replan_cannot_claim_environment_rollback_or_close_failure(memory):
    add_conflict(memory);version=memory.state_version
    memory.apply_graph(graph('repair_indicator',effects=()),'Task_Memory',{'op':'inspect'})
    assert memory.state_version==version and memory.final_state()['environment_restoration_claimed']is False
    assert not memory.nodes['repair_indicator']['verified']
    with pytest.raises(ValueError,match='actual post-discovery'):
        memory.verify('repair_indicator',[])


def test_invalid_graph_prevents_tool_execution(memory):
    class Desktop:
        name='Desktop_Action'
        def invoke(self,call,memory):
            raise AssertionError('Must not execute before a valid goal plan')
    result=RecordedCapability(Desktop()).invoke(VirtualCall('x','Desktop_Action',{'command':'DONE'}),memory)
    assert not result.ok and result.error['code']=='retryable_graph_protocol'


def test_tool_result_cannot_be_reviewed_before_reaching_model_input(memory):
    memory.record('Desktop_Action','{"command":"x"}',json.dumps({'image_id':'input_image_1'}),images=['input_image_1'])
    with pytest.raises(ValueError,match='reached a model input'):
        memory.apply_graph(graph(),'Task_Memory',{'op':'inspect'})


def test_recalls_are_driven_by_missing_information(memory):
    with pytest.raises(ValueError,match='missing information'):
        memory.apply_graph(graph(),'Task_Memory',{'op':'recall','refs':[]})
    g=graph();g['plan']['missing_information']=['Need the exact original constraint and current bounded view']
    memory.apply_graph(g,'Task_Memory',{'op':'recall','refs':[]})
    assert memory.nodes['task']['plan']['missing_information']


def test_reviewed_but_unverified_discovery_remains_in_active_view(memory):
    add_conflict(memory)
    original=memory.nodes['task']['public_notes'][0]
    assert original['reviewed'] and not original['settled']
    view=GraphWorkingContext(memory,memory.directory.parent/'ctx',counter=Counter()).view()
    assert view['active_nodes']['task']['pending_public_observations'][0]['text']==original['text']
    assert 'task' in memory.final_state()['pending_goal_review_nodes']


def test_goal_dependency_blocks_desktop_execution(memory):
    first={'id':'first','parent':'task','goal':'Establish the indicator state',
           'source_requirements':['task/r'],'scope':['indicator']}
    second={**first,'id':'second','goal':'Confirm the dependent indicator outcome','depends_on':['first']}
    with pytest.raises(ValueError,match='dependencies'):
        memory.apply_graph(graph('second',nodes=[first,second]),'Desktop_Action',{'command':'WAIT'})
    assert set(memory.nodes)=={'task'}


def test_real_agent_and_context_loop_persists_contradiction_then_ends_qualified(tmp_path):
    from examples.osworld import DesktopCapability, build_desktop_agent
    memory=StructuredMemory(tmp_path/'memory')
    context=GraphWorkingContext(memory,tmp_path/'ctx',counter=Counter())
    class Environment:
        def __init__(self):self.calls=[]
        def step(self,command,*,pause):
            self.calls.append(command)
            output=io.BytesIO();scene('blue' if len(self.calls)>1 else 'orange').save(output,'PNG')
            return {'screenshot':output.getvalue()},0,command=='DONE',{}
    env=Environment()
    desktop=DesktopCapability(env,tmp_path/'desktop',max_steps=None,pause=0)
    agent=build_desktop_agent({'alias':'kimi-k3','base':'http://fixture.invalid/v1','max_tokens':4096},
                              desktop,max_iterations=7)
    agent.memory_factory=lambda:memory
    agent.capabilities={'Desktop_Action':RecordedCapability(desktop),'Task_Memory':TaskMemoryCapability()}
    agent.json_schema=[cap.public_schema()for cap in agent.capabilities.values()]
    agent.adapter.profile={**agent.adapter.profile,'extra_final_request':False}
    receipts=[]
    def request(payload):
        number=len(receipts)+1;memory.last_model_request=number
        compiled,_=context.compile(payload,number)
        prepared=requests.Request('POST','https://fixture.invalid/v1',json=compiled).prepare()
        receipts.append(json.loads(prepared.body))
        g=graph();name='Task_Memory';args={'op':'inspect'};text=''
        if number==1:
            g['plan']['requirement_refs']=[]
            g['plan']['effects']=[]
            args={'op':'decompose','nodes':[{'id':'task','requirements':[{
                'id':'r','kind':'outcome','source':{'kind':'text','record_id':'record_0000','field':'input.text'},
                'quote':GOAL,'expectation':'The entire visible indicator is blue','scope':['indicator']}]}]}
        elif number==2:
            g['plan']['missing_information']=['Need the exact original instruction, current task graph and source pixels']
            args={'op':'recall','refs':[
                {'kind':'text','record_id':'record_0000','field':'input.text'},
                {'kind':'mermaid','snapshot_id':memory.last_snapshot,'node_id':'task'},
                {'kind':'image','source_image_id':'input_image_1','coords':[0,0,150,110],'padding':0}]}
        elif number==3:name='Desktop_Action';args={'command':'WAIT'}
        elif number==4:
            f=finding();f['image_ids']=[memory.records[memory.nodes['task']['pending_io']]['output']['images'][0]]
            g=graph('repair_indicator','contradiction',[f]);text='The action ran but the indicator is still orange.'
        elif number==5:
            name='Desktop_Action';args={'command':'WAIT'};g=graph('repair_indicator')
        elif number==6:
            g=graph('repair_indicator');g['plan']['stop_reason']='evidence_limit'
            args={'op':'finish_review','summary':'The visual repair was attempted; full goal verification remains unavailable.',
                  'acknowledge_unverified':True}
        else:
            name='Desktop_Action';args={'command':'DONE'};g=graph('repair_indicator')
        return {'choices':[{'message':{'content':text,'tool_calls':[{'id':str(number),'type':'function',
            'function':{'name':name,'arguments':json.dumps({**args,'graph':g})}}]}}],
                'usage':{'prompt_tokens':10,'completion_tokens':7}}
    agent.adapter.requester=request
    result=agent.generate([{'type':'text','value':GOAL},{'type':'image','value':url(scene('orange'))}])
    turns=result['extra_records']['trajectory']['chat_history']
    assert len(receipts)==7 and env.calls==['WAIT','WAIT','DONE']
    assert all(response['ok'] for turn in turns for response in turn['tool_responses'])
    assert memory.desktop_episode_ended and memory.final_state()['open_repair_nodes']==['repair_indicator']
    assert 'remaining' in result['prediction'].lower() or 'unverified' in result['prediction'].lower()
    # Actual prepared input retains the semantic observation after its original
    # assistant/tool group has been evicted; completion stays explicitly bounded.
    actual=json.dumps(receipts[-1]['messages'][2])
    assert 'The action ran but the indicator is still orange.'in actual
    assert 'repair_indicator'in actual
    assert result['extra_records']['usage']['total']=={'prompt_tokens':70,'completion_tokens':49}
