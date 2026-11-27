"""Goal-first recursive state for desktop agents; no task/application rules.

The sole mutable authority is nodes. Logs archive transitions, not a second issue
database. Tool execution, observed outcome and bounded verification are distinct.
"""
import copy
import hashlib
import json

from jsonschema import Draft7Validator, ValidationError

from examples import desktop_structured_memory_v4 as evidence_protocol
from examples.desktop_structured_memory import append_json
from openvlharness.capabilities._base import failure
from openvlharness.contracts import VirtualCall


STRINGS = {'type': 'array', 'items': {'type': 'string'}}
GOAL = {'type': 'object', 'properties': {
    'id': {'type': 'string'}, 'parent': {'type': 'string'}, 'goal': {'type': 'string', 'minLength': 8},
    'source_requirements': {**STRINGS, 'minItems': 1}, 'scope': {**STRINGS, 'minItems': 1},
    'depends_on': STRINGS, 'verification_mode': {'enum': ['visual', 'visible_pixels_equal', 'resource_global']},
    'views': copy.deepcopy(evidence_protocol.req_schema['properties']['views'])},
    'required': ['id', 'parent', 'goal', 'source_requirements', 'scope'], 'additionalProperties': False}
FINDING = {'type': 'object', 'properties': {
    **copy.deepcopy(GOAL['properties']), 'summary': {'type': 'string', 'minLength': 8},
    'image_ids': {**STRINGS, 'minItems': 1}},
    'required': [*GOAL['required'], 'summary', 'image_ids'], 'additionalProperties': False}
GRAPH = {'type': 'object', 'properties': {
    'focus': {'type': 'string'}, 'nodes': {'type': 'array', 'items': GOAL},
    'findings': {'type': 'array', 'items': FINDING},
    'review': {'type': 'object', 'properties': {
        'record_id': {'type': 'string'},
        'assessment': {'enum': ['progress', 'contradiction', 'uncertain', 'protocol_only', 'not_applicable']},
        'explanation': {'type': 'string', 'minLength': 8}},
        'required': ['record_id', 'assessment', 'explanation'], 'additionalProperties': False},
    'plan': {'type': 'object', 'properties': {
        'next_step': {'type': 'string', 'minLength': 8}, 'expected_observation': {'type': 'string', 'minLength': 8},
        'missing_information': STRINGS, 'requirement_refs': STRINGS, 'effects': STRINGS,
        'atomic_reason': {'type': 'string'}, 'stop_reason': {'type': 'string'}},
        'required': ['next_step', 'expected_observation', 'missing_information', 'requirement_refs', 'effects'],
        'additionalProperties': False}},
    'required': ['focus', 'review', 'plan'], 'additionalProperties': False}

MEMORY_PROMPT = evidence_protocol.MEMORY_PROMPT + """

GRAPH AUTHORITY PROTOCOL
Every tool call additionally requires graph={focus,review,plan,nodes?,findings?}.
The task graph is the execution state, not a drawing accompanying tool logs.
Put semantic discoveries in graph.findings BEFORE another action. Tool ok only
means execution succeeded; it never certifies the goal. Your public prose is
also captured on its active node and must be reviewed, so an omitted discovery
does not silently disappear with recent conversation. Review assessment is your
semantic judgment; the runtime cannot independently interpret arbitrary prose.

First use Task_Memory decompose to declare the original root requirements, with
their exact original quotes and source. Create outcome-oriented goal children
after those requirements exist. The initial declaration's graph.plan uses
requirement_refs=[] and effects=[]; subsequent plans reference declared IDs.
Create children
using graph.nodes=[{id,parent,goal,source_requirements:['task/requirement_id'],
scope:[...],depends_on?:[...]}]. A generated child's requirement is named 'goal'.
These children refine execution; they NEVER replace or weaken original goals.
Separate independent resources/outcomes and decompose further when observations
require it. Do not create a node for each click/navigation step. A genuinely
atomic root with one coherent outcome may stay a leaf. Every original outcome
must have a graph owner before editing a multi-goal task.

graph.review={record_id:'latest' (or an exact unreviewed record, or 'none'),
assessment:progress/contradiction/uncertain/protocol_only/not_applicable,
explanation:'what the last result/current public observation means for goals'}.
A successful script with wrong/partial output is contradiction, not progress.
For a contradiction supply graph.findings=[{id,parent,goal:desired repaired
state,source_requirements:[...],scope:[...],summary:observed discrepancy,
image_ids:[actual image IDs]}]. This creates/updates REQUIRED repair children in
the SAME graph and withdraws affected parent/dependent completion. Keep each
finding until scope-matched verification after actual corrective action. Do not
put it only in prose or erase it as a protocol error. Protocol argument errors
normally need correction, not a semantic repair child.

Execute on a ready leaf: graph.focus must name it. graph.plan={next_step,
expected_observation,missing_information:[],requirement_refs:[...],effects:[...]}
is stored on that node before the tool runs. Use actual declared scope IDs;
unknown mutation scope is ['*']; [] is observation-only and remains a model
assumption. Parent scope propagation is conservative. Known repair children and
unverified dependencies govern where execution is permitted.

Recall must answer graph.plan.missing_information on the active node. Returned
refs, screenshots and tool IO are attached to that node. Reuse those exact refs
for the existing bind_target / verify M/P checks; no new file reader or oracle.
Validate required children, then the PARENT'S original full scope. A local repair
is not permission to certify an entire parent/resource from that smaller crop.
An observed failure is not closed by tool ok=True or a new label. Repair closure
needs fresh post-edit evidence and the existing fixed-scope verification.

Replanning/memory correction never rolls the desktop back. There is NO reliable
environment-checkpoint restore tool here. An undo command is only an attempted
edit until observed/verified; keep failure experience and monotonically advancing
environment versions. Do not claim actual environment restoration from memory
history or a dialogue rollback.

Finish via Task_Memory finish_review with explicit remaining limits, then
Desktop_Action DONE. Known actionable repair nodes must be resolved, or use an
explicit qualified stop near budget/capability limits. Unverifiable global
preservation stays qualified; do not loop or manufacture proof for it. A bare
final answer cannot bypass graph review. All planning/maintenance/recall uses the
same primary model-turn budget; there is no auxiliary model.
"""


class StructuredMemory(evidence_protocol.StructuredMemory):
    PROTOCOL_VERSION = 'authoritative-recursive-goal-graph-v5'

    def __init__(self, directory):
        super().__init__(directory)
        self.last_model_request = 0
        self.seen_image_ids = set()
        self.desktop_episode_ended = False
        self._graph_planning = False
        self._pending_graph_events = None
        self.last_input_review_records = set()

    @staticmethod
    def blank_node(key, parent='task'):
        node = evidence_protocol.StructuredMemory.blank_node(key, parent)
        node.update(work_state='planned', source_requirements=[], io_refs=[], evidence_refs=[],
                    public_notes=[], pending_io=None, plan={}, plan_history=[], kind='goal', repair_of=None,
                    observed_failure=None, last_edit_version=None, resolved_by=None)
        return node

    def event(self, kind, **data):
        event = {'event': kind, 'model_request': self.last_model_request, 'state_version': self.state_version, **copy.deepcopy(data)}
        if self._pending_graph_events is not None:
            self._pending_graph_events.append(event)
        else:
            append_json(self.directory/'graph_transitions.jsonl', event)

    def decompose(self, changes):
        if not self._graph_planning and any(c['id'] != 'task' and c['id'] not in self.nodes for c in changes):
            raise ValueError('Create goal children through graph.nodes with explicit original requirement links')
        super().decompose(changes)

    def record(self, tool, input_text, output_text, *, images=(), **kwargs):
        target = kwargs.get('target_node') or self.focus
        if target not in self.nodes:
            target = 'task'
        node = self.nodes[target]
        identity = f'record_{len(self.records):04d}'
        node['io_refs'].append(identity)
        if tool in {'Desktop_Action', 'Zoom_In_Tool', 'Task_Memory'}:
            args = json.loads(input_text)
            finishing = tool == 'Task_Memory' and args.get('op') == 'finish_review'
            done = tool == 'Desktop_Action' and args.get('command') == 'DONE'
            if not finishing and not done:
                node['pending_io'] = identity
                node['work_state'] = 'awaiting_goal_review'
            if tool == 'Desktop_Action' and kwargs.get('ok', True) and not done:
                node['last_edit_version'] = self.state_version
            if tool == 'Task_Memory' and args.get('op') == 'recall' and kwargs.get('ok', True):
                data = json.loads(output_text)
                for ref in data.get('resolved_refs', []):
                    if ref.get('evidence_id') and ref['evidence_id'] not in node['evidence_refs']:
                        node['evidence_refs'].append(ref['evidence_id'])
                self.event('recall_attached_to_goal', node=target, record_id=identity,
                           evidence_ids=list(node['evidence_refs']), missing_information=node['plan'].get('missing_information'))
        kwargs['target_node'] = target
        result = super().record(tool, input_text, output_text, images=images, **kwargs)
        self.event('node_io', node=target, record_id=identity, tool=tool, execution_ok=kwargs.get('ok', True),
                   goal_verified=node['verified'], pending_io=node['pending_io'])
        return result

    def observe_assistant_turn(self, number, text, calls):
        self.last_model_request = number
        if text.strip():
            note = {'id': f'public_{number:04d}', 'text': text, 'reviewed': False,
                    'settled': False, 'source_state_version': self.state_version,
                    'source_request': number, 'source_snapshot': self.last_snapshot}
            self.nodes[self.focus]['public_notes'].append(note)
            self.record('Assistant_Public_Observation', text, 'Pending semantic review on the active goal', target_node=self.focus)
            self.event('public_observation_pinned', node=self.focus, note=note)

    def _source(self, identity):
        if identity not in self.original_obligations:
            raise ValueError('Unknown requirement ref: '+identity)
        return self.original_obligations[identity]

    def _add_goal(self, descriptor, *, repair=False):
        key, parent = descriptor['id'], descriptor['parent']
        if parent not in self.nodes:
            raise ValueError('Parent must already exist: '+parent)
        sources = [self._source(ref) for ref in descriptor['source_requirements']]
        if key not in self.nodes:
            req = {'id': 'goal', 'kind': 'preservation' if descriptor.get('verification_mode') == 'visible_pixels_equal' else 'outcome',
                   'source': copy.deepcopy(sources[0]['source']), 'quote': sources[0]['quote'],
                   'expectation': descriptor['goal'], 'scope': descriptor['scope'],
                   'verification_mode': descriptor.get('verification_mode', 'visual')}
            if descriptor.get('views'):
                req['views'] = descriptor['views']
            self._graph_planning = True
            try:
                self.decompose([{'id': key, 'parent': parent, 'label': descriptor['goal'],
                                 'requirements': [req], 'depends_on': descriptor.get('depends_on', []), 'effects': ['*']}])
            finally:
                self._graph_planning = False
            self.nodes[key]['source_requirements'] = list(descriptor['source_requirements'])
            self.event('goal_decomposed', node=key, parent=parent, source_requirements=descriptor['source_requirements'])
        else:
            node = self.nodes[key]
            if (node['parent'] != parent or node['requirements'][0]['expectation'] != descriptor['goal']
                    or node['source_requirements'] != descriptor['source_requirements']):
                raise ValueError('Do not replace an existing goal; update its plan or append a refinement')
        if repair:
            node = self.nodes[key]
            if node.get('observed_failure'):
                node.setdefault('failure_history', []).append(copy.deepcopy(node['observed_failure']))
            notes = [copy.deepcopy(p) for n in self.nodes.values() for p in n['public_notes'] if not p['reviewed']]
            node.update(kind='repair', repair_of=parent, work_state='needs_repair',
                        observed_failure={'summary': descriptor['summary'], 'image_ids': descriptor['image_ids'],
                                          'source_public_notes': notes,
                                          'source_record_ids': [n['pending_io'] for n in self.nodes.values() if n['pending_io']],
                                          'discovered_request': self.last_model_request, 'state_version': self.state_version},
                        resolved_by=None)
            self.invalidate({parent, key}, 'semantic contradiction observed on '+key)
            self.event('semantic_failure_committed', node=key, parent=parent, finding=node['observed_failure'])

    def apply_graph(self, graph, tool, arguments):
        Draft7Validator(GRAPH).validate(graph)
        old_nodes, old_requirements = copy.deepcopy(self.nodes), copy.deepcopy(self.original_obligations)
        old_focus, old_resources = self.focus, copy.deepcopy(self.resource_versions)
        old_finish = copy.deepcopy(self.finish_receipt)
        self._pending_graph_events = []
        try:
            # Validate source observations before planning changes; public text is
            # always retained even if this proposed graph transaction is rejected.
            for finding in graph.get('findings', []):
                if any(image not in self.seen_image_ids for image in finding['image_ids']):
                    raise ValueError('A semantic finding must cite actual previously supplied image IDs')
            if graph['review']['assessment'] == 'contradiction' and not graph.get('findings'):
                raise ValueError('Commit contradiction as required repair child nodes, not only prose')
            for descriptor in graph.get('nodes', []):
                self._add_goal(descriptor)
            for finding in graph.get('findings', []):
                self._add_goal(finding, repair=True)
            focus = graph['focus']
            if focus not in self.nodes:
                raise ValueError('Unknown active goal: '+focus)
            review = graph['review']; pending = [(k, n['pending_io']) for k, n in self.nodes.items() if n['pending_io']]
            if pending:
                target = pending[-1][1] if review['record_id'] == 'latest' else review['record_id']
                if target not in {ref for _, ref in pending}:
                    raise ValueError('Review must reference an actual pending node IO record')
                if target not in self.last_input_review_records:
                    raise ValueError('Review the result after it has reached a model input, not in the same tool batch')
                record = self.records[target]
                if review['assessment'] == 'protocol_only' and record['ok']:
                    raise ValueError('Tool ok is not a goal assessment; inspect actual result and compare with goal')
                if review['assessment'] == 'not_applicable' and record['tool'] in {'Desktop_Action', 'Zoom_In_Tool'}:
                    raise ValueError('Desktop/image results need goal review: progress, contradiction or uncertainty')
                self.nodes[record['node']]['pending_io'] = None
                self.nodes[record['node']]['last_goal_review'] = {
                    **copy.deepcopy(review), 'record_id': target, 'request': self.last_model_request,
                    'execution_ok_is_not_goal_success': True}
                self.event('node_goal_review', node=record['node'], review=self.nodes[record['node']]['last_goal_review'])
            elif review['record_id'] not in {'none', 'latest'}:
                raise ValueError('No pending record with that ID')
            for node in self.nodes.values():
                for note in node['public_notes']:
                    if not note['reviewed']:
                        note.update(reviewed=True, assessment=review['assessment'], review=review['explanation'],
                                    linked_repairs=[f['id'] for f in graph.get('findings', [])],
                                    settled=review['assessment'] in {'not_applicable', 'protocol_only'})
            for ref in graph['plan']['requirement_refs']:
                self._source(ref)
            self.focus = focus
            node = self.nodes[focus]
            node['plan_history'].append(copy.deepcopy(node['plan']))
            node['plan'] = copy.deepcopy(graph['plan'])
            expanded_effects = set(graph['plan']['effects'])
            known_scopes = {s for r in self.original_obligations.values() for s in r['scope']}
            if any(s != '*' and s not in known_scopes for s in expanded_effects):
                raise ValueError('Effects must name declared requirement scopes or *')
            for ref in node['source_requirements']:
                if expanded_effects:
                    expanded_effects.update(self._source(ref)['scope'])
            node['effects'] = sorted(expanded_effects)
            if tool == 'Desktop_Action' and arguments.get('command') != 'DONE':
                if not node['requirements']:
                    raise ValueError('Declare original requirements and an outcome goal before editing')
                children = [n for n in self.nodes.values() if n['parent'] == focus and not n['verified']]
                if children:
                    raise ValueError('Execute on an unfinished leaf, including its repair branch')
                if any(not self.nodes[dep]['verified'] for dep in node['depends_on']):
                    raise ValueError('Active goal has unverified required dependencies; inspect/unblock them first')
                outcomes = [r for r in node['requirements'] if r['kind'] == 'outcome']
                if focus == 'task' and len(outcomes) > 1:
                    scopes = {tuple(sorted(r['scope'])) for r in outcomes}
                    if len(scopes) > 1 or not graph['plan'].get('atomic_reason', '').strip():
                        raise ValueError('Decompose independently scoped outcomes into goal owners before execution')
                root_outcomes = {'task/'+r['id'] for r in self.nodes['task']['requirements'] if r['kind'] == 'outcome'}
                owners = {ref for k, n in self.nodes.items() if k != 'task' for ref in n['source_requirements']}
                if len(root_outcomes) > 1 and root_outcomes-owners:
                    raise ValueError('Original outcomes without graph owners: '+', '.join(sorted(root_outcomes-owners)))
            if tool == 'Task_Memory' and arguments.get('op') == 'recall' and not graph['plan']['missing_information']:
                raise ValueError('Recall must answer missing information on the active goal plan')
            if tool == 'Task_Memory' and arguments.get('op') == 'focus' and arguments.get('node_id') != focus:
                raise ValueError('Task_Memory focus must agree with the authoritative graph focus')
            for key in reversed(list(self.nodes)):
                self.refresh_aggregate(key)
        except Exception:
            self.nodes, self.original_obligations, self.focus, self.resource_versions = old_nodes, old_requirements, old_focus, old_resources
            self.finish_receipt = old_finish
            self._pending_graph_events = None
            self.event('graph_update_rejected', task_facts_restored=True, environment_restored=False)
            raise
        events, self._pending_graph_events = self._pending_graph_events, None
        for event in events:
            append_json(self.directory/'graph_transitions.jsonl', event)
        self.record('Graph_Update', json.dumps(graph), json.dumps({'focus': self.focus, 'plan': self.nodes[self.focus]['plan']}), target_node=self.focus)
        self.event('plan_committed_before_tool', node=self.focus, tool=tool, plan=self.nodes[self.focus]['plan'])

    def verify(self, key, claims, **kwargs):
        node = self.nodes[key]
        if node['kind'] == 'repair':
            floor = node.get('last_edit_version')
            if floor is None or floor <= node['observed_failure']['state_version']:
                raise ValueError('Repair needs actual post-discovery environment action, not memory/label rollback')
            for claim in claims:
                if claim['verdict'] == 'supported':
                    for link in claim['evidence']:
                        ev = self.evidence[link['evidence_id']]
                        if ev['state_version'] < floor:
                            raise ValueError('Repair closure requires fresh post-edit evidence in the same goal scope')
        proof = super().verify(key, claims, **kwargs)
        self.refresh_aggregate(key)
        if node['verified']:
            node['work_state'] = 'verified'
            for note in node['public_notes']:
                if note['source_state_version'] <= proof['state_version']:
                    note['settled'] = True
            if node['kind'] == 'repair':
                node['resolved_by'] = {'request': self.last_model_request, 'state_version': self.state_version,
                                       'evidence_ids': [e['evidence_id'] for c in proof['claims'] for e in c['evidence']],
                                       'assurance': [c['verification_level'] for c in proof['claims']]}
                self.event('repair_verified_in_scope', node=key, parent=node['parent'], resolution=node['resolved_by'])
        self.event('goal_verification', node=key, verified=node['verified'], claims=proof['claims'])
        return proof

    def refresh_aggregate(self, key):
        super().refresh_aggregate(key)
        node = self.nodes[key]
        if any(n['parent'] == key and n['kind'] == 'repair' and not n['verified'] for n in self.nodes.values()):
            node.update(verified=False, work_state='needs_repair')
        elif node['verified']:
            node['work_state'] = 'verified'
        elif node['pending_io']:
            node['work_state'] = 'awaiting_goal_review'
        elif node['kind'] == 'repair' and not node.get('resolved_by'):
            node['work_state'] = 'needs_repair'
        elif node['plan'].get('missing_information'):
            node['work_state'] = 'needs_observation'
        else:
            node['work_state'] = 'in_progress' if node['requirements'] else 'planned'

    def facts_digest(self):
        archive = {'io_refs', 'evidence_refs', 'public_notes', 'plan', 'plan_history', 'last_goal_review', 'work_state', 'effects'}
        nodes = {k: {f: v for f, v in n.items() if f not in archive} for k, n in self.nodes.items()}
        pending_public = {k: [p['id'] for p in n['public_notes'] if not p['reviewed']] for k, n in self.nodes.items()}
        return hashlib.sha256(json.dumps({'nodes': nodes, 'pending_public': pending_public, 'state_version': self.state_version}, sort_keys=True).encode()).hexdigest()

    def finish_review(self, summary, acknowledge_unverified):
        open_repairs = [k for k, n in self.nodes.items() if n['kind'] == 'repair' and not n['verified']]
        reason = self.nodes[self.focus]['plan'].get('stop_reason', '')
        if open_repairs and self.last_model_request < 74 and reason not in {'capability_limit', 'evidence_limit'}:
            raise ValueError('Known repair goals remain actionable: '+', '.join(open_repairs))
        receipt = super().finish_review(summary, acknowledge_unverified)
        self.event('qualified_finish_review', remaining_repairs=open_repairs, stop_reason=reason)
        return receipt

    def validate_final_answer(self, answer):
        if not self.desktop_episode_ended:
            self.event('unstructured_final_rejected', node=self.focus)
            return 'The graph has not ended the desktop episode. Review the pinned observation, update graph state, then use finish_review and DONE. A final sentence does not close unfinished goals.'
        return None

    def end_after_tool_turn(self):
        return self.final_state()['user_visible_text'] if self.desktop_episode_ended else None

    def final_state(self):
        result = super().final_state()
        open_repairs = [k for k, n in self.nodes.items() if n['kind'] == 'repair' and not n['verified']]
        pending = [k for k, n in self.nodes.items() if n['pending_io'] or any(not p['settled'] for p in n['public_notes'])]
        result.update(open_repair_nodes=open_repairs, pending_goal_review_nodes=pending,
                      environment_restoration_claimed=False)
        if not self.nodes['task']['requirements']:
            result['status'] = 'no_goal_plan_established'
            result['user_visible_text'] = 'Original goals have not been declared or verified. No task-completion assurance is available.'
        if open_repairs or pending:
            result['status'] = 'ended_with_unverified_requirements'
            result['user_visible_text'] += '\nOpen graph repair/review nodes: '+json.dumps({'repairs': open_repairs, 'reviews': pending})
        return result


def graph_schema(schema):
    schema = copy.deepcopy(schema)
    parameters = schema['function']['parameters']
    parameters['properties']['graph'] = GRAPH
    parameters.setdefault('required', []).append('graph')
    return schema


def guarded_invoke(capability, call, memory, invoke):
    args = copy.deepcopy(call.arguments)
    try:
        if not isinstance(args, dict):
            raise ValueError('Tool arguments must be an object with an authoritative graph update')
        graph = args.pop('graph')
        memory.apply_graph(graph, capability.name, args)
    except (KeyError, ValueError, TypeError, ValidationError) as error:
        message = 'Graph update required before execution: '+str(error)
        memory.record('Graph_Protocol_Error', json.dumps(call.arguments), message, ok=False,
                      target_node=memory.focus, error_kind='protocol', retryable=True)
        return failure(call, 'retryable_graph_protocol', message,
                       details={'environment_action_executed': False, 'environment_restored': False})
    # After this boundary an environment operation may have run. Its original
    # recorded wrapper owns execution-uncertainty handling; never call it a mere
    # memory rollback or claim no world action occurred.
    result = invoke(VirtualCall(call.call_id, call.name, args), memory)
    if capability.name == 'Desktop_Action' and args.get('command') == 'DONE' and result.ok:
        memory.desktop_episode_ended = True
    return result


class RecordedCapability(evidence_protocol.RecordedCapability):
    def public_schema(self):
        return graph_schema(super().public_schema())

    def invoke(self, call, memory):
        return guarded_invoke(self, call, memory, super().invoke)


class TaskMemoryCapability(evidence_protocol.TaskMemoryCapability):
    def public_schema(self):
        return graph_schema(super().public_schema())

    def invoke(self, call, memory):
        return guarded_invoke(self, call, memory, super().invoke)
