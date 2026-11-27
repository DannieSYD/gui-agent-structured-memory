"""Opt-in v7 repair: explicit operation ownership and truthful terminal requests."""
import copy
import math
from types import SimpleNamespace

from examples import desktop_task_graph_v7 as v7


SYSTEM_PROMPT = v7.SYSTEM_PROMPT
MEMORY_PROMPT = v7.MEMORY_PROMPT.replace(
    'node defaults to the current goal.',
    'node is REQUIRED on every call and explicitly selects the goal.') + """

Ownership and finishing contract (v7.1):
Every call must include node. When switching to another subtask, explicitly name
its goal node; changing application tabs does not switch graph ownership.
Declared write_scope must belong to that node's original requirement scopes, or
use ['*'] only for genuinely unknown effects. Broad declarations invalidate more
proofs. A finding plus its corrective action must select the new repair node,
not the parent it now blocks. Use exact keys such as esc and enter.

Use finish_readiness in each working view. Start fixed-scope verification before
the final requests. Verify each child, then the root's OWN complete obligations;
a child proof does not prove the root's full scope. Recall image evidence IDs,
not text record IDs, to prove resulting screen state. No prose can certify it.
For terminal control always node='task'. DONE with stop_reason='complete' requires
all obligations verified. Otherwise use FAIL with an explicit evidence_limit,
capability_limit or truthful budget_limit and acknowledge the remaining items.
The last primary request advertises only the terminal function and its currently
legal reasons. It does not execute an invented completion or add a model call.
"""


def exit_readiness(memory):
    state = memory.final_state()
    complete = bool(memory.original_obligations) and state['status'] == 'bounded_checks_passed'
    maximum = memory.maximum_primary_requests
    remaining = maximum - memory.last_model_request if maximum is not None else None
    budget_accurate = remaining is not None and remaining <= max(2, math.ceil(maximum * .05))
    reasons = ['evidence_limit', 'capability_limit']
    if budget_accurate:
        reasons.append('budget_limit')
    if complete:
        reasons.insert(0, 'complete')
    qualified_reason = 'budget_limit' if budget_accurate else 'evidence_limit'
    qualified_control = memory.finish_control(qualified_reason)
    return {'complete_allowed': complete, 'terminal_node': 'task',
            'legal_stop_reasons': reasons, 'requests_remaining_after_this': remaining,
            'verification_phase': remaining is not None and remaining <= max(6, math.ceil(maximum * .2)),
            'unverified_requirements': state['unverified_requirements'],
            'open_repair_nodes': state['open_repair_nodes'],
            'next_step': ('Use DONE/complete, or explicitly qualify an evidence/capability limit.' if complete else
                          f'Verify original-scope requirements before claiming completion. Use {qualified_control} with a qualified stop reason.'),
            'example_qualified_finish': {'node': 'task', 'control': qualified_control,
                'expect': 'End the episode with the remaining unverified obligations explicitly disclosed.',
                'finish_review': {'summary': 'State the actual achieved work and remaining limits here.',
                    'acknowledge_unverified': True,
                    'stop_reason': qualified_reason}}}


def explicit_schema(schema):
    schema = copy.deepcopy(schema)
    params = schema['function']['parameters']
    params['required'] = list(dict.fromkeys([*params.get('required', []), 'node']))
    params['properties']['node'] = {'type': 'string', 'minLength': 1,
        'description': 'Explicit operation owner. Select the other goal node when changing subtasks. Terminal controls use task.'}
    return schema


def terminal_schema(memory):
    ready = exit_readiness(memory)
    controls = list(dict.fromkeys(memory.finish_control(reason) for reason in ready['legal_stop_reasons']))
    return {'type': 'function', 'function': {'name': 'Desktop_Action',
        'description': 'Final primary request: explicitly finish with verified completion or disclose an incomplete result.',
        'strict': True, 'parameters': {'type': 'object', 'additionalProperties': False,
            'properties': {'node': {'type': 'string', 'enum': ['task']},
                'expect': {'type': 'string'},
                'control': {'type': 'string', 'enum': controls},
                'finish_review': {'type': 'object', 'additionalProperties': False,
                    'properties': {'summary': {'type': 'string'},
                        'acknowledge_unverified': {'type': 'boolean', 'enum': [True]},
                        'stop_reason': {'type': 'string', 'enum': ready['legal_stop_reasons']}},
                    'required': ['summary', 'acknowledge_unverified', 'stop_reason']}},
            'required': ['node', 'expect', 'control', 'finish_review']}}}


class StructuredMemory(v7.StructuredMemory):
    PROTOCOL_VERSION = 'event-belief-graph-v7.1'

    def finish_control(self, reason):
        return 'DONE' if reason == 'complete' else 'FAIL'

    def prepare(self, tool, arguments):
        node = arguments.get('node')
        if not isinstance(node, str) or not node:
            raise ValueError('node is required; explicitly choose the operation owner')
        if tool == 'Desktop_Action':
            terminal = arguments.get('control') in {'DONE', 'FAIL'}
            if terminal:
                if node != 'task':
                    raise ValueError('Terminal controls belong to node task; child completion is not full-task completion')
                finish = arguments['finish_review']
                expected = self.finish_control(finish['stop_reason'])
                if arguments['control'] != expected:
                    raise ValueError(f'Use {expected} for stop_reason={finish["stop_reason"]}')
            else:
                descriptor = next((n for n in arguments.get('graph', {}).get('nodes', []) +
                                   arguments.get('graph', {}).get('findings', []) if n['id'] == node), None)
                scopes = set(descriptor['scope']) if descriptor else {
                    s for requirement in self.nodes.get(node, {}).get('requirements', [])
                    for s in requirement['scope']}
                declared = set(arguments.get('write_scope', []))
                if '*' not in scopes and '*' not in declared and declared - scopes:
                    raise ValueError('write_scope is outside node '+node+' scopes '+str(sorted(scopes))+
                                     '; explicitly choose the matching goal node before executing')
        return super().prepare(tool, arguments)

    def working_context(self):
        from examples.desktop_graph_v7_1_context import GraphWorkingContext
        return GraphWorkingContext(self, self.journal.directory / 'context_audit', **self.context_options)

    def note_model_request(self, payload, number):
        self._run('request_started', {'request': number}, lambda m: setattr(m, 'last_model_request', number))
        payload['parallel_tool_calls'] = False
        compiled, _ = self.working_context().compile(payload, number)
        payload.clear()
        payload.update(compiled)
        if number == self.maximum_primary_requests:
            payload['tools'] = [terminal_schema(self)]
            payload['tool_choice'] = {'type': 'function', 'name': 'Desktop_Action'}


class RecordedCapability(v7.RecordedCapability):
    def public_schema(self):
        return explicit_schema(super().public_schema())

    def invoke(self, call, memory):
        result = super().invoke(call, memory)
        if not result.ok:
            result.payload['error'].setdefault('details', {})['finish_readiness'] = exit_readiness(memory)
        return result


class TaskMemoryCapability(v7.TaskMemoryCapability):
    def public_schema(self):
        return explicit_schema(super().public_schema())


def protocol(*, maximum_primary_requests, context_options=None):
    if type(maximum_primary_requests) is not int or maximum_primary_requests < 1:
        raise ValueError('maximum_primary_requests must be a positive integer')

    class ConfiguredMemory(StructuredMemory):
        def __init__(self, directory):
            super().__init__(directory, context_options=context_options)
            if self.journal.seq and self.maximum_primary_requests != maximum_primary_requests:
                self.journal.close(checkpoint=False)
                raise ValueError('Restored episode has a different primary request budget')
            self.maximum_primary_requests = maximum_primary_requests

    return SimpleNamespace(StructuredMemory=ConfiguredMemory, RecordedCapability=RecordedCapability,
                           TaskMemoryCapability=TaskMemoryCapability,
                           SYSTEM_PROMPT=SYSTEM_PROMPT, MEMORY_PROMPT=MEMORY_PROMPT)
