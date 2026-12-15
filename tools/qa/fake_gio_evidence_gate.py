"""Deterministic evidence gate for the synthetic fake-GIO launch fixture.

Reads the logs produced by tools/qa/fake_gio_launch_fixture/run_fixture.sh and
fails closed unless every case of every group -- the eleven-case core group,
the five capability cases (including the present-but-hidden entry), the
no-GIO refusal -- plus the six desktop-ID mappings, the four GIO refusal
paths and the unmodified production source hashes are exactly as
contracted. The core group's eleven cases are the pre-#1252 set; the
present-but-hidden entry case is counted in the capability group so its
regression coverage survives without an owner-gated workflow edit. The gate
reads each group from its own log against its own count: the group boundary
is enforced, never recounted. Each group has its own summary line, so no run
can report eleven cases while it also ran five more. The emitted JSON is
explicitly labelled
SYNTHETIC / not Mint; it is not real-GIO, desktop, visual or screen-reader
evidence.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

from typing import Dict, List, Optional, Sequence


class FakeGioEvidenceError(ValueError):
    """Domain error: fixture logs do not prove the exact case contract."""


SOURCE_SHA256 = {
    # Merged bytes at the #1110 fold: this branch adds the Thunderbird snap id
    # (thunderbird_thunderbird.desktop) to the Mail allowlist, and trunk added
    # org.kde.elisa.desktop to the Music allowlist (#1163) on top of the
    # Gwenview/Photos and one-refusal-sentence changes.  Neither side's digest
    # describes the merged SystemAppLauncher.cpp, and the branch's own digest
    # also predates the Mail snap id being de-duplicated against trunk's copy of
    # the same id.  Recomputed from the merged bytes with
    # `sha256sum prototype/classic/SystemAppLauncher.cpp`; the value is
    # re-checked at TIP by fake_gio_launch_fixture/run_fixture.sh, which exports
    # `git show $TIP:prototype/classic/SystemAppLauncher.cpp` and runs
    # `sha256sum -c expected-source-sha256.txt` on the exported bytes.
    #
    # Refreshed for the CANOPY_RUST_LAUNCH table branch: the file gained one
    # guarded include and a `#ifdef CANOPY_RUST_LAUNCH` branch in
    # candidatesFor(). The decision, the GIO calls and the refusal text did not
    # move, but the fixture must be re-run at this PR's tip before its logs are
    # cited again; the digest proves bytes, not that the run happened.
    #
    # Refreshed for the one-owner move: the refusal decision left this file.
    # refusalFor()/tileOffered() now gather the facts into a canopy::launch::Sheet
    # and ask Rust (or the mirror in a build without the capsule); the GIO calls,
    # the allowlist and the launch paths did not move. The fixture must be re-run
    # at this tip before its logs are cited again -- these bytes are not the bytes
    # its previous logs were produced from.
    # Refreshed for the hidden-entry arm: refusalFor() remembers that an entry
    # resolved and answers Refusal::HiddenEntry instead of folding it into
    # NotInstalled. The GIO call sequence is unchanged (one new / should_show
    # per id, in the same order), so the mapping case assertions and their call
    # counts still describe the binary the fixture builds; the bytes moved, and
    # both copies of this pin move with them.
    #
    # Refreshed again when the falsified half of that arm was fixed: presence is
    # now read from the `.desktop` file's [Desktop Entry] group (Hidden,
    # NoDisplay, OnlyShowIn/NotShowIn) with GKeyFile, because
    # g_desktop_app_info_new() returns NULL for Hidden=true. A file that exists
    # is no longer absent, refusalFor() asks GIO only for ids whose file says
    # they are showable, and the fixture grew `refusal:hidden-entry`. The
    # `new`-call count for the all-absent case drops 12 -> 6 for the same
    # reason, and the fallback case no longer asks GIO about the absent first
    # id. Recomputed from the pinned bytes.
    # NotInstalled. Refreshed again for the capability fallback: a tile probes
    # its approved ids first and consults the desktop registry only when none
    # of them is usable, so the six mapping cases and their call counts are
    # unchanged and three new cases describe the fallback. Both copies of this
    # pin move with the bytes.
    # Recomputed for the 2026-12-11 carry: the merged launcher names the
    # plan entry and observes that same entry by process name; neither
    # side's digest describes the merged bytes. Recomputed again after the
    # b111d422 trunk carry, which adds the hidden-entry presence path.
    "SystemAppLauncher.cpp": (
        "ac2366d2c9bb104549c58a893f9396296321f425c74a3ffad93015dcf779887c"
    ),
    # The header gained one inline Q_INVOKABLE delegate (refusal(name) ->
    # refusalToken(refusalFor(name))) so QML can read the launcher's own answer
    # instead of guessing from canLaunch(), and later moved candidatesFor() to
    # the public section for the opt-in table probe. It now also declares
    # tileOffered(), the dock's population probe: false only when no approved
    # id and no capability candidate resolves here. No entry point changed
    # meaning and no inline body changed: SystemAppLauncher.cpp's decision
    # path still matches the hash above, so the fixture's launch path is the
    # source it proved.
    #
    # Refreshed once more for `Presence`/`presenceFor()`: the header now names
    # the three facts (Absent/Hidden/Visible) the fixture's hidden case reads,
    # so the pin describes the header the new decision path was compiled from.
    # Recomputed after the b111d422 carry so both halves are in these bytes.
    "SystemAppLauncher.h": (
        "dee22319047b8a6ca59d9d6ebfece8b899963d8edf0be6fbdb26d66547eb2ae2"
    ),
}

_MAPPING_CALLS = {
    "Browser": "firefox.desktop",
    "Terminal": "gnome-terminal.desktop",
    "Calendar": "org.gnome.Calendar.desktop",
    "Photos": "pix.desktop",
    "Mail": "thunderbird.desktop",
    "Files": "nemo.desktop",
}

EXPECTED_MAPPING_CALLS = {
    "mapping:" + label: [
        "new " + desktop_id,
        "should_show " + desktop_id,
        "new " + desktop_id,
        "should_show " + desktop_id,
        # The launcher resolves the process name from the same entry before it
        # launches it; both are reads, and neither starts anything.
        "executable " + desktop_id,
        "id " + desktop_id,
        "launch " + desktop_id,
    ]
    for label, desktop_id in _MAPPING_CALLS.items()
}
EXPECTED_MAPPING_CALLS["mapping:Browser-fallback-order"] = [
    "new firefox.desktop",
    "new org.mozilla.firefox.desktop",
    "should_show org.mozilla.firefox.desktop",
    "new firefox.desktop",
    "new org.mozilla.firefox.desktop",
    "should_show org.mozilla.firefox.desktop",
    "executable org.mozilla.firefox.desktop",
    "id org.mozilla.firefox.desktop",
    "launch org.mozilla.firefox.desktop",
]

EXPECTED_REFUSAL_DETAILS = {
    "refusal:opt-in-disabled": "gio_calls=0",
    "refusal:unknown-action": "gio_calls=0 message=1",
    # One GIO probe per approved id in the launch attempt: six ids, six
    # files missing, so the launch phase records six `new` calls and no
    # `should_show`/`launch`. (The can-launch phase probes the same six
    # against files that do not exist and states nothing.)
    "refusal:unavailable": "can=0 launch=0 new_calls=6",
    # A file that exists with Hidden=true: GIO returns NULL for it exactly
    # like a missing file, and the launcher states it from the file, so
    # the answer is the hidden token, never not-installed.
    "refusal:hidden-entry": "can=0 refusal=hidden launch=0",
    "capability:fixed-ids-win": "can=1 launch=1 capability_queries=0",
    "capability:resolves-the-image-calendar":
        "can=1 launch=1 id=org.kde.korganizer.desktop attributed=Calendar "
        "table_first=1",
    "refusal:capability-rejects-a-mail-client":
        "can=0 launch=0 launch_calls=0 asked=1",
    "capability:tile-offered":
        "calendar_present=1 mail_only=0 disabled=1",
    "refusal:launch-failure-no-fallback": "can=1 launch=0 launch_calls=1",
    "refusal:no-gio-fallback-build": "7 labels x (canLaunch,launch) all false",
}

CORE_CASE_NAMES = list(EXPECTED_MAPPING_CALLS) + [
    "refusal:opt-in-disabled",
    "refusal:unknown-action",
    "refusal:unavailable",
    "refusal:launch-failure-no-fallback",
]
# The capability cases run in their own argv group and their own log. Keeping
# the two sets apart is what holds the core group at the eleven cases the
# owner-gated workflow asserts: this gate reads gio-fixture.log against
# CORE_CASE_NAMES and gio-capability.log against CAPABILITY_CASE_NAMES, so a
# case that moves between groups -- or a group that silently drops one -- is a
# mismatch, not a number someone adjusted. The present-but-hidden entry is
# counted here, in the capability group, so its #1217 regression coverage is
# preserved in a non-workflow module while the workflow stays unedited.
CAPABILITY_CASE_NAMES = [
    "capability:fixed-ids-win",
    "capability:resolves-the-image-calendar",
    "refusal:capability-rejects-a-mail-client",
    "capability:tile-offered",
    "refusal:hidden-entry",
]
FALLBACK_CASE_NAMES = ["refusal:no-gio-fallback-build"]

# Each case resets the shim log; the final log is the last GIO case.
EXPECTED_FINAL_CALL_LOG = [
    "new gnome-terminal.desktop",
    "should_show gnome-terminal.desktop",
    "new gnome-terminal.desktop",
    "should_show gnome-terminal.desktop",
    "executable gnome-terminal.desktop",
    "id gnome-terminal.desktop",
    "launch gnome-terminal.desktop",
]


def _read_text(path: Path, label: str) -> str:
    if not isinstance(path, Path):
        raise FakeGioEvidenceError("path must be a pathlib.Path")
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise FakeGioEvidenceError(f"cannot read {label}: {path}") from exc


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _parse_report(text: str, expected_names: Sequence[str],
                  expected_summary: str, label: str) -> Dict[str, str]:
    """Parse one CASE_PASS-per-line report, failing closed on any anomaly."""
    if not isinstance(text, str) or not isinstance(expected_names, (list, tuple)):
        raise FakeGioEvidenceError("invalid report arguments")
    details: Dict[str, str] = {}
    summary = ""
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("CASE_FAIL:"):
            raise FakeGioEvidenceError(f"{label}: CASE_FAIL present: {line}")
        if line.startswith("CASE_PASS: "):
            body = line[len("CASE_PASS: "):]
            if " | " not in body:
                raise FakeGioEvidenceError(f"{label}: malformed CASE_PASS: {line}")
            name, detail = body.split(" | ", 1)
            if name in details:
                raise FakeGioEvidenceError(f"{label}: duplicate case {name}")
            details[name] = detail.strip()
        elif line.startswith("SUMMARY: "):
            if summary:
                raise FakeGioEvidenceError(f"{label}: duplicate SUMMARY")
            summary = line
        elif line.startswith("DEBUG_MESSAGES:"):
            continue
        else:
            raise FakeGioEvidenceError(f"{label}: unexpected line: {line}")
    if list(details) != list(expected_names):
        raise FakeGioEvidenceError(
            f"{label}: case set/order mismatch: {list(details)}"
        )
    if summary != expected_summary:
        raise FakeGioEvidenceError(
            f"{label}: expected {expected_summary!r}, got {summary!r}"
        )
    return details


def _check_mapping_calls(name: str, detail: str) -> List[str]:
    prefix = "can=1 launch=1 calls="
    if not detail.startswith(prefix):
        raise FakeGioEvidenceError(f"{name}: unexpected detail {detail!r}")
    calls = detail[len(prefix):].split(" > ")
    expected = EXPECTED_MAPPING_CALLS[name]
    if calls != expected:
        raise FakeGioEvidenceError(
            f"{name}: expected calls {expected!r}, got {calls!r}"
        )
    return calls


def _check_sources(check_text: str) -> Dict[str, str]:
    found: Dict[str, str] = {}
    for raw in check_text.splitlines():
        parts = raw.split()
        if len(parts) != 2:
            raise FakeGioEvidenceError(f"malformed source hash line: {raw!r}")
        digest, name = parts
        # MSYS2 sha256sum emits "hash *name" (binary marker); Linux emits
        # "hash  name". Accept both, nothing else.
        name = name[1:] if name.startswith("*") else name
        if not name or name in found:
            raise FakeGioEvidenceError(f"duplicate source hash entry: {name}")
        found[name] = digest
    if found != SOURCE_SHA256:
        raise FakeGioEvidenceError("production source SHA-256 set mismatch")
    return dict(found)


def assess(log_dir: Path, verify_sources: bool = True) -> dict:
    """Validate fixture logs and return a bounded synthetic evidence record."""
    if not isinstance(log_dir, Path):
        raise FakeGioEvidenceError("log_dir must be a pathlib.Path")
    fixture_text = _read_text(log_dir / "gio-fixture.log", "gio-fixture.log")
    capability_text = _read_text(log_dir / "gio-capability.log",
                                "gio-capability.log")
    fallback_text = _read_text(log_dir / "gio-fallback.log", "gio-fallback.log")
    call_text = _read_text(log_dir / "fake-gio-call-log.txt", "call log")

    fixture_cases = _parse_report(
        fixture_text, CORE_CASE_NAMES,
        "SUMMARY: cases=11 result=ALL_PASS", "gio-fixture.log",
    )
    capability_cases = _parse_report(
        capability_text, CAPABILITY_CASE_NAMES,
        "SUMMARY: cases=5 result=ALL_PASS", "gio-capability.log",
    )
    fallback_cases = _parse_report(
        fallback_text, FALLBACK_CASE_NAMES,
        "SUMMARY: cases=1 result=ALL_PASS", "gio-fallback.log",
    )

    mapping: Dict[str, List[str]] = {}
    for name in EXPECTED_MAPPING_CALLS:
        mapping[name] = _check_mapping_calls(name, fixture_cases[name])
    refusals: Dict[str, str] = {}
    for name, expected in EXPECTED_REFUSAL_DETAILS.items():
        source = fallback_cases if name in FALLBACK_CASE_NAMES else (
            capability_cases if name in CAPABILITY_CASE_NAMES else fixture_cases)
        if source[name] != expected:
            raise FakeGioEvidenceError(
                f"{name}: expected detail {expected!r}, got {source[name]!r}"
            )
        refusals[name] = source[name]

    actual_calls = [line.strip() for line in call_text.splitlines() if line.strip()]
    if actual_calls != EXPECTED_FINAL_CALL_LOG:
        raise FakeGioEvidenceError(
            f"final fake-GIO call log mismatch: {actual_calls!r}"
        )

    sources: Dict[str, str] = {}
    if verify_sources:
        sources = _check_sources(
            _read_text(log_dir / "source-sha256-check.txt", "source sha256 check")
        )

    artifacts = {
        name: _sha256_bytes(path.read_bytes())
        for name, path in (
            ("gio-fixture.log", log_dir / "gio-fixture.log"),
            ("gio-capability.log", log_dir / "gio-capability.log"),
            ("gio-fallback.log", log_dir / "gio-fallback.log"),
            ("fake-gio-call-log.txt", log_dir / "fake-gio-call-log.txt"),
        )
    }
    return {
        "schema": 1,
        "fixture": "synthetic-fake-gio-system-app-launcher",
        "status": "PASS",
        "classification": "SYNTHETIC",
        "linux_mint": False,
        "real_gio": False,
        "real_desktop_launch": False,
        "visual_approval": False,
        "screen_reader": "NOT_RUN",
        "source_sha256": sources,
        "case_count": len(fixture_cases) + len(capability_cases)
        + len(fallback_cases),
        "case_groups": {
            "core": len(fixture_cases),
            "capability": len(capability_cases),
            "no_gio_fallback": len(fallback_cases),
        },
        "mapping": mapping,
        "refusals": refusals,
        "final_call_log": actual_calls,
        "artifact_sha256": artifacts,
        "provenance": (
            "Unmodified SystemAppLauncher sources + fake GIO shim + real Qt6 "
            "Core objects; no GLib/GIO dev package, desktop database, X "
            "server or application process."
        ),
    }


def write_evidence(evidence: dict, output: Path) -> None:
    if not isinstance(output, Path):
        raise FakeGioEvidenceError("output must be a pathlib.Path")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(evidence, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate synthetic fake-GIO fixture logs and emit evidence."
    )
    parser.add_argument("--log-dir", required=True, type=Path,
                        help="directory written by run_fixture.sh")
    parser.add_argument("--output", required=True, type=Path,
                        help="JSON evidence file to write")
    parser.add_argument("--no-source-check", action="store_true",
                        help="skip source hash check (local harness use only)")
    args = parser.parse_args(argv)
    try:
        evidence = assess(args.log_dir, verify_sources=not args.no_source_check)
        write_evidence(evidence, args.output)
    except FakeGioEvidenceError as exc:
        print(f"FAKE_GIO_EVIDENCE_GATE_FAIL: {exc}", file=sys.stderr)
        return 1
    print(
        "FAKE_GIO_EVIDENCE_GATE_PASS: "
        f"cases={evidence['case_count']} classification=SYNTHETIC mint=false "
        f"output={args.output}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
