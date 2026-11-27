"""Compact context with visible evidence lineage and explicit remaining review work."""
import json
from functools import partial
from types import SimpleNamespace

from examples import desktop_task_graph_v7_2_evidence_views as views
from examples import desktop_task_graph_v7_2_evidence_compact as compact
from examples.desktop_graph_v7_compact_context import claim_view, fields, memory_result_view


SYSTEM_PROMPT = views.SYSTEM_PROMPT
MEMORY_PROMPT = views.MEMORY_PROMPT + """
The compact view includes supported_goals with their exact evidence references.
Reuse a still-supported claim when changing focus or returning to a sheet. A new
view alone does not require verifying an unchanged supported goal again. Recall
only when you need pixels or information absent from the current view and prior
evidence. Use actual image IDs from the supplied evidence, never filenames.
For tracking, prefer stable document content outside the target, not sheet tabs
or controls that move when sheets are copied or reordered. Existing fixed target
bindings and freshness requirements still apply.
At the root, verify all remaining original requirements and supply coverage_review
explaining their full coverage. If only coverage_review is missing, provide it
in a verify call before finishing. Inspect and finish_review do not supply it.
"""


class RepairWorkingContext(compact.CompactGraphWorkingContext):
    def view(self):
        view = super().view()
        for identity, projected in view['active_nodes'].items():
            node = self.store.nodes[identity]
            projected.update(id=identity, goal=node['label'], verified=node['verified'], work_state=node['work_state'])
        root_refs = set(self.store.original_obligations)
        view['supported_goals'] = [
            {'node': identity, 'source_requirements': list(node['source_requirements']),
             'claims': [claim_view(c) for c in node.get('verification', {}).get('claims', []) if c.get('verified')]}
            for identity, node in self.store.nodes.items()
            if identity != 'task' and node['verified'] and root_refs.intersection(node['source_requirements'])
        ]
        remaining = self.store.remaining_obligations('task')
        view['finish_readiness']['root_coverage_review_needed'] = remaining['root_coverage_review_needed']
        if remaining['root_coverage_review_needed']:
            view['finish_readiness']['next_step'] = (
                'Verify remaining original root requirements using supported evidence and include coverage_review; '
                'a finish_review does not replace that review.')
        return view


class StructuredMemory(views.StructuredMemory):
    PROTOCOL_VERSION = 'event-belief-graph-v7.2-compact-repair'

    def working_context(self):
        return RepairWorkingContext(self, self.journal.directory/'context_audit', **self.context_options)


class TaskMemoryCapability(views.evidence.TaskMemoryCapability):
    def invoke(self, call, memory):
        result = super().invoke(call, memory)
        if result.ok:
            shown = memory_result_view(result.data)
            if shown is not result.data:
                if 'verification' in result.data:
                    proof = result.data['verification']
                    shown['verification'] = {
                        **fields(proof, 'coverage_review', 'uncovered_requirements'),
                        'claims': [claim_view(c) for c in proof.get('claims', [])],
                    }
                if 'node' in shown:
                    node = memory.nodes[shown['node']['id']]
                    shown['node']['verified'] = node['verified']
                    shown['node']['claims'] = [claim_view(c) for c in node.get('verification', {}).get('claims', [])]
                result.evidence[0] = {'type': 'text', 'text': json.dumps(shown, ensure_ascii=False, separators=(',', ':'))}
        return result


def protocol(*, maximum_primary_requests, context_options=None):
    return SimpleNamespace(
        StructuredMemory=partial(StructuredMemory, maximum_primary_requests=maximum_primary_requests,
                                 context_options=context_options),
        RecordedCapability=views.RecordedCapability, TaskMemoryCapability=TaskMemoryCapability,
        SYSTEM_PROMPT=SYSTEM_PROMPT, MEMORY_PROMPT=MEMORY_PROMPT)
