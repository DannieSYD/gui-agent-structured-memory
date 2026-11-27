"""Desktop content evidence survives saving and declared sheet navigation."""
from functools import partial
from types import SimpleNamespace

from examples import desktop_task_graph_v7_1 as previous
from examples.desktop_actions import ArgumentError


SYSTEM_PROMPT = previous.SYSTEM_PROMPT
MEMORY_PROMPT = previous.MEMORY_PROMPT.replace('(v7.1)', '(v7.2)').replace('WAIT/DONE/FAIL', 'WAIT/DONE').replace(
    'Only move/wait can omit it.', 'Content-preserving operations described below can omit it.'
).replace(
    'Finish with Desktop_Action control DONE/FAIL and', 'Finish with Desktop_Action control DONE and'
).replace(
    "For terminal control always node='task'. DONE with stop_reason='complete' requires\n"
    "all obligations verified. Otherwise use FAIL with an explicit evidence_limit,\n"
    "capability_limit or truthful budget_limit and acknowledge the remaining items.",
    """For terminal control always use node='task', control='DONE'. DONE ends desktop
interaction. finish_review separately reports what you verified. Use 'complete'
only when all obligations are verified, otherwise specify evidence_limit,
capability_limit or a truthful budget_limit and acknowledge unverified items.
The benchmark will independently inspect the resulting desktop or file."""
) + """

Saving with Ctrl+S alone preserves previously verified content. Finish any cell
editing first. To switch between existing spreadsheet sheets, pass
sheet_navigation=true with exactly one left click on an existing sheet tab.
The batch may include Ctrl+S, moves and waits. Omit write_scope for such actions.
Use the existing goal that owns the work. Save and sheet navigation need no
separate goal nodes. Leave sheet_navigation unset for editing, creating or
reordering sheets. These navigation coordinates are your semantic declaration.
"""


def is_save(step):
    return step['op'] == 'hotkey' and step.get('keys') in (['ctrl', 's'], ['ctrlleft', 's'], ['ctrlright', 's'])


class StructuredMemory(previous.StructuredMemory):
    PROTOCOL_VERSION = 'event-belief-graph-v7.2'

    def __init__(self, directory, *, maximum_primary_requests, context_options=None):
        super().__init__(directory, context_options=context_options)
        if self.journal.seq and self.maximum_primary_requests != maximum_primary_requests:
            self.journal.close(checkpoint=False)
            raise ValueError('Restored episode has a different primary request budget')
        self.maximum_primary_requests = maximum_primary_requests

    def finish_control(self, reason):
        return 'DONE'

    def preserves_content(self, arguments):
        if arguments.get('control') == 'WAIT':
            return True
        steps = arguments.get('steps', [])
        gestures = [step for step in steps if step['op'] not in {'move', 'wait'} and not is_save(step)]
        if arguments.get('sheet_navigation'):
            if len(gestures) != 1:
                return False
            click = gestures[0]
            return click['op'] == 'click' and click.get('button', 'left') == 'left' and click.get('clicks', 1) == 1
        return bool(steps) and not gestures

    def prepare(self, tool, arguments):
        if tool == 'Desktop_Action' and self.preserves_content(arguments):
            arguments = {key: value for key, value in arguments.items() if key != 'write_scope'}
        return super().prepare(tool, arguments)


class RecordedCapability(previous.RecordedCapability):
    def public_schema(self):
        schema = super().public_schema()
        if self.name == 'Desktop_Action':
            properties = schema['function']['parameters']['properties']
            properties['control']['enum'] = ['WAIT', 'DONE']
            properties['sheet_navigation'] = {
                'type': 'boolean', 'const': True,
                'description': 'One left click on an existing spreadsheet sheet tab, optionally with Ctrl+S, moves and waits.'}
        return schema

    def preflight(self, call, memory):
        error = super().preflight(call, memory)
        if error is not None:
            return error
        if self.name == 'Desktop_Action' and call.arguments.get('sheet_navigation'):
            if call.arguments.get('control') or not memory.preserves_content(call.arguments):
                return ArgumentError('sheet_navigation', 'requires a single left click on an existing sheet tab, with only save, move or wait gestures')
        return None


def protocol(*, maximum_primary_requests, context_options=None):
    if type(maximum_primary_requests) is not int or maximum_primary_requests < 1:
        raise ValueError('maximum_primary_requests must be a positive integer')
    memory_factory = partial(StructuredMemory, maximum_primary_requests=maximum_primary_requests,
                             context_options=context_options)
    return SimpleNamespace(StructuredMemory=memory_factory, RecordedCapability=RecordedCapability,
                           TaskMemoryCapability=previous.TaskMemoryCapability,
                           SYSTEM_PROMPT=SYSTEM_PROMPT, MEMORY_PROMPT=MEMORY_PROMPT)
