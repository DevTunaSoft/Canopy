"""Offline deterministic analyzer for bounded event-queue latency evidence.

Summarizes an in-memory trace of enqueue/dequeue observations taken from a
bounded shell event queue. Every sample is a frozen :class:`LatencySample`, so
the analyzer never mutates caller data and never retains the trace: the report
holds scalar metrics only.

Trace order need not follow timestamp order. Samples are sorted by
``(enqueued_ns, sequence)`` before the distribution is computed, and the report
counts how many input steps ran backwards in enqueue time.

It does not import Qt, open a queue, capture OS events, poll, spawn threads,
read a clock or use randomness, and it opens no file or socket. It also proves
nothing about a running desktop: a ``MEASURED`` status is a measurement of the
supplied evidence, not a latency pass, and only an explicit ``budget_ns``
turns a measurement into ``PASS`` or ``FAIL``.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Sequence, Tuple

SCHEMA_VERSION = 1
MAX_SAMPLES = 4096
MAX_TIMESTAMP_NS = 10 ** 18
MAX_LATENCY_NS = 10 ** 15
MAX_SEQUENCE = 10 ** 13
MAX_CAPACITY = MAX_SAMPLES

STATUS_NO_DATA = "NO_DATA"
STATUS_MEASURED = "MEASURED"
STATUS_PASS = "PASS"
STATUS_FAIL = "FAIL"

STATUSES: Tuple[str, ...] = (
    STATUS_NO_DATA, STATUS_MEASURED, STATUS_PASS, STATUS_FAIL,
)


class LatencyEvidenceError(ValueError):
    """Invalid, unbounded or impossible queue latency evidence."""


def _bounded_int(value: object, name: str, minimum: int, maximum: int) -> int:
    if type(value) is not int or not minimum <= value <= maximum:
        raise LatencyEvidenceError("invalid bounded value for " + name)
    return value


@dataclass(frozen=True)
class LatencySample:
    """One observation: when an event entered and left the queue, and depth.

    ``depth`` is the queue depth at enqueue time and is checked against the
    caller's capacity by :func:`analyze`, which is where the capacity lives.
    """

    sequence: int
    enqueued_ns: int
    dequeued_ns: int
    depth: int

    def __post_init__(self) -> None:
        _bounded_int(self.sequence, "sequence", 0, MAX_SEQUENCE)
        _bounded_int(self.enqueued_ns, "enqueued_ns", 0, MAX_TIMESTAMP_NS)
        _bounded_int(self.dequeued_ns, "dequeued_ns", 0, MAX_TIMESTAMP_NS)
        if type(self.depth) is not int or self.depth < 0:
            raise LatencyEvidenceError("depth must be a non-negative int")
        latency = self.dequeued_ns - self.enqueued_ns
        if latency < 0 or latency > MAX_LATENCY_NS:
            raise LatencyEvidenceError("impossible or unbounded queue latency")

    @property
    def latency_ns(self) -> int:
        """Dequeue time minus enqueue time; never negative by construction."""
        return self.dequeued_ns - self.enqueued_ns


@dataclass(frozen=True)
class LatencyReport:
    """Scalar distribution summary; holds no reference to the input trace."""

    schema: int
    capacity: int
    status: str
    sample_count: int
    out_of_order_steps: int
    min_ns: int
    max_ns: int
    mean_ns: float
    median_ns: int
    p95_ns: int
    p99_ns: int
    peak_depth: int
    saturated_samples: int


def nearest_rank(sorted_values: Sequence[int], percent: int) -> int:
    """Return the nearest-rank percentile; integer math avoids drift.

    ``sorted_values`` must be non-empty and ascending, and ``percent`` must be
    an int in 1..100. No interpolation is performed, so the result is always
    one of the observed values.
    """
    if type(percent) is not int or not 1 <= percent <= 100:
        raise LatencyEvidenceError("percent must be an int in 1..100")
    if isinstance(sorted_values, (str, bytes)) or not isinstance(
            sorted_values, (tuple, list)) or not sorted_values:
        raise LatencyEvidenceError("nearest_rank needs a non-empty sequence")
    rank = -(-percent * len(sorted_values) // 100)
    return sorted_values[max(0, rank - 1)]


def _require_samples(samples: object) -> Sequence[LatencySample]:
    if isinstance(samples, (str, bytes)) or not isinstance(samples, (tuple, list)):
        raise LatencyEvidenceError("trace must be a tuple or list of LatencySample")
    if len(samples) > MAX_SAMPLES:
        raise LatencyEvidenceError("trace exceeds sample bound")
    for sample in samples:
        if not isinstance(sample, LatencySample):
            raise LatencyEvidenceError("trace must contain LatencySample")
    return samples


def analyze(
    samples: Sequence[LatencySample],
    *,
    capacity: int,
    budget_ns: Optional[int] = None,
) -> LatencyReport:
    """Validate a bounded trace and return its latency distribution.

    ``status`` is ``NO_DATA`` for an empty trace, ``PASS``/``FAIL`` against an
    optional p99 budget, or ``MEASURED`` when no budget is supplied. Duplicate
    sequences, depths above ``capacity`` and impossible latencies are refused
    rather than repaired.
    """
    capacity = _bounded_int(capacity, "capacity", 1, MAX_CAPACITY)
    if budget_ns is not None:
        _bounded_int(budget_ns, "budget_ns", 1, MAX_LATENCY_NS)
    samples = _require_samples(samples)

    records = []
    sequences = set()
    out_of_order_steps = 0
    previous_enqueued = None
    for sample in samples:
        if sample.depth > capacity:
            raise LatencyEvidenceError("queue depth exceeds capacity")
        if sample.sequence in sequences:
            raise LatencyEvidenceError("duplicate event sequence")
        sequences.add(sample.sequence)
        if previous_enqueued is not None and sample.enqueued_ns < previous_enqueued:
            out_of_order_steps += 1
        previous_enqueued = sample.enqueued_ns
        records.append((sample.enqueued_ns, sample.sequence,
                        sample.latency_ns, sample.depth))

    if not records:
        return LatencyReport(SCHEMA_VERSION, capacity, STATUS_NO_DATA, 0,
                             out_of_order_steps, 0, 0, 0.0, 0, 0, 0, 0, 0)

    records.sort(key=lambda row: (row[0], row[1]))
    latencies = sorted(row[2] for row in records)
    p99 = nearest_rank(latencies, 99)
    status = STATUS_MEASURED
    if budget_ns is not None:
        status = STATUS_PASS if p99 <= budget_ns else STATUS_FAIL
    return LatencyReport(
        schema=SCHEMA_VERSION,
        capacity=capacity,
        status=status,
        sample_count=len(records),
        out_of_order_steps=out_of_order_steps,
        min_ns=latencies[0],
        max_ns=latencies[-1],
        mean_ns=round(sum(latencies) / len(latencies), 3),
        median_ns=nearest_rank(latencies, 50),
        p95_ns=nearest_rank(latencies, 95),
        p99_ns=p99,
        peak_depth=max(row[3] for row in records),
        saturated_samples=sum(1 for row in records if row[3] == capacity),
    )
