from copy import deepcopy

import pytest

from examples.desktop_sol_computer import ComputerAdapter, action_command, run_computer
from examples.desktop_memory_eval import write
from examples.desktop_sol_full_eval import case_path, results, resume_cases


def test_native_continuation_replays_actions_and_screenshot():
    action = {'type': 'click', 'x': 20, 'y': 30, 'button': 'left'}
    call = {'id': 'cu_1', 'type': 'computer_call', 'call_id': 'call_1', 'actions': [action]}
    captured = {'type': 'computer_screenshot', 'image_url': 'data:image/png;base64,Yg==',
                'detail': 'original'}

    class Transport:
        max_requests = 2

        def __init__(self):
            self.inputs = []

        def __call__(self, items):
            self.inputs.append(deepcopy(items))
            if len(self.inputs) == 1:
                return {'id': 'resp_1', 'status': 'completed', 'output': [call]}
            return {'id': 'resp_2', 'status': 'completed', 'output': [
                {'type': 'message', 'content': [{'type': 'output_text', 'text': 'Saved.'}]}]}

    class Desktop:
        def execute(self, issued, screenshot):
            assert issued == call and screenshot == b'a'
            return b'b', captured

    transport = Transport()
    result = run_computer(transport, Desktop(), 'Save the file.', b'a')
    assert result['prediction'] == 'Saved.'
    assert result['extra_records']['trajectory']['error'] is None
    payload = ComputerAdapter('test-key').native_payload(transport.inputs[-1])
    assert payload['tools'] == [{'type': 'computer'}]
    assert payload['store'] is False
    assert payload['input'][-2:] == [call, {
        'type': 'computer_call_output', 'call_id': 'call_1', 'output': captured}]


def test_native_scroll_and_geometry():
    scroll = {'type': 'scroll', 'x': 30, 'y': 40, 'scroll_x': 0, 'scroll_y': 460}
    assert 'pyautogui.scroll(-5)' in action_command(scroll, (200, 100))
    with pytest.raises(ValueError, match='outside'):
        action_command(scroll, (200, 40))


def test_native_key_aliases_match_observed_api_actions():
    action = {'type': 'keypress', 'keys': ['Control_L', 'slash']}
    assert "pyautogui.hotkey('ctrl', '/')" in action_command(action, (200, 100))
    action = {'type': 'click', 'button': 'wheel', 'x': 10, 'y': 20}
    assert "button='middle'" in action_command(action, (200, 100))


def test_native_pair_comparison_excludes_missing_and_broken_graders():
    rows = []
    for arm, score in [('bare-sol', 0), ('v7.2', 1)]:
        for name in ['gimp/gimp_T2', 'gimp/gimp_T3']:
            rows.append({'arm': arm, 'task': name, 'score': score, 'status': 'completed'})
        rows.append({'arm': arm, 'task': 'gimp/gimp_T6', 'score': None, 'compatibility_score': score,
                     'status': 'completed'})
    report = results(rows, 30)
    assert report['paired']['valid_native_pairs'] == 1
    assert report['paired']['v7_2_new_passes'] == ['gimp/gimp_T2']
    assert report['arms']['v7.2']['compatibility']['gimp/gimp_T6']['score'] == 1

def test_resume_preserves_completed_case_and_driver_failure_audit(tmp_path):
    name = 'gimp/gimp_T2'
    failed = case_path(tmp_path, 'bare-sol', name)
    completed = case_path(tmp_path, 'v7.2', name)
    write(failed/'summary.json', {'task': name, 'status': 'inference_error'})
    write(completed/'summary.json', {'task': name, 'status': 'completed', 'score': 1})
    (failed/'api_requests.jsonl').write_text('original attempt')

    rows = resume_cases(tmp_path, [name])

    assert rows == [{'task': name, 'status': 'completed', 'score': 1, 'arm': 'v7.2'}]
    assert (completed/'summary.json').exists()
    assert not failed.exists()
    assert (tmp_path/'initial_attempts'/'bare-sol'/name/'api_requests.jsonl').read_text() == 'original attempt'


def test_native_unicode_text_is_pasted_as_a_literal():
    import ast

    text = "Test — it’s literal.\\n'; echo test"
    command = action_command({'type': 'type', 'text': text}, (200, 100))
    clipboard = next(statement.value for statement in ast.parse(command).body
                     if isinstance(statement, ast.Expr) and statement.value.func.attr == 'set_text')
    assert ast.literal_eval(clipboard.args[0]) == text
    assert "pyautogui.hotkey('ctrl', 'v')" in command
