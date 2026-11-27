"""Useful graded evidence checks with immutable propositions and tracked views.

M: model visual judgment over an explicitly bounded tracked view.
P: program-checked equality of specified captured pixels across two frames.
N: independent native evaluation after inference only, never an agent tool.
No task/application/resource-specific success rules or document readers.
"""
import base64
import copy
import hashlib
import io
import json

import numpy as np
from jsonschema import Draft7Validator, ValidationError
from PIL import Image

from examples import desktop_structured_memory_v3 as bounded
from examples.desktop_structured_memory import append_json
from openvlharness.capabilities._base import failure
from openvlharness.contracts import ArtifactRef, CapabilityResult

MEMORY_PROMPT = """
Use one function call per turn. Task_Memory stores original-source requirements,
DAG, exact refs, tracked view contracts and graded claim checks. Declare root
requirements before acting. Each requirement has id, kind outcome/preservation,
source={kind:text,record_id:record_0000,field:input.text}, exact quote, expectation
(observable desired final state, not your intended method), and stable scope IDs.
Compare alternative interpretations by their different FINAL STATES against the
original quote; record unresolved ambiguities rather than silently choosing a
method. No prior answers, benchmark reference or grader access is permitted.
Requirements cannot later be deleted, weakened or have scope/expectation/mode
rewritten. Add refinements/extra requirements instead. Interpretation and goal
completeness are model judgments, not a semantic oracle.

verification_mode is visual (default for outcomes), visible_pixels_equal (only
for an explicitly bounded pixel-preservation proposition), or resource_global
(default for preservation). Optional views=[{id,description}] enumerate required
view slots; visual/pixel modes default to one slot 'main'. Every declared slot
must be covered. Whole-resource no-deletion/unchanged assertions need an audited
resource observation; GUI crops alone cannot certify these, so keep them unknown.
Do not downgrade global preservation into a local pixel proposition.

Decompose/focus before acting, and first recall original task text, a Mermaid
node and an image. Mermaid node_id is a logical snapshot.nodes key. Image refs
use exact source_image_id and ORIGINAL screenshot pixel coords/padding, unlike
Zoom_In_Tool normalized coords. Only recall reads refs. Once an appropriate view
is visible, bind_target(node_id,requirement_id,view_id='main',source_image_id,
region=[left,top,right,bottom],anchors=[[...]],description,coverage_rationale).
Use a real full captured image, not a Zoom image. The region must cover the
entire declared visible proposition, not just an easy fragment. Choose one or
more informative, uniquely identifiable unchanged context patches OUTSIDE the
target as anchors. The runtime checks actual anchor pixels and unique consistent
translation to later frames; no resizing or label-only correspondence. Bindings
are append-only and cannot be shrunk/relabelled after seeing a failed proof.
The pixel-to-resource interpretation and why the bound represents the original
goal are model-proposed and recorded as such, NEVER independent hard evidence.

verify/recover uses node_id, claims=[{requirement_id,assertion,verdict,
coverage,basis,scope,unknowns,evidence:[{evidence_id,view_id,observation,region}]}].
Use verdict supported/unknown/insufficient_evidence/contradicted, coverage
full/partial/unknown, basis model_visual/model_inference. The proposition checked
is the stored requirement expectation, not a replacement assertion. Evidence
scope strings are optional annotations and NEVER provide coverage. Recall current
crops covering every fixed target region. Same-frame crop unions may cover a
whole target; repeated/overlapping sources do not manufacture missing coverage.
Actual source/version, ROI bounds and context-anchor matches are checked.

A sufficiently observed visual proposition may PASS at M (model visual, with
program-checked geometry/tracking). Its semantic truth and resource identity
remain model judgments. visible_pixels_equal may PASS at P when the fixed initial
bound and a later current matched view have exactly equal RGBA pixels; this
proves that pixel predicate only, not hidden content or global preservation.
These positive paths are useful but are not independent semantic judges.
Missing area/anchors, stale observations, unknowns or global preservation without
suitable evidence remain unconfirmed. Collect new evidence or inspect the named
missing target; changing labels or repeating self-evaluation is not a repair.

Node effects are explicit MODEL-DECLARED changed scopes, default ['*'] unknown;
[] declares observation-only. Scope-based persistence is conditional on these
assumptions, never a program-audited mutation footprint. Affected claims and their
ancestors/dependents lose validity, unrelated declared scopes may retain it.
On new desktop captures, actual tracked target pixels are also compared with
previously checked views. Visible changes invalidate even a claimed readonly
action. Identical bounded appearance can transfer an existing M check to the
new capture (or recheck P); this is recorded as a pixel derivation, not a new
independent semantic judgment. Missing context cannot supply such a derivation.
Unknown execution invalidates all. Recheck after relevant changes. Protocol
errors are atomic retryable operations, not task failures; correct the same
operation without recovery children. Use recover with current evidence and a
resolution only for execution uncertainty.

After saving/inspecting, verify each requirement and provide root coverage_review
against the original request. A node is verified only when all own requirements,
children and ambiguities are sufficiently checked at their stated M/P levels.
If evidence cannot establish a requirement, do not loop until it is magically
true. finish_review(summary,acknowledge_unverified=true) records sufficient and
unconfirmed items separately. DONE ends work, not proof; unresolved items are
retained. Your final response MUST name remaining unknown/unfinished requirements
and assurance levels, not merely Done. The user-visible renderer also preserves
these limits even if the raw model final answer omits them. Native N scoring is
separate and runs only after inference.
"""

PARAMETERS = copy.deepcopy(bounded.PARAMETERS)
PARAMETERS['properties']['op']['enum'].append('bind_target')
PARAMETERS['properties'].update({
    'requirement_id': {'type': 'string'}, 'view_id': {'type': 'string'},
    'source_image_id': {'type': 'string'}, 'region': copy.deepcopy(bounded.RECT),
    'anchors': {'type': 'array', 'items': copy.deepcopy(bounded.RECT), 'minItems': 1, 'maxItems': 4},
    'description': {'type': 'string', 'minLength': 3}, 'coverage_rationale': {'type': 'string', 'minLength': 10}})
PARAMETERS['allOf'].append({'if': {'properties': {'op': {'const': 'bind_target'}}}, 'then': {
    'required': ['node_id','requirement_id','source_image_id','region','anchors','description','coverage_rationale']}})
req_schema = PARAMETERS['properties']['nodes']['items']['properties']['requirements']['items']
req_schema['properties']['verification_mode'] = {'enum': ['visual','visible_pixels_equal','resource_global']}
req_schema['properties']['views'] = {'type': 'array', 'items': {'type': 'object', 'properties': {
    'id': {'type': 'string', 'minLength': 1}, 'description': {'type': 'string', 'minLength': 3}},
    'required': ['id','description'], 'additionalProperties': False}, 'minItems': 1}
claim_schema = PARAMETERS['properties']['claims']['items']
claim_schema['properties']['evidence']['items']['properties']['view_id'] = {'type': 'string'}
# A proof cannot select a smaller target or an arbitrary comparison baseline.
claim_schema['properties'].pop('targets', None)
claim_schema['properties'].pop('comparisons', None)


def unique_translation(frame, template):
    """Find an exact unique RGB patch; reject ambiguous/flat correspondences."""
    h,w = template.shape[:2];height,width = frame.shape[:2]
    if h > height or w > width or h*w > 131072:
        raise ValueError('Anchor dimensions are unsuitable for exact tracking')
    if np.array_equal(template, np.broadcast_to(template[0,0], template.shape)):
        raise ValueError('Flat anchors cannot identify a view')
    # Select a rare sampled pixel first, then filter candidates using actual pixels.
    samples = [(int(y),int(x)) for y,x in zip(np.linspace(0,h-1,12),np.linspace(0,w-1,12))]
    samples += [(0,w-1),(h-1,0)]
    frequencies = [(int(np.count_nonzero(np.all(frame == template[y,x],axis=2))),y,x) for y,x in samples]
    _,dy,dx = min(frequencies)
    ys,xs = np.where(np.all(frame == template[dy,dx],axis=2));ys=ys-dy;xs=xs-dx
    valid=(ys>=0)&(xs>=0)&(ys+h<=height)&(xs+w<=width);ys=ys[valid];xs=xs[valid]
    for y,x in samples:
        keep=np.all(frame[ys+y,xs+x]==template[y,x],axis=1);ys=ys[keep];xs=xs[keep]
    found=[]
    for y,x in zip(ys,xs):
        if np.array_equal(frame[y:y+h,x:x+w],template):
            found.append((int(x),int(y)))
            if len(found)>1:
                raise ValueError('Anchor matches multiple locations; choose uniquely identifying context')
    if len(found)!=1:
        raise ValueError('Context anchor is absent in this captured view; observe the intended view again')
    return found[0]


class StructuredMemory(bounded.StructuredMemory):
    PROTOCOL_VERSION = 'graded-evidence-sufficiency-v4'
    PRESERVE_MODEL_STATE_AFTER_GRADING = True

    def __init__(self,directory):
        super().__init__(directory)
        self.original_obligations={}
        self.bindings={}
        self._changed_scopes=None

    def snapshot(self):
        key=f'snapshot_{self.version:04d}'
        if key in self.snapshots:
            return self.snapshots[key]
        value={'id':key,'version':self.version,'protocol':self.PROTOCOL_VERSION,'focus':self.focus,
            'nodes':copy.deepcopy(self.nodes),'mermaid':self.mermaid(),'last_record':self.last_event,
            'state_version':self.state_version,'unknown_epoch':self.unknown_epoch,
            'resource_versions':copy.deepcopy(self.resource_versions),'image_ids':list(self.image_versions),
            'evidence_ids':list(self.evidence),'proof_bindings':copy.deepcopy(self.bindings),
            'original_obligations':copy.deepcopy(self.original_obligations),
            'completion_provenance':'M model visual with checked bounds; P bounded pixels; N post-inference only'}
        self.snapshots[key]=value
        (self.directory/(key+'.json')).write_text(json.dumps(value,ensure_ascii=False,indent=2))
        (self.directory/(key+'.mmd')).write_text(value['mermaid']);self.last_snapshot=key
        return value

    def decompose(self,changes):
        changes=copy.deepcopy(changes);registry=copy.deepcopy(self.original_obligations)
        for change in changes:
            if 'requirements' not in change:
                continue
            normalized=[]
            for req in change['requirements']:
                req.setdefault('verification_mode','resource_global' if req['kind']=='preservation' else 'visual')
                if req['verification_mode']=='visible_pixels_equal' and req['kind']!='preservation':
                    raise ValueError('Pixel equality proves bounded preservation, not an arbitrary outcome predicate')
                if req['verification_mode']!='resource_global':
                    req.setdefault('views',[{'id':'main','description':req['expectation']}])
                ids=[v['id'] for v in req.get('views',[])]
                if len(ids)!=len(set(ids)):
                    raise ValueError('View slot IDs must be unique')
                identity=change['id']+'/'+req['id']
                if identity in registry and registry[identity]!=req:
                    raise ValueError('Original proposition/scope/mode/view slots are immutable; append a refinement rather than weakening or shrinking them')
                registry[identity]=copy.deepcopy(req);normalized.append(req)
            previous={k for k in registry if k.startswith(change['id']+'/')}
            if previous-{change['id']+'/'+r['id'] for r in normalized}:
                raise ValueError('Original requirements cannot be removed from a node')
            change['requirements']=normalized
        super().decompose(changes)
        self.original_obligations=registry;self.finish_receipt=None

    def frame_array(self,image_id):
        if image_id not in self.image_versions or self.image_versions[image_id]['root_image_id']!=image_id:
            raise ValueError('Use a real full captured root image ID, not a crop/Zoom image')
        data=self.state.images.registry[image_id]['data_url']
        with Image.open(io.BytesIO(base64.b64decode(data.split(',',1)[1]))) as image:
            return np.array(image.convert('RGB'))

    def capture_image(self,image_id,origin):
        super().capture_image(image_id,origin)
        if not self.bindings:return
        frame=self.frame_array(image_id)
        for key,node in self.nodes.items():
            proof=node.get('verification')
            if not proof:continue
            for claim in proof['claims']:
                if claim.get('verification_level') not in {'M','P'}:continue
                comparisons=[]
                try:
                    for view in claim['checked_views']:
                        binding=self.bindings[view['binding_id']]
                        target,tracking=self.tracked_region(binding,image_id)
                        # M transfers an already assessed exact appearance; P
                        # recomputes equality to its original fixed baseline.
                        reference_id=(binding['source_image_id'] if claim['verification_level']=='P' else view['root_image_id'])
                        region=(binding['region'] if claim['verification_level']=='P' else view['target_region'])
                        reference=self.frame_array(reference_id)
                        a,b,c,d=region;x,y,z,t=target
                        changed=int(np.count_nonzero(np.any(reference[b:d,a:c]!=frame[y:t,x:z],axis=2)))
                        comparisons.append({'binding_id':binding['id'],'reference_image_id':reference_id,
                            'reference_region':region,'current_image_id':image_id,'current_region':target,
                            'changed_pixels':changed,'tracking':tracking})
                except ValueError:
                    # No geometric correspondence: never invent a fresh proof.
                    continue
                if not comparisons:continue
                same=all(c['changed_pixels']==0 for c in comparisons)
                admissible=all(i.startswith(('proof invalidated:','observed target pixels changed')) for i in claim['runtime_issues'])
                if same and admissible and not node['error_unresolved']:
                    claim.update(verified=True,check_status='verified_by_recorded_pixel_derivation',runtime_issues=[])
                elif not same:
                    claim.update(verified=False,check_status='observed_pixels_changed')
                    claim['runtime_issues']=list(dict.fromkeys(claim['runtime_issues']+['observed target pixels changed after verification']))
                derivation={'node_id':key,'requirement_id':claim['requirement_id'],'state_version':self.state_version,
                    'level':claim['verification_level'],'comparisons':comparisons,'equal':same,'verified_after':claim['verified'],
                    'rule':'identical captured appearance transfers prior M; P rechecks fixed pixels; no new semantic oracle'}
                claim['latest_pixel_derivation']=derivation
                append_json(self.directory/'view_rechecks.jsonl',derivation)
            self.refresh_aggregate(key)
        # Children/dependencies may appear after their parent in insertion order.
        for _ in range(len(self.nodes)+1):
            before={k:n['verified'] for k,n in self.nodes.items()}
            for key in reversed(list(self.nodes)):self.refresh_aggregate(key)
            if before=={k:n['verified'] for k,n in self.nodes.items()}:break

    def refresh_aggregate(self,key):
        node=self.nodes[key];proof=node.get('verification')
        if not proof:return
        issues=[i for c in proof['claims'] for i in c['runtime_issues']]
        missing={r['id'] for r in node['requirements']}-{c['requirement_id'] for c in proof['claims']}
        if missing:issues.append('unassessed requirements: '+', '.join(sorted(missing)))
        if any(not n['verified'] for n in self.nodes.values() if n['parent']==key):issues.append('child requirements remain unconfirmed')
        if any(not self.nodes[d]['verified'] for d in node['depends_on']):issues.append('dependency goals remain unconfirmed')
        if any(a['status']!='resolved' for a in node['ambiguities']):issues.append('unresolved original-goal interpretations')
        if key=='task' and (not proof['coverage_review'].strip() or proof['uncovered_requirements']):issues.append('root original-goal review is missing or incomplete')
        if node['error_unresolved']:issues.append('execution uncertainty unresolved')
        proof['issues']=list(dict.fromkeys(issues));node['verified']=not issues
        node['status']='done' if not issues else 'error' if node['error_unresolved'] else 'unconfirmed'

    def bind_target(self,key,requirement_id,source_image_id,region,anchors,description,coverage_rationale,view_id='main'):
        req=next(r for r in self.nodes[key]['requirements'] if r['id']==requirement_id)
        if req['verification_mode']=='resource_global':
            raise ValueError('An image target cannot replace a resource-global preservation obligation')
        if view_id not in {v['id'] for v in req['views']}:
            raise ValueError('Unknown required view slot; do not replace the original target')
        identity=key+'/'+requirement_id+'/'+view_id
        if identity in self.bindings:
            raise ValueError('Target already bound and cannot be shrunk/relabelled; inspect it and collect evidence for the same target')
        frame=self.frame_array(source_image_id);height,width=frame.shape[:2]
        if not bounded.contained(region,[0,0,width,height]):
            raise ValueError('Target must be inside its actual captured frame')
        anchor_details=[]
        for box in anchors:
            if not bounded.contained(box,[0,0,width,height]):
                raise ValueError('Anchor must be inside its captured frame')
            a,b,c,d=box;x0,y0,x1,y1=region
            if a<x1 and c>x0 and b<y1 and d>y0:
                raise ValueError('Context anchors must lie outside the target region')
            patch=frame[b:d,a:c];location=unique_translation(frame,patch)
            if location!=(a,b):
                raise ValueError('Anchor source position does not match its unique image location')
            anchor_details.append({'region':box,'RGB_sha256':hashlib.sha256(patch.tobytes()).hexdigest()})
        meta=self.image_versions[source_image_id]
        binding={'id':identity,'node_id':key,'requirement_id':requirement_id,'view_id':view_id,
            'source_image_id':source_image_id,'source_state_version':meta['state_version'],
            'source_frame_RGB_sha256':hashlib.sha256(frame.tobytes()).hexdigest(),'region':region,
            'anchors':anchor_details,'description':description,'coverage_rationale':coverage_rationale,
            'original_baseline_assumption':meta['unknown_epoch']==0 and all(meta['resources'].get(s,0)==0 for s in req['scope']),
            'semantic_resource_mapping':'model proposed, not independently verified; this is not a trusted scope label'}
        self.bindings[identity]=copy.deepcopy(binding);self.finish_receipt=None
        append_json(self.directory/'target_bindings.jsonl',binding)
        return binding

    def tracked_region(self,binding,image_id):
        source=self.frame_array(binding['source_image_id']);frame=self.frame_array(image_id);offsets=[]
        for anchor in binding['anchors']:
            a,b,c,d=anchor['region'];patch=source[b:d,a:c]
            assert hashlib.sha256(patch.tobytes()).hexdigest()==anchor['RGB_sha256']
            x,y=unique_translation(frame,patch);offsets.append((x-a,y-b))
        if len(set(offsets))!=1:
            raise ValueError('Context anchors do not agree on a single translation')
        dx,dy=offsets[0];a,b,c,d=binding['region'];region=[a+dx,b+dy,c+dx,d+dy]
        if not bounded.contained(region,[0,0,frame.shape[1],frame.shape[0]]):
            raise ValueError('The fixed target extends outside this captured view')
        return region,{'translation':[dx,dy],'anchor_count':len(offsets),'rule':'unique exact RGB context patches; no label-based correspondence'}

    def invalidate(self,affected,reason):
        affected=set(affected)
        while True:
            more={n['parent'] for k,n in self.nodes.items() if k in affected and n['parent']}
            more.update(k for k,n in self.nodes.items() if set(n['depends_on'])&affected)
            expanded=affected|more
            if expanded==affected:break
            affected=expanded
        for key in affected:
            node=self.nodes[key];proof=node.get('verification')
            if proof:
                node['verification_history'].append({**copy.deepcopy(proof),'invalidated_by':reason})
                requirements={r['id']:r for r in node['requirements']}
                for claim in proof['claims']:
                    scopes=requirements[claim['requirement_id']]['scope']
                    if self._changed_scopes is None or '*' in self._changed_scopes or '*' in scopes or set(scopes)&set(self._changed_scopes):
                        claim.update(verified=False,check_status='stale')
                        claim['runtime_issues']=list(dict.fromkeys(claim['runtime_issues']+['proof invalidated: '+reason]))
                proof['issues']=list(dict.fromkeys([x for c in proof['claims'] for x in c['runtime_issues']]+['node aggregate needs review']))
            node.update(verified=False,status='error' if node.get('error_unresolved') else 'unconfirmed')
        self.finish_receipt=None
        event={'state_version':self.state_version,'nodes':sorted(affected),'reason':reason,
            'changed_scopes':self._changed_scopes,'scope_basis':'model-declared effect boundary; conditional persistence only'}
        self.invalidations.append(event);append_json(self.directory/'invalidations.jsonl',event)

    def action_changed(self,*,uncertain=False):
        self._changed_scopes=['*'] if uncertain else list(self.nodes[self.focus]['effects'])
        try:super().action_changed(uncertain=uncertain)
        finally:self._changed_scopes=None
        self.finish_receipt=None

    def verify(self,key,claims,*,coverage_review='',uncovered_requirements=(),resolution=None):
        node=self.nodes[key];requirements={r['id']:r for r in node['requirements']}
        if len({c['requirement_id'] for c in claims})!=len(claims) or any(c['requirement_id'] not in requirements for c in claims):
            raise ValueError('Provide one assessment per known requirement_id')
        if node['error_unresolved'] and not resolution:
            raise ValueError('Execution uncertainty needs inspection and a resolution; no recovery child is required')
        results=[];problems=[]
        for claim in claims:
            req=requirements[claim['requirement_id']];mode=req['verification_mode'];issues=[];view_results=[];footprints=[];groups={}
            if claim['verdict']!='supported' or claim['coverage']!='full' or claim['unknowns'] or claim['basis']!='model_visual':
                issues.append('model assessment is partial, unknown, inferred or contradicted')
            for link in claim['evidence']:
                ev=self.evidence[link['evidence_id']]
                if ev['kind']!='image':
                    issues.append('text/graph is not resulting-state evidence');continue
                region=link.get('region')
                if region is None or not bounded.contained(region,ev['region']):
                    raise ValueError('Image observation region must lie inside the real recalled crop')
                self.image_slice(link['evidence_id'],region)
                item={'evidence_id':link['evidence_id'],'root_image_id':ev['root_image_id'],'region':region,
                    'state_version':ev['state_version'],'crop_sha256':ev['sha256']}
                if item not in footprints:footprints.append(item)
                groups.setdefault((link.get('view_id','main'),ev['root_image_id']),[]).append((region,ev))
            if mode=='resource_global':
                issues.append('resource-global preservation needs audited resource/change evidence; local final-state pixels and scope labels are insufficient')
            else:
                for view in req['views']:
                    identity=key+'/'+req['id']+'/'+view['id'];binding=self.bindings.get(identity);candidates=[];reasons=[]
                    if not binding:
                        issues.append('bind_target is required for fixed view '+view['id']);continue
                    for (view_id,root),pieces in groups.items():
                        if view_id!=view['id']:continue
                        if not all(self.evidence_current(ev,req['scope']) for _,ev in pieces):
                            reasons.append('stale resource observation; recall after the relevant change');continue
                        try:target,tracking=self.tracked_region(binding,root)
                        except ValueError as error:reasons.append(str(error));continue
                        if not bounded.covered_rectangle(target,[r for r,_ in pieces]):
                            reasons.append('fixed target has unobserved area; broader labels/repeated crops cannot cover it');continue
                        candidate={'binding_id':identity,'view_id':view_id,'root_image_id':root,'target_region':target,'tracking':tracking,
                            'capture_state_version':pieces[0][1]['state_version'],'coverage':'full fixed pixel target',
                            'semantic_mapping':'model-proposed, not independently certified'}
                        if mode=='visible_pixels_equal':
                            if root==binding['source_image_id']:
                                reasons.append('one captured frame is not a before/after comparison');continue
                            if not binding['original_baseline_assumption']:
                                reasons.append('binding baseline was not established before declared resource changes');continue
                            source=self.frame_array(binding['source_image_id']);current=self.frame_array(root)
                            a,b,c,d=binding['region'];x,y,z,t=target
                            before=source[b:d,a:c];after=current[y:t,x:z]
                            changed=int(np.count_nonzero(np.any(before!=after,axis=2)))
                            candidate['comparison']={'rule':'exact RGB equality on fixed observed bounds','baseline_image_id':binding['source_image_id'],
                                'baseline_state_version':binding['source_state_version'],'changed_pixels':changed,'total_pixels':int(before.shape[0]*before.shape[1]),
                                'equal':changed==0,'global_resource_preservation':False}
                            if changed:
                                reasons.append(f'bounded pixels changed: {changed}; preservation predicate contradicted');continue
                        candidates.append(candidate)
                    if not candidates:
                        issues.extend(reasons or ['no observed image covers required view '+view['id']])
                    else:view_results.append(candidates[-1])
            if mode!='resource_global' and len(view_results)!=len(req['views']):
                issues.append('not every original required view has sufficient evidence')
            verified=not issues;level=('P' if mode=='visible_pixels_equal' else 'M') if verified else None
            result={**copy.deepcopy(claim),'proposition':req['expectation'],'original_quote':req['quote'],
                'verification_mode':mode,'verified':verified,'verification_level':level,
                'check_status':'verified_at_declared_level' if verified else 'insufficient_evidence',
                'runtime_issues':list(dict.fromkeys(issues)),'checked_views':view_results,'observation_footprints':footprints,
                'unique_source_frames':len({f['root_image_id'] for f in footprints}),'scope_labels_used_for_coverage':False,
                'guarantee_scope':'the fixed tracked view bounds only' if verified else 'no sufficient proof for the declared obligation',
                'semantic_support':'model visual judgment' if level=='M' else 'bounded pixel equality; semantic interpretation remains model-proposed' if level=='P' else 'unconfirmed',
                'external_verification':False,'conditional_freshness':'resource versions depend on declared action effects; unknown effects invalidate all'}
            if mode=='visible_pixels_equal':
                result['program_predicate']='the fixed baseline and tracked current target pixels are equal for every required view'
                result['original_goal_entailment']='bounded-goal interpretation is model proposed; program checks only the stated pixel predicate'
            results.append(result);problems.extend(issues)
        missing=set(requirements)-{c['requirement_id'] for c in claims}
        if missing:problems.append('unassessed requirements: '+', '.join(sorted(missing)))
        if any(not n['verified'] for n in self.nodes.values() if n['parent']==key):problems.append('child requirements remain unconfirmed')
        if any(not self.nodes[d]['verified'] for d in node['depends_on']):problems.append('dependency goals remain unconfirmed')
        if any(a['status']!='resolved' for a in node['ambiguities']):problems.append('unresolved original-goal interpretations')
        if key=='task' and (not coverage_review.strip() or uncovered_requirements):problems.append('root original-goal review is missing or incomplete')
        proof={'kind':'graded_evidence_sufficiency','state_version':self.state_version,'unknown_epoch':self.unknown_epoch,
            'resources':copy.deepcopy(self.resource_versions),'claims':results,'coverage_review':coverage_review,
            'uncovered_requirements':list(uncovered_requirements),'resolution':resolution,'issues':list(dict.fromkeys(problems)),
            'external_verification':False,'levels':{'M':'model visual with checked source/bounds/context','P':'program-checked bounded pixels','N':'post-inference native only'}}
        if node.get('verification'):node['verification_history'].append(copy.deepcopy(node['verification']))
        node.update(verification=proof,verified=not problems,status='done' if not problems else 'unconfirmed')
        if resolution:node['error_unresolved']=False
        self.finish_receipt=None;self.invalidate_ancestors_after_verification(key)
        append_json(self.directory/'claim_verifications.jsonl',{'node':key,**proof});return proof

    def final_state(self):
        items=[]
        for identity,req in self.original_obligations.items():
            key,requirement_id=identity.split('/',1);node=self.nodes[key]
            claim=next((c for c in node.get('verification',{}).get('claims',[]) if c['requirement_id']==requirement_id),None)
            items.append({'node_id':key,'requirement_id':requirement_id,'proposition':req['expectation'],
                'verified':bool(claim and claim['verified']),'level':claim.get('verification_level') if claim else None,
                'issues':claim['runtime_issues'] if claim else ['unassessed or invalidated requirement']})
        unknown=[i for i in items if not i['verified']]
        review_issues=[{'node_id':key,'issues':[i for i in node.get('verification',{}).get('issues',[])
            if i.startswith(('root original-goal','unresolved original-goal','child requirements','dependency goals','execution uncertainty'))]}
            for key,node in self.nodes.items() if not node['verified']]
        review_issues=[r for r in review_issues if r['issues']]
        incomplete=bool(unknown or review_issues)
        text=('Work ended with unverified/unfinished requirements.' if incomplete else 'Requested bounded checks passed at their stated M/P assurance levels.')
        text+=' M is model visual judgment, P is a bounded pixel check; neither is native external scoring.'
        if unknown:text+='\nRemaining unverified: '+'; '.join(i['requirement_id']+': '+i['proposition']+' ['+', '.join(i['issues'])+']' for i in unknown)
        if review_issues:text+='\nUnresolved goal review/dependencies: '+json.dumps(review_issues)
        return {'status':'ended_with_unverified_requirements' if incomplete else 'bounded_checks_passed',
            'requirements':items,'unverified_requirements':unknown,'unresolved_reviews':review_issues,'user_visible_text':text,'external_verification':False}

    def finish_review(self,summary,acknowledge_unverified):
        if not acknowledge_unverified or len(summary.strip())<10:raise ValueError('Provide a summary and acknowledge remaining unverified items')
        if not self.original_obligations:raise ValueError('Declare original requirements before ending')
        self.finish_receipt={'summary':summary,'state_version':self.state_version,'facts_digest':self.facts_digest(),
            **self.final_state(),'meaning':'ending does not certify unresolved requirements'}
        append_json(self.directory/'finish_reviews.jsonl',self.finish_receipt);return copy.deepcopy(self.finish_receipt)

    def user_conclusion(self,raw_prediction,score,error):
        state=self.final_state()
        return {**state,'raw_model_prediction':raw_prediction,'native_score_after_inference':score,'agent_error':error,
            'user_visible_text':f'Native evaluation after inference: {score}. '+state['user_visible_text'],
            'rendering_policy':'always disclose unresolved items; raw trajectory answer retained separately'}


class TaskMemoryCapability:
    name='Task_Memory'

    def public_schema(self):
        return {'type':'function','function':{'name':self.name,'description':'Graded M visual/P pixel evidence with fixed target contracts and actual context tracking; global resource claims need suitable evidence. Labels never cover unseen area. Atomic protocol errors; honest finish_review retains unknowns.','parameters':copy.deepcopy(PARAMETERS)}}

    def invoke(self,call,memory):
        args=call.arguments;key=args.get('node_id') if isinstance(args,dict) else None;parts=[];ids=[]
        try:
            Draft7Validator(PARAMETERS).validate(args);op=args['op'];data={'op':op,'refs_read':False}
            if op=='decompose':memory.decompose(args['nodes'])
            elif op=='focus':memory.nodes[key];memory.focus=key
            elif op=='recall':data['resolved_refs'],parts,ids=memory.resolve_refs(args['refs']);data['refs_read']=True
            elif op=='bind_target':data['binding']=memory.bind_target(key,args['requirement_id'],args['source_image_id'],args['region'],args['anchors'],args['description'],args['coverage_rationale'],args.get('view_id','main'))
            elif op in {'verify','recover'}:
                if op=='recover' and not args.get('resolution'):raise ValueError('recover requires a resolution, not a recovery child')
                data['verification']=memory.verify(key,args['claims'],coverage_review=args.get('coverage_review',''),uncovered_requirements=args.get('uncovered_requirements',[]),resolution=args.get('resolution'))
            elif op=='finish_review':data['finish_review']=memory.finish_review(args['summary'],args['acknowledge_unverified'])
            elif op=='inspect':data['node']=memory.nodes[key] if key else memory.nodes;data['bindings']=memory.bindings
            data.update(focus=memory.focus,state_version=memory.state_version,assurance='M visual judgment / P bounded program check; no inference-time N')
            memory.record(self.name,json.dumps(args),json.dumps(data),images=ids,refs=args.get('refs',[]),target_node=key);data['snapshot_id']=memory.last_snapshot
            return CapabilityResult(ok=True,data=data,payload={'ok':True,'tool_name':self.name,'tool_call_id':call.call_id,'result':data,'error':None},evidence=[{'type':'text','text':json.dumps(data)},*parts],artifact_refs=[ArtifactRef('image',i) for i in ids],prepared={'image_refs':ids,'image_parts':parts},processor_info={'mode':'custom','status':'ok'})
        except (KeyError,ValueError,TypeError,StopIteration,ValidationError) as error:
            message=('.'.join(map(str,error.absolute_path))+': '+error.message) if isinstance(error,ValidationError) else str(error)
            message+='; correct this operation or inspect missing evidence. Task facts unchanged; no recovery child is required.'
            memory.record(self.name,json.dumps(args),message,ok=False,target_node=key,error_kind='protocol',retryable=True)
            return failure(call,'retryable_memory_protocol',message,details={'target_node':key,'task_facts_unchanged':True,'recovery_child_required':False})


class RecordedCapability(bounded.RecordedCapability):
    def invoke(self,call,memory):
        if self.name=='Desktop_Action' and call.arguments!={'command':'DONE'} and not any(k.startswith('task/') for k in memory.original_obligations):
            message='Declare original-source root requirements before acting; do not substitute a method-only child goal.'
            memory.record(self.name,json.dumps(call.arguments),message,ok=False,error_kind='protocol',retryable=True,target_node=memory.focus)
            return failure(call,'retryable_desktop_protocol',message,details={'task_facts_unchanged':True})
        return super().invoke(call,memory)
