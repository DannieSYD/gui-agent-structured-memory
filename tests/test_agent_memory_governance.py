"""Opt-in graph authority cannot bypass the existing model-turn budget."""
import copy

from openvlharness.agent.agent import MainAgent
from openvlharness.contracts import CapabilityResult
from openvlharness.memory.store import MemoryStore
from openvlharness.services.models import ModelAdapter


def response(text='',tool=False):
    message={'content':text}
    if tool:message['tool_calls']=[{'id':'c','type':'function','function':{'name':'FinishProbe','arguments':'{}'}}]
    return {'choices':[{'message':message}],'usage':{'prompt_tokens':3,'completion_tokens':2}}


class GovernedMemory(MemoryStore):
    def __init__(self):
        super().__init__();self.observed=[];self.closed=False
    def observe_assistant_turn(self,number,text,calls):
        self.observed.append((number,text,bool(calls)))
    def validate_final_answer(self,answer):
        return None if self.closed else 'An unfinished graph requires an explicit tool decision.'
    def end_after_tool_turn(self):
        return 'Graph-decided qualified ending.' if self.closed else None


class FinishProbe:
    name='FinishProbe'
    def public_schema(self):
        return {'type':'function','function':{'name':self.name,'parameters':{'type':'object','properties':{}}}}
    def invoke(self,call,memory):
        memory.closed=True
        return CapabilityResult(ok=True,data={},evidence=[{'type':'text','text':'ended'}],
                                payload={'ok':True,'tool_name':call.name,'tool_call_id':call.call_id,'result':{},'error':None})


def build(responses,budget):
    queue=list(responses);requests=[];memory=GovernedMemory()
    def request(body):requests.append(copy.deepcopy(body));return queue.pop(0)
    adapter=ModelAdapter({'alias':'kimi-k3','base':'http://fixture.invalid/v1','max_tokens':4096},requester=request)
    adapter.profile={**adapter.profile,'extra_final_request':False}
    agent=MainAgent(adapter,{'FinishProbe':FinishProbe()},lambda:memory,'generic system','{user_query}',max_iterations=budget)
    return agent,memory,requests


def test_premature_final_is_preserved_then_graph_ends_without_an_extra_request():
    agent,memory,requests=build([response('<answer>Premature done.</answer>'),response(tool=True)],2)
    result=agent.generate('A generic multi-step goal')
    assert result['prediction']=='Graph-decided qualified ending.' and len(requests)==2
    turns=result['extra_records']['trajectory']['chat_history']
    assert turns[0]['assistant']['content']=='<answer>Premature done.</answer>' and turns[0]['final_answer_rejected']
    assert turns[1]['memory_termination']=='Graph-decided qualified ending.'
    assert memory.observed==[(1,'<answer>Premature done.</answer>',False),(2,'',True)]
    assert result['extra_records']['usage']['total']=={'prompt_tokens':6,'completion_tokens':4}


def test_rejected_finals_use_the_normal_turn_limit_without_hidden_retry():
    agent,memory,requests=build([response('<answer>Done.</answer>')for _ in range(3)],3)
    result=agent.generate('An unfinished generic goal')
    assert len(requests)==3 and len(memory.observed)==3
    assert result['prediction']==agent.limit_msg
    assert 'max_iterations (3)'in result['extra_records']['trajectory']['error']
