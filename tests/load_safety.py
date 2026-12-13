"""Wait for a child's signal, never for a duration.

A test that bounds a child by wall-clock time is a schedule: it encodes how
long the work took on the machine where it was written. On a loaded host the
same work takes longer and the verdict flips, so the suite teaches people to
re-run until green.

This module replaces that with two rules:

* the child's exit status is the signal; nothing bounds the total run time,
* the only bound is a *silence* guard -- if the child produces no output at
  all for ``HANG_GUARD_SECONDS`` it is wedged (a compiler that is working is
  silent but not for ten minutes; a script replay prints as it goes).

``HANG_GUARD_SECONDS`` is therefore a hang guard, not a schedule: it is not
derived from any measured duration, and raising it never makes a slow host
pass -- a slow host that keeps printing is allowed to finish.
"""
from __future__ import annotations

import os
import subprocess
import threading
import time

#: Ten minutes without a single byte from the child means it is wedged.
#: This is deliberately unrelated to how long any step "should" take.
HANG_GUARD_SECONDS = 600.0

#: How often the parent re-checks whether the child exited. This is a poll
#: interval on the child's state, not a wait for a duration.
POLL_SECONDS = 0.05


class ChildWentSilent(Exception):
    """The child printed nothing at all for the hang guard's whole window."""

    def __init__(self, argv, silence_seconds, output):
        self.argv = list(argv)
        self.silence_seconds = silence_seconds
        self.output = output
        super().__init__(
            "no output for %.0fs, assumed wedged: %s"
            % (silence_seconds, " ".join(str(part) for part in argv)))


class GuardedResult:
    """What a guarded child produced, in the shape of CompletedProcess."""

    def __init__(self, args, returncode, stdout, stderr):
        self.args = args
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr

    def __repr__(self):  # pragma: no cover - diagnostics only
        return ("GuardedResult(returncode=%r, stdout=%r, stderr=%r)"
                % (self.returncode, self.stdout[-200:], self.stderr[-200:]))


def _decode(raw, encoding, errors):
    return raw.decode(encoding, errors)


def _pump(pipe, sink, activity):
    """Drain one pipe into ``sink`` and record when bytes last arrived."""
    try:
        while True:
            chunk = os.read(pipe.fileno(), 65536)
            if not chunk:
                break
            sink.append(chunk)
            activity[0] = time.monotonic()
    finally:
        pipe.close()


def run_guarded(argv, *, cwd=None, env=None, silence_seconds=HANG_GUARD_SECONDS,
                encoding="utf-8", errors="replace"):
    """Run ``argv`` to completion, bounded only by output silence.

    Returns a :class:`GuardedResult`. Raises :class:`ChildWentSilent` if the
    child produced no output for ``silence_seconds``; the child is killed
    first, so a wedged compiler cannot leave the suite hanging.
    """
    activity = [time.monotonic()]
    out_chunks, err_chunks = [], []
    proc = subprocess.Popen(
        [str(part) for part in argv], cwd=None if cwd is None else str(cwd),
        env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE)
    readers = [
        threading.Thread(target=_pump, args=(proc.stdout, out_chunks, activity),
                         daemon=True),
        threading.Thread(target=_pump, args=(proc.stderr, err_chunks, activity),
                         daemon=True),
    ]
    for reader in readers:
        reader.start()
    killed = False
    try:
        while True:
            if proc.poll() is not None:
                break
            if time.monotonic() - activity[0] > silence_seconds:
                killed = True
                proc.kill()
                proc.wait()
                break
            time.sleep(POLL_SECONDS)
    finally:
        for reader in readers:
            reader.join(timeout=30)
        if proc.poll() is None:  # a reader wedged on a live child
            proc.kill()
            proc.wait()
    stdout = _decode(b"".join(out_chunks), encoding, errors)
    stderr = _decode(b"".join(err_chunks), encoding, errors)
    if killed:
        raise ChildWentSilent(argv, silence_seconds, stdout + stderr)
    return GuardedResult(argv, proc.returncode, stdout, stderr)
