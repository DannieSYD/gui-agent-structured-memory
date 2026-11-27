"""Generic readiness/schema clarification, independent of applications/tasks."""
import copy
import json

from jsonschema import Draft7Validator, ValidationError

from examples import desktop_structured_memory_v2 as core
from examples.desktop_structured_memory_v2_1 import StructuredMemory as SourceMemory
from openvlharness.capabilities._base import failure
from openvlharness.contracts import ArtifactRef, CapabilityResult

MEMORY_PROMPT = core.MEMORY_PROMPT + """
A root node with original-source outcome requirements can itself be actionable.
Use real subtasks when useful; the number of nodes is not a readiness test.
Focus identifies the work whose declared effects apply. A focused node or its
ancestors must declare an original-source observable outcome before acting.
Root verification always needs coverage_review and uncovered_requirements.
Mermaid refs use logical keys in snapshot.nodes (such as task); rendered diagram
IDs are display labels. refs are resolved only by recall. Supplying refs in a
different operation records their declaration but does not read them. Optional
text offsets can be omitted when retaining an exact quote from original input.
An explicit empty effects list declares observation-only work, leaving narrow
persistent-resource versions unchanged while advancing the observation version.
This is a model assumption, like any declared effect scope; it is never an
independent audit. Unknown effects still default to ["*"].
"""

PARAMETERS = copy.deepcopy(core.PARAMETERS)
node_schema = PARAMETERS['properties']['nodes']['items']
node_schema['properties']['effects']['minItems'] = 0
node_schema['properties']['effects']['description'] = 'Model-declared changed resource scopes; [] observation-only; default ["*"] unknown.'
node_schema['properties']['id']['pattern'] = r'^[A-Za-z][A-Za-z0-9_.-]{0,79}$'
ref_schema = PARAMETERS['properties']['refs']['items']
ref_schema['properties']['node_id']['description'] = 'Logical key in immutable snapshot.nodes, not a rendered n0/n1 label.'
ref_schema['allOf'] = [
    {'if': {'properties': {'kind': {'const': kind}}}, 'then': {'required': required}}
    for kind, required in [('text', ['record_id']), ('mermaid', ['snapshot_id', 'node_id']), ('image', ['source_image_id', 'coords'])]]
source = copy.deepcopy(ref_schema)
for name, value in [('kind', 'text'), ('record_id', 'record_0000'), ('field', 'input.text')]:
    source['properties'][name] = {'const': value}
source['required'] = ['kind', 'record_id', 'field']
node_schema['properties']['requirements']['items']['properties']['source'] = source
PARAMETERS['allOf'] = [
    {'if': {'properties': {'op': {'const': op}}}, 'then': {'required': required}}
    for op, required in [('decompose', ['nodes']), ('focus', ['node_id']), ('recall', ['refs']),
                         ('verify', ['node_id', 'claims']), ('recover', ['node_id', 'claims', 'resolution'])]]


class StructuredMemory(SourceMemory):
    PROTOCOL_VERSION = 'goal-claim-evidence-v2.2'
    VERIFY_ROOT_COVERAGE = True

    def action_changed(self, *, uncertain=False):
        if uncertain or self.nodes[self.focus]['effects']:
            return super().action_changed(uncertain=uncertain)
        # Observation-only is explicitly model-declared; retain that limitation.
        self.state_version += 1
        self.resource_versions['*'] = self.state_version
        affected = {key for key, node in self.nodes.items()
                    if any('*' in requirement['scope'] for requirement in node['requirements'])}
        if affected:
            self.invalidate(affected, 'observation-only action changed global observation version')


class TaskMemoryCapability:
    name = 'Task_Memory'

    def public_schema(self):
        return {'type': 'function', 'function': {'name': self.name,
            'description': 'Original-source goals and per-claim evidence. A goal-defined leaf root is actionable. Recall alone reads refs. Mermaid node_id is a logical snapshot.nodes key. Protocol errors report their field path and preserve facts. Completion remains model judgment.',
            'parameters': copy.deepcopy(PARAMETERS)}}

    def invoke(self, call, memory):
        args, parts, ids = call.arguments, [], []
        key = args.get('node_id') if isinstance(args, dict) else None
        try:
            Draft7Validator(PARAMETERS).validate(args)
            op = args['op']; data = {'op': op, 'resolved_refs': [], 'refs_read': False}
            if op == 'decompose':
                memory.decompose(args['nodes'])
            elif op == 'focus':
                node = memory.nodes[key]
                if any(not memory.nodes[d]['verified'] for d in node['depends_on']):
                    raise ValueError('A dependency lacks current verification; inspect or complete it first')
                memory.focus = key
            elif op == 'recall':
                data['resolved_refs'], parts, ids = memory.resolve_refs(args['refs'])
                data['refs_read'] = True
            elif op in {'verify', 'recover'}:
                if op == 'recover' and not args.get('resolution'):
                    raise ValueError('recover.resolution is required; no recovery child is required')
                data['verification'] = memory.verify(key, args['claims'], coverage_review=args.get('coverage_review', ''),
                    uncovered_requirements=args.get('uncovered_requirements', []), resolution=args.get('resolution'))
            elif op == 'inspect':
                data['node'] = memory.nodes[key] if key else memory.nodes
            if op != 'recall' and args.get('refs'):
                data['declared_but_unread_refs'] = args['refs']
                data['next_step'] = 'Use recall to actually read these refs; this operation did not read them.'
            data.update(focus=memory.focus, state_version=memory.state_version, completion_is='model-observed; not external verification')
            memory.record(self.name, json.dumps(args), json.dumps(data), images=ids, refs=args.get('refs', []), target_node=key)
            data['snapshot_id'] = memory.last_snapshot
            return CapabilityResult(ok=True, data=data,
                payload={'ok': True, 'tool_name': self.name, 'tool_call_id': call.call_id, 'result': data, 'error': None},
                evidence=[{'type': 'text', 'text': json.dumps(data)}, *parts],
                artifact_refs=[ArtifactRef('image', image) for image in ids], prepared={'image_refs': ids, 'image_parts': parts},
                processor_info={'mode': 'custom', 'status': 'ok'})
        except (KeyError, ValueError, TypeError, ValidationError) as error:
            if isinstance(error, ValidationError):
                location = '.'.join(map(str, error.absolute_path)) or 'arguments'
                message = f'{location}: {error.message}'
            elif isinstance(error, KeyError):
                message = f'Missing or unknown key {error}. Use exact record/evidence IDs and logical snapshot.nodes keys for Mermaid refs.'
            else:
                message = str(error)
            message += '; correct this operation and retry. Task facts are unchanged; no recovery child is required.'
            memory.record(self.name, json.dumps(args), message, ok=False, refs=args.get('refs', []) if isinstance(args, dict) else [],
                target_node=key, error_kind='protocol', retryable=True)
            return failure(call, 'retryable_memory_protocol', message,
                details={'target_node': key, 'task_facts_unchanged': True, 'recovery_child_required': False})


class RecordedCapability(core.RecordedCapability):
    def invoke(self, call, memory):
        desktop = self.name == 'Desktop_Action'
        command = call.arguments.get('command') if isinstance(call.arguments, dict) else None
        if desktop:
            try:
                from examples.osworld import validate_command
                if set(call.arguments) != {'command'}:
                    raise ValueError('Desktop_Action requires exactly one command argument')
                validate_command(command)
                if command == 'DONE':
                    if any(not n['verified'] or n['status'] != 'done' or n['error_unresolved'] for n in memory.nodes.values()):
                        raise ValueError('DONE requires current verified goals and root coverage; inspect unresolved claims')
                else:
                    key, outcomes = memory.focus, []
                    while key is not None:
                        outcomes.extend(r for r in memory.nodes[key]['requirements'] if r['kind'] == 'outcome')
                        key = memory.nodes[key]['parent']
                    if not outcomes:
                        raise ValueError('Declare an original-source observable outcome on the focused node or its ancestors before acting')
                    missing = {'text', 'mermaid', 'image'} - memory.ref_kinds_read
                    if missing:
                        raise ValueError('Use recall for missing reference kinds: ' + ', '.join(sorted(missing)))
            except (ValueError, TypeError, SyntaxError) as error:
                memory.record(self.name, json.dumps(call.arguments), str(error), ok=False,
                    error_kind='protocol', retryable=True, target_node=memory.focus)
                return failure(call, 'retryable_desktop_protocol', str(error), details={'task_facts_unchanged': True})
        # The observed execution path is shared with v2; only its old readiness
        # check is bypassed, never tool execution/validation or error recording.
        if not desktop:
            return super().invoke(call, memory)
        try:
            with memory.desktop_lock:
                result = self.inner.invoke(call, memory)
        except Exception as error:
            memory.action_changed(uncertain=True)
            memory.record(self.name, json.dumps(call.arguments), str(error), ok=False,
                error_kind='execution_uncertain', target_node=memory.focus)
            raise
        protocol_failure = not result.ok and (result.error or {}).get('code') in {
            'invalid_tool_arguments', 'invalid_arguments', 'schema_validation_error', 'episode_finished'}
        if not protocol_failure and command != 'DONE':
            memory.action_changed(uncertain=not result.ok)
        images = result.prepared.get('image_refs', [])
        for image in images:
            memory.capture_image(image, 'Desktop_Action')
        memory.record(self.name, json.dumps(call.arguments), json.dumps(core.compact(result.data or result.error)),
            images=images, ok=result.ok, error_kind='protocol' if protocol_failure else 'execution_uncertain' if not result.ok else None,
            retryable=protocol_failure, target_node=memory.focus)
        return result
