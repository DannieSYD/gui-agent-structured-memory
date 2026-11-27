"""Synthetic clock/transport checks; no sleeps or HTTP requests."""
from types import SimpleNamespace

from examples.desktop_quota_queue import QuotaWindowPacer, QuotaAwareTurnTransport
from examples.desktop_parallel_recovery import TurnLimitedTransport


class Clock:
    def __init__(self): self.now = 0
    def monotonic(self): return self.now
    def sleep(self, seconds): self.now += seconds


def test_small_retry_after_does_not_create_repeated_subwindow_retries():
    clock, events = Clock(), []
    pacer = QuotaWindowPacer(clock=clock, jitter=lambda: 0, event_sink=events.append)
    assert pacer.wait() == 120
    for delay in (65, 130, 260, 300):
        pacer.cool_down(2)
        assert pacer.wait() == delay
    assert [x['effective_seconds'] for x in events] == [65, 130, 260, 300]
    pacer.note_success(); pacer.cool_down(2)
    assert pacer.wait() == 65


def test_long_server_cooldown_is_never_shortened_by_the_local_cap():
    clock = Clock(); pacer = QuotaWindowPacer(clock=clock, jitter=lambda: 0, initial_cooldown=0)
    pacer.wait(); pacer.cool_down(900)
    assert pacer.wait() == 900
    pacer.cool_down(3, reason='transient_error')
    assert pacer.wait() == 60


def test_success_hook_does_not_add_or_hide_model_requests(monkeypatch):
    events = []
    monkeypatch.setattr(TurnLimitedTransport, '__call__', lambda self, payload: events.append(payload) or {'ok': True})
    transport = object.__new__(QuotaAwareTurnTransport)
    transport.pacer = SimpleNamespace(note_success=lambda: events.append('success'))
    assert transport({'messages': []}) == {'ok': True}
    assert events == [{'messages': []}, 'success']
