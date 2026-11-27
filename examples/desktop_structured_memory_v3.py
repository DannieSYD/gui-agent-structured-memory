"""Pixel-bounded evidence assessment without trusting semantic scope labels.

No application, benchmark, file reader or answer logic lives here. This version
can check observation geometry and pixel comparisons, not resource semantics.
Unverified obligations stay unverified even when the rollout ends normally.
"""
import base64
import copy
import hashlib
import io
import json

from jsonschema import Draft7Validator, ValidationError
from PIL import Image, ImageChops

from examples import desktop_structured_memory_v2_2 as previous
from examples.desktop_structured_memory import append_json, compact
from openvlharness.capabilities._base import failure
from openvlharness.contracts import ArtifactRef, CapabilityResult


MEMORY_PROMPT = """
Use one function call per turn. Task_Memory maintains an original-source task
DAG, immutable snapshots, and exact text/Mermaid/image refs. Requirements have
id, kind=outcome/preservation, source={kind:text,record_id:record_0000,
field:input.text}, exact original quote, observable expectation, and scope.
Scope strings are MODEL PROPOSALS, never trusted observation coverage. Include
all original outcomes and preservation requirements. Keep alternative final
states explicit in ambiguities when needed. Do not reduce the user's goal to
your chosen method. Decompose and focus before acting; a legitimate goal-defined
leaf root is allowed. Before desktop actions, recall original text, a Mermaid
node (logical snapshot.nodes key), and an image. Only recall actually reads refs.
Image refs use source_image_id, coords in ORIGINAL screenshot pixels, padding.
Text offsets are optional; omit them rather than guessing. Inspect tool errors.

Evidence IDs identify immutable source frames, pixel regions, capture versions
and hashes. Neither claim.scope nor evidence link.scope expands this footprint.
They are explicitly unverified semantic labels. verify takes per-requirement
claims: requirement_id, assertion, verdict=supported/contradicted/unknown/
insufficient_evidence, coverage=full/partial/unknown, basis=model_visual or
model_inference, scope, unknowns, evidence. Image links contain evidence_id,
observation and region (root screenshot pixels inside the recalled crop);
optional scope labels are recorded but ignored by the coverage checker.
Optional targets=[{root_image_id,region}] ask for exact pixel-union coverage:
only observed rectangles in that same captured frame can cover each target.
Overlapping/repeated/nested crops do not create extra coverage. A new independent
frame does not prove the same resource is unchanged just because labels match.

A supported current visual claim remains YOUR model assessment of the observed
pixels, not proof of an entire resource. The runtime never certifies the mapping
from pixels to named resources or the semantics of arbitrary natural language.
Preservation claims need suitable before/after or audited change evidence; a
final-state crop alone is insufficient. You may request comparisons=[{
before_evidence_id,after_evidence_id,before_region,after_region}] to compare actual
RGBA pixels. The baseline must be from the initial observation and the later
frame current; equal pixels establish only those pixels, never invisible data,
no deletion anywhere, whole-file equality, or absence of unrelated changes.
The tool reports differences; it does not hide them or infer file semantics.
There is no file/state-diff tool or grader feedback in this configuration.
Global preservation may therefore remain unknown. Do not invent broader scope
tags, reword a claim, add recovery children, or repeat the same refs to fix that.
Instead collect relevant new evidence, use a bounded comparison when useful,
or retain explicit unknowns and explain the limit.

Effects are only model-declared mutation scopes; unknown defaults to ["*"].
They never independently certify state. Observations retain their exact capture
version. Protocol/precondition failures preserve task facts: correct the same
operation, no recovery child is required. Execution uncertainty needs inspection
and a resolution. verify stores model verdicts and machine-checkable footprint
results separately; it never sets semantic verification true. Read its feedback.
Use root coverage_review and uncovered_requirements. Avoid unnecessary graph or
verification loops. Save and inspect outputs. When finished as far as observable,
call finish_review with summary and acknowledge_unverified=true. This records
all assessed/unassessed requirements and remaining limits without clearing them.
Then DONE may end the rollout despite honestly retained unknowns. New actions or
goal/proof revisions require a new finish_review. Ending is not verification.
Do not call the independent native grader or access references/answers. The
unchanged whole-task native grader runs only after inference, outside memory.
"""

PARAMETERS = copy.deepcopy(previous.PARAMETERS)
PARAMETERS['properties']['op']['enum'].append('finish_review')
PARAMETERS['properties']['summary'] = {'type': 'string', 'minLength': 10}
PARAMETERS['properties']['acknowledge_unverified'] = {'const': True}
PARAMETERS['allOf'].append({'if': {'properties': {'op': {'const': 'finish_review'}}},
                          'then': {'required': ['summary', 'acknowledge_unverified']}})
claim_schema = PARAMETERS['properties']['claims']['items']
claim_schema['properties']['evidence']['items']['required'] = ['evidence_id', 'observation']
claim_schema['properties']['evidence']['items']['properties']['scope']['description'] = 'Unverified model label; ignored by coverage calculation.'
RECT = {'type': 'array', 'items': {'type': 'integer'}, 'minItems': 4, 'maxItems': 4}
TARGET = {'type': 'object', 'properties': {'root_image_id': {'type': 'string'}, 'region': RECT},
          'required': ['root_image_id', 'region'], 'additionalProperties': False}
claim_schema['properties']['targets'] = {'type': 'array', 'items': TARGET}
claim_schema['properties']['comparisons'] = {'type': 'array', 'items': {'type': 'object', 'properties': {
    'before_evidence_id': {'type': 'string'}, 'after_evidence_id': {'type': 'string'},
    'before_region': RECT, 'after_region': RECT},
    'required': ['before_evidence_id', 'after_evidence_id', 'before_region', 'after_region'],
    'additionalProperties': False}}


def covered_rectangle(target, rectangles):
    """Exact rectangle-union coverage; overlapping pieces cannot inflate area."""
    x0, y0, x1, y1 = target
    if not x0 < x1 or not y0 < y1:
        raise ValueError('A target region must have positive width and height')
    clipped = [(max(x0, a), max(y0, b), min(x1, c), min(y1, d)) for a, b, c, d in rectangles
               if a < x1 and c > x0 and b < y1 and d > y0]
    edges = sorted({x0, x1, *(x for r in clipped for x in (r[0], r[2]))})
    for left, right in zip(edges, edges[1:]):
        intervals = sorted((b, d) for a, b, c, d in clipped if a <= left and c >= right)
        end = y0
        for bottom, top in intervals:
            if bottom > end:
                return False
            end = max(end, top)
        if end < y1:
            return False
    return True


def contained(region, bounds):
    a, b, c, d = region
    x0, y0, x1, y1 = bounds
    return x0 <= a < c <= x1 and y0 <= b < d <= y1


class StructuredMemory(previous.StructuredMemory):
    PROTOCOL_VERSION = 'pixel-bounded-assessment-v3'

    def __init__(self, directory):
        super().__init__(directory)
        self.finish_receipt = None

    def resolve_refs(self, refs):
        resolved, parts, ids = super().resolve_refs(refs)
        for item in resolved:
            source = self.evidence[item['evidence_id']]
            if source['kind'] == 'image':
                # Capture-only provenance. No model-entered object labels become facts.
                source.setdefault('observation_footprint', {
                    'root_image_id': source['root_image_id'], 'region': copy.deepcopy(source['region']),
                    'state_version': source['state_version'], 'crop_sha256': source['sha256'],
                    'semantic_resource_mapping': 'not independently established'})
                item['provenance'] = copy.deepcopy(source)
        append_json(self.directory / 'bounded_evidence_reads.jsonl', {'resolved': resolved})
        return resolved, parts, ids

    def image_slice(self, evidence_id, region):
        evidence = self.evidence[evidence_id]
        if evidence['kind'] != 'image' or not contained(region, evidence['region']):
            raise ValueError('Observation region must be inside the actual image evidence footprint')
        data = self.state.images.registry[evidence['image_id']]['data_url']
        a, b = evidence['region'][:2]
        with Image.open(io.BytesIO(base64.b64decode(data.split(',', 1)[1]))) as image:
            return image.crop((region[0]-a, region[1]-b, region[2]-a, region[3]-b)).convert('RGBA')

    def compare_pixels(self, comparison):
        before = self.evidence[comparison['before_evidence_id']]
        after = self.evidence[comparison['after_evidence_id']]
        a = self.image_slice(comparison['before_evidence_id'], comparison['before_region'])
        b = self.image_slice(comparison['after_evidence_id'], comparison['after_region'])
        if a.size != b.size:
            raise ValueError('Pixel comparison regions must have identical dimensions; no rescaling or inferred correspondence')
        if before['root_image_id'] == after['root_image_id']:
            raise ValueError('A repeated crop of one captured frame is not before/after evidence')
        if before['state_version'] != 0 or after['state_version'] != self.state_version:
            raise ValueError('Preservation pixel comparison needs an initial baseline and a current captured frame')
        difference = ImageChops.difference(a, b)
        count = sum(any(pixel) for pixel in difference.getdata())
        return {**copy.deepcopy(comparison), 'rule': 'exact_RGBA_pixel_equality', 'pixels': a.width*a.height,
                'changed_pixels': count, 'equal': count == 0, 'resampling': False,
                'guarantee': 'only the specified observed pixels; no semantic/resource/hidden-state guarantee',
                'resource_correspondence': 'model proposed; not independently established'}

    def verify(self, key, claims, *, coverage_review='', uncovered_requirements=(), resolution=None):
        node = self.nodes[key]
        requirements = {r['id']: r for r in node['requirements']}
        if len({c['requirement_id'] for c in claims}) != len(claims):
            raise ValueError('Combine each requirement into one assessment')
        if any(c['requirement_id'] not in requirements for c in claims):
            raise ValueError('Unknown requirement_id for this node')
        if node['error_unresolved'] and not resolution:
            raise ValueError('Execution uncertainty needs inspection and a resolution, no recovery child is required')
        # Build and validate the complete transaction before changing nodes/focus.
        results, problems = [], []
        for claim in claims:
            requirement = requirements[claim['requirement_id']]
            footprints, groups, sources, issues = [], {}, set(), []
            if claim['verdict'] != 'supported' or claim['coverage'] != 'full' or claim['unknowns']:
                issues.append('model assessment is incomplete, contradicted, partial or unknown')
            if claim['basis'] != 'model_visual':
                issues.append('model inference is not a directly observed state')
            for link in claim['evidence']:
                evidence = self.evidence[link['evidence_id']]
                if evidence['kind'] != 'image':
                    issues.append('task text or graph is not resulting-state evidence')
                    continue
                region = link.get('region')
                if region is None or not contained(region, evidence['region']):
                    raise ValueError('Image links require an observed region inside the immutable evidence footprint')
                # Validate crop bytes too; this check never consults a grader.
                self.image_slice(link['evidence_id'], region)
                root = evidence['root_image_id']
                groups.setdefault(root, []).append(region)
                sources.add(root)
                item = {'evidence_id': link['evidence_id'], 'root_image_id': root, 'region': copy.deepcopy(region),
                        'state_version': evidence['state_version'], 'crop_sha256': evidence['sha256']}
                if item not in footprints:
                    footprints.append(item)
                if evidence['state_version'] != self.state_version:
                    issues.append('observation is historical, not the current global desktop version')
            targets = []
            for target in claim.get('targets', []):
                if target['root_image_id'] not in self.image_versions:
                    raise ValueError('Target must name a real captured root image')
                targets.append({**copy.deepcopy(target),
                    'covered': covered_rectangle(target['region'], groups.get(target['root_image_id'], []))})
            if any(not t['covered'] for t in targets):
                issues.append('requested pixel target has unobserved area; recall that area, not broader scope labels')
            if not footprints:
                issues.append('no observed image footprint')
            comparisons = [self.compare_pixels(p) for p in claim.get('comparisons', [])]
            if requirement['kind'] == 'preservation':
                if not comparisons:
                    issues.append('preservation lacks baseline/current comparison or audited change evidence')
                if any(not c['equal'] for c in comparisons):
                    issues.append('compared pixels differ; do not claim unchanged based on this comparison')
                issues.append('resource-wide preservation remains unknown: pixel comparisons do not audit hidden content or all changes')
            # No scope string can remove this semantic boundary, including on first use.
            issues.append('resource/semantic coverage is unverified; model scope labels cannot establish it')
            result = {**copy.deepcopy(claim), 'runtime_issues': list(dict.fromkeys(issues)),
                'observation_footprints': footprints, 'pixel_targets': targets, 'pixel_comparisons': comparisons,
                'unique_source_frames': len(sources), 'scope_labels_used_for_coverage': False,
                'coverage_guarantee': 'only explicit captured pixel regions; no resource completeness guarantee',
                'resource_coverage': 'unknown', 'semantic_support': 'model judgment, not independently verified',
                'preservation_status': 'unknown' if requirement['kind'] == 'preservation' else 'not_applicable'}
            results.append(result); problems.extend(issues)
        missing = set(requirements)-{c['requirement_id'] for c in claims}
        if missing:
            problems.append('unassessed requirements: '+', '.join(sorted(missing)))
        if (key == 'task' or any(n['parent'] == key for n in self.nodes.values())) and (not coverage_review.strip() or uncovered_requirements):
            problems.append('original-goal review missing or has uncovered requirements')
        if any(a['status'] != 'resolved' for a in node['ambiguities']):
            problems.append('unresolved alternative interpretations')
        proof = {'kind': 'bounded_observation_assessment', 'state_version': self.state_version,
            'claims': results, 'coverage_review': coverage_review, 'uncovered_requirements': list(uncovered_requirements),
            'resolution': resolution, 'issues': list(dict.fromkeys(problems)), 'external_verification': False,
            'semantic_verification': False, 'scope_labels_used_for_coverage': False}
        if node.get('verification'):
            node['verification_history'].append(copy.deepcopy(node['verification']))
        node.update(verification=proof, verified=False, status='unconfirmed',
                    assessment_recorded=True, error_unresolved=False if resolution else node['error_unresolved'])
        self.finish_receipt = None
        self.invalidate_ancestors_after_verification(key)
        append_json(self.directory / 'claim_verifications.jsonl', {'node': key, **proof})
        return proof

    def facts_digest(self):
        return hashlib.sha256(json.dumps({'nodes': self.nodes, 'state_version': self.state_version},
            sort_keys=True).encode()).hexdigest()

    def finish_review(self, summary, acknowledge_unverified):
        if not acknowledge_unverified or len(summary.strip()) < 10:
            raise ValueError('finish_review requires a summary and explicit acknowledgement of remaining unknowns')
        obligations = []
        for key, node in self.nodes.items():
            claims = {c['requirement_id']: c for c in node.get('verification', {}).get('claims', [])}
            for requirement in node['requirements']:
                claim = claims.get(requirement['id'])
                obligations.append({'node_id': key, 'requirement_id': requirement['id'],
                    'kind': requirement['kind'], 'model_scope': requirement['scope'], 'verified': False,
                    'model_verdict': claim['verdict'] if claim else 'unassessed',
                    'unknowns': claim.get('runtime_issues', []) if claim else ['no evidence assessment recorded'],
                    'assessment_state_version': node.get('verification', {}).get('state_version'),
                    'assessment_current': node.get('verification', {}).get('state_version') == self.state_version})
        if not obligations:
            raise ValueError('Declare original-source requirements before ending the rollout')
        self.finish_receipt = {'summary': summary, 'state_version': self.state_version, 'facts_digest': self.facts_digest(),
            'all_obligations': obligations, 'acknowledge_unverified': True,
            'meaning': 'rollout may end; unknowns retained, no semantic completion certification',
            'external_verification': False}
        append_json(self.directory / 'finish_reviews.jsonl', self.finish_receipt)
        return copy.deepcopy(self.finish_receipt)

    def finish_current(self):
        return bool(self.finish_receipt and self.finish_receipt['facts_digest'] == self.facts_digest())


class TaskMemoryCapability:
    name = 'Task_Memory'

    def public_schema(self):
        return {'type': 'function', 'function': {'name': self.name,
            'description': 'Pixel-bounded observations and explicitly unverified model scopes. Labels never expand coverage. Preservation needs comparison and stays unknown beyond visible pixels. finish_review may end honestly without certifying unknowns. Protocol errors preserve facts.',
            'parameters': copy.deepcopy(PARAMETERS)}}

    def invoke(self, call, memory):
        args, parts, ids = call.arguments, [], []
        key = args.get('node_id') if isinstance(args, dict) else None
        try:
            Draft7Validator(PARAMETERS).validate(args)
            op = args['op']; data = {'op': op, 'refs_read': False}
            if op == 'decompose':
                memory.decompose(args['nodes'])
            elif op == 'focus':
                memory.nodes[key]
                memory.focus = key
            elif op == 'recall':
                data['resolved_refs'], parts, ids = memory.resolve_refs(args['refs']); data['refs_read'] = True
            elif op in {'verify', 'recover'}:
                if op == 'recover' and not args.get('resolution'):
                    raise ValueError('recover needs a resolution and evidence, no recovery child is required')
                data['verification'] = memory.verify(key, args['claims'], coverage_review=args.get('coverage_review', ''),
                    uncovered_requirements=args.get('uncovered_requirements', []), resolution=args.get('resolution'))
            elif op == 'finish_review':
                data['finish_review'] = memory.finish_review(args['summary'], args['acknowledge_unverified'])
            elif op == 'inspect':
                data['node'] = memory.nodes[key] if key else memory.nodes
            data.update(focus=memory.focus, state_version=memory.state_version, completion_is='not certified; model assessments and unknowns retained')
            memory.record(self.name, json.dumps(args), json.dumps(data), images=ids, refs=args.get('refs', []), target_node=key)
            data['snapshot_id'] = memory.last_snapshot
            return CapabilityResult(ok=True, data=data,
                payload={'ok': True, 'tool_name': self.name, 'tool_call_id': call.call_id, 'result': data, 'error': None},
                evidence=[{'type': 'text', 'text': json.dumps(data)}, *parts],
                artifact_refs=[ArtifactRef('image', image) for image in ids], prepared={'image_refs': ids, 'image_parts': parts},
                processor_info={'mode': 'custom', 'status': 'ok'})
        except (KeyError, ValueError, TypeError, ValidationError) as error:
            if isinstance(error, ValidationError):
                message = '.'.join(map(str, error.absolute_path)) + ': ' + error.message
            else:
                message = str(error)
            message += '; correct this operation, inspect or retain unknowns. Facts unchanged; no recovery child is required.'
            memory.record(self.name, json.dumps(args), message, ok=False, target_node=key, error_kind='protocol', retryable=True)
            return failure(call, 'retryable_memory_protocol', message,
                details={'target_node': key, 'task_facts_unchanged': True, 'recovery_child_required': False})


class RecordedCapability(previous.RecordedCapability):
    def invoke(self, call, memory):
        if self.name != 'Desktop_Action' or call.arguments != {'command': 'DONE'}:
            return super().invoke(call, memory)
        if not memory.finish_current():
            message = 'Call finish_review with acknowledge_unverified=true and a summary before DONE; unknowns remain unknown. Do not repeat verify or add recovery children merely to end.'
            memory.record(self.name, json.dumps(call.arguments), message, ok=False,
                error_kind='protocol', retryable=True, target_node=memory.focus)
            return failure(call, 'retryable_desktop_protocol', message, details={'task_facts_unchanged': True})
        with memory.desktop_lock:
            result = self.inner.invoke(call, memory)
        images = result.prepared.get('image_refs', [])
        for image in images:
            memory.capture_image(image, 'Desktop_Action')
        memory.record(self.name, json.dumps(call.arguments), json.dumps(compact(result.data or result.error)),
            images=images, ok=result.ok, target_node=memory.focus)
        return result
