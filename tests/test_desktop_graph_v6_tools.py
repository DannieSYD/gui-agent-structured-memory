"""Public interface behavior, non-execution on bad input, and old failure replay."""
import base64
import copy
import io
import json
from pathlib import Path

from PIL import Image
import pytest

from examples.desktop_actions import compile_action, ArgumentError
from examples.desktop_task_graph_v6 import StructuredMemory, RecordedCapability, TaskMemoryCapability
from examples.osworld import DesktopCapability, build_desktop_agent
from openvlharness.contracts import VirtualCall


def picture():
    stream=io.BytesIO();Image.new('RGB',(160,120),'orange').save(stream,'PNG');return stream.getvalue()


def decision():
    return {'focus':'task','review':{'record_id':'latest','assessment':'progress','explanation':'Compare the visible result with the requested blue indicator'},
            'plan':{'next_step':'Change the indicator and observe the result','expected_observation':'The indicator should be blue',
                    'missing_information':[],'requirement_refs':['task/r'],'effects':['indicator']}}


@pytest.fixture
def runtime(tmp_path):
    memory=StructuredMemory(tmp_path/'memory')
    memory.start([{'type':'text','value':'Make the indicator blue.'},
                  {'type':'image','value':'data:image/png;base64,'+base64.b64encode(picture()).decode()}])
    memory.decompose([{'id':'task','requirements':[{'id':'r','kind':'outcome','source':{
        'kind':'text','record_id':'record_0000','field':'input.text'},'quote':'Make the indicator blue.',
        'expectation':'The whole visible indicator is blue','scope':['indicator']}]}])
    memory.ref_kinds_read.update({'text','mermaid','image'})
    class Env:
        def __init__(self):self.commands=[]
        def step(self,command,*,pause):
            self.commands.append(command);return {'screenshot':picture()},0,command=='DONE',{}
    env=Env();desktop=DesktopCapability(env,tmp_path/'desktop',max_steps=None,pause=0)
    return memory,env,desktop


@pytest.mark.parametrize('steps,field',[
    ([{'op':'click','x':10,'y':12},{'op':'type','text':3}],'steps[1].text'),
    ([{'op':'click','x':160,'y':1}],'steps[0].x/y'),
    ([{'op':'wait','seconds':float('inf')}],'steps[0].seconds'),
    ([{'op':'hotkey','keys':['control','a']}],'steps[0].key(s)'),
    ([{'op':'type','text':'中文'}],'steps[0].text'),
    ([{'op':'click','x':10.5,'y':4}],'steps[0].x'),
])
def test_entire_declared_operation_is_checked_before_any_gesture(runtime,steps,field):
    memory,env,desktop=runtime;before=memory.facts_digest()
    cap=RecordedCapability(desktop)
    result=cap.invoke(VirtualCall('x','Desktop_Action',{'steps':steps,'graph':decision()}),memory)
    assert not result.ok and not env.commands and memory.state_version==0
    assert result.error['details']['graph_committed']is False
    assert memory.facts_digest()==before
    # The standalone compiler exposes the exact nested field, while public
    # schema errors may point to the enclosing gesture's union.
    with pytest.raises(ArgumentError,match=__import__('re').escape(field)):
        compile_action({'steps':steps},memory)


def test_literal_text_is_never_host_or_guest_code(runtime):
    memory,env,desktop=runtime
    text="a'); import os; print('b"
    cap=RecordedCapability(desktop)
    result=cap.invoke(VirtualCall('x',cap.name,{'steps':[{'op':'click','x':12,'y':9},{'op':'type','text':text}],
                                                 'graph':decision()}),memory)
    assert result.ok and len(env.commands)==1
    import ast
    program=ast.parse(env.commands[0]);assert len(program.body)==3
    assert ast.literal_eval(program.body[-1].value.args[0])==text
    assert memory.state_version==1 and not memory.nodes['task']['verified']


def test_multiple_functions_are_rejected_as_a_whole_at_agent_entry(runtime):
    memory,env,desktop=runtime
    agent=build_desktop_agent({'alias':'kimi-k3','base':'http://fixture.invalid'},desktop,max_iterations=1)
    agent.memory_factory=lambda:memory
    agent.capabilities={'Desktop_Action':RecordedCapability(desktop),'Task_Memory':TaskMemoryCapability()}
    agent.json_schema=[c.public_schema()for c in agent.capabilities.values()]
    agent.adapter.profile={**agent.adapter.profile,'extra_final_request':False}
    args={'steps':[{'op':'click','x':10,'y':10}],'graph':decision()}
    agent.adapter.requester=lambda p:{'choices':[{'message':{'content':'','tool_calls':[
        {'id':str(i),'type':'function','function':{'name':'Desktop_Action','arguments':json.dumps(args)}}for i in range(2)]}}]}
    result=agent.generate([{'type':'text','value':'Make the indicator blue.'},
                          {'type':'image','value':'data:image/png;base64,'+base64.b64encode(picture()).decode()}])
    errors=result['extra_records']['trajectory']['chat_history'][0]['tool_responses']
    assert len(errors)==2 and not env.commands
    assert all(e['error']['code']=='multiple_tool_calls_not_allowed'and e['error']['details']['task_facts_unchanged']for e in errors)


def test_replay_old_mechanical_inputs_is_prevented_without_graph_or_desktop_mutation(runtime):
    memory,env,desktop=runtime;cap=RecordedCapability(desktop)
    project=Path(__file__).resolve().parents[1]
    old=project/'runs/osexpert-calc-t8-graph-authority-b-v1/memory/libreoffice_calc/libreoffice_calc_T8/trajectory.json'
    if not old.exists():pytest.skip('Historical raw run is outside the offline test checkout')
    turns=json.loads(old.read_text())['extra_records']['trajectory']['chat_history']
    # Diagnostic IDs only select archived input; no runtime task rules are added.
    selected=[]
    for turn in turns:
        if any((r.get('error')or{}).get('code')=='retryable_desktop_protocol'for r in turn['tool_responses']):
            selected.extend(c for c in turn['assistant']['tool_calls']if c['name']=='Desktop_Action')
    assert len(selected)==4
    for call in selected:
        before=memory.facts_digest();result=cap.invoke(VirtualCall(call['id'],cap.name,copy.deepcopy(call['args'])),memory)
        assert not result.ok and memory.facts_digest()==before and not env.commands


def test_memory_missing_fields_do_not_commit_a_valid_graph(runtime):
    memory,env,_=runtime;before=memory.facts_digest()
    result=TaskMemoryCapability().invoke(VirtualCall('x','Task_Memory',{'op':'bind_target','node_id':'task','graph':decision()}),memory)
    assert not result.ok and not env.commands and memory.facts_digest()==before


def test_zoom_padding_and_truncated_json_fail_before_execution(runtime):
    memory,env,_=runtime
    class Zoom:
        name='Zoom_In_Tool'
        def public_schema(self):
            return {'type':'function','function':{'name':self.name,'parameters':{'type':'object',
                'properties':{'image_id':{'type':'string'},'coords':{'type':'array','items':{'type':'number'}},'padding':{'type':'number'}},
                'required':['image_id','coords']}}}
        def invoke(self,call,memory):raise AssertionError('Invalid padding must never reach the backend')
    cap=RecordedCapability(Zoom());before=memory.facts_digest()
    result=cap.invoke(VirtualCall('z',cap.name,{'image_id':'input_image_1','coords':[0,0,100,100],'padding':0,'graph':decision()}),memory)
    assert not result.ok and result.error['details']['field']=='padding'
    rejected=memory.preflight_tool_turn([{'id':'broken','name':'Task_Memory','args':{},
        'parse_error':{'code':'invalid_tool_arguments_json'}}],{'Task_Memory':TaskMemoryCapability()})
    assert rejected['broken'].error['details']['task_facts_unchanged']and not env.commands
    assert memory.facts_digest()==before
