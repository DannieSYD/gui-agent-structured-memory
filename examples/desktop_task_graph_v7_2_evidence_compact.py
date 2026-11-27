"""Compact Sol-facing context with the same desktop and evidence guards."""
import json
from functools import partial
from types import SimpleNamespace

from examples import desktop_task_graph_v7_2_evidence_views as views
from examples.desktop_graph_v7_compact_context import CompactGraphWorkingContext, memory_result_view


SYSTEM_PROMPT = """You operate an Ubuntu desktop through GUI screenshots and typed gestures.
Use absolute screenshot pixels. Save edited files. Use one function per response.
Use the desktop only. Host files, reference answers, evaluators, external APIs,
shell, Python and document APIs are outside the task interface.
"""

MEMORY_PROMPT = """
First use Task_Memory decompose with original requirements on node task. Quote
the original request using source={kind:"text",record_id:"record_0000",field:"input.text"}.
Keep expectations, scopes and view slots fixed. Use graph.nodes for subgoals
and graph.findings with real image IDs for unexpected content effects. Use
canonical source_requirements such as task/heading. A temporary menu or zoom
change alone needs no repair. If a dialog fails to open, check for side effects.

Every call supplies node and a fresh expect. For document changes choose a
ready leaf and a nonempty write_scope within its scope, or ["*"] if uncertain.
For an edit and new repair finding in one call, choose the repair node.
Use view_navigation=true and omit write_scope for menu and zoom controls,
scrolling or canceling. Writer confirms unchanged content before preserving
proofs for these actions. Keep edits separate. Move, wait, Ctrl+Home/End and
Ctrl+S alone preserve content. For existing spreadsheet tabs use
sheet_navigation=true with a single left click and optional save/move/wait.
Compare the latest result with expect and correct unexpected content effects.

Verify using the displayed full frame ID as evidence_id and the actual pixel
region. Use recall with exact refs and missing_information for missing detail
or old frames. Image recall uses original pixels and padding:0. Use local
requirement_id (for example goal), not the canonical graph reference. For a new
visual target, include binding with requirement_id, source_image_id, region,
external unique anchors, description and coverage_rationale in the verify call.
Use the same frame in binding and claim. Existing targets stay fixed.
Bind pixel-preservation baselines before edits. M covers model visual judgment
with checked geometry/freshness. P covers bounded pixel equality. Global
resource preservation needs suitable independent evidence. A repair needs an
actual corrective edit and fresh evidence.

Reuse existing bindings and supported claims. Verify after the relevant edits
settle, using every required full view. Reassess only stale or missing obligations.
Read the compact view before requesting inspect or recall. Recover needs resolution when
execution uncertainty was resolved. Verify root obligations and include a
coverage_review explaining how they cover the original request.
Finish via Desktop_Action node task, control DONE, with finish_review including
summary, acknowledge_unverified:true and a legal stop_reason. Use complete only
when the checks pass. For an incomplete result acknowledge remaining limits.
Native scoring follows inference independently.
"""


class StructuredMemory(views.StructuredMemory):
    PROTOCOL_VERSION = 'event-belief-graph-v7.2-evidence-compact'

    def working_context(self):
        return CompactGraphWorkingContext(self, self.journal.directory/'context_audit', **self.context_options)


class TaskMemoryCapability(views.evidence.TaskMemoryCapability):
    def invoke(self, call, memory):
        result = super().invoke(call, memory)
        if result.ok:
            shown = memory_result_view(result.data)
            if shown is not result.data:
                result.evidence[0] = {'type': 'text', 'text': json.dumps(shown, ensure_ascii=False, separators=(',', ':'))}
        return result


def protocol(*, maximum_primary_requests, context_options=None):
    factory = partial(StructuredMemory, maximum_primary_requests=maximum_primary_requests,
                      context_options=context_options)
    return SimpleNamespace(StructuredMemory=factory, RecordedCapability=views.RecordedCapability,
                           TaskMemoryCapability=TaskMemoryCapability, disabled_tools={'Zoom_In_Tool'},
                           SYSTEM_PROMPT=SYSTEM_PROMPT, MEMORY_PROMPT=MEMORY_PROMPT)


class ProjectionOnlyMemory(StructuredMemory):
    PROTOCOL_VERSION = 'event-belief-graph-v7.2-evidence-compact-projection'


def projection_only_protocol(*, maximum_primary_requests, context_options=None):
    selected = views.protocol(maximum_primary_requests=maximum_primary_requests,
                              context_options=context_options)
    selected.StructuredMemory = partial(ProjectionOnlyMemory, maximum_primary_requests=maximum_primary_requests,
                                        context_options=context_options)
    selected.TaskMemoryCapability = TaskMemoryCapability
    return selected


PROJECTION_ONLY = SimpleNamespace(StructuredMemory=ProjectionOnlyMemory, protocol=projection_only_protocol)
