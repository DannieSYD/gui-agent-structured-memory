"""Choose a paired observation for fusion using channel reads or capture provenance."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Generic, Literal, TypeVar


Observation = TypeVar("Observation")
Policy = Literal["default", "always", "on_disagreement", "on_capture_mismatch"]
Reading = Mapping[str, str | None]
MAX_CAPTURE_SKEW_NS = 250_000_000


@dataclass(frozen=True)
class CaptureStamp:
    """Completion time on a shared monotonic clock and version on a shared action sequence."""

    captured_ns: int
    source_version: int


@dataclass(frozen=True)
class CapturePair:
    pixels: CaptureStamp
    structure: CaptureStamp

    @property
    def skew_ns(self) -> int:
        return abs(self.pixels.captured_ns - self.structure.captured_ns)


@dataclass(frozen=True)
class RoutedObservation(Generic[Observation]):
    observation: Observation
    recaptured: bool
    conflicts: tuple[str, ...] = ()
    unreadable: tuple[str, ...] = ()
    trigger_reasons: tuple[str, ...] = ()


def route_observation(
    initial: Observation,
    policy: Policy,
    recapture: Callable[[], Observation],
    *,
    pixel_read: Reading | None = None,
    structure_read: Reading | None = None,
    capture_pair: CapturePair | None = None,
    max_capture_skew_ns: int = MAX_CAPTURE_SKEW_NS,
) -> RoutedObservation[Observation]:
    """Choose the observation before fusion, with at most one recapture.

    Missing, invalid and `unknown` values do not assert a fact. The caller
    supplies independently decoded reads of the same set of questions.
    """
    if policy == "default":
        return RoutedObservation(initial, False)
    if policy == "always":
        return RoutedObservation(recapture(), True)
    if policy == "on_capture_mismatch":
        if capture_pair is None or max_capture_skew_ns < 0:
            raise ValueError("Capture routing requires paired provenance and a nonnegative skew budget")
        reasons = []
        if capture_pair.pixels.source_version != capture_pair.structure.source_version:
            reasons.append("source_version_mismatch")
        if capture_pair.skew_ns > max_capture_skew_ns:
            reasons.append("capture_time_skew")
        if reasons:
            return RoutedObservation(recapture(), True, trigger_reasons=tuple(reasons))
        return RoutedObservation(initial, False)
    if policy != "on_disagreement":
        raise ValueError(f"Unknown observation policy: {policy}")
    if pixel_read is None or structure_read is None:
        raise ValueError("On-demand routing requires both independent reads")

    conflicts, unreadable = [], []
    for fact in sorted(pixel_read.keys() | structure_read.keys()):
        pixel, structure = pixel_read.get(fact), structure_read.get(fact)
        if pixel in (None, "unknown") or structure in (None, "unknown"):
            unreadable.append(fact)
        elif pixel != structure:
            conflicts.append(fact)
    if conflicts:
        return RoutedObservation(recapture(), True, tuple(conflicts), tuple(unreadable))
    return RoutedObservation(initial, False, unreadable=tuple(unreadable))
