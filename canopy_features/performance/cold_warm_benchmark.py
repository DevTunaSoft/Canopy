"""Offline summary of recorded Canopy Classic cold/warm startup runs.

Consumes immutable run records that an external, real benchmark runner already
collected (for example time-to-``CANOPY_CLASSIC_WINDOW_READY``) and returns a
bounded, auditable summary paired per environment signature. A run is compared
only when the same environment has at least one cold and one warm record;
unpaired runs are reported, never silently compared.

It does not start a process, poll, read ``/proc``, read a clock, open a socket,
write a file or run a background service, and it never grants release approval
or claims that a real Linux Mint guest or a compiled Qt build was exercised.
Recorded metadata such as ``distro=linuxmint`` is data, not proof. A host
adapter must produce these records before any startup behaviour is claimed.
"""
from __future__ import annotations

import math
import re
import statistics
from dataclasses import dataclass
from typing import Optional, Sequence, Tuple

SCHEMA_VERSION = 1

COLD = "cold"
WARM = "warm"
KINDS: Tuple[str, ...] = (COLD, WARM)

BACKENDS: Tuple[str, ...] = ("software", "opengl", "vulkan", "default")
MEASUREMENT_METHODS: Tuple[str, ...] = (
    "qelapsedtimer-to-window-ready",
    "elapsed-to-CANOPY_CLASSIC_WINDOW_READY",
)
ENVIRONMENT_FIELDS: Tuple[str, ...] = (
    "distro", "kernel", "session_type", "qt_version", "backend",
    "cpu", "gpu", "driver",
)

RUN_FIELDS = frozenset((
    "schema", "kind", "startup_ms", "environment", "source_sha",
    "binary_sha256", "measurement_method",
))

MAX_RUNS = 256
MAX_STARTUP_MS = 3_600_000.0  # one hour; generous but bounded
MAX_TEXT_LENGTH = 200

_SHA40 = re.compile(r"[0-9a-f]{40}\Z")
_SHA256 = re.compile(r"[0-9a-f]{64}\Z")


class BenchmarkError(ValueError):
    """Invalid, unbounded or self-reported startup run record."""


def _require_text(field: str, value: object) -> str:
    if type(value) is not str or not 1 <= len(value) <= MAX_TEXT_LENGTH:
        raise BenchmarkError(field + " must be bounded text")
    if any(not char.isprintable() for char in value):
        raise BenchmarkError(field + " contains a non-printable character")
    return value


def _require_digest(field: str, value: object, pattern: "re.Pattern[str]") -> str:
    if type(value) is not str or not pattern.fullmatch(value):
        raise BenchmarkError(field + " must be a lowercase hex digest")
    return value


@dataclass(frozen=True, order=True)
class Environment:
    """Recorded environment of one startup run. Every field is bounded text."""

    distro: str
    kernel: str
    session_type: str
    qt_version: str
    backend: str
    cpu: str
    gpu: str
    driver: str

    def __post_init__(self) -> None:
        for field in ENVIRONMENT_FIELDS:
            _require_text("environment." + field, getattr(self, field))
        if self.backend not in BACKENDS:
            raise BenchmarkError("unsupported rendering backend")


@dataclass(frozen=True)
class StartupRun:
    """One bounded, already-observed cold or warm startup measurement."""

    kind: str
    startup_ms: float
    environment: Environment
    source_sha: str
    binary_sha256: str
    measurement_method: str
    schema: int = SCHEMA_VERSION

    def __post_init__(self) -> None:
        if type(self.schema) is not int or self.schema != SCHEMA_VERSION:
            raise BenchmarkError("unrecognized startup run schema")
        if type(self.kind) is not str or self.kind not in KINDS:
            raise BenchmarkError("invalid startup run kind")
        if type(self.startup_ms) not in (int, float):
            raise BenchmarkError("startup_ms must be a finite number")
        if not math.isfinite(self.startup_ms):
            raise BenchmarkError("startup_ms must be a finite number")
        if not 0 < float(self.startup_ms) <= MAX_STARTUP_MS:
            raise BenchmarkError("startup_ms must be positive and bounded")
        if not isinstance(self.environment, Environment):
            raise BenchmarkError("environment must be an Environment")
        _require_digest("source_sha", self.source_sha, _SHA40)
        _require_digest("binary_sha256", self.binary_sha256, _SHA256)
        if self.measurement_method not in MEASUREMENT_METHODS:
            raise BenchmarkError("unverified measurement method")

    @property
    def milliseconds(self) -> float:
        """The measured startup time as a float, never a bool or string."""
        return float(self.startup_ms)


def parse_run(record: object) -> StartupRun:
    """Validate one untrusted mapping and return an immutable run record.

    The key set is exact, so self-reported claims such as ``release_approved``,
    ``claim`` or ``linux_mint_proven`` are refused instead of being carried
    into a summary. Nested environment metadata is validated field by field.
    """
    if type(record) is not dict:
        raise BenchmarkError("startup run must be an object")
    if set(record) != RUN_FIELDS:
        raise BenchmarkError("unknown or self-reported claim field in startup run")
    environment = record["environment"]
    if type(environment) is not dict or set(environment) != set(ENVIRONMENT_FIELDS):
        raise BenchmarkError(
            "environment metadata must carry exactly the required fields")
    return StartupRun(
        kind=record["kind"],
        startup_ms=record["startup_ms"],
        environment=Environment(**{
            field: environment[field] for field in ENVIRONMENT_FIELDS
        }),
        source_sha=record["source_sha"],
        binary_sha256=record["binary_sha256"],
        measurement_method=record["measurement_method"],
        schema=record["schema"],
    )


@dataclass(frozen=True)
class RunStats:
    """Order statistics for one kind of run inside one environment."""

    count: int
    min_ms: float
    median_ms: float
    max_ms: float
    mean_ms: float


@dataclass(frozen=True)
class Comparison:
    """Median cold/warm delta; an observation, not an acceptance verdict."""

    cold_median_ms: float
    warm_median_ms: float
    warm_minus_cold_ms: float
    warm_faster: bool
    scope: str = "observation of recorded runs only"


@dataclass(frozen=True)
class EnvironmentSummary:
    """Summary for one exact build/environment signature."""

    environment: Environment
    source_sha: str
    binary_sha256: str
    measurement_method: str
    cold: Optional[RunStats]
    warm: Optional[RunStats]
    unpaired_reason: Optional[str]
    comparison: Optional[Comparison]

    @property
    def paired(self) -> bool:
        """True only when this environment carries both a cold and a warm run."""
        return self.comparison is not None


@dataclass(frozen=True)
class BenchmarkSummary:
    """Bounded offline summary. It carries no release or guest-run claim."""

    run_count: int
    environments: Tuple[EnvironmentSummary, ...]
    unpaired_run_count: int
    source_sha_pinned: bool
    binary_sha256_pinned: bool

    @property
    def schema(self) -> int:
        return SCHEMA_VERSION

    @property
    def scope(self) -> str:
        return "offline summary of externally recorded startup runs"

    @property
    def environment_count(self) -> int:
        return len(self.environments)

    @property
    def paired_environment_count(self) -> int:
        return sum(1 for entry in self.environments if entry.paired)

    @property
    def unpaired_environment_count(self) -> int:
        return self.environment_count - self.paired_environment_count

    @property
    def release_approved(self) -> bool:
        return False

    @property
    def linux_mint_guest_proven(self) -> bool:
        return False

    @property
    def compiled_qt_proven(self) -> bool:
        return False

    @property
    def visual_approval(self) -> bool:
        return False


def _stats(values: Sequence[float]) -> RunStats:
    ordered = sorted(float(value) for value in values)
    return RunStats(
        count=len(ordered),
        min_ms=round(ordered[0], 3),
        median_ms=round(statistics.median(ordered), 3),
        max_ms=round(ordered[-1], 3),
        mean_ms=round(sum(ordered) / len(ordered), 3),
    )


def _signature(run: StartupRun) -> Tuple[object, ...]:
    return (run.environment, run.source_sha, run.binary_sha256,
            run.measurement_method)


def summarize(
    runs: object,
    *,
    expected_source_sha: Optional[str] = None,
    expected_binary_sha256: Optional[str] = None,
) -> BenchmarkSummary:
    """Summarize recorded cold/warm runs, pairing only identical builds.

    ``runs`` is a bounded sequence of :class:`StartupRun` values. A run whose
    source or binary digest differs from a supplied pin is refused rather than
    averaged into the group, so a stale binary cannot be summarized as the
    current one.
    """
    if isinstance(runs, (dict, str, bytes)) or not isinstance(runs, (tuple, list)):
        raise BenchmarkError("runs must be a sequence of run records")
    if len(runs) > MAX_RUNS:
        raise BenchmarkError("more than " + str(MAX_RUNS) + " startup runs rejected")
    if expected_source_sha is not None:
        _require_digest("expected_source_sha", expected_source_sha, _SHA40)
    if expected_binary_sha256 is not None:
        _require_digest("expected_binary_sha256", expected_binary_sha256, _SHA256)

    grouped = {}
    for run in runs:
        if not isinstance(run, StartupRun):
            raise BenchmarkError("startup run must be a StartupRun")
        if (expected_source_sha is not None
                and run.source_sha != expected_source_sha):
            raise BenchmarkError("run source SHA does not match external pin")
        if (expected_binary_sha256 is not None
                and run.binary_sha256 != expected_binary_sha256):
            raise BenchmarkError("run binary SHA does not match external pin")
        grouped.setdefault(_signature(run), []).append(run)

    summaries = []
    unpaired_run_count = 0
    for signature in sorted(grouped, key=lambda item: item[1:]):
        records = grouped[signature]
        cold = [run.milliseconds for run in records if run.kind == COLD]
        warm = [run.milliseconds for run in records if run.kind == WARM]
        paired = bool(cold and warm)
        if not paired:
            unpaired_run_count += len(records)
        comparison = None
        if paired:
            cold_median = statistics.median(cold)
            warm_median = statistics.median(warm)
            comparison = Comparison(
                cold_median_ms=round(cold_median, 3),
                warm_median_ms=round(warm_median, 3),
                warm_minus_cold_ms=round(warm_median - cold_median, 3),
                warm_faster=warm_median < cold_median,
            )
        summaries.append(EnvironmentSummary(
            environment=records[0].environment,
            source_sha=records[0].source_sha,
            binary_sha256=records[0].binary_sha256,
            measurement_method=records[0].measurement_method,
            cold=_stats(cold) if cold else None,
            warm=_stats(warm) if warm else None,
            unpaired_reason=None if paired else (
                "no_warm_run" if cold else "no_cold_run"),
            comparison=comparison,
        ))

    return BenchmarkSummary(
        run_count=len(runs),
        environments=tuple(summaries),
        unpaired_run_count=unpaired_run_count,
        source_sha_pinned=expected_source_sha is not None,
        binary_sha256_pinned=expected_binary_sha256 is not None,
    )
