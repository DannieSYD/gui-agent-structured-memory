"""Project-wide pacing for one desktop batch, with server-directed cooldowns."""
from email.utils import parsedate_to_datetime
import json
import random
import time

import requests

from examples.osworld import MeasuredTransport
from openvlharness.services.http import raise_for_status_with_detail


class RateLimitCircuitOpen(RuntimeError):
    """Stop the batch rather than spend every task on an unavailable project."""


def retry_after_seconds(value, *, now=None):
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except (ValueError, TypeError):
        try:
            return max(0.0, parsedate_to_datetime(str(value)).timestamp() - (time.time() if now is None else now))
        except (ValueError, TypeError, OverflowError):
            return None


def response_rate_headers(response):
    return {key.lower(): value for key, value in response.headers.items()
            if any(word in key.lower() for word in ("ratelimit", "rate-limit", "quota"))
            or key.lower() in {"retry-after", "x-request-id", "request-id", "date"}}


class ProjectPacer:
    """Share minimum start spacing and cooldowns across tasks and retries.

    This controls the batch's own traffic, not other users of the remote project.
    No unobserved remote RPM/TPM quota is invented.
    """
    def __init__(self, min_interval=20, *, clock=time):
        self.min_interval = min_interval
        self.clock = clock
        self.last_start = None
        self.cooldown_until = 0.0
        self.cooldown_reason = None
        self.total_wait_seconds = 0.0

    def wait(self, deadline=None):
        now = self.clock.monotonic()
        spacing = self.last_start + self.min_interval if self.last_start is not None else now
        target = max(spacing, self.cooldown_until)
        wait = max(0.0, target - now)
        if deadline is not None and target >= deadline:
            if self.cooldown_until >= deadline and self.cooldown_reason == "rate_limit":
                raise RateLimitCircuitOpen("RATE_LIMIT_CIRCUIT_OPEN: project cooldown cannot fit remaining rollout budget")
            raise RuntimeError("Task rollout time budget exhausted during project pacing")
        before = self.clock.monotonic()
        if wait:
            self.clock.sleep(wait)
        elapsed = self.clock.monotonic() - before
        self.total_wait_seconds += elapsed
        self.last_start = self.clock.monotonic()
        return elapsed

    def cool_down(self, seconds, reason="rate_limit"):
        until = self.clock.monotonic() + seconds
        if until > self.cooldown_until:
            self.cooldown_until = until
            self.cooldown_reason = reason


class PacedTransport(MeasuredTransport):
    """Record every attempt; retry 429 after Retry-After, never in a tight loop."""
    def __init__(self, adapter, output_dir, deadline=None, *, pacer):
        super().__init__(adapter, output_dir, deadline)
        self.pacer = pacer
        self.client_wait_seconds = 0.0
        self.rate_limits = 0

    def __call__(self, payload):
        self.requests += 1
        request_id = self.requests
        started = time.monotonic()
        attempt_count = 0
        headers = {"Content-Type": "application/json"}
        if self.adapter.key:
            headers["Authorization"] = "Bearer " + self.adapter.key
        try:
            for index in range(self.adapter.retry + 1):
                remaining = self.deadline - time.monotonic() if self.deadline is not None else self.adapter.timeout
                if remaining <= 0:
                    raise RuntimeError("Task rollout time budget exhausted")
                waited = self.pacer.wait(self.deadline)
                self.client_wait_seconds += waited
                if waited > 0.001:
                    self.log({"event": "project_pacing", "request": request_id, "seconds": round(waited, 4)})
                remaining = self.deadline - time.monotonic() if self.deadline is not None else self.adapter.timeout
                if remaining <= 0:
                    raise RuntimeError("Task rollout time budget exhausted")
                attempt_count += 1
                self.attempts += 1
                before = time.monotonic()
                event = {"event": "api_attempt", "request": request_id, "attempt": attempt_count,
                         "started_at_epoch": time.time()}
                retry_delay = None
                rate_limited = False
                response = None
                body = None
                failure = None
                try:
                    response = requests.post(self.adapter.endpoint, json=payload, headers=headers,
                                             timeout=min(self.adapter.timeout, remaining))
                    event.update(status_code=response.status_code, rate_headers=response_rate_headers(response))
                    if response.status_code == 429:
                        self.rate_limits += 1
                        rate_limited = True
                        server_delay = retry_after_seconds(response.headers.get("Retry-After"))
                        retry_delay = (server_delay if server_delay is not None else 65) + random.uniform(0.1, 1.0)
                        event["retry_after_seconds"] = server_delay
                        event["cooldown_seconds"] = retry_delay
                    raise_for_status_with_detail(response, prefix="Model request failed")
                    body = response.json()
                    choices = body.get("choices") if isinstance(body, dict) else None
                    if (not isinstance(choices, list) or not choices or not isinstance(choices[0], dict)
                            or not isinstance(choices[0].get("message"), dict)):
                        raise ValueError("Invalid chat response payload: missing choices/message")
                except Exception as exc:
                    failure = exc
                    status = getattr(exc, "status_code", None)
                    transient = (status in {408, 429, 500, 502, 503, 504} if status is not None else
                                 isinstance(exc, (requests.Timeout, requests.ConnectionError, ValueError)))
                    event["error"] = str(exc).replace(self.adapter.key, "[REDACTED]") if self.adapter.key else str(exc)
                    if not transient:
                        raise
                    if retry_delay is None:
                        retry_delay = min(30, 2 ** (index + 1) * random.uniform(1, 2))
                finally:
                    elapsed = time.monotonic() - before
                    self.http_seconds += elapsed
                    event["seconds"] = round(elapsed, 4)
                    self.log(event)
                    if event.get("error"):
                        print(json.dumps(event), flush=True)
                if failure is None:
                    first = body["choices"][0]
                    message = first["message"]
                    self.log({"event": "model_response", "request": request_id,
                              "finish_reason": first.get("finish_reason"),
                              "content_characters": len(message.get("content") or ""),
                              "tool_calls": len(message.get("tool_calls") or []), "usage": body.get("usage")})
                    return body
                if retry_delay is not None:
                    self.pacer.cool_down(retry_delay, reason="rate_limit" if rate_limited else "transient_error")
                if index == self.adapter.retry:
                    if rate_limited:
                        raise RateLimitCircuitOpen(f"RATE_LIMIT_CIRCUIT_OPEN: 429 persisted after {self.adapter.retry} additional retries; " + event["error"]) from failure
                    if isinstance(failure, ValueError):
                        raise RuntimeError(str(failure)) from failure
                    raise failure
        finally:
            elapsed = time.monotonic() - started
            self.seconds += elapsed
            event = {"event": "model_request", "request": request_id, "attempts": attempt_count,
                     "seconds": round(elapsed, 4)}
            self.log(event)
            print(json.dumps(event), flush=True)

    def summary(self):
        return {**super().summary(), "client_wait_seconds": round(self.client_wait_seconds, 4),
                "http429": self.rate_limits,
                "non_http_time_includes": "project pacing, retry backoff and minor client overhead"}
