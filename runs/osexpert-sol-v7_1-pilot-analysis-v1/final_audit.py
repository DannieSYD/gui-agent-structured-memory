"""Validate completed artifacts without executing a model or desktop action."""
from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path
import statistics
import sys

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
RUN = HERE.parent/'osexpert-sol-v7_1-pilot-v1'
sys.path.insert(0, str(PROJECT/'OpenVLHarness'))
from examples.desktop_openai_budget import usage_cost


def read(path):
    return json.loads(path.read_text())


def lines(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def main():
    summary, progress, ledger = [read(RUN/name) for name in ['summary.json', 'progress.json', 'budget.json']]
    assert progress['state'] == 'finished' and len(summary['tasks']) == 5
    assert len(ledger['attempts']) == 282
    assert all(r['state'] == 'usage_known' for r in ledger['attempts'])
    for row in ledger['attempts']:
        assert usage_cost(row['usage']) == row['pricing']
        assert row['exposure_nanos'] == row['pricing']['cost_upper_nanos']
    assert sum(r['exposure_nanos'] for r in ledger['attempts']) <= ledger['limit_nanos'] <= 100000000000
    manifest = read(RUN/'manifest.json')
    for name, checksum in manifest['source_sha256'].items():
        assert hashlib.sha256((RUN/'source_snapshot'/name).read_bytes()).hexdigest() == checksum
    validation = read(HERE/'validation.json')
    for name, checksum in validation['source_sha256'].items():
        assert hashlib.sha256((PROJECT/name).read_bytes()).hexdigest() == checksum
    assert len(summary['prior_integrity_after']) == 11
    assert all(r['all_unchanged'] for r in summary['prior_integrity_after'])
    response_models, tiers, http = Counter(), Counter(), Counter()
    terminals, costs, seconds, owners = [], [], [], {}
    image_counts, retained_call_counts = [], []
    for row in summary['tasks']:
        directory = RUN/'cases'/row['task']
        assert not row.get('cleanup_errors') and row['terminal_executed']
        trajectory = read(directory/'trajectory.json')['extra_records']['trajectory']['chat_history']
        calls = [c['args'] for t in trajectory for c in t['assistant']['tool_calls']
                 if c.get('args', {}).get('control') in {'DONE', 'FAIL'}]
        terminal = calls[-1]
        assert terminal['node'] == 'task'
        if terminal['control'] == 'DONE':
            assert row['model_verification']['status'] == 'bounded_checks_passed'
        else:
            assert terminal['finish_review']['acknowledge_unverified']
        terminals.append({'task': row['task'], 'control': terminal['control'],
                          'reason': terminal['finish_review']['stop_reason'], 'native_score': row['score'],
                          'artifact_metrics_skipped_by_native_FAIL': terminal['control'] == 'FAIL'})
        api = [x for x in lines(directory/'api_requests.jsonl') if x['event'] == 'api_attempt']
        assert len(api) == row['model_requests'] == row['physical_attempts'] <= 75
        for event in api:
            assert event['status_code'] == 200 and not event.get('error')
            http[str(event['status_code'])] += 1
            seconds.append(event['seconds'])
            wire = gzip.decompress((directory/event['payload_file']).read_bytes())
            assert hashlib.sha256(wire).hexdigest() == event['wire_sha256']
            body = json.loads(wire)
            assert body['model'] == 'gpt-6.1-sol' and body['service_tier'] == 'default'
            assert body['max_output_tokens'] == 4096 and not body['store']
            assert body['reasoning'] == {'effort': 'medium', 'context': 'current_turn'}
            assert body['prompt_cache_options'] == {'ttl': '30m'}
            assert 'previous_response_id' not in body and not body['parallel_tool_calls']
            assert all(t['type'] == 'function' for t in body['tools'])
            image_counts.append(sum(p['type'] == 'input_image' for item in body['input']
                                    for p in item.get('content', []) if isinstance(p, dict)))
            retained_call_counts.append(sum(item.get('type') == 'function_call' for item in body['input']))
            response = json.loads(gzip.decompress((directory/event['response_file']).read_bytes()))
            response_models[response['model']] += 1
            tiers[response['service_tier']] += 1
        events = lines(directory/'memory/events.jsonl')
        owners[row['task']] = dict(Counter(x['node'] for x in events if x['event'] == 'action_intent'))
        costs.append(row['budget_delta']['known_usage_cost_upper_usd'])
    assert max(image_counts) <= 4 and max(retained_call_counts) <= 2
    assert dict(response_models) == {'gpt-6.1-sol': 282} and dict(tiers) == {'default': 282}
    assert abs(sum(costs)-summary['budget']['known_usage_cost_upper_usd']) < 1e-8
    native = Path('/xuanwu-tank/center/dannie/projects/26summer/projects/self-evolving-agents/harness-repro/benchmarks/OSWorld')
    environment = read(HERE/'runtime_environment.json')
    assert all(hashlib.sha256((native/name).read_bytes()).hexdigest() == checksum
               for name, checksum in environment['native_sources_sha256'].items())
    for root in [RUN, HERE]:
        for path in root.rglob('*'):
            if not path.is_file():
                continue
            data = path.read_bytes()
            if path.suffix == '.gz':
                data = gzip.decompress(data)
            # Assemble sentinels so this scanner does not flag its own source.
            assert b'sk'+b'-proj-' not in data and b'sk'+b'-01M5G0' not in data, 'Credential-like data: '+str(path)
    result = {'passed': True, 'physical_attempts': 282, 'http': dict(http),
              'response_models': dict(response_models), 'service_tiers': dict(tiers),
              'cost_usd_from_complete_usage': summary['budget']['known_usage_cost_upper_usd'],
              'wall_seconds': summary['wall_seconds'], 'median_api_seconds': statistics.median(seconds),
              'api_seconds': sum(seconds), 'max_input_images': max(image_counts),
              'max_retained_native_function_calls': max(retained_call_counts),
              'prior_experiment_roots_unchanged': 11, 'native_sources_unchanged_since_environment_snapshot': True,
              'credential_scan_passed': True, 'terminals': terminals, 'action_owners': owners,
              'final_request_terminal_only_schema_live_exercised': False,
              'final_request_terminal_only_schema_offline_tests_passed': True}
    (HERE/'final_validation.json').write_text(json.dumps(result, indent=2))
    print(json.dumps({k: result[k] for k in ['passed', 'physical_attempts', 'cost_usd_from_complete_usage', 'wall_seconds']}))


if __name__ == '__main__':
    main()
