"""Check the effects of Writer search and selection shortcuts as navigation."""
from functools import partial

from examples import desktop_task_graph_v7_2_compact_calc as calc
from examples.desktop_task_graph_v7_2_nav import is_navigation_step


def writer_navigation_step(step):
    return is_navigation_step(step) or (
        step['op'] == 'hotkey' and tuple(step.get('keys', ())) in {('ctrl', 'a'), ('ctrl', 'h')}
    )


class StructuredMemory(calc.StructuredMemory):
    PROTOCOL_VERSION = 'event-belief-graph-v7.2-compact-repair-writer'

    def allows_blocked_navigation(self, arguments):
        if super().allows_blocked_navigation(arguments):
            return True
        steps = arguments.get('steps', [])
        return (arguments.get('view_navigation') is True and not arguments.get('control')
                and not arguments.get('sheet_navigation') and bool(steps)
                and all(writer_navigation_step(step) for step in steps))


def protocol(*, maximum_primary_requests, context_options=None):
    selected = calc.protocol(maximum_primary_requests=maximum_primary_requests, context_options=context_options)
    selected.StructuredMemory = partial(StructuredMemory, maximum_primary_requests=maximum_primary_requests,
                                       context_options=context_options)
    selected.MEMORY_PROMPT += """
In Writer, Ctrl+A (select only) and Ctrl+H (open Find and Replace) can share
a batch with view_navigation=true and no write_scope. When the dialog is open,
use the visible fields in your next edit. For entering fields and applying a
replacement, use a separate ordinary edit with the text owner's write_scope;
do not label that edit as navigation. Close the dialog after the replacement.
"""
    return selected
