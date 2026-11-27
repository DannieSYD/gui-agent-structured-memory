"""Writer find/replace navigation keeps only independently unchanged proofs."""
import pytest

from examples.desktop_task_graph_v7_2_compact_writer import protocol
from openvlharness.contracts import VirtualCall
from test_desktop_task_graph import ANCHOR, Counter, GOAL, REGION, claim, scene, url
from test_desktop_task_graph_v7 import desktop, edit, requirements
from test_desktop_task_graph_v7_2_evidence import memory_call, present


@pytest.mark.parametrize(('guest_output', 'keeps_proof'), [
    ('OPENVL_DOCUMENT_VIEW_UNCHANGED\n', True),
    ('OPENVL_DOCUMENT_DOCUMENT_CHANGED\n', False),
    ('', False),
])
def test_search_shortcuts_are_checked_and_edit_cannot_use_navigation(tmp_path, guest_output, keeps_proof):
    selected = protocol(maximum_primary_requests=75, context_options={'counter': Counter()})
    memory = selected.StructuredMemory(tmp_path/'memory')
    env, old = desktop(memory, tmp_path/'desktop')
    capability = selected.RecordedCapability(old.inner)
    step = env.step

    class Controller:
        def execute_python_command(self, command):
            return {'returncode': 0, 'output': guest_output if 'private:stream' in command else ''}

    controller = env.controller = Controller()

    def guest_step(command, *, pause):
        env.controller.execute_python_command(command)
        return step(command, pause=pause)

    env.step = guest_step
    try:
        memory.start([{'type': 'text', 'value': GOAL}, {'type': 'image', 'value': url(scene('orange'))}])
        task_memory = selected.TaskMemoryCapability()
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
        assert memory_call(task_memory, memory, 'verify', node='repair',
                           claims=[claim(current, 'goal', REGION)], binding=binding).ok
        assert memory.nodes['repair']['verified']
        versions = memory.resource_versions.copy()

        args = {'node': 'task', 'view_navigation': True, 'expect': 'Find and Replace opens',
                'steps': [{'op': 'hotkey', 'keys': ['ctrl', 'a']},
                          {'op': 'hotkey', 'keys': ['ctrl', 'h']}]}
        unsafe = {**args, 'steps': [*args['steps'], {'op': 'type', 'text': 'replacement'}]}
        assert not capability.invoke(VirtualCall('bad', 'Desktop_Action', unsafe), memory).ok
        assert len(env.commands) == 1

        assert capability.invoke(VirtualCall('view', 'Desktop_Action', args), memory).ok
        assert len(env.commands) == 2
        assert env.controller is controller
        assert memory.nodes['repair']['verified'] is keeps_proof
        assert (memory.resource_versions == versions) is keeps_proof
    finally:
        memory.close()
