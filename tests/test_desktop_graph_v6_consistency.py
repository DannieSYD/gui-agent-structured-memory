"""Independent parent obligations survive child bookkeeping, without scope promotion."""
import copy
import json

import pytest

from examples.desktop_task_graph_v6 import StructuredMemory, TaskMemoryCapability
from examples.desktop_graph_context_v6 import GraphWorkingContext
from openvlharness.contracts import VirtualCall
from test_desktop_task_graph import scene, url, GOAL, REGION, LEFT, ANCHOR, recall, claim, Counter


@pytest.fixture
def memory(tmp_path):
    m=StructuredMemory(tmp_path/'memory')
    m.start([{'type':'text','value':GOAL},{'type':'image','value':url(scene('blue'))}])
    m.decompose([{'id':'task','requirements':[{'id':'r','kind':'outcome',
        'source':{'kind':'text','record_id':'record_0000','field':'input.text'},'quote':GOAL,
        'expectation':'The entire indicator is blue','scope':['indicator']}]}])
    return m


def add_child(m):
    m.apply_graph({'nodes':[{'id':'part','parent':'task','goal':'The left indicator region is blue',
                            'source_requirements':['task/r'],'scope':['indicator']}]},'Task_Memory',{'op':'inspect'})


def bind(m,key,req,region):
    return m.bind_target(key,req,'input_image_1',region,[ANCHOR],
                         'Entire declared visual region','The full declared region is visible inside these fixed bounds')


def test_child_pass_reconciles_parent_without_erasing_its_independent_supported_proof(memory):
    add_child(memory);bind(memory,'task','r',REGION);bind(memory,'part','goal',LEFT)
    full=recall(memory,'input_image_1',REGION)
    memory.verify('task',[claim(full,'r',REGION)],coverage_review='The complete original visible indicator requirement has been assessed')
    assert not memory.nodes['task']['verified']
    assert memory.remaining_obligations('task')['already_supported_requirements']==['r']
    assert memory.remaining_obligations('task')['unconfirmed_children']==['part']
    before=copy.deepcopy(memory.nodes['task']['verification']['claims'])
    small=recall(memory,'input_image_1',LEFT)
    memory.verify('part',[claim(small,'goal',LEFT)])
    assert memory.nodes['task']['verified']and memory.nodes['task']['verification']['claims']==before
    assert memory.remaining_obligations('task')['own_requirements']==[]


def test_partial_child_pass_never_supplies_missing_full_parent_proof(memory):
    add_child(memory);bind(memory,'task','r',REGION);bind(memory,'part','goal',LEFT)
    small=recall(memory,'input_image_1',LEFT)
    memory.verify('part',[claim(small,'goal',LEFT)])
    assert memory.nodes['part']['verified']and not memory.nodes['task']['verified']
    assert memory.remaining_obligations('task')['own_requirements'][0]['requirement_id']=='r'
    proof=memory.verify('task',[claim(small,'r',LEFT)],coverage_review='Compare against the full original indicator scope')
    assert not proof['claims'][0]['verified']and memory.bindings['task/r/main']['region']==REGION


def test_partial_updates_keep_prior_supported_requirements_without_reassessment(memory):
    first=copy.deepcopy(memory.nodes['task']['requirements'][0]);second={**first,'id':'other'}
    memory.decompose([{'id':'task','requirements':[first,second]}])
    bind(memory,'task','r',REGION);bind(memory,'task','other',REGION)
    evidence=recall(memory,'input_image_1',REGION)
    memory.verify('task',[claim(evidence,'r',REGION)],coverage_review='All original declared visual obligations are covered by this view')
    assert memory.remaining_obligations('task')['already_supported_requirements']==['r']
    memory.verify('task',[claim(evidence,'other',REGION)])
    assert memory.nodes['task']['verified']
    assert {c['requirement_id']for c in memory.nodes['task']['verification']['claims']}=={'r','other'}


def test_semantic_discovery_withdraws_claims_and_a_readonly_identical_frame_cannot_erase_it(memory):
    bind(memory,'task','r',REGION);e=recall(memory,'input_image_1',REGION)
    memory.verify('task',[claim(e,'r',REGION)],coverage_review='The original full indicator goal was observed')
    memory.invalidate({'task'},'semantic contradiction reported by a later observation')
    image=memory.register_image(url(scene('blue')),provenance='identical new observation')
    memory.capture_image(image,'Desktop_Action')
    assert not memory.nodes['task']['verification']['claims'][0]['verified']


def test_failed_graph_transaction_restores_goal_facts_without_claiming_environment_restore(memory):
    memory.seen_image_ids.add('input_image_1');before=memory.facts_digest()
    finding={'id':'repair','parent':'task','goal':'Restore the desired blue indicator',
             'source_requirements':['task/r'],'scope':['indicator'],'summary':'The observed indicator violates the original requirement',
             'image_ids':['input_image_1']}
    with pytest.raises(ValueError):
        memory.apply_graph({'findings':[finding],'focus':'missing'},'Task_Memory',{'op':'inspect'})
    assert memory.facts_digest()==before and memory.state_version==0 and set(memory.nodes)=={'task'}
    events=[json.loads(x)for x in(memory.directory/'graph_transitions.jsonl').read_text().splitlines()]
    assert not any(e['event']=='semantic_failure_committed'for e in events)


def test_post_commit_evidence_setup_rejection_reports_graph_commit_separately(memory):
    plan={'next_step':'Bind the declared original indicator scope','expected_observation':'The target contract will have unique context',
          'missing_information':[],'requirement_refs':['task/r'],'effects':[]}
    args={'op':'bind_target','node_id':'task','requirement_id':'r','source_image_id':'input_image_1','region':REGION,
          'anchors':[[0,0,5,5]],'description':'Complete indicator','coverage_rationale':'The target includes the full indicator',
          'graph':{'plan':plan}}
    result=TaskMemoryCapability().invoke(VirtualCall('x','Task_Memory',args),memory)
    assert not result.ok and result.payload['commit']['graph_committed']
    assert not result.payload['commit']['operation_applied']and not result.error['details']['task_facts_unchanged']
    assert memory.nodes['task']['plan']==plan and not memory.bindings and memory.state_version==0


def test_work_view_exposes_remaining_obligations_and_ready_frontier(memory,tmp_path):
    add_child(memory)
    view=GraphWorkingContext(memory,tmp_path/'context',counter=Counter()).view()
    assert view['focus']=='task'
    assert memory.ready_frontier()[0]['node_id']=='part'
    assert view['execution_frontier'][0]['node_id']=='part'
    assert view['active_nodes']['task']['remaining_obligations']['unconfirmed_children']==['part']


def test_post_commit_desktop_readiness_refusal_cannot_claim_all_task_facts_unchanged(memory,tmp_path):
    from examples.desktop_task_graph_v6 import RecordedCapability
    from examples.osworld import DesktopCapability
    class Env:
        def step(self,*args,**kwargs):raise AssertionError('Missing reference prerequisite must block desktop execution')
    cap=RecordedCapability(DesktopCapability(Env(),tmp_path/'desktop',max_steps=None,pause=0))
    plan={'next_step':'Apply the original indicator change','expected_observation':'The original whole indicator is blue',
          'missing_information':[],'requirement_refs':['task/r'],'effects':['indicator']}
    result=cap.invoke(VirtualCall('x','Desktop_Action',{'steps':[{'op':'click','x':12,'y':12}],'graph':{'plan':plan}}),memory)
    assert not result.ok and result.error['code']=='retryable_desktop_protocol'
    assert result.payload['commit']['graph_committed']is True
    assert result.payload['commit']['operation_executed']is False
    assert result.error['details']['task_facts_unchanged']is False
    assert memory.nodes['task']['plan']==plan and memory.state_version==0


def test_unclassified_execution_failure_does_not_falsely_claim_nonexecution(memory):
    from examples.desktop_task_graph_v6 import RecordedCapability
    from openvlharness.capabilities._base import failure
    class Backend:
        name='Desktop_Action'
        def invoke(self,call,memory):return failure(call,'execution_uncertain','The bridge outcome is uncertain')
    memory.ref_kinds_read.update({'text','mermaid','image'})
    cap=RecordedCapability(Backend())
    plan={'next_step':'Attempt the indicator change and inspect uncertainty','expected_observation':'The original visible indicator is blue',
          'missing_information':[],'requirement_refs':['task/r'],'effects':['indicator']}
    result=cap.invoke(VirtualCall('x',cap.name,{'steps':[{'op':'click','x':12,'y':12}],'graph':{'plan':plan}}),memory)
    assert not result.ok and result.payload['commit']['operation_executed']=='unknown'
    assert result.error['details']['task_facts_unchanged']is False
