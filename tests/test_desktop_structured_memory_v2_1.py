import copy

from examples.desktop_structured_memory_v2_1 import StructuredMemory, TaskMemoryCapability
from openvlharness.contracts import VirtualCall


def test_generic_exact_quote_feedback_repairs_offsets_without_changing_goal_facts(tmp_path):
    memory = StructuredMemory(tmp_path)
    memory.start([{'type': 'text', 'value': 'Prefix: activate the indicator; retain the caption.'}])
    requirement = {'id': 'result', 'kind': 'outcome', 'source': {'kind': 'text', 'record_id': 'record_0000',
        'field': 'input.text', 'start': 1, 'end': 8}, 'quote': 'activate the indicator',
        'expectation': 'The indicator is active', 'scope': ['indicator']}
    args = {'op': 'decompose', 'nodes': [{'id': 'work', 'requirements': [requirement]}]}
    before = copy.deepcopy(memory.nodes)
    result = TaskMemoryCapability().invoke(VirtualCall('bad-range', 'Task_Memory', args), memory)
    assert not result.ok and memory.nodes == before
    assert '[[8, 30]]' in result.error['message'] and 'omit optional start/end' in result.error['message']
    requirement['source'].pop('start'); requirement['source'].pop('end')
    result = TaskMemoryCapability().invoke(VirtualCall('corrected-range', 'Task_Memory', args), memory)
    assert result.ok and not memory.nodes['work']['verified']
