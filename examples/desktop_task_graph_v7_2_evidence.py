"""Verify already presented desktop pixels without a separate recall round."""
import base64
import copy
from functools import partial
import hashlib
import io
from types import SimpleNamespace

from PIL import Image

from examples import desktop_task_graph_v7_2_nav as navigation
from examples.desktop_actions import ArgumentError


SYSTEM_PROMPT = navigation.SYSTEM_PROMPT
MEMORY_PROMPT = navigation.MEMORY_PROMPT.replace(
    'Use actual returned evidence_id values.',
    'For the full desktop screenshot presented in this turn, use its displayed image ID as evidence_id. '
    'For other observations use the evidence_id returned by recall.'
) + """

Review the current screenshot before requesting a crop. If it already covers
the fixed target and shows enough detail, verify directly with its displayed
image ID and the actual pixel region. Use recall for details absent from the
current view. For a new visual target, verify can include one binding object
with requirement_id, source_image_id, region, anchors, description and
coverage_rationale. Use the same screenshot for the claim and binding. An
existing target stays fixed. Pixel-preservation baselines are bound separately
before editing. recover requires resolution describing how execution uncertainty
was resolved. Normal evidence checks use verify.
Zooming and menu navigation are inspection steps. Record a repair branch when
a command causes an unexpected change to task content. If the expected UI does
not open, inspect the result for side effects before trying another route.
A temporary viewport change alone does not require a repair proof.
"""


class StructuredMemory(navigation.StructuredMemory):
    PROTOCOL_VERSION = 'event-belief-graph-v7.2-evidence'

    def mark_input(self, number, image_ids, pending_records, receipt=None):
        current = receipt.get('current_image_id') if receipt else None

        def operation(memory):
            super(StructuredMemory, memory).mark_input(number, image_ids, pending_records, receipt)
            if current in image_ids:
                memory.register_presented_frame(current, number)

        return self._run('input_presented', {'request': number}, operation)

    def register_presented_frame(self, image_id, request):
        meta = self.image_versions.get(image_id)
        if (not meta or meta['root_image_id'] != image_id or meta['origin'] not in {'initial', 'Desktop_Action'}
                or image_id in self.evidence):
            return
        data = self.state.images.registry[image_id]['data_url']
        raw = base64.b64decode(data.split(',', 1)[1], validate=True)
        with Image.open(io.BytesIO(raw)) as screenshot:
            width, height = screenshot.size
        self.evidence[image_id] = {
            **copy.deepcopy(meta), 'id': image_id, 'kind': 'image', 'image_id': image_id,
            'region': [0, 0, width, height], 'region_coordinate_system': 'root screenshot pixels',
            'sha256': hashlib.sha256(raw).hexdigest(),
            'evidence_source': 'presented_full_frame', 'presented_at_request': request,
        }
        self.event('full_frame_evidence_presented', image_id=image_id, request=request)


class TaskMemoryCapability(navigation.TaskMemoryCapability):
    def public_schema(self):
        schema = super().public_schema()
        function = schema['function']
        function['description'] += (
            ' Use the presented full screenshot ID as evidence_id. '
            'verify accepts a binding for a new visual target. bind_target needs anchors, description '
            'and coverage_rationale. recover needs a resolution.'
        )
        parameters = function['parameters']
        properties = parameters['properties']
        fields = ('requirement_id', 'source_image_id', 'region', 'anchors', 'description', 'coverage_rationale')
        properties['binding'] = {
            'type': 'object', 'description': 'An initial visual target to bind in the same verify call.',
            'properties': {k: copy.deepcopy(properties[k]) for k in (*fields, 'view_id')},
            'required': list(fields), 'additionalProperties': False,
        }
        parameters['allOf'].append({
            'if': {'required': ['binding']}, 'then': {'properties': {'op': {'const': 'verify'}}},
        })
        return schema

    def legacy_arguments(self, memory, arguments, node):
        legacy = super().legacy_arguments(memory, arguments, node)
        binding = legacy.pop('binding', None)
        if binding is None:
            return legacy
        identity = binding['requirement_id']
        view_id = binding.get('view_id', 'main')
        source = binding['source_image_id']
        requirement = memory.original_obligations.get(f'{node}/{identity}')
        if not requirement or requirement['verification_mode'] != 'visual':
            raise ArgumentError('binding.requirement_id', 'inline binding requires an existing visual requirement')
        evidence = memory.evidence.get(source, {})
        if evidence.get('evidence_source') != 'presented_full_frame':
            raise ArgumentError('binding.source_image_id', 'use an already presented full desktop frame')
        if not memory.evidence_current(evidence, requirement['scope']):
            raise ArgumentError('binding.source_image_id', 'use a frame captured after relevant changes')
        if not any(claim['requirement_id'] == identity and any(
                link['evidence_id'] == source and link.get('view_id', 'main') == view_id
                for link in claim['evidence']) for claim in arguments['claims']):
            raise ArgumentError('binding', 'the matching visual claim must cite the same frame and view')
        memory.bind_target(node, **binding)
        return legacy


def protocol(*, maximum_primary_requests, context_options=None):
    factory = partial(StructuredMemory, maximum_primary_requests=maximum_primary_requests,
                      context_options=context_options)
    return SimpleNamespace(StructuredMemory=factory, RecordedCapability=navigation.RecordedCapability,
                           TaskMemoryCapability=TaskMemoryCapability,
                           SYSTEM_PROMPT=SYSTEM_PROMPT, MEMORY_PROMPT=MEMORY_PROMPT)
