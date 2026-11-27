"""Conservative single-client RPM queue; does not control other project users."""
import random
import time

from examples.desktop_parallel_recovery import TurnLimitedTransport
from examples.desktop_rate_limit import ProjectPacer


class QuotaWindowPacer(ProjectPacer):
    def __init__(self, min_interval=60, *, clock=time, jitter=None, event_sink=None,
                 window_seconds=65, max_backoff=300, initial_cooldown=120):
        super().__init__(min_interval, clock=clock)
        self.window_seconds = window_seconds
        self.max_backoff = max_backoff
        self.consecutive_rate_limits = 0
        self.jitter = jitter or (lambda: random.uniform(1, 5))
        self.event_sink = event_sink or (lambda event: None)
        if initial_cooldown:
            super().cool_down(initial_cooldown, reason='initial_quota_cooldown')

    def cool_down(self, seconds, reason='rate_limit'):
        if reason == 'rate_limit':
            self.consecutive_rate_limits += 1
            policy_delay = min(self.max_backoff, self.window_seconds * 2 ** (self.consecutive_rate_limits - 1))
            effective = max(seconds, policy_delay + self.jitter())
            self.event_sink({'event': 'conservative_RPM_cooldown', 'transport_requested_seconds': seconds,
                'effective_seconds': effective, 'consecutive_rate_limits': self.consecutive_rate_limits,
                'remote_project_limit_known': False})
            return super().cool_down(effective, reason=reason)
        return super().cool_down(seconds, reason=reason)

    def note_success(self):
        self.consecutive_rate_limits = 0


class QuotaAwareTurnTransport(TurnLimitedTransport):
    def __call__(self, payload):
        result = super().__call__(payload)
        self.pacer.note_success()
        return result
