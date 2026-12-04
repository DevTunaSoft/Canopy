"""Pure, bounded classifier for unittest-log failure signatures.

SYNTHETIC / LOG-ONLY: this module reads a bounded log string supplied by the
caller. It starts no process, opens no file, creates no baseline and never
turns a failed suite into a PASS. Its only purpose is to keep the observed
2026-11-28 host-contention failure class triageable in CI without depending on
a Windows host, a VM or a live subprocess.

A ``HOST_CONTENTION_SIGNATURE`` verdict means "this log carries the child
process startup signature seen under host contention"; it is not a product
acceptance verdict and never overrides a real content assertion.
"""
from __future__ import annotations

import re

MAX_LOG_BYTES = 65536

# Windows STATUS_DLL_INIT_FAILED / ERROR_DLL_INIT_FAILED observed as a child
# process exit status in the 2026-11-28 full-suite failure (agent35).
CHILD_START_FAILURE = re.compile(r"0[xX][cC]0000142|3221225794")
# Content-level contradictions must never be laundered into a host verdict.
CONTENT_MISMATCH = re.compile(
    r"(?i)approved asset modified|byte mismatch|sha-?256\s+mismatch"
    r"|expected .{1,120}?\bbut (?:was|got)\b"
)
RUN_SUMMARY = re.compile(r"^Ran (\d+) tests? in [0-9.]+s$", re.MULTILINE)
TERMINAL_VERDICT = re.compile(r"^(?:OK(?: \(skipped=\d+\))?|FAILED \()", re.MULTILINE)

HOST_CONTENTION = "HOST_CONTENTION_SIGNATURE"
CONTENT_CANDIDATE = "CONTENT_ASSERTION_CANDIDATE"
MIXED = "MIXED_SIGNATURE_REQUIRES_TRIAGE"
UNCLASSIFIED = "UNCLASSIFIED"


def classify(text: str, *, max_bytes: int = MAX_LOG_BYTES) -> dict:
    """Return a count-only verdict for a bounded log string.

    Oversized or non-text input fails closed with ``ValueError``: a capped
    classifier must never silently scan an unbounded tail.
    """
    if not isinstance(text, str):
        raise ValueError("fault signature log must be text")
    if type(max_bytes) is not int or not 1 <= max_bytes <= MAX_LOG_BYTES:
        raise ValueError("invalid fault signature bound")
    if len(text.encode("utf-8", "strict")) > max_bytes:
        raise ValueError("fault signature log exceeds its byte bound")
    child_count = len(CHILD_START_FAILURE.findall(text))
    content_count = len(CONTENT_MISMATCH.findall(text))
    if child_count and content_count:
        verdict = MIXED
    elif content_count:
        verdict = CONTENT_CANDIDATE
    elif child_count:
        verdict = HOST_CONTENTION
    else:
        verdict = UNCLASSIFIED
    summary = RUN_SUMMARY.search(text)
    return {
        "verdict": verdict,
        "child_start_failures": child_count,
        "content_mismatch_markers": content_count,
        "tests_run": int(summary.group(1)) if summary else None,
        "terminal_summary": bool(summary and TERMINAL_VERDICT.search(text)),
        "bytes_scanned": len(text.encode("utf-8", "strict")),
        "max_bytes": max_bytes,
    }
