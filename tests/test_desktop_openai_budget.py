"""Billing bounds are enforced before every physical request, including retries."""
from concurrent.futures import ThreadPoolExecutor

import pytest

from examples.desktop_openai_budget import (
    ATTEMPT_RESERVATION, BudgetExceeded, BudgetLedger, usage_cost)


def test_cache_reads_writes_and_output_are_counted_once():
    cost = usage_cost({'input_tokens': 20000, 'output_tokens': 1000,
        'input_tokens_details': {'cached_tokens': 15000, 'cache_write_tokens': 4000,
            'cache_write_tokens_details': {'ttl_30m_tokens': 4000, 'ttl_12h_tokens': 0}}})
    assert cost['price_exact'] and cost['cost_upper_nanos'] == 23500000


def test_missing_cache_fields_use_conservative_writes_and_not_zero():
    cost = usage_cost({'input_tokens': 20000, 'output_tokens': 1000})
    assert not cost['price_exact'] and cost['cost_upper_nanos'] == 60000000
    maximum = usage_cost({'input_tokens': 1050000, 'output_tokens': 4096})
    assert maximum['cost_upper_nanos'] == 5311440000 < ATTEMPT_RESERVATION


def test_retry_after_unknown_usage_requires_another_full_reservation(tmp_path):
    ledger = BudgetLedger(tmp_path/'budget.json', limit_usd=10)
    identity = ledger.reserve(task='fixture', request=1, attempt=1)
    ledger.settle(identity, error='timeout')
    with pytest.raises(BudgetExceeded):
        ledger.reserve(task='fixture', request=1, attempt=2)
    report = ledger.summary()
    assert report['unknown_usage_attempts'] == 1
    assert report['cost_exposure_upper_usd'] == 5.4
    assert report['known_usage_cost_upper_usd'] == 0


def test_known_usage_releases_unused_reservation_but_lost_process_does_not(tmp_path):
    path = tmp_path/'budget.json'
    ledger = BudgetLedger(path, limit_usd=10)
    first = ledger.reserve()
    ledger.settle(first, usage={'input_tokens': 20000, 'output_tokens': 1000})
    ledger.reserve()
    restored = BudgetLedger(path, limit_usd=10)
    assert restored.summary()['inflight_reservations'] == 1
    with pytest.raises(BudgetExceeded):
        restored.reserve()


def test_concurrent_workers_cannot_both_spend_the_same_capacity(tmp_path):
    ledger = BudgetLedger(tmp_path/'budget.json', limit_usd=10)
    def attempt(i):
        try:
            return ledger.reserve(worker=i)
        except BudgetExceeded:
            return None
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(attempt, range(2)))
    assert sum(x is not None for x in results) == 1
    assert ledger.summary()['cost_exposure_upper_usd'] <= 10


def test_invalid_partitions_and_accounting_override_fail_closed(tmp_path):
    with pytest.raises(ValueError):
        usage_cost({'input_tokens': 10, 'output_tokens': 0,
            'input_tokens_details': {'cached_tokens': 11}})
    ledger = BudgetLedger(tmp_path/'budget.json')
    with pytest.raises(ValueError):
        ledger.reserve(exposure_nanos=0)
    assert ledger.summary()['physical_attempts'] == 0
