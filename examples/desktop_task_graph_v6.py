"""Generic structured-tool and graph-consistency experiment, layered on v5."""
import copy
import json

from jsonschema import Draft7Validator, ValidationError

from examples import desktop_task_graph as prior
from examples.desktop_actions import PARAMETERS as ACTIONS, ArgumentError, compile_action
from examples import desktop_evidence_recovery as recovery
from examples.desktop_structured_memory import append_json
from openvlharness.capabilities._base import failure
from openvlharness.contracts import VirtualCall, ArtifactRef, CapabilityResult

GRAPH=copy.deepcopy(prior.GRAPH)
GRAPH['required']=[]
GRAPH['properties']['review']['required']=['assessment','explanation']
GRAPH['properties']['review']['properties']['finding_ids']=copy.deepcopy(prior.STRINGS)


def graph_schema(schema):
    schema=prior.graph_schema(schema)
    parameters=schema['function']['parameters']
    parameters['properties']['graph']=copy.deepcopy(GRAPH)
    parameters['required']=[k for k in parameters['required']if k!='graph']
    return schema


MEMORY_PROMPT=prior.MEMORY_PROMPT+'''
STRUCTURED GUI INTERFACE
Desktop_Action takes steps=[{op:'click',x,y}, {op:'type',text},
{op:'press',key}, {op:'hotkey',keys:[...]}, {op:'key_down',key},
{op:'key_up',key}, {op:'move',x,y}, {op:'drag',x,y,duration},
{op:'scroll',amount}, {op:'wait',seconds}] OR control='DONE'/'FAIL'/'WAIT',
plus graph. No Python command field is accepted. All steps of this explicitly
declared single tool are validated before any gesture. Runtime execution can
still be partial/uncertain and is never called an atomic desktop rollback.
One function call per response. parallel_tool_calls=false is requested;
if the service ignores it, the entire multi-function batch is rejected, not
silently executed in sequence. Do not combine three bindings as three calls.
Invalid fields are returned by path without editing the graph or desktop.
Zoom coords stay normalized 0..1000; padding must be at least 50.
'''


def preflight_failure(memory,call,error,code='invalid_tool_arguments'):
    code=getattr(error,'code',code)
    field=getattr(error,'field',None)or'.'.join(map(str,getattr(error,'absolute_path',[])))or'arguments'
    message=(getattr(error,'message',None)or str(error)).split('\n',1)[0]
    details={'field':field,'environment_action_executed':False,'environment_unchanged':True,
             'task_facts_unchanged':True,'graph_committed':False,'audit_observations_retained':True}
    memory.record('Tool_Preflight',json.dumps(call.arguments),json.dumps({'message':message,**details}),
                  ok=False,error_kind='preflight',target_node=memory.focus,retryable=True)
    append_json(memory.directory/'tool_preflights.jsonl',{'request':memory.last_model_request,
                'tool':call.name,'code':code,'message':message,**details})
    return failure(call,code,field+': '+message+'; NOT EXECUTED. Environment and goal/claim facts unchanged.',details=details)


class EvidenceRetry(ArgumentError):
    code='verification_retry_requires_change'


FINISH={'type':'object','properties':{'summary':{'type':'string','minLength':10},
        'acknowledge_unverified':{'const':True},'stop_reason':{'enum':['complete','evidence_limit','capability_limit','budget_limit']}},
        'required':['summary','acknowledge_unverified','stop_reason'],'additionalProperties':False}


class StructuredMemory(prior.StructuredMemory):
    PROTOCOL_VERSION='structured-tools-graph-v6'

    def __init__(self,directory):
        super().__init__(directory)
        self.maximum_primary_requests=None

    @staticmethod
    def blank_node(key,parent='task'):
        node=prior.StructuredMemory.blank_node(key,parent)
        node.update(evidence_recovery=[],verification_attempts={})
        return node

    def record(self,tool,input_text,output_text,*,images=(),**kwargs):
        target=kwargs.get('target_node')or self.focus
        if target not in self.nodes:target=self.focus
        node=self.nodes[target];identity=f'record_{len(self.records):04d}'
        node['io_refs'].append(identity)
        if tool in {'Desktop_Action','Zoom_In_Tool'}:
            args=json.loads(input_text)
            if args.get('command')not in {'DONE','FAIL'}:
                node['pending_io']=identity
            if tool=='Desktop_Action'and kwargs.get('ok',True)and args.get('command')not in {'DONE','FAIL'}and getattr(self,'_desktop_effect_class',None)!='observation_only':
                node['last_edit_version']=self.state_version
        if tool=='Task_Memory':
            args=json.loads(input_text)
            if args.get('op')=='recall'and kwargs.get('ok',True):
                for ref in json.loads(output_text).get('resolved_refs',[]):
                    if ref.get('evidence_id')and ref['evidence_id']not in node['evidence_refs']:node['evidence_refs'].append(ref['evidence_id'])
                self.event('recall_attached_to_goal',node=target,record_id=identity,evidence_ids=node['evidence_refs'],
                           missing_information=node['plan'].get('missing_information'))
        self.reconcile()
        kwargs['target_node']=target
        result=prior.evidence_protocol.StructuredMemory.record(self,tool,input_text,output_text,images=images,**kwargs)
        self.event('node_io',node=target,record_id=identity,tool=tool,execution_ok=kwargs.get('ok',True),
                   goal_verified=node['verified'],pending_io=node['pending_io'])
        return result

    def remaining_obligations(self,key):
        node=self.nodes[key];proof=node.get('verification')or{}
        claims={c['requirement_id']:c for c in proof.get('claims',[])}
        own=[{'requirement_id':r['id'],'expectation':r['expectation'],'scope':r['scope'],
              'reason':claims.get(r['id'],{}).get('runtime_issues')or['unassessed requirement']}
             for r in node['requirements']if not claims.get(r['id'],{}).get('verified')]
        return {'own_requirements':own,
                'unconfirmed_children':[k for k,n in self.nodes.items()if n['parent']==key and not n['verified']],
                'unconfirmed_dependencies':[k for k in node['depends_on']if not self.nodes[k]['verified']],
                'root_coverage_review_needed':key=='task'and(not proof.get('coverage_review')or bool(proof.get('uncovered_requirements'))),
                'execution_uncertainty':node['error_unresolved'],
                'already_supported_requirements':[r['id']for r in node['requirements']if claims.get(r['id'],{}).get('verified')]}

    def ready_frontier(self):
        result=[]
        for key,node in self.nodes.items():
            missing=self.remaining_obligations(key)
            if not node['verified']and not missing['unconfirmed_children']and not missing['unconfirmed_dependencies']:
                result.append({'node_id':key,'plan':node['plan'],'remaining':missing,
                               'execution_allowed':bool(node['requirements'])and not node['error_unresolved']})
        return result

    def add_tracking_anchors(self,key,requirement_id,anchors,description,view_id='main'):
        identity=key+'/'+requirement_id+'/'+view_id
        binding=self.bindings[identity]
        source=self.frame_array(binding['source_image_id']);height,width=source.shape[:2]
        details=[]
        for box in anchors:
            if not prior.evidence_protocol.bounded.contained(box,[0,0,width,height]):raise ValueError('Alternate anchor lies outside original baseline frame')
            a,b,c,d=box;x,y,z,t=binding['region']
            if a<z and c>x and b<t and d>y:raise ValueError('Alternate anchors must remain outside the ORIGINAL target')
            patch=source[b:d,a:c]
            if prior.evidence_protocol.unique_translation(source,patch)!=(a,b):raise ValueError('Alternate anchor does not uniquely match its original position')
            details.append({'region':box,'RGB_sha256':__import__('hashlib').sha256(patch.tobytes()).hexdigest()})
        signature=__import__('hashlib').sha256(json.dumps(details,sort_keys=True).encode()).hexdigest()
        if any(s['id']==signature for s in binding.get('tracking_sets',[])):raise ValueError('Same tracking method already exists; inspect current evidence instead of repeating it')
        method={'id':signature,'anchors':details,'description':description,
                'source_image_id':binding['source_image_id'],'original_target_region':binding['region'],
                'scope_or_baseline_changed':False}
        binding.setdefault('tracking_sets',[]).append(method)
        append_json(self.directory/'tracking_methods.jsonl',{'binding_id':identity,**method})
        self.event('tracking_method_added',node=key,binding_id=identity,method=method)
        return method

    def tracked_region(self,binding,image_id):
        failures=[]
        methods=[{'id':'original','anchors':binding['anchors']},*binding.get('tracking_sets',[])]
        for method in methods:
            try:
                candidate={**binding,'anchors':method['anchors']}
                region,tracking=prior.evidence_protocol.StructuredMemory.tracked_region(self,candidate,image_id)
                return region,{**tracking,'tracking_method':method['id'],'selected_anchors':method['anchors']}
            except ValueError as error:failures.append(str(error))
        raise ValueError('; '.join(dict.fromkeys(failures)))

    def reconcile(self):
        for _ in range(len(self.nodes)+1):
            before={k:n['verified']for k,n in self.nodes.items()}
            for key in reversed(list(self.nodes)):self.refresh_aggregate(key)
            if before=={k:n['verified']for k,n in self.nodes.items()}:break

    def refresh_aggregate(self,key):
        prior.evidence_protocol.StructuredMemory.refresh_aggregate(self,key)
        node=self.nodes[key]
        missing=self.remaining_obligations(key)
        if node['verified']:node['work_state']='verified'
        elif missing['unconfirmed_children']:node['work_state']='needs_child_evidence'
        elif missing['unconfirmed_dependencies']:node['work_state']='dependency_blocked'
        elif node['pending_io']:node['work_state']='awaiting_goal_review'
        elif node['kind']=='repair':node['work_state']='needs_repair'
        elif node['plan'].get('missing_information'):node['work_state']='needs_observation'
        else:node['work_state']='in_progress'if node['requirements']else'planned'

    def invalidate_ancestors_after_verification(self,key):
        # A changed assessment alters aggregate readiness, not the truth or
        # freshness of independently checked, unchanged parent requirements.
        self.reconcile()
        self.event('aggregate_reconciled',source_node=key,
                   remaining={k:self.remaining_obligations(k)for k in self.nodes})

    def invalidate(self,affected,reason):
        affected=set(affected)
        while True:
            more={self.nodes[k]['parent']for k in affected if self.nodes[k]['parent']}
            more.update(k for k,n in self.nodes.items()if set(n['depends_on'])&affected)
            if more<=affected:break
            affected.update(more)
        for key in affected:
            node=self.nodes[key];proof=node.get('verification')
            if proof:
                node['verification_history'].append({**copy.deepcopy(proof),'invalidated_by':reason})
                reqs={r['id']:r for r in node['requirements']}
                for claim in proof['claims']:
                    scopes=reqs[claim['requirement_id']]['scope']
                    if self._changed_scopes is None or'*'in self._changed_scopes or'*'in scopes or set(scopes)&set(self._changed_scopes):
                        claim.update(verified=False,check_status='stale')
                        extra=['proof invalidated: '+reason]
                        if reason.startswith('semantic contradiction'):extra.append('semantic finding requires new scoped assessment')
                        claim['runtime_issues']=list(dict.fromkeys(claim['runtime_issues']+extra))
            node.update(verified=False,status='error'if node['error_unresolved']else'unconfirmed')
        self.finish_receipt=None
        event={'state_version':self.state_version,'nodes':sorted(affected),'reason':reason,'changed_scopes':self._changed_scopes}
        self.invalidations.append(event)
        self.event('claims_invalidated',**{k:v for k,v in event.items()if k!='state_version'})

    def apply_graph(self,graph,tool,arguments):
        Draft7Validator(GRAPH).validate(graph)
        names=['nodes','original_obligations','focus','resource_versions','finish_receipt','invalidations']
        old={k:copy.deepcopy(getattr(self,k))for k in names};version=self.state_version
        self._pending_graph_events=[]
        try:
            if tool=='Task_Memory'and arguments.get('op')=='decompose':
                self.decompose(arguments['nodes'])
            for descriptor in graph.get('nodes',[]):self._add_goal(descriptor)
            for descriptor in graph.get('findings',[]):
                if any(image not in self.seen_image_ids for image in descriptor['image_ids']):
                    raise ArgumentError('graph.findings.image_ids','cite actual previously supplied images')
                self._changed_scopes=sorted(set(descriptor['scope'])|{s for r in descriptor['source_requirements']for s in self._source(r)['scope']})
                try:self._add_goal(descriptor,repair=True)
                finally:self._changed_scopes=None
            focus=graph.get('focus',arguments.get('node_id',self.focus)if tool=='Task_Memory'else self.focus)
            if focus not in self.nodes:raise ArgumentError('graph.focus','unknown goal; declare it before selecting it')
            if tool=='Task_Memory'and arguments.get('node_id',focus)!=focus:
                raise ArgumentError('node_id','must match explicit graph.focus; omit graph.focus to use node_id')
            review=graph.get('review');pending=sorted((n['pending_io']for n in self.nodes.values()if n['pending_io']))
            if review:
                if review['assessment']=='contradiction'and not graph.get('findings'):
                    linked=review.get('finding_ids',[])
                    if not linked or any(k not in self.nodes or self.nodes[k]['kind']!='repair'or self.nodes[k]['verified']for k in linked):
                        raise ArgumentError('graph.review.finding_ids','commit a semantic finding or reference existing open repair IDs')
                if pending:
                    target=pending[-1]if review.get('record_id','latest')=='latest'else review['record_id']
                    if target not in pending:raise ArgumentError('graph.review.record_id','choose an actually pending result: '+', '.join(pending))
                    if target not in self.last_input_review_records:raise ArgumentError('graph.review.record_id','result has not yet reached model input')
                    record=self.records[target]
                    if record['ok']and review['assessment']in {'protocol_only','not_applicable'}:
                        raise ArgumentError('graph.review.assessment','desktop/image execution success requires a goal assessment, not protocol success')
                    self.nodes[record['node']]['pending_io']=None
                    self.nodes[record['node']]['last_goal_review']={**copy.deepcopy(review),'record_id':target,'request':self.last_model_request}
                    self.event('node_goal_review',node=record['node'],review=self.nodes[record['node']]['last_goal_review'])
                for n in self.nodes.values():
                    for note in n['public_notes']:
                        if not note['reviewed']:
                            note.update(reviewed=True,assessment=review['assessment'],review=review['explanation'],
                                        linked_repairs=[f['id']for f in graph.get('findings',[])] + review.get('finding_ids',[]),
                                        settled=review['assessment']in {'protocol_only','not_applicable'})
                            if n['verified']and review['assessment']=='progress'and not graph.get('findings'):note['settled']=True
            self.focus=focus;node=self.nodes[focus]
            plan=graph.get('plan',node['plan'])
            if not plan:
                if tool=='Desktop_Action'and arguments.get('command')not in {'DONE','FAIL'}:
                    raise ArgumentError('graph.plan','supply an explicit semantic next plan before editing')
                plan={'next_step':'Inspect fixed-scope protocol state for the active goal','expected_observation':'Return evidence metadata without certifying semantic success',
                      'missing_information':[],'requirement_refs':[],'effects':[]}
            for ref in plan['requirement_refs']:self._source(ref)
            known_scopes={s for r in self.original_obligations.values()for s in r['scope']}
            if any(s!='*'and s not in known_scopes for s in plan['effects']):raise ArgumentError('graph.plan.effects','use declared scopes or *')
            node['plan_history'].append(copy.deepcopy(node['plan']));node['plan']=copy.deepcopy(plan)
            effects=set(plan['effects'])
            if effects:
                for ref in node['source_requirements']:effects.update(self._source(ref)['scope'])
            node['effects']=sorted(effects)
            if tool=='Desktop_Action'and arguments.get('command')not in {'DONE','FAIL'}:
                if not node['requirements']:raise ArgumentError('graph.nodes','declare original requirements before editing')
                missing=self.remaining_obligations(focus)
                blocked=missing['unconfirmed_children']or missing['unconfirmed_dependencies']
                if blocked and not arguments.get('_view_navigation'):
                    raise ArgumentError('graph.focus','choose a ready leaf; blocked by '+str(missing))
                if any(n['pending_io']for n in self.nodes.values()):
                    raise ArgumentError('graph.review','review the prior desktop/image goal outcome before another edit')
                roots={'task/'+r['id']for r in self.nodes['task']['requirements']if r['kind']=='outcome'}
                owners={ref for k,n in self.nodes.items()if k!='task'for ref in n['source_requirements']}
                if len(roots)>1 and roots-owners:raise ArgumentError('graph.nodes','original outcomes need graph owners: '+str(sorted(roots-owners)))
            if tool=='Task_Memory'and arguments.get('op')=='recall'and not plan['missing_information']:
                raise ArgumentError('graph.plan.missing_information','state what this recall must resolve')
            self.reconcile();assert self.state_version==version
        except Exception:
            for key,value in old.items():setattr(self,key,value)
            self._pending_graph_events=None;self._changed_scopes=None
            self.event('graph_update_rejected',task_facts_restored=True,environment_restored=False)
            raise
        events,self._pending_graph_events=self._pending_graph_events,None
        for event in events:append_json(self.directory/'graph_transitions.jsonl',event)
        self.record('Graph_Update',json.dumps(graph),json.dumps({'focus':self.focus,'plan':node['plan'],'graph_committed':True}),target_node=self.focus)
        self.event('plan_committed_before_tool',node=self.focus,tool=tool,plan=node['plan'],
                   commit_scope='graph only; environment/pure operation not executed yet')

    def verify(self,key,claims,**kwargs):
        node=self.nodes[key];old=copy.deepcopy(node.get('verification')or{})
        if node['kind']=='repair':
            subtree={key}
            while True:
                more={k for k,n in self.nodes.items()if n['parent']in subtree}
                if more<=subtree:break
                subtree.update(more)
            edits=[(n['last_edit_version'],k)for k,n in self.nodes.items()if k in subtree and n['last_edit_version']is not None]
            floor,source=max(edits,default=(None,None))
            if floor is None or floor<=node['observed_failure']['state_version']:
                raise ValueError('Repair requires post-discovery action in its branch, followed by fresh scope-matched evidence')
            for claim in claims:
                for link in claim['evidence']:
                    if claim['verdict']=='supported'and self.evidence[link['evidence_id']]['state_version']<floor:
                        raise ValueError('Repair evidence predates the latest corrective branch action')
            node['repair_action_provenance']={'node_id':source,'state_version':floor,'declared_branch_relation_only':True}
        proof=prior.evidence_protocol.StructuredMemory.verify(self,key,claims,**kwargs)
        supplied={c['requirement_id']for c in proof['claims']}
        carried=[c for c in old.get('claims',[])if c['requirement_id']not in supplied and c['verified']]
        proof['claims'].extend(carried)
        if not proof['coverage_review']and old.get('coverage_review'):
            proof['coverage_review']=old['coverage_review'];proof['uncovered_requirements']=old['uncovered_requirements']
        self.reconcile()
        for c in carried:self.event('supported_claim_retained',node=key,requirement_id=c['requirement_id'],scope='existing own proof only; no child-to-parent scope promotion')
        # A fully supported own requirement can be retained while children still
        # block aggregation. Completing children then closes that aggregate.
        for nkey,n in self.nodes.items():
            if n['verified']:
                for note in n['public_notes']:note['settled']=True
                if n['kind']=='repair'and not n.get('resolved_by'):
                    n['resolved_by']={'request':self.last_model_request,'state_version':self.state_version,
                        'evidence_ids':[e['evidence_id']for c in n['verification']['claims']for e in c['evidence']],
                        'assurance':[c['verification_level']for c in n['verification']['claims']]}
                    self.event('repair_verified_in_scope',node=nkey,parent=n['parent'],resolution=n['resolved_by'])
        self.event('goal_verification',node=key,verified=node['verified'],claims=proof['claims'])
        if node['verified']:node['pending_io']=None
        append_json(self.directory/'verification_outcomes.jsonl',{'request':self.last_model_request,'node':key,
                    'verification':copy.deepcopy(proof),'node_complete':node['verified'],
                    'remaining':self.remaining_obligations(key),'semantic_mapping_remains_model_judged':True})
        return proof

    def finish_review(self,summary,acknowledge_unverified):
        self.reconcile()
        reason=self.nodes[self.focus]['plan'].get('stop_reason','complete')
        state=self.final_state()
        if state['status']!='bounded_checks_passed'and reason=='complete':
            raise ValueError('Unverified obligations remain; explicitly choose evidence_limit, capability_limit or a truthful budget_limit to end qualified')
        if reason=='budget_limit'and self.maximum_primary_requests is not None:
            remaining=self.maximum_primary_requests-self.last_model_request
            if remaining>max(2,__import__('math').ceil(self.maximum_primary_requests*.05)):
                raise ValueError('budget_limit is not yet accurate; continue the ready frontier or name the actual evidence/capability limit')
        receipt=prior.evidence_protocol.StructuredMemory.finish_review(self,summary,acknowledge_unverified)
        self.event('qualified_finish_review',remaining_repairs=state['open_repair_nodes'],stop_reason=reason)
        return receipt

    def preflight_tool_turn(self,calls,capabilities):
        rejected={}
        if len(calls)>1:
            for item in calls:
                call=VirtualCall(item['id'],item['name'],item.get('args')or{})
                rejected[item['id']]=preflight_failure(self,call,ArgumentError('tool_calls','one function per turn; entire batch rejected'),
                                                        'multiple_tool_calls_not_allowed')
            return rejected
        for item in calls:
            call=VirtualCall(item['id'],item['name'],item.get('args')or{})
            if item.get('parse_error'):
                rejected[item['id']]=preflight_failure(self,call,ArgumentError('arguments','complete valid JSON is required; truncated JSON is not repaired'),
                                                        item['parse_error']['code'])
            elif call.name in capabilities:
                error=capabilities[call.name].preflight(call,self)
                if error:rejected[item['id']]=preflight_failure(self,call,error)
            else:rejected[item['id']]=preflight_failure(self,call,ArgumentError('tool_name','choose one of '+', '.join(capabilities)),'tool_not_found')
        return rejected


class RecordedCapability(prior.RecordedCapability):
    def public_schema(self):
        if self.name=='Desktop_Action':
            schema={'type':'function','function':{'name':self.name,'description':'Explicit GUI gestures in one declared operation; all arguments preflight before any execution.',
                                                  'parameters':copy.deepcopy(ACTIONS)}}
            parameters=schema['function']['parameters']
            parameters['properties']['finish_review']=copy.deepcopy(FINISH)
            parameters['allOf']=[{'if':{'required':['control'],'properties':{'control':{'enum':['DONE','FAIL']}}},
                                  'then':{'required':['finish_review']},'else':{'not':{'required':['finish_review']}}}]
            return graph_schema(schema)
        schema=super().public_schema()
        if self.name=='Zoom_In_Tool':
            parameters=schema['function']['parameters']
            parameters['properties']['padding'].update(minimum=50)
            parameters['properties']['coords'].update(minItems=4,maxItems=4)
            parameters['required']=list(dict.fromkeys([*parameters['required'],'image_id']))
            parameters['additionalProperties']=False
        return graph_schema(schema)

    def preflight(self,call,memory):
        try:
            if self.name=='Desktop_Action':
                if not isinstance(call.arguments,dict):raise ArgumentError('arguments','must be an object')
                try:Draft7Validator(GRAPH).validate(call.arguments.get('graph',{}))
                except ValidationError as error:raise ArgumentError('graph.'+'.'.join(map(str,error.absolute_path)),error.message)from error
            else:Draft7Validator(self.public_schema()['function']['parameters']).validate(call.arguments)
            args={k:v for k,v in call.arguments.items()if k not in {'graph','finish_review'}}
            if self.name=='Desktop_Action':compile_action(args,memory)
            elif self.name=='Zoom_In_Tool':
                if args['image_id']not in memory.state.images.registry:raise ArgumentError('image_id','unknown image; use a supplied exact ID')
                a,b,c,d=args['coords']
                if not(0<=a<c<=1000 and 0<=b<d<=1000):raise ArgumentError('coords','normalized nonempty bounds must lie in 0..1000')
            if self.name=='Desktop_Action':
                finish=call.arguments.get('finish_review')
                if args.get('control')in {'DONE','FAIL'}:
                    if finish is None:raise ArgumentError('finish_review','explicit summary, acknowledgement and stop_reason are required for terminal control')
                    Draft7Validator(FINISH).validate(finish)
                elif finish is not None:raise ArgumentError('finish_review','only terminal DONE/FAIL may include finish_review')
        except (ValidationError,ValueError,TypeError,KeyError)as error:return error
        return None

    def invoke(self,call,memory):
        error=self.preflight(call,memory)
        if error:return preflight_failure(memory,call,error)
        if self.name=='Desktop_Action':
            original=copy.deepcopy(call.arguments)
            args={k:v for k,v in call.arguments.items()if k not in {'graph','finish_review'}}
            command=compile_action(args,memory)
            call=VirtualCall(call.call_id,call.name,{'command':command,'graph':call.arguments.get('graph',{})})
        args=copy.deepcopy(call.arguments);graph=args.pop('graph',{})
        try:memory.apply_graph(graph,self.name,args)
        except (ValueError,KeyError,TypeError,ValidationError)as error:return preflight_failure(memory,call,error,'graph_consistency_rejected')
        if self.name=='Desktop_Action'and args.get('command')in {'DONE','FAIL'}:
            finish=original['finish_review']
            memory.nodes[memory.focus]['plan']['stop_reason']=finish['stop_reason']
            if finish['stop_reason']=='complete':
                # The explicit terminal packet also supplies the model's final
                # semantic review for already proved, unchanged goal nodes.
                for node in memory.nodes.values():
                    if node['verified']:
                        for note in node['public_notes']:
                            note.update(reviewed=True,settled=True,assessment='progress',review=finish['summary'])
            try:memory.finish_review(finish['summary'],finish['acknowledge_unverified'])
            except ValueError as error:
                result=failure(call,'finish_review_rejected',str(error),details={'graph_committed':True,'environment_action_executed':False})
                result.payload['commit']={'graph_committed':True,'operation_executed':False};return result
        memory._desktop_effect_class=('observation_only'if self.name=='Desktop_Action'and all(s['op']in {'wait','move'}for s in original.get('steps',[]))else'potential_mutation')
        try:
            if self.name=='Desktop_Action'and args.get('command')=='FAIL':
                with memory.desktop_lock:result=self.inner.invoke(VirtualCall(call.call_id,call.name,args),memory)
                for image in result.prepared.get('image_refs',[]):memory.capture_image(image,'Desktop_Action')
                memory.record(self.name,json.dumps(args),json.dumps(result.data or result.error),images=result.prepared.get('image_refs',[]),ok=result.ok)
            else:result=prior.evidence_protocol.RecordedCapability.invoke(self,VirtualCall(call.call_id,call.name,args),memory)
        finally:memory._desktop_effect_class=None
        protocol_codes={'invalid_tool_arguments','invalid_arguments','schema_validation_error','episode_finished','retryable_desktop_protocol'}
        executed=True if result.ok else False if(result.error or{}).get('code')in protocol_codes else 'unknown'
        details={'graph_committed':True,'operation_executed':executed,'goal_verified':memory.nodes[memory.focus]['verified']}
        if result.error:
            result.error['message']=result.error['message'].replace('Task facts unchanged','Inner operation not applied; graph plan already committed')
            result.error.setdefault('details',{}).update(details)
            result.error['details']['task_facts_unchanged']=False
        result.payload.setdefault('commit',{}).update(details)
        if self.name=='Desktop_Action'and args.get('command')in {'DONE','FAIL'}and result.ok:memory.desktop_episode_ended=True
        return result


# This experiment's public contract replaces the legacy Python-command prompt.
# The fixed-scope verifier itself remains the v4 implementation above.
SYSTEM_PROMPT='''You operate an Ubuntu desktop using GUI screenshots and explicit
Desktop_Action steps. Coordinates are absolute screenshot pixels. Do not read
host files, reference answers, the evaluator or external APIs. Do not execute
Python, shell commands or document APIs. Save edited documents. Use one function
per response; inspect the resulting screenshot before another GUI operation.
Zoom_In_Tool uses normalized 0..1000 coordinates and padding >=50; image recall
uses original screenshot PIXEL coordinates. These coordinate systems differ.
'''

MEMORY_PROMPT='''
The recursive task graph is authoritative. Program-maintained remaining
obligations, supported claims and execution_frontier determine readiness.
You supply semantic interpretation, observations, next plans and judgments;
the program is not an independent semantic oracle. Tool ok means the operation
ran; verification_result.assessed_requirements says whether a claim passed.

First Task_Memory decompose declares root requirements with exact original
quotes: {id:'task',requirements:[{id,kind:'outcome'/'preservation',
source:{kind:'text',record_id:'record_0000',field:'input.text'},quote,
expectation:desired FINAL STATE,scope:[stable resource IDs],verification_mode}]}.
Modes: visual for a bounded visible outcome; resource_global for whole-resource
preservation; visible_pixels_equal only for a declared bounded pixel predicate.
Original requirements, scope, mode and target bounds cannot be weakened/removed.
Task interpretation and completeness remain your responsibility.

Create outcome-oriented children in graph.nodes=[{id,parent,goal,
source_requirements:['task/requirement_id'],scope:[...],depends_on?:[...]}].
Child requirement ID is 'goal'. A child must describe a desired state, not just
a click or a preferred method. A multi-outcome task needs all outcome owners.
Before the first GUI operation recall original text, a Mermaid node and an image
in ONE Task_Memory recall refs list. Mermaid node_id is a logical graph key.

Desktop_Action takes steps=[{op:'click',x,y,button?,clicks?}, {op:'type',text},
{op:'press',key}, {op:'hotkey',keys:[...]}, {op:'key_down',key},
{op:'key_up',key}, {op:'move',x,y}, {op:'drag',x,y,duration?,button?},
{op:'scroll',amount}, {op:'wait',seconds}], at most 128 explicit gestures.
Text uses the existing ASCII typewrite bridge. No command/code field exists.
All declared gestures are checked before execution. Runtime desktop execution
may be partial; no rollback/checkpoint capability is available.

graph is optional on information-only calls: omitted fields reuse CURRENT
authoritative focus/plan; explicit Task_Memory node_id chooses that node.
Supply graph.plan={next_step,expected_observation,missing_information:[],
requirement_refs:[...],effects:[...]} before edits. Effects name declared scopes;
['*'] means unknown changes; [] is a MODEL assertion of observation-only.
Supply graph.focus when switching GUI work to a ready leaf. The entry rejects
an entire multi-function batch, even if parallel_tool_calls=false is ignored.

After Desktop/Zoom outcomes, graph.review={assessment:'progress'/'contradiction'/
'uncertain'/'protocol_only',explanation}; record_id defaults to latest pending
result. Protocol-only applies to failed operations, never successful desktop
execution. Read-only memory/observation calls may gather evidence before this
semantic review. Before another edit review the visible outcome against goals.
For contradiction graph.findings=[{id,parent,goal:desired repaired state,
source_requirements:[...],scope:[...],summary:observed discrepancy,image_ids:[...]}]
commits a required repair child. If it is already recorded, review.finding_ids
may name existing open repairs instead of repeating the full finding. Do not
put discoveries only in prose. Public observations also remain pinned on nodes.

Task_Memory recall answers graph.plan.missing_information. Refs include
{kind:'text',record_id,field:'input.text'/'output.text'},
{kind:'mermaid',snapshot_id,node_id}, or
{kind:'image',source_image_id,coords:[left,top,right,bottom],padding:0}.
Use the RETURNED evidence_id for verification, never invent a symbolic alias.
Returned evidence attaches to the active goal.

bind_target(node_id,requirement_id,source_image_id,region,anchors,description,
coverage_rationale,view_id='main') freezes a full ORIGINAL visible target with
1..4 unique unchanged context anchors outside it. Source must be a full desktop
frame. Semantic resource mapping/fullness remain model judgments. A later
failure never permits shrinking/relabeling the target or replacing its baseline.
add_tracking_anchors(node_id,requirement_id,anchors,description,view_id) can append
an alternate set of unique context patches from the ORIGINAL bound frame. It
does not change target coordinates, scope, baseline, scale or goal. If no exact
translation can track the same target, restore that view/zoom via real GUI
operations or report the evidence limit; do not manufacture a correspondence.

verify/recover(node_id,claims:[{requirement_id,assertion,verdict,coverage,basis,
scope,unknowns:[],evidence:[{evidence_id,view_id:'main',region,observation}]}],
coverage_review?,uncovered_requirements?:[],resolution?) assesses stored goals.
Supported/full/model_visual with current complete fixed-view evidence may pass
M (model visual judgment plus checked geometry). Pixel equality may pass P only
for its fixed before/after pixel predicate. Neither proves hidden state or
global preservation; that obligation remains specifically unverified without an
audited resource observer. Native N is performed only AFTER inference.

Use evidence_recovery to collect the exact missing region/current capture or
new tracking method. Repeating rejected material inputs with changed wording
is blocked; new evidence/method must address the named reason. Binding/proof
refusals are often correct guards. A valid tool call can return an unpassed
claim. Supported unchanged own requirements are retained across partial updates;
child assessment changes recompute parent remaining duties without discarding
its independent proofs. A child crop cannot certify a broader parent scope.
After repair use fresh post-action scoped evidence. Memory replanning never
restores the environment; a GUI undo is only an attempted edit until observed.

To finish, use ONE Desktop_Action {control:'DONE' (or 'FAIL'),
finish_review:{summary,acknowledge_unverified:true,
stop_reason:'complete'/'evidence_limit'/'capability_limit'/'budget_limit'},graph?}.
The finish receipt precedes terminal control and the result ends the agent loop
without another model request. Unknown requirements and assurance limits remain
in the final result. complete requires no unverified obligations; qualified
stops must state the real limit. Use the visible remaining-request budget to
save and finish, rather than spending the last turn rebinding a rejected target.
All planning, recall, validation and recovery use the same primary model budget.
'''


class TaskMemoryCapability(prior.TaskMemoryCapability):
    def public_schema(self):
        schema=graph_schema(super().public_schema());parameters=schema['function']['parameters']
        parameters['properties']['op']['enum'].append('add_tracking_anchors')
        parameters['allOf'].append({'if':{'properties':{'op':{'const':'add_tracking_anchors'}}},
                                    'then':{'required':['node_id','requirement_id','anchors','description']}})
        return schema
    def preflight(self,call,memory):
        try:
            Draft7Validator(self.public_schema()['function']['parameters']).validate(call.arguments)
            args=call.arguments;op=args['op'];node=args.get('node_id',memory.focus)
            if node in memory.nodes and op in {'verify','recover','bind_target','add_tracking_anchors'}:
                signature=recovery.fingerprint(memory,node,op,args)
                attempt=memory.nodes[node]['verification_attempts'].get(signature)
                if attempt and attempt['rejected']:
                    raise EvidenceRetry('evidence','same material inputs already failed: '+', '.join(attempt['reason_codes'])+
                                        '; use the stored recovery plan with new evidence/new tracking method, or name the specific block')
        except (ValidationError,ValueError,KeyError,TypeError)as error:return error
        return None

    def invoke(self,call,memory):
        error=self.preflight(call,memory)
        if error:return preflight_failure(memory,call,error)
        args=copy.deepcopy(call.arguments);graph=args.pop('graph',{})
        try:memory.apply_graph(graph,self.name,args)
        except (ValueError,KeyError,TypeError,ValidationError)as error:return preflight_failure(memory,call,error,'graph_consistency_rejected')
        key=args.get('node_id',memory.focus);op=args['op'];parts=[];images=[]
        data={'op':op,'focus':memory.focus,'state_version':memory.state_version,'resolved_refs':[]}
        try:
            if op=='decompose':pass  # Declarations were part of the committed graph transaction.
            elif op=='focus':memory.nodes[key]
            elif op=='recall':data['resolved_refs'],parts,images=memory.resolve_refs(args['refs'])
            elif op=='bind_target':data['binding']=memory.bind_target(key,args['requirement_id'],args['source_image_id'],args['region'],args['anchors'],args['description'],args['coverage_rationale'],args.get('view_id','main'))
            elif op=='add_tracking_anchors':
                binding=memory.bindings[key+'/'+args['requirement_id']+'/'+args.get('view_id','main')]
                if args.get('source_image_id',binding['source_image_id'])!=binding['source_image_id']:
                    raise ValueError('Alternate tracking cannot replace the ORIGINAL bound frame or baseline')
                data['tracking_method']=memory.add_tracking_anchors(key,args['requirement_id'],args['anchors'],args['description'],args.get('view_id','main'))
            elif op in {'verify','recover'}:
                if op=='recover'and not args.get('resolution'):raise ValueError('recover requires an explicit execution-uncertainty resolution')
                data['verification']=memory.verify(key,args['claims'],coverage_review=args.get('coverage_review',''),
                    uncovered_requirements=args.get('uncovered_requirements',[]),resolution=args.get('resolution'))
                failed=[c for c in data['verification']['claims']if not c['verified']]
                if failed:
                    reasons=[r for c in failed for r in c['runtime_issues']]
                    data['evidence_recovery']=recovery.record_rejection(memory,key,op,args,reasons,claim_reasons=failed)
                else:memory.nodes[key]['evidence_recovery']=[]
                data['verification_result']={'operation_ok':True,'assessed_requirements':{c['requirement_id']:c['verified']for c in data['verification']['claims']},
                                              'node_complete':memory.nodes[key]['verified'],'remaining':memory.remaining_obligations(key)}
            elif op=='finish_review':data['finish_review']=memory.finish_review(args['summary'],args['acknowledge_unverified'])
            elif op=='inspect':
                data['node']={'id':key,'requirements':memory.nodes[key]['requirements'],'plan':memory.nodes[key]['plan'],
                              'remaining':memory.remaining_obligations(key),'known_failure':memory.nodes[key]['observed_failure'],
                              'evidence_recovery':memory.nodes[key]['evidence_recovery']}
                data['bindings']={k:v for k,v in memory.bindings.items()if v['node_id']==key}
            memory.record(self.name,json.dumps(args),json.dumps(data),images=images,refs=args.get('refs',[]),target_node=key)
            result=CapabilityResult(ok=True,data=data,payload={'ok':True,'tool_name':self.name,'tool_call_id':call.call_id,'result':data,'error':None},
                evidence=[{'type':'text','text':json.dumps(data)},*parts],artifact_refs=[ArtifactRef('image',i)for i in images],
                prepared={'image_refs':images,'image_parts':parts},processor_info={'mode':'custom','status':'ok'})
        except (ValueError,KeyError,TypeError,StopIteration)as error:
            if isinstance(error,StopIteration):message='requirement_id does not match any original requirement on node '+key
            elif isinstance(error,KeyError):message='Unknown exact reference or missing prerequisite: '+str(error)
            else:message=str(error)
            needs=recovery.record_rejection(memory,key,op,args,[message],args.get('requirement_id'))if op in {'verify','recover','bind_target','add_tracking_anchors'}else[]
            memory.record(self.name,json.dumps(args),json.dumps({'message':message,'evidence_recovery':needs}),ok=False,target_node=key,error_kind='evidence_guard',retryable=True)
            result=failure(call,'evidence_setup_rejected',message,details={'evidence_recovery':needs,'valid_boundary_guard':True})
        details={'graph_committed':True,'operation_applied':result.ok,'environment_action_executed':False,
                 'claim_verified':bool(result.data.get('verification',{}).get('claims'))and all(c['verified']for c in result.data.get('verification',{}).get('claims',[]))if result.ok else False}
        if result.error:
            result.error['message']=result.error['message'].replace('Task facts unchanged','Inner operation not applied; graph plan already committed')
            result.error.setdefault('details',{}).update(details)
            result.error['details']['task_facts_unchanged']=False
        result.payload.setdefault('commit',{}).update(details)
        append_json(memory.directory/'tool_results_v6.jsonl',{'request':memory.last_model_request,'tool':self.name,
                    'op':op,'operation_ok':result.ok,'verification_result':data.get('verification_result'),
                    'commit':details,'error':result.error,'evidence_recovery':memory.nodes[key].get('evidence_recovery')})
        return result
