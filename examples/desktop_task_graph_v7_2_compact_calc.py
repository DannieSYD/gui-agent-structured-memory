"""Retain view-only Writer and Calc proofs after a checked content comparison."""
from functools import partial

from examples import desktop_task_graph_v7_2_compact_repair as repaired
from examples import desktop_task_graph_v7_2_evidence_views as views


OBSERVER = views.WRITER_OBSERVER.replace('ovh-writer-view-audit', 'ovh-desktop-view-audit').replace(
    "not doc.supportsService('com.sun.star.text.TextDocument')",
    "not (doc.supportsService('com.sun.star.text.TextDocument') or doc.supportsService('com.sun.star.sheet.SpreadsheetDocument'))",
).replace(
    "'OpenDocument Text Flat XML'",
    "('OpenDocument Spreadsheet Flat XML' if doc.supportsService('com.sun.star.sheet.SpreadsheetDocument') else 'OpenDocument Text Flat XML')",
).replace('OPENVL_WRITER_', 'OPENVL_DOCUMENT_')


class ObservedController(views.ObservedController):
    def execute_python_command(self, command):
        self.executions += 1
        reply = self.inner.execute_python_command(OBSERVER.replace('__OVH_COMMAND__', repr(command)))
        self.outcome = 'unavailable'
        if self.executions == 1 and isinstance(reply, dict) and reply.get('returncode') == 0:
            outcomes = {'OPENVL_DOCUMENT_VIEW_UNCHANGED': 'unchanged', 'OPENVL_DOCUMENT_DOCUMENT_CHANGED': 'changed'}
            observed = [outcomes[line] for line in (reply.get('output') or '').splitlines() if line in outcomes]
            if len(observed) == 1:
                self.outcome = observed[0]
        return reply


class RecordedCapability(views.navigation.RecordedCapability):
    def execute_inner(self, call, memory, arguments):
        eligible = memory.allows_blocked_navigation({**arguments, 'view_navigation': True})
        if self.name != 'Desktop_Action' or not eligible or memory.preserves_content(arguments):
            return super().execute_inner(call, memory, arguments)
        env = getattr(self.inner, 'env', None)
        original = getattr(env, 'controller', None)
        if original is None:
            return super().execute_inner(call, memory, arguments)
        observer = ObservedController(original)
        env.controller = observer
        try:
            result = super().execute_inner(call, memory, arguments)
        finally:
            env.controller = original
        result.prepared['document_view_observation'] = observer.outcome
        return result


class StructuredMemory(repaired.StructuredMemory):
    PROTOCOL_VERSION = 'event-belief-graph-v7.2-compact-repair-calc'

    def observed_navigation_preserves_content(self, arguments, result):
        outcome = result.prepared.get('document_view_observation')
        if outcome is not None:
            self.event('document_navigation_checked', outcome=outcome)
            return outcome == 'unchanged'
        return False


def protocol(*, maximum_primary_requests, context_options=None):
    selected = repaired.protocol(maximum_primary_requests=maximum_primary_requests, context_options=context_options)
    selected.StructuredMemory = partial(StructuredMemory, maximum_primary_requests=maximum_primary_requests,
                                       context_options=context_options)
    selected.RecordedCapability = RecordedCapability
    selected.MEMORY_PROMPT = selected.MEMORY_PROMPT.replace(
        'Writer navigation retains existing proofs when the editor confirms the document is unchanged.',
        'Writer and Calc navigation retain existing proofs when a content comparison confirms the document is unchanged.')
    return selected
