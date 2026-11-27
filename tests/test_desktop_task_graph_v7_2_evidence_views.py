"""Writer observation must preserve a repair only for unchanged document state."""
import pytest

from examples.desktop_task_graph_v7_2_evidence_views import protocol
from examples.desktop_task_graph_v7_2_compact_calc import protocol as calc_protocol
from openvlharness.contracts import VirtualCall
from test_desktop_task_graph import ANCHOR, Counter, GOAL, REGION, claim, scene, url
from test_desktop_task_graph_v7 import desktop, edit, requirements
from test_desktop_task_graph_v7_2_evidence import memory_call, present


@pytest.mark.parametrize(('guest_output', 'keeps_proof'), [
    ('OPENVL_WRITER_VIEW_UNCHANGED\n', True),
    ('OPENVL_WRITER_DOCUMENT_CHANGED\n', False),
    ('', False),
])
@pytest.mark.parametrize(('selected_protocol', 'prefix'), [(protocol, 'OPENVL_WRITER'), (calc_protocol, 'OPENVL_DOCUMENT')])
@pytest.mark.parametrize('explicit_view', [True, False])
def test_menu_keeps_repair_only_if_writer_is_unchanged(tmp_path, guest_output, keeps_proof, selected_protocol, prefix, explicit_view):
    keeps_proof = keeps_proof and (explicit_view or selected_protocol is calc_protocol)
    selected = selected_protocol(maximum_primary_requests=75, context_options={'counter': Counter()})
    memory = selected.StructuredMemory(tmp_path/'memory')
    task_memory = selected.TaskMemoryCapability()
    env, old = desktop(memory, tmp_path/'desktop')
    capability = selected.RecordedCapability(old.inner)
    step = env.step

    class Controller:
        def execute_python_command(self, command):
            return {'returncode': 0, 'output': guest_output.replace('OPENVL_WRITER', prefix) if 'private:stream' in command else ''}

    controller = Controller()
    env.controller = controller

    def guest_step(command, *, pause):
        env.controller.execute_python_command(command)
        return step(command, pause=pause)

    env.step = guest_step
    try:
        memory.start([{'type': 'text', 'value': GOAL}, {'type': 'image', 'value': url(scene('orange'))}])
        assert memory_call(task_memory, memory, 'decompose', nodes=requirements()).ok
        present(memory, 1)
        initial = list(memory.image_versions)[-1]
        finding = {'id': 'repair', 'parent': 'task', 'goal': 'Restore the original indicator appearance',
                   'source_requirements': ['task/r'], 'scope': ['indicator'], 'image_ids': [initial],
                   'summary': 'A prior attempt left the indicator in the wrong state'}
        assert edit(capability, memory, node='repair', graph={'findings': [finding]},
                    steps=[{'op': 'type', 'text': 'blue'}]).ok
        present(memory, 2)
        current = list(memory.image_versions)[-1]
        binding = {'requirement_id': 'goal', 'source_image_id': current, 'region': REGION,
                   'anchors': [ANCHOR], 'description': 'Full original indicator',
                   'coverage_rationale': 'Covers the entire original visual target'}
        result = memory_call(task_memory, memory, 'verify', node='repair',
                             claims=[claim(current, 'goal', REGION)], binding=binding)
        assert result.ok and memory.nodes['repair']['verified']
        versions = memory.resource_versions.copy()
        resolution = memory.nodes['repair']['resolved_by']

        mode = {'view_navigation': True} if explicit_view else {'write_scope': ['indicator']}
        menu = VirtualCall('view', 'Desktop_Action', {'node': 'task', **mode,
                           'expect': 'Inspect the menu', 'steps': [{'op': 'click', 'x': 35, 'y': 45}]})
        assert capability.invoke(menu, memory).ok
        assert env.controller is controller
        assert memory.nodes['repair']['verified'] is keeps_proof
        if keeps_proof:
            assert memory.resource_versions == versions
            assert memory.nodes['repair']['resolved_by'] == resolution
        else:
            assert memory.resource_versions != versions
            assert memory.nodes['repair']['resolved_by'] is None

        present(memory, 3)
        assert edit(capability, memory, node='task').ok is keeps_proof
        assert len(env.commands) == (3 if keeps_proof else 2)
    finally:
        memory.close()
