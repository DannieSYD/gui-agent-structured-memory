"""Translate bounded-proof refusals into evidence needs, never into passing claims."""
import copy
import hashlib
import json


def fingerprint(memory,node,op,args):
    if op in {'verify','recover'}:
        claims=[]
        for c in args['claims']:
            links=[]
            for link in c['evidence']:
                ev=memory.evidence.get(link['evidence_id'],{})
                links.append({'sha256':ev.get('sha256'),'capture_state':ev.get('state_version'),
                              'resources':ev.get('resources'),'region':link.get('region'),
                              'view_id':link.get('view_id','main'),'missing_id':link['evidence_id']if not ev else None})
            claims.append({'requirement_id':c['requirement_id'],'verdict':c['verdict'],'coverage':c['coverage'],
                           'basis':c['basis'],'unknowns_present':bool(c['unknowns']),'evidence':links})
        target={'claims':claims,'bindings':{k:{f:v for f,v in b.items()if f in {
            'region','source_frame_RGB_sha256','anchors','tracking_sets'}}for k,b in memory.bindings.items()if b['node_id']==node},
            'resources':{s:memory.resource_versions.get(s,0)for r in memory.nodes[node]['requirements']
                         if r['id']in {c['requirement_id']for c in args['claims']}for s in r['scope']}}
    else:
        target={k:v for k,v in args.items()if k in {'requirement_id','view_id','source_image_id','region','anchors'}}
    return hashlib.sha256(json.dumps({'node':node,'op':op,'material_inputs':target},sort_keys=True).encode()).hexdigest()


def reason_code(reason):
    tests=[('immutable_target',('already bound','immutable','shrunk/relabelled')),
           ('unknown_evidence',('evidence_id','unknown image','ev_','evidence_')),
           ('anchor_ambiguity',('multiple locations','Flat anchors','unique')),
           ('anchor_location',('anchor is absent','single translation','outside this captured view')),
           ('missing_binding',('bind_target is required','/main','Unknown required view')),
           ('stale_evidence',('stale resource','predates','fresh','post-discovery')),
           ('scope_coverage',('unobserved area','sufficient evidence','inside the real recalled crop')),
           ('global_capability',('resource-global','audited resource')),
           ('pixel_contradiction',('bounded pixels changed',)),
           ('semantic_assessment',('model assessment is partial','unknown','inferred','contradicted'))]
    for code,terms in tests:
        if any(t.lower()in reason.lower()for t in terms):return code
    return 'evidence_setup'


def plans(memory,node,reasons,requirement_id=None):
    result=[];roots=[k for k,v in memory.image_versions.items()if k==v['root_image_id']]
    latest=roots[-1]if roots else None
    for reason in dict.fromkeys(reasons):
        code=reason_code(reason)
        req_ids=[requirement_id]if requirement_id else[r['id']for r in memory.nodes[node]['requirements']]
        for rid in req_ids:
            bindings=[b for b in memory.bindings.values()if b['node_id']==node and b['requirement_id']==rid]
            operations=[]
            if code=='global_capability':
                need='This whole-resource obligation needs an audited resource observer that this toolset does not have. Retain this specific obligation unverified and name the capability limit if ending.'
            elif code in {'anchor_location','anchor_ambiguity'}:
                need='Observe the same original fixed view again, or add uniquely identifiable alternate anchors from the ORIGINAL bound frame using add_tracking_anchors. No target resizing or new baseline.'
                operations=[{'tool':'Desktop_Action','arguments':{'steps':[{'op':'wait','seconds':0.2}]}},
                            {'tool':'Task_Memory','arguments_template':{'op':'add_tracking_anchors','node_id':node,'requirement_id':rid,
                             'anchors':'MODEL: unique original-frame context patches outside the original target',
                             'description':'MODEL: why these patches track the same original resource'}}]
            elif code=='immutable_target':
                need='Keep the stored target contract. Use inspect to read its original bounds and collect evidence for that same scope; an alternative target or smaller goal is not admissible.'
                operations=[{'tool':'Task_Memory','arguments':{'op':'inspect','node_id':node}}]
            elif code=='missing_binding':
                need='Bind each named original view once using a real full screenshot, its full declared target and unique external context anchors.'
                operations=[{'tool':'Task_Memory','arguments_template':{'op':'bind_target','node_id':node,'requirement_id':rid,
                             'source_image_id':latest,'region':'MODEL: full original visible target','anchors':'MODEL: unique external context'}}]
            elif code=='unknown_evidence':
                need='Use recall and use its returned evidence_id exactly. An image_id or invented alias is not a registered evidence_id.'
            elif code=='pixel_contradiction':
                need='The fixed pixel-preservation predicate was contradicted. Correct the actual desktop state and observe it again; new labels or a new baseline cannot repair it.'
            elif code=='semantic_assessment':
                need='The model has not supplied a full supported visual assessment. Inspect the actual original-scope evidence; keep only these specific unsupported requirements unverified.'
            else:
                need='Collect current evidence covering every original required view after relevant changes. Preserve original scope, freshness and target bindings.'
            if code in {'scope_coverage','stale_evidence','unknown_evidence','evidence_setup','semantic_assessment'}:
                if latest:
                    for binding in bindings:
                        try:region,_=memory.tracked_region(binding,latest)
                        except ValueError:continue
                        operations.append({'tool':'Task_Memory','arguments':{'op':'recall','refs':[{
                            'kind':'image','source_image_id':latest,'coords':region,'padding':0}]},
                            'missing_information':['Current complete fixed view '+binding['id']]})
                if not operations:operations=[{'tool':'Desktop_Action','arguments':{'steps':[{'op':'wait','seconds':0.2}]}}]
            result.append({'requirement_id':rid,'reason_code':code,'original_reason':reason,'need':need,
                           'next_operations':operations,'status':'blocked_capability'if code=='global_capability'else'needs_new_evidence_or_method',
                           'same_material_retry_allowed':False})
    return result


def record_rejection(memory,node,op,args,reasons,requirement_id=None,claim_reasons=None):
    key=fingerprint(memory,node,op,args)
    needs=(plans(memory,node,reasons,requirement_id)if claim_reasons is None else
           [need for claim in claim_reasons for need in plans(memory,node,claim['runtime_issues'],claim['requirement_id'])])
    state=memory.nodes[node]
    state.setdefault('verification_attempts',{})[key]={'rejected':True,'op':op,'request':memory.last_model_request,
                                                      'reason_codes':[n['reason_code']for n in needs]}
    state['evidence_recovery']=copy.deepcopy(needs)
    memory.event('evidence_recovery_required',node=node,operation=op,fingerprint=key,needs=needs)
    return needs
