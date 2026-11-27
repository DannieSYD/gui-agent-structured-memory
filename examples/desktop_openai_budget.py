"""Process-safe, pre-request cost reservations for a capped OpenAI pilot.

Only Standard GPT-6.1 Sol, local desktop tools and a 4096 output limit are allowed.
Reserve the entire documented context window at the maximum long-context,
30-minute write rate before EACH physical attempt. Unknown usage is never zero.
"""
from contextlib import contextmanager
from decimal import Decimal
import fcntl
import json
import os
from pathlib import Path
import time


NANOS = 1_000_000_000
ATTEMPT_RESERVATION = 5_400_000_000
MODEL = 'gpt-6.1-sol'
MAX_CONTEXT = 1_050_000
MAX_OUTPUT = 4096


class BudgetExceeded(RuntimeError):
    pass


def usage_cost(usage):
    """Return a usage-derived upper bound and whether its price is fully known."""
    a, b = usage['input_tokens'], usage['output_tokens']
    if type(a) is not int or type(b) is not int or not 0 <= a <= MAX_CONTEXT or not 0 <= b <= MAX_OUTPUT:
        raise ValueError('Usage exceeds the documented request bounds')
    details = usage.get('input_tokens_details') or {}
    cached = details.get('cached_tokens')
    exact = type(cached) is int
    cached = cached if exact else 0
    writes = details.get('cache_write_tokens')
    split = details.get('cache_write_tokens_details')
    if type(writes) is int and isinstance(split, dict):
        short, long = split.get('ttl_30m_tokens', 0), split.get('ttl_12h_tokens', 0)
        if any(type(n) is not int or n < 0 for n in (cached, writes, short, long)) or short+long != writes:
            raise ValueError('Invalid cache write accounting')
    else:
        # This pilot explicitly requests 30m. Missing write fields do not imply
        # no writes: conservatively price every non-cached input as a write.
        exact = False
        short, long = a-cached, 0
    ordinary = a-cached-short-long
    if min(cached, short, long, ordinary) < 0:
        raise ValueError('Overlapping input token partitions')
    input_scale = 2 if a > 272000 else 1
    output_rate = 15000 if a > 272000 else 10000
    cost = (ordinary*2000+cached*100+short*2500+long*5000)*input_scale+b*output_rate
    if cost > ATTEMPT_RESERVATION:
        raise ValueError('Usage cost exceeds the conservative physical-attempt reservation')
    return {'cost_upper_nanos': cost, 'price_exact': exact,
            'input_tokens': a, 'output_tokens': b, 'cached_tokens': cached,
            'ordinary_tokens': ordinary, 'write_30m_tokens': short, 'write_12h_tokens': long}


class BudgetLedger:
    def __init__(self, path, *, limit_usd=100):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock_path = self.path.with_suffix('.lock')
        self.limit = int(Decimal(str(limit_usd))*NANOS)
        if self.limit <= 0:
            raise ValueError('Budget must be positive')
        with self._locked() as data:
            if not data:
                data.update(format=1, limit_nanos=self.limit, model=MODEL, attempts=[])
            if data['limit_nanos'] != self.limit or data['model'] != MODEL:
                raise ValueError('Existing ledger belongs to a different budget/model')

    @contextmanager
    def _locked(self, *, write=True):
        with self.lock_path.open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            data = json.loads(self.path.read_text()) if self.path.exists() else {}
            yield data
            if write:
                temporary = self.path.with_suffix('.tmp')
                with temporary.open('w') as stream:
                    json.dump(data, stream, indent=2)
                    stream.flush()
                    os.fsync(stream.fileno())
                temporary.replace(self.path)

    def reserve(self, **metadata):
        if set(metadata) & {'id', 'state', 'exposure_nanos', 'reserved_at'}:
            raise ValueError('Reservation accounting fields cannot be supplied as metadata')
        with self._locked() as data:
            exposure = sum(x['exposure_nanos'] for x in data['attempts'])
            if exposure+ATTEMPT_RESERVATION > self.limit:
                raise BudgetExceeded('Experiment budget cannot cover another conservative request reservation')
            identity = len(data['attempts'])+1
            data['attempts'].append({'id': identity, 'state': 'reserved', 'reserved_at': time.time(),
                                    'exposure_nanos': ATTEMPT_RESERVATION, **metadata})
            return identity

    def settle(self, identity, *, usage=None, status=None, error=None):
        priced = usage_cost(usage) if isinstance(usage, dict) else None
        with self._locked() as data:
            row = next(x for x in data['attempts'] if x['id'] == identity)
            if row['state'] != 'reserved':
                raise ValueError('A physical request can only be settled once')
            row.update(state='usage_known' if priced else 'usage_unknown', status=status, error=error,
                       settled_at=time.time(), usage=usage, pricing=priced,
                       exposure_nanos=priced['cost_upper_nanos'] if priced else ATTEMPT_RESERVATION)

    def summary(self, *, task=None):
        with self._locked(write=False) as data:
            rows = data['attempts'] if task is None else [r for r in data['attempts'] if r.get('task') == task]
            known = [r for r in rows if r['state'] == 'usage_known']
            exposure = sum(r['exposure_nanos'] for r in rows)
            return {'limit_usd': self.limit/NANOS, 'physical_attempts': len(rows),
                    'known_usage_cost_upper_usd': sum(r['exposure_nanos'] for r in known)/NANOS,
                    'exact_priced_attempts': sum(r['pricing']['price_exact'] for r in known),
                    'unknown_usage_attempts': sum(r['state'] == 'usage_unknown' for r in rows),
                    'inflight_reservations': sum(r['state'] == 'reserved' for r in rows),
                    'cost_exposure_upper_usd': exposure/NANOS,
                    'unreserved_remaining_usd': (self.limit-exposure)/NANOS,
                    'input_tokens_known': sum(r['usage']['input_tokens'] for r in known),
                    'output_tokens_known': sum(r['usage']['output_tokens'] for r in known),
                    'pricing_note': 'Default Standard, explicit 30m caching; missing cache writes are conservatively priced. Unknown usage retains a full-context reservation.'}
