#!/usr/bin/env python3
"""Name the kind of every pin, and ratchet the bad kinds down one file at a time.

A *pin* is an assertion that requires a literal to be present in live product
source, or that compares a stored digest with a freshly computed one.  The
repository already audits pins for *freshness* (``tools/qa/pin_audit.py``) and
counts *defect-pinning* assertions (``tools/qa/bug_pinning_tests.py``, #1050:
1,201 across 93 files).  Neither answers the question a reviewer has to answer
when a pin turns red: may a literal digest pin this kind of thing at all?

This module answers that, per pin.  Every pin is exactly one of five kinds:

===================  ======================================================
kind                 what the pinned value is
===================  ======================================================
``byte-freeze``      bytes that must not change: a frozen asset, a wire
                     format, a shipped artifact, a git blob
``output-digest``    a digest the test computes from an input it holds,
                     where the output itself is the contract
``source-shape``     a code expression or statement required to be written
                     a particular way
``literal-presence`` a literal token required to occur in source: copy, an
                     ``objectName``, a property binding, a constant
``mirror``           another test's expectation re-read from that test's text
===================  ======================================================

Only the first two are legitimate.  A correct fix to behaviour does not
change frozen bytes or a documented output, so those pins cannot block it.
The other three can: the fix changes the source in exactly the place they
pinned, so the easiest way to get green again is to edit the literal, which
teaches the next reader to do the same.

A sixth label, ``not-a-pin``, covers assertions that require text to be
*absent* (``assertNotIn``/``assertNotRegex``/``assertNotEqual``) or that read
parsed data.  They are reported so nothing is silently dropped, but they pin
no value and are never ratcheted.

The ratchet
-----------
``CEILINGS`` is the bad-kind count (``source-shape`` + ``literal-presence`` +
``mirror``) of every test file at ``BASELINE_COMMIT``.  A file may sit at its
ceiling or below it and may never rise above it.  A file absent from
``CEILINGS`` starts at zero, so a new test file cannot add a single bad pin.
The ceiling is an absolute number, not a percentage: improving one file never
buys headroom for another, and nothing is ever auto-raised.  Lower a ceiling
only by fixing the file, never by editing this dict to match a regression.

    >>> ledger = Ledger({"tests/a.py": 3, "tests/b.py": 0})
    >>> ledger.check({"tests/a.py": 2}).ok        # improvement is allowed
    True
    >>> ledger.check({"tests/a.py": 3}).ok        # staying put is allowed
    True
    >>> ledger.check({"tests/a.py": 4}).ok        # a regression is refused
    False
    >>> ledger.check({"tests/new.py": 1}).ok      # a new file starts at zero
    False

Repair is one sentence per kind, and no sentence says "loosen the assertion":
see ``REPAIR``.  Each says what to assert *instead*.

Usage
    python tools/qa/pin_kind.py explain
    python tools/qa/pin_kind.py ledger [--findings PATH] [--top N]

``ledger`` without ``--findings`` prints the ``BASELINE_COMMIT`` snapshot.
``bug_pinning_tests.py json`` writes the live findings this module classifies:

    python tools/qa/bug_pinning_tests.py json --root . > findings.json
    python tools/qa/pin_kind.py ledger --findings findings.json

Exit codes
    0  a ledger was printed and every file is at or below its ceiling
    1  ``--findings`` supplied and at least one file is above its ceiling
    2  the findings file is missing or malformed
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Mapping, Sequence

ROOT = Path(__file__).resolve().parents[2]

#: The trunk commit the ceilings were measured on.
BASELINE_COMMIT = "51be4015"

KINDS: tuple[str, ...] = (
    "byte-freeze",
    "output-digest",
    "source-shape",
    "literal-presence",
    "mirror",
)
LEGITIMATE_KINDS: tuple[str, ...] = ("byte-freeze", "output-digest")
BAD_KINDS: tuple[str, ...] = ("source-shape", "literal-presence", "mirror")
NOT_A_PIN = "not-a-pin"
ALL_KINDS: tuple[str, ...] = KINDS + (NOT_A_PIN,)

#: What a pin of each kind would fail on.
FAILS_ON: Mapping[str, str] = {
    "byte-freeze": (
        "a deliberate re-freeze of the frozen bytes; a behavioural fix does "
        "not change them"
    ),
    "output-digest": (
        "a change to the documented output for a fixed input; the input and "
        "the output are pinned together, so the change is a deliberate "
        "re-freeze"
    ),
    "source-shape": (
        "any rewrite of the pinned expression or statement, including a "
        "behaviour-preserving refactor and the correct fix"
    ),
    "literal-presence": (
        "any change to the pinned literal (copy, objectName, constant), "
        "including the correct one"
    ),
    "mirror": (
        "any change to the other test's table or line, which the fix must "
        "then make twice"
    ),
    NOT_A_PIN: (
        "nothing: it requires text to be absent, or reads parsed data, so "
        "removing the bad token keeps it green"
    ),
}

#: Whether a correct fix to behaviour could fail the pin.
CORRECT_FIX_CAN_TRIP: Mapping[str, bool] = {
    "byte-freeze": False,
    "output-digest": False,
    "source-shape": True,
    "literal-presence": True,
    "mirror": True,
    NOT_A_PIN: False,
}

#: One sentence per kind: what to assert instead.  Never "loosen the
#: assertion" -- a looser assertion still pins the same wrong thing.
REPAIR: Mapping[str, str] = {
    "byte-freeze": (
        "Leave it alone: bytes that must not change are the only thing a "
        "literal digest may pin."
    ),
    "output-digest": (
        "Keep the input that produces the digest beside it and re-freeze "
        "deliberately when the documented output changes."
    ),
    "source-shape": (
        "Assert the decision the product makes for a given input -- call the "
        "function with a fixture and check the returned value -- instead of "
        "requiring its source text to be written a particular way."
    ),
    "literal-presence": (
        "Assert the value the literal produces at runtime -- the objectName, "
        "property or signal payload a caller actually observes -- instead of "
        "the literal's presence in the source."
    ),
    "mirror": (
        "State the property once in the test that owns it and have the other "
        "test call that assertion, instead of re-reading the other test's "
        "text."
    ),
    NOT_A_PIN: "No repair needed: nothing is pinned.",
}

_NEGATIVE_ASSERTIONS = frozenset(
    {"assertNotIn", "assertNotRegex", "assertNotEqual"})
# A digest computed inside the test from a value it already holds.
_IN_TEST_DIGEST = re.compile(
    r"(?:\.hexdigest\s*\(|content_digest\s*\(|digest_for\s*\(|"
    r"_digest_hex\s*\()")
# A digest of bytes read from disk or git, i.e. a frozen artifact.
_FILE_DIGEST = re.compile(r"read_bytes|sha256_file|git_blob_sha1|blob_sha")

#: Bad-kind counts per test file on ``BASELINE_COMMIT``.  These are ceilings.
CEILINGS: Mapping[str, int] = {
    "tests/test_classic_source.py": 129,
    "tests/test_classic_files_browser.py": 61,
    "tests/test_classic_quick_controls_state.py": 61,
    "tests/test_c100_guest_launch_script.py": 57,
    "tests/test_classic_notification_center.py": 50,
    "tests/test_classic_shared_icon_framing.py": 46,
    "tests/test_classic_overlay_focus.py": 45,
    "tests/test_classic_settings_reachability.py": 38,
    "tests/test_c100_notification_center_model_wiring.py": 33,
    "tests/test_classic_shell_menus.py": 30,
    "tests/test_classic_shell_menu_polish.py": 28,
    "tests/test_c100_menu_model.py": 27,
    "tests/test_classic_default_owner_icons_optin_128c973.py": 26,
    "tests/test_c100_quick_controls_power_row.py": 25,
    "tests/test_classic_files_file_manager_launch.py": 24,
    "tests/test_classic_file_manager_intent.py": 23,
    "tests/test_classic_menu_geometry.py": 23,
    "tests/test_agent55_visual_defect_regression.py": 21,
    "tests/test_classic_desktop_integration.py": 20,
    "tests/test_dock_alignment.py": 19,
    "tests/test_rounded_dock_color_tux.py": 19,
    "tests/test_classic_dock_frozen.py": 17,
    "tests/test_quick_controls_host_state.py": 17,
    "tests/test_classic_error_feedback_consistency.py": 16,
    "tests/test_classic_files_forward_navigation.py": 15,
    "tests/test_c100_runbook_flags.py": 14,
    "tests/test_shell_host.py": 14,
    "tests/test_classic_files_contract_alignment.py": 13,
    "tests/test_five_dock_centering.py": 13,
    "tests/test_c100_accessibility_screen_reader_metadata.py": 12,
    "tests/test_classic_mail_dock_integration.py": 12,
    "tests/test_c100_launcher_runtime_catalog.py": 11,
    "tests/test_classic_overlay_order.py": 11,
    "tests/test_classic_preview_menu.py": 11,
    "tests/test_pe082_screen_reader_metadata_completeness.py": 11,
    "tests/test_approved_art.py": 10,
    "tests/test_c100_acceptance_script_contract.py": 9,
    "tests/test_reliability_99_gate_matrix.py": 9,
    "tests/test_c100_acceptance_run_script.py": 8,
    "tests/test_classic_qt_source.py": 7,
    "tests/test_pe080_native_catalog_integration_boundary.py": 7,
    "tests/test_approved_manifest_contract.py": 6,
    "tests/test_c100_preferences_store.py": 6,
    "tests/test_c100_reliability_startup_checkpoints.py": 6,
    "tests/test_classic_browser_dock_integration.py": 6,
    "tests/test_classic_cli_argument_validation.py": 6,
    "tests/test_classic_five_icon_runtime_mode.py": 6,
    "tests/test_c100_native_catalog_producer.py": 5,
    "tests/test_c100_pin_kind_contract.py": 5,
    "tests/test_classic_menu_actions.py": 5,
    "tests/test_classic_menu_click_path.py": 5,
    "tests/test_classic_remaining_dock_integration.py": 5,
    "tests/test_classic_wallpaper_path.py": 5,
    "tests/test_icon_set.py": 5,
    "tests/test_nd041_native_settings_controls_wiring.py": 5,
    "tests/test_c100_dock_autohide_state.py": 4,
    "tests/test_c100_overlay_order_source.py": 4,
    "tests/test_c100_qml_tree_integrity.py": 4,
    "tests/test_disk_pressure_fault.py": 4,
    "tests/test_nd038_compiled_catalog_refresh.py": 4,
    "tests/test_pe025_display_change_response.py": 4,
    "tests/test_quick_controls_host_injection.py": 4,
    "tests/test_authority_manifest.py": 3,
    "tests/test_c100_dock_display_geometry_contract.py": 3,
    "tests/test_c100_installer_preview_install_plan.py": 3,
    "tests/test_c100_notification_host_snapshot.py": 3,
    "tests/test_c100_test_shards.py": 3,
    "tests/test_classic_window_activation_host.py": 3,
    "tests/test_native_host_event_compiled_contract.py": 3,
    "tests/test_pe003_launcher_catalog_runtime_bridge.py": 3,
    "tests/test_c100_badge_context_property.py": 2,
    "tests/test_c100_plasmoid_running_state.py": 2,
    "tests/test_c100_settings_corrupt_config_recovery.py": 2,
    "tests/test_classic_a11y_names.py": 2,
    "tests/test_core_capability_cli.py": 2,
    "tests/test_host_event_bounded_lifetime.py": 2,
    "tests/test_pe075_display_scaling_contracts.py": 2,
    "tests/test_c100_canopy_release_gate.py": 1,
    "tests/test_c100_classic_keyboard_accessibility.py": 1,
    "tests/test_c100_host_shell_readiness_snapshot.py": 1,
    "tests/test_c100_plasmoid_launcher_contract.py": 1,
    "tests/test_c100_settings_persisted_preferences.py": 1,
    "tests/test_c100_windows_wayland_portal_capabilities.py": 1,
    "tests/test_ci_fault_injection_regressions.py": 1,
    "tests/test_classic_dock_interaction.py": 1,
    "tests/test_classic_launcher_grid.py": 1,
    "tests/test_five_production_pack_version_gate.py": 1,
    "tests/test_foss_evidence.py": 1,
    "tests/test_host_event_ceiling_contracts.py": 1,
    "tests/test_notifications_host_event_source.py": 1,
    "tests/test_pe107_virtual_desktop_switch_contract.py": 1,
    "tests/test_safe_uri_open_gate_matrix.py": 1,
}

#: One file measured in the 1050 audit was retired after that baseline.
#: Its ceiling is not a live ratchet entry, but the audit totals include it.
RETIRED_BASELINE_CEILINGS: Mapping[str, int] = {
    "tests/test_mint_classic_qt_smoke.py": 2,
}

#: Kind counts across the whole test tree on ``BASELINE_COMMIT``.
BASELINE_BY_KIND: Mapping[str, int] = {
    "byte-freeze": 62,
    "output-digest": 7,
    "source-shape": 445,
    "literal-presence": 754,
    "mirror": 2,
    NOT_A_PIN: 330,
}
BASELINE_BAD = 1201
BASELINE_BAD_FILES = 93


class PinKindError(ValueError):
    """A pin or findings document could not be classified."""


@dataclass(frozen=True)
class Pin:
    """One assertion, in the shape ``bug_pinning_tests.py`` reports it."""

    path: str
    assertion: str
    subject: str
    klass: str
    reason: str = ""
    line: int = 0
    test: str = ""

    @classmethod
    def from_finding(cls, finding: Mapping[str, object]) -> "Pin":
        try:
            return cls(
                path=str(finding["path"]),
                assertion=str(finding["assertion"]),
                subject=str(finding.get("subject", "")),
                klass=str(finding["klass"]),
                reason=str(finding.get("reason", "")),
                line=int(finding.get("line", 0) or 0),
                test=str(finding.get("test", "")),
            )
        except KeyError as error:
            raise PinKindError("finding has no %s" % error) from error


@dataclass(frozen=True)
class ClassifiedPin:
    pin: Pin
    kind: str
    fails_on: str
    correct_fix_can_trip: bool
    repair: str

    @property
    def legitimate(self) -> bool:
        return self.kind in LEGITIMATE_KINDS

    @property
    def is_bad(self) -> bool:
        return self.kind in BAD_KINDS


def classify_kind(pin: Pin) -> str:
    """Return the kind of one pin.

    The audit's three bad classes map one-to-one.  Its single ``legitimate``
    class covers three different things, so it is split here: a negative
    assertion or an assertion over parsed data pins no value
    (``not-a-pin``); a digest the test computes from a value it holds is an
    ``output-digest``; every other digest is a ``byte-freeze``.
    """
    if pin.klass == "source-shape":
        return "source-shape"
    if pin.klass == "literal-presence":
        return "literal-presence"
    if pin.klass == "mirror-of-mirror":
        return "mirror"
    if pin.klass != "legitimate":
        raise PinKindError("unknown audit class %r" % pin.klass)
    if pin.assertion in _NEGATIVE_ASSERTIONS:
        return NOT_A_PIN
    if "parsed data" in pin.reason:
        return NOT_A_PIN
    if "digest" in pin.reason or "checksum" in pin.reason:
        if _IN_TEST_DIGEST.search(pin.subject) and not _FILE_DIGEST.search(
                pin.subject):
            return "output-digest"
        return "byte-freeze"
    if "frozen bytes" in pin.reason:
        return "byte-freeze"
    return NOT_A_PIN


def classify(pin: Pin) -> ClassifiedPin:
    """Classify one pin into kind, failure mode, trippability and repair."""
    kind = classify_kind(pin)
    return ClassifiedPin(
        pin=pin,
        kind=kind,
        fails_on=FAILS_ON[kind],
        correct_fix_can_trip=CORRECT_FIX_CAN_TRIP[kind],
        repair=REPAIR[kind],
    )


def counts_by_kind(pins: Iterable[Pin]) -> dict[str, int]:
    """Count pins per kind, including ``not-a-pin``, with zeroes filled in."""
    counts = {kind: 0 for kind in ALL_KINDS}
    for pin in pins:
        counts[classify_kind(pin)] += 1
    return counts


def bad_counts(pins: Iterable[Pin]) -> dict[str, int]:
    """Bad-kind counts per file; files with none are omitted."""
    counts: dict[str, int] = {}
    for pin in pins:
        if classify_kind(pin) in BAD_KINDS:
            counts[pin.path] = counts.get(pin.path, 0) + 1
    return counts


def load_findings(source: object) -> list[Pin]:
    """Load ``bug_pinning_tests.py json`` output from a path or a document."""
    if isinstance(source, (str, Path)):
        path = Path(source)
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise PinKindError("cannot read findings %s: %s"
                               % (path, error)) from error
    else:
        document = source
    if isinstance(document, Mapping):
        findings = document.get("findings")
    elif isinstance(document, list):
        findings = document
    else:
        findings = None
    if not isinstance(findings, list):
        raise PinKindError("findings document has no 'findings' list")
    return [Pin.from_finding(finding) for finding in findings]


@dataclass(frozen=True)
class Row:
    """One file's ceiling and its count today."""

    path: str
    ceiling: int
    count: int

    @property
    def delta(self) -> int:
        return self.count - self.ceiling

    @property
    def at_or_below(self) -> bool:
        return self.count <= self.ceiling


@dataclass(frozen=True)
class LedgerResult:
    ok: bool
    regressions: tuple[Row, ...]
    improvements: tuple[Row, ...]


class Ledger:
    """The ratchet: fixed per-file ceilings for bad-kind counts."""

    def __init__(self, ceilings: Mapping[str, int] | None = None) -> None:
        source = CEILINGS if ceilings is None else ceilings
        self.ceilings = {path: int(value) for path, value in source.items()}

    def rows(self, counts: Mapping[str, int]) -> list[Row]:
        paths = set(self.ceilings) | {path for path, n in counts.items() if n}
        return [
            Row(path=path, ceiling=self.ceilings.get(path, 0),
                count=int(counts.get(path, 0)))
            for path in sorted(paths)
        ]

    def check(self, counts: Mapping[str, int]) -> LedgerResult:
        rows = self.rows(counts)
        regressions = tuple(row for row in rows if not row.at_or_below)
        improvements = tuple(row for row in rows if row.delta < 0)
        return LedgerResult(ok=not regressions, regressions=regressions,
                            improvements=improvements)

    def top(self, counts: Mapping[str, int], limit: int = 10) -> list[Row]:
        rows = [row for row in self.rows(counts) if row.count]
        rows.sort(key=lambda row: (-row.count, row.path))
        return rows[:limit]

    def stale(self, root: Path = ROOT) -> list[str]:
        """Ceilings whose file no longer exists, so the ratchet is current."""
        return [path for path in sorted(self.ceilings)
                if not (Path(root) / path).is_file()]


def render(counts: Mapping[str, int], ledger: Ledger | None = None,
           top: int = 10, commit: str = BASELINE_COMMIT) -> str:
    """Render the ledger: every file, its ceiling, today's count, top ten."""
    ledger = ledger or Ledger()
    rows = ledger.rows(counts)
    width = max([len(row.path) for row in rows] + [4])
    lines = [
        "Pin kind ledger (baseline %s)" % commit,
        "%-*s  %7s  %5s  %5s" % (width, "file", "ceiling", "today", "delta"),
    ]
    for row in sorted(rows, key=lambda item: (-item.count, item.path)):
        lines.append("%-*s  %7d  %5d  %+5d"
                     % (width, row.path, row.ceiling, row.count, row.delta))
    result = ledger.check(counts)
    lines.append("")
    lines.append("%d file(s); ceilings %d; today %d; %d regression(s)"
                 % (len(rows), sum(row.ceiling for row in rows),
                    sum(row.count for row in rows), len(result.regressions)))
    lines.append("")
    lines.append("Top %d files by bad-kind total:" % top)
    for index, row in enumerate(ledger.top(counts, top), 1):
        lines.append("  %2d. %4d  %s  (ceiling %d)"
                     % (index, row.count, row.path, row.ceiling))
    return "\n".join(lines)


def explain() -> str:
    lines = ["%-18s %-6s %s" % ("kind", "trip?", "repair")]
    for kind in ALL_KINDS:
        lines.append("%-18s %-6s %s"
                     % (kind,
                        "yes" if CORRECT_FIX_CAN_TRIP[kind] else "no",
                        REPAIR[kind]))
    return "\n".join(lines)


def _baseline_counts() -> dict[str, int]:
    return dict(CEILINGS)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("mode", nargs="?", default="explain",
                        choices=("explain", "ledger"))
    parser.add_argument("--findings", help="bug_pinning_tests.py json output")
    parser.add_argument("--top", type=int, default=10)
    arguments = parser.parse_args(argv)
    if arguments.mode == "explain":
        print(explain())
        return 0
    ledger = Ledger()
    if arguments.findings:
        try:
            pins = load_findings(arguments.findings)
        except PinKindError as error:
            print("FAIL: %s" % error, file=sys.stderr)
            return 2
        counts = bad_counts(pins)
        commit = "live findings"
    else:
        counts = _baseline_counts()
        commit = BASELINE_COMMIT
    print(render(counts, ledger, arguments.top, commit))
    return 0 if ledger.check(counts).ok else 1


if __name__ == "__main__":
    sys.exit(main())
