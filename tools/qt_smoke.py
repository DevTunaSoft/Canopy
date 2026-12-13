#!/usr/bin/env python3
"""Run a Qt app under Xvfb and require it to come up before a deadline."""
import os
from pathlib import Path
import subprocess
import sys
import time

READY_MARKER = b"CANOPY_CLASSIC_WINDOW_READY"
READY_DEADLINE_SECONDS = 12.0
LIVENESS_SECONDS = 0.0
POLL_SECONDS = 0.05
MAX_STARTUP_BYTES = 262144
CLEANUP_TIMEOUT_SECONDS = 5.0

def qml_diagnostics(stderr: bytes) -> list[str]:
    """Return actionable QML binding/runtime diagnostics (not benign Qt notices)."""
    markers = (
        "Unable to assign",
        "ReferenceError:",
        "TypeError:",
        "Binding loop detected",
        "QQmlApplicationEngine failed to load component",
    )
    return [line for line in stderr.decode(errors="replace").splitlines()
            if any(marker in line for marker in markers)]


class StartupFailure(RuntimeError):
    """The helper never reached the readiness marker."""

    def __init__(self, message: str, output: bytes = b""):
        super().__init__(message)
        self.output = bytes(output)


class StartupTimeout(StartupFailure, TimeoutError):
    """No readiness marker before the deadline; ``str()`` is the reason."""


def cleanup_process(process, *, timeout_seconds: float = CLEANUP_TIMEOUT_SECONDS) -> None:
    """Terminate and reap a helper within bounded time, never masking an error.

    Idempotent: a second call on an already reaped process is a no-op beyond
    a bounded ``communicate``. All waits are capped, so a stuck helper cannot
    keep the smoke script alive indefinitely.
    """
    if process is None:
        return
    try:
        if process.poll() is None:
            try:
                process.terminate()
            except OSError:
                process.kill()
        try:
            process.communicate(timeout=timeout_seconds)
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate(timeout=timeout_seconds)
    except (OSError, ValueError, subprocess.SubprocessError):
        # Already reaped or its pipes are closed: nothing remains resident.
        pass


def _stderr_pump(process, timeout_seconds: float) -> bytes | None:
    """Read available stderr bytes; None on timeout, b'' on EOF.

    A selector would be the POSIX way to do this, but ``selectors`` resolves
    to ``select()`` on Windows and ``select()`` accepts sockets only there:
    waiting on a pipe raises ``OSError: [WinError 10093]`` (WSAStartup). The
    pipe handle does support non-blocking reads on both POSIX and Windows, so
    the wait is a deadline-bounded read/pause loop over that handle instead.

    Windows does not always report EOF on a pipe whose writer closed while the
    process lives, so a silent helper is still bounded by the caller's
    deadline; ``b''`` means the read itself reported end of file.
    """
    if process.stderr is None:
        raise StartupFailure("missing startup channel")
    descriptor = process.stderr.fileno()
    os.set_blocking(descriptor, False)
    try:
        deadline = time.monotonic() + max(0.0, timeout_seconds)
        while True:
            try:
                return os.read(descriptor, 65536)
            except BlockingIOError:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return None
                time.sleep(min(POLL_SECONDS, remaining))
    finally:
        os.set_blocking(descriptor, True)


def observe_startup(process, *, pump=None,
                    deadline_seconds: float = READY_DEADLINE_SECONDS,
                    liveness_seconds: float = LIVENESS_SECONDS,
                    poll_seconds: float = POLL_SECONDS) -> bytes:
    """Wait for the readiness marker until a deadline, not for a duration.

    The wait ends the moment the app prints ``READY_MARKER`` (or exits), so a
    fast host pays only the startup it actually needed, while a slow one can
    never creep past ``deadline_seconds`` unnoticed: the deadline expires with
    the missing marker named in the failure. ``liveness_seconds`` is an opt-in
    soak window measured from launch and defaults to zero: the smoke asserts
    readiness and that the app was alive when readiness was observed.
    """
    if (not isinstance(liveness_seconds, (int, float))
            or isinstance(liveness_seconds, bool)
            or not 0 <= liveness_seconds <= 60):
        raise ValueError("liveness_seconds must be a bounded non-negative number")
    if (not isinstance(deadline_seconds, (int, float))
            or isinstance(deadline_seconds, bool)
            or not 0 < deadline_seconds <= 120):
        raise ValueError("deadline_seconds must be a bounded positive number")
    if pump is None:
        pump = lambda timeout: _stderr_pump(process, timeout)
    try:
        return _observe_startup(
            process, pump=pump, deadline_seconds=deadline_seconds,
            liveness_seconds=liveness_seconds, poll_seconds=poll_seconds)
    except BaseException:
        cleanup_process(process)
        raise


def _observe_startup(process, *, pump, deadline_seconds: float,
                     liveness_seconds: float, poll_seconds: float) -> bytes:
    """Bounded readiness/liveness observation; the caller owns cleanup."""
    started = time.monotonic()
    deadline = started + deadline_seconds
    captured = bytearray()
    ready = False
    while not ready:
        code = process.poll()
        if code is not None:
            raise StartupFailure("app exited before window readiness",
                                 bytes(captured))
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise StartupTimeout(
                f"no {READY_MARKER.decode()} within {deadline_seconds:g}s "
                "readiness deadline", bytes(captured))
        chunk = pump(max(0.0, min(poll_seconds, remaining)))
        if chunk:
            captured.extend(chunk)
            if len(captured) > MAX_STARTUP_BYTES:
                del captured[:-MAX_STARTUP_BYTES]
            if READY_MARKER in captured:
                ready = True
        elif chunk == b"":
            raise StartupFailure("app closed startup channel before readiness",
                                 bytes(captured))
    if process.poll() is not None:
        raise StartupFailure("app exited at window readiness", bytes(captured))
    remaining = max(0.0, liveness_seconds - (time.monotonic() - started))
    if remaining:
        try:
            process.wait(timeout=remaining)
        except subprocess.TimeoutExpired:
            pass
    code = process.poll()
    if code is not None:
        raise StartupFailure(f"app exited early ({code})", bytes(captured))
    return bytes(captured)


def main():
    if len(sys.argv) != 2:
        print("Usage: qt_smoke.py /path/to/executable", file=sys.stderr)
        return 2
    exe = Path(sys.argv[1]).resolve()
    if not exe.is_file():
        print(f"Missing executable: {exe}", file=sys.stderr)
        return 2
    env = os.environ.copy()
    env.setdefault("QT_QUICK_BACKEND", "software")
    started = time.monotonic()
    process = subprocess.Popen([str(exe)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
    try:
        try:
            startup_output = observe_startup(process)
        except StartupFailure as exc:
            print(f"FAIL: {exc}", file=sys.stderr)
            if exc.output:
                print(exc.output.decode(errors="replace"), file=sys.stderr)
            return 1
        ready_seconds = time.monotonic() - started
        process.terminate()
        try:
            stdout, stderr = process.communicate(timeout=CLEANUP_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            process.kill()
            stdout, stderr = process.communicate(timeout=CLEANUP_TIMEOUT_SECONDS)
        stderr = startup_output + stderr
        errors = qml_diagnostics(stderr)
        if errors:
            print("\n".join(errors), file=sys.stderr)
            print("FAIL: actionable QML diagnostics detected", file=sys.stderr)
            return 1
        if READY_MARKER not in stderr:
            print(stderr.decode(errors="replace"), file=sys.stderr)
            print("FAIL: Qt process did not confirm a visible QML window", file=sys.stderr)
            return 1
        print(f"PASS: visible Qt Quick window initialized in {ready_seconds:.2f}s "
              "and was alive when observed")
        return 0
    finally:
        cleanup_process(process)

if __name__ == "__main__":
    raise SystemExit(main())
