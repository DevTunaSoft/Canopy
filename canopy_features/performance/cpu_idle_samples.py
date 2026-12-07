"""Idle-CPU percentage from caller-supplied monotonic counter samples.

Pure arithmetic over frozen snapshots. Callers read cumulative counters
elsewhere (``/proc/stat``, a performance counter) and pass them in; this
module only compares two snapshots or the last pair of a bounded history.

It does not read ``/proc``, read a clock, sleep, poll, sample in the
background or decide that a process is healthy. A drop in a cumulative
counter is refused as a reset instead of being turned into a negative or
clamped percentage, and equal timestamps are refused instead of yielding 0%.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

MAX_SAMPLES = 1024
MAX_TICKS = 10 ** 15
MAX_TIME_SECONDS = 10 ** 9


class SampleError(ValueError):
    """A sample, sample pair or sample sequence is invalid."""


class CounterResetError(SampleError):
    """A cumulative counter decreased between two samples."""


class ZeroDurationError(SampleError):
    """Two samples share a timestamp, so no interval elapsed."""


@dataclass(frozen=True)
class CpuSample:
    """One cumulative snapshot; ``total_ticks`` includes ``idle_ticks``."""

    time_seconds: float
    idle_ticks: int
    total_ticks: int

    def __post_init__(self) -> None:
        time_value = self.time_seconds
        if isinstance(time_value, bool) or not isinstance(time_value, (int, float)):
            raise SampleError("time_seconds must be a real number")
        if (not math.isfinite(time_value) or time_value < 0.0
                or time_value > MAX_TIME_SECONDS):
            raise SampleError("time_seconds out of bounded range")
        for name in ("idle_ticks", "total_ticks"):
            value = getattr(self, name)
            if type(value) is not int or value < 0 or value > MAX_TICKS:
                raise SampleError(name + " out of bounded range")
        if self.idle_ticks > self.total_ticks:
            raise SampleError("idle_ticks cannot exceed total_ticks")


def _require_sample(sample: object) -> CpuSample:
    if not isinstance(sample, CpuSample):
        raise SampleError("sample must be a CpuSample")
    return sample


def idle_percentage(start: CpuSample, end: CpuSample) -> float:
    """Return idle percent in ``[0, 100]`` between two cumulative samples.

    ``start`` must precede ``end`` in time and neither counter may decrease.
    A reset raises :class:`CounterResetError`, a zero-length interval raises
    :class:`ZeroDurationError`, and every other bad input raises
    :class:`SampleError`.
    """
    start = _require_sample(start)
    end = _require_sample(end)
    if end.time_seconds < start.time_seconds:
        raise SampleError("sample time is not monotonic")
    if end.time_seconds == start.time_seconds:
        raise ZeroDurationError("zero duration between samples")
    if (end.idle_ticks < start.idle_ticks
            or end.total_ticks < start.total_ticks):
        raise CounterResetError("cumulative counter decreased")
    delta_total = end.total_ticks - start.total_ticks
    if delta_total == 0:
        raise SampleError("total_ticks did not advance")
    delta_idle = end.idle_ticks - start.idle_ticks
    return 100.0 * delta_idle / delta_total


def window_idle_percentage(samples: tuple) -> float:
    """Return the idle percentage of the last two samples in a history.

    The whole sequence is checked for monotonic time and counters before the
    final pair is used, so a reset anywhere in the supplied window is refused
    rather than hidden behind the newest pair. Two samples are required and
    at most :data:`MAX_SAMPLES` are accepted.
    """
    if type(samples) not in (tuple, list):
        raise SampleError("samples must be a tuple or list")
    if len(samples) < 2:
        raise SampleError("at least two samples are required")
    if len(samples) > MAX_SAMPLES:
        raise SampleError("too many samples")
    previous = None
    for sample in samples:
        sample = _require_sample(sample)
        if previous is not None:
            if sample.time_seconds < previous.time_seconds:
                raise SampleError("sample time is not monotonic")
            if (sample.idle_ticks < previous.idle_ticks
                    or sample.total_ticks < previous.total_ticks):
                raise CounterResetError("cumulative counter decreased")
        previous = sample
    return idle_percentage(samples[-2], samples[-1])
