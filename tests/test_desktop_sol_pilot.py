"""Partial and infrastructure failures cannot inflate the pilot success rate."""
from examples.desktop_sol_pilot import inference_status, metrics


def test_unprocessed_and_infrastructure_cases_remain_outside_native_accuracy():
    rows = [{'status': 'completed', 'score': 1},
            {'status': 'turn_budget_exhausted', 'score': 0},
            {'status': 'api_error', 'score': 0},
            {'status': 'setup_or_evaluation_error', 'inference_status': 'api_error', 'score': None}]
    value = metrics(rows)
    assert value['planned'] == 5 and value['unprocessed'] == 1
    assert value['valid_native_tasks'] == 2 and value['passed'] == 1
    assert value['success_rate'] == .5 and value['infrastructure_or_api_errors'] == 2
    assert value['api_error_tasks'] == 2


def test_request_budget_api_retries_and_dollar_budget_are_distinct():
    assert inference_status('Reached max_iterations (75)') == 'turn_budget_exhausted'
    assert inference_status('Experiment budget cannot cover another conservative request reservation') == 'cost_budget_exhausted'
    assert inference_status('OpenAI retries exhausted: overloaded') == 'api_error'
    assert inference_status('OpenAI request rejected without retry: invalid_request_error', 'fatal') == 'api_error'
    assert inference_status(None) == 'completed'
