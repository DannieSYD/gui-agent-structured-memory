"""Allow bounded desktop navigation while a goal awaits a repair or dependency."""
from functools import partial
from types import SimpleNamespace

from examples import desktop_task_graph_v7_2 as previous
from examples.desktop_actions import ArgumentError
from examples.desktop_task_graph_v7_1 import TaskMemoryCapability


SYSTEM_PROMPT = previous.SYSTEM_PROMPT
MEMORY_PROMPT = previous.MEMORY_PROMPT + """

Use canonical source_requirements such as ["task/heading"], including when
declaring root requirements and their child owners together.

Desktop inspection can select an existing goal even while its repair or
dependency is open. For moving the cursor, waiting, or Ctrl+Home/End omit
write_scope. Use view_navigation=true for clicking an app icon, opening a menu
or dialog, switching its tabs, scrolling, or dismissing it with Esc or Cancel.
Omit write_scope for that navigation. Leave this flag off for document edits,
typing, confirming changes, or invoking a menu command that changes content.
A navigation click may have unknown effects, so existing proofs can become
stale. It never counts as the corrective edit needed to resolve a repair.
For actual edits choose a ready leaf with the right write_scope. A ready repair
node may perform an edit within its own scope. Use scroll with an amount
rather than putting "mousewheel" in hotkey keys.
"""


def is_observation_step(step):
    return step['op'] in {'move', 'wait'} or (
        step['op'] == 'hotkey' and tuple(step.get('keys', ())) in
        {('ctrl', 'home'), ('ctrl', 'end')})


def is_navigation_step(step):
    op = step['op']
    if op == 'click':
        return step.get('button', 'left') == 'left' and step.get('clicks', 1) == 1
    if op == 'press':
        return step.get('key') in {'esc', 'escape'}
    return op == 'scroll' or is_observation_step(step)


class StructuredMemory(previous.StructuredMemory):
    PROTOCOL_VERSION = 'event-belief-graph-v7.2-nav'

    def allows_blocked_navigation(self, arguments):
        if arguments.get('control') == 'WAIT':
            return True
        steps = arguments.get('steps', [])
        if not steps or arguments.get('sheet_navigation'):
            return False
        check = is_navigation_step if arguments.get('view_navigation') else is_observation_step
        return all(check(step) for step in steps)

    def preserves_content(self, arguments):
        steps = arguments.get('steps', [])
        return (super().preserves_content(arguments)
                or (bool(steps) and all(is_observation_step(step) for step in steps)))

    def prepare(self, tool, arguments):
        if tool == 'Desktop_Action' and arguments.get('view_navigation'):
            if arguments.get('control') or not self.allows_blocked_navigation(arguments):
                raise ArgumentError('view_navigation', 'use only navigation gestures in a separate batch')
            if not self.preserves_content(arguments):
                # The clicked widget's effects cannot be inferred from coordinates.
                arguments = {**arguments, 'write_scope': ['*']}
        return super().prepare(tool, arguments)


class RecordedCapability(previous.RecordedCapability):
    def public_schema(self):
        schema = super().public_schema()
        if self.name == 'Desktop_Action':
            schema['function']['parameters']['properties']['view_navigation'] = {
                'type': 'boolean', 'const': True,
                'description': 'UI inspection only: open menus/dialogs, switch their tabs, scroll, or cancel. '
                               'Use separate batches for edits and never use this flag to confirm changes.',
            }
        return schema

    def preflight(self, call, memory):
        error = super().preflight(call, memory)
        if error is not None:
            return error
        arguments = call.arguments
        if self.name == 'Desktop_Action' and arguments.get('view_navigation') and (
                arguments.get('control') or not memory.allows_blocked_navigation(arguments)):
            return ArgumentError('view_navigation', 'use only navigation gestures in a separate batch')
        return None


def protocol(*, maximum_primary_requests, context_options=None):
    factory = partial(StructuredMemory, maximum_primary_requests=maximum_primary_requests,
                      context_options=context_options)
    return SimpleNamespace(StructuredMemory=factory, RecordedCapability=RecordedCapability,
                           TaskMemoryCapability=TaskMemoryCapability,
                           SYSTEM_PROMPT=SYSTEM_PROMPT, MEMORY_PROMPT=MEMORY_PROMPT)
