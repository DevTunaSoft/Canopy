"""C100 live inventory: the pin audit must see every pin the tree carries.

``tools/qa/pin_audit.py`` recomputes the pin tables it knows about, but nothing
checks that its inventory *is* the tree's inventory, so a pin table added
tomorrow would be audited by nobody.  This module rebuilds the inventory with
an independent reader -- ``ast`` for Python tables and ``json`` for the
approved manifest -- and holds the tool to it:

* no invented pins: every pin the audit reports must exist in the tree, with
  the same recorded digest, in the same table, under the same key;
* no silent misses: every pin the tree carries must be either reported by the
  audit or named in ``GAP`` with the reason it is not;
* the entries must add up, not merely the set of tables;
* every gap pin whose source is determinable is recomputed with the same
  projection its owning test uses, and the rest are reported as unverified
  with the reason, never assumed.

``GAP`` is the freeze.  A new pin table -- or a new entry in an existing table
-- lands in neither the audit's report nor ``GAP``, and
``closure_failure_text`` names it.  The failure is also the remedy: for an
unrostered pin it prints the module and line that declare it, the file the
recorded digest pins (resolved by recomputing the projection, never by
trusting the value), and the exact ``Gap(...)`` source line to add.  A pin
nobody rostered is an authority nobody reviewed, so this stays a failure --
never a warning -- and the message says which line makes it pass.
"""
from __future__ import annotations

import ast
import functools
import json
import re
import tempfile
import unittest
from dataclasses import dataclass
from pathlib import Path

from tools.qa import pin_audit

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required

# Measured per site over three runs of this module at this tip (2026-12-04,
# loaded host): the slowest child took 1.32 s, the median child
# 0.31 s.  The bound is six times the median, never less than twice the
# slowest observation, rounded up to a 30 s multiple; the per-site table is
# pinned in tests/test_c100_subprocess_bounds.py (MEASUREMENTS).
CHILD_TIMEOUT_SECONDS = 30

REPO, HEX40, HEX64 = (
    Path(__file__).resolve().parents[1],
    re.compile(r"^[0-9a-f]{40}$"),
    re.compile(r"^[0-9a-f]{64}$"),
)
# The discovery rule: a constant is a pin candidate when its name says so, or
# when its literal value is a table of digests keyed by string.
PIN_NAME = re.compile(r"SHA256|SHA1|(?:^|_)SHA$")
# Cheap pre-filter so 461 test modules are not all parsed: a pin table must
# contain a 40/64-digit hex run, and a named digest constant must be assigned.
HEX_RUN = re.compile(r"[0-9a-f]{40,64}")
SHA_ASSIGN = re.compile(
    r"(?m)^[A-Za-z0-9_]*(?:SHA256|SHA1|SHA)[^=\n]*=")

# Where pin tables live.  ``tools/`` is not scanned wholesale: those modules
# carry build and licence digests that are not visual/asset pins.  The two
# tool modules listed here are scanned because the audit reports one of them
# (``PROTECTED_FILES``) and discloses the other (``check_wallpaper``).
TESTS_DIR = "tests"
TOOL_TABLES = (
    "tools/check_wallpaper.py",
    "tools/protected_asset_guard.py",
)
MANIFEST, MANIFEST_TABLE = "prototype/classic/assets/approved/manifest.json", "manifest.json"


@dataclass(frozen=True)
class Gap:
    """One pin the audit does not recompute, and why it is not."""

    module: str
    table: str
    entry: str
    how: str            # projection key; see ``projection``
    reason: str = ""
    declared: bool = False  # named in pin_audit.NOT_AUDITED

    @property
    def key(self) -> tuple[str, str, str]:
        return (self.module, self.table, self.entry)


# ---------------------------------------------------------------------------
# The audit's disclosed omissions, mirrored so drift is visible.
# ---------------------------------------------------------------------------

_GAP = (
    # tests/test_classic_dock_frozen.py: scalar git-blob pins of the settled
    # dock, read through ``git show HEAD:<path>``.
    Gap("tests/test_classic_dock_frozen.py", "DOCK_TILE_GIT_BLOB_SHA1", "",
        "git-blob:prototype/classic/DockTile.qml"),
    Gap("tests/test_classic_dock_frozen.py", "APPROVED_MANIFEST_GIT_BLOB_SHA1", "",
        "git-blob:prototype/classic/assets/approved/manifest.json"),
    # tests/test_classic_default_owner_icons_optin_128c973.py: the eight owner
    # preview icons are hashed by the owning test and recorded in the manifest.
    *(
        Gap("tests/test_classic_default_owner_icons_optin_128c973.py",
            "EXPECTED_HASHES", name,
            "sha256:prototype/classic/assets/owner_icons_20261126/icons/"
            + name + ".png")
        for name in ("Browser", "Mail", "Files", "Calendar", "Photos",
                     "Music", "Terminal", "Settings")
    ),
    # The owner-icon source ZIP was delivered out of tree; only its digest is
    # committed, so the bytes cannot be re-derived here.
    Gap("tests/test_classic_default_owner_icons_optin_128c973.py",
        "SOURCE_ZIP_SHA256", "",
        "unverified",
        "the owner-icon source ZIP is not committed; the digest is recorded "
        "in manifest.json source_zip_sha256 and copied into main.cpp"),
    # tests/test_classic_wallpaper_path.py: the approved master wallpaper.
    Gap("tests/test_classic_wallpaper_path.py", "APPROVED_SHA256", "",
        "sha256:prototype/classic/assets/approved/wallpaper/"
        "Canopy_Classic_Master_Wallpaper_1920x1080.png"),
    # tests/test_classic_window_activation_host.py: LF-normalised whole-file
    # digests of the PR #573 state component.
    Gap("tests/test_classic_window_activation_host.py", "PR573_HEADER_SHA", "",
        "text-sha256:prototype/classic/WindowActivationState.h"),
    Gap("tests/test_classic_window_activation_host.py", "PR573_SOURCE_SHA", "",
        "text-sha256:prototype/classic/WindowActivationState.cpp"),
    # tests/test_classic_five_icon_runtime_mode.py: byte identity of the merged
    # PR #580 renderer.
    Gap("tests/test_classic_five_icon_runtime_mode.py",
        "PROVIDER_SHA256_AT_A3714EF", "",
        "sha256:prototype/classic/RoundedDockIconProvider.cpp",
        declared=True),
    # tests/test_five_dock_centering.py: the constant is only asserted to
    # appear in the acceptance document; the normalised pack it names is a Qt
    # export that is not in the tree.
    Gap("tests/test_five_dock_centering.py", "V3_PACK_MANIFEST_SHA256", "",
        "unverified",
        "digest of a normalised v3 render pack produced by "
        "tools/check_five_dock_centering from a Qt export; the pack is not "
        "committed and the constant is only cross-checked against "
        "docs/CLASSIC_FIVE_DOCK_PRODUCTION_ACCEPTANCE.md"),
    # tests/test_native_archive_rebuild.py: the four shipped legal documents.
    *(
        Gap("tests/test_native_archive_rebuild.py", "LEGAL_PINS", name,
            "sha256:" + name)
        for name in ("LICENSE", "LICENSE.GPL-3.0", "NOTICE", "SBOM.json")
    ),
    # ...and the committed shipped package. It is a real tree file now, so
    # the census recomputes this pin from its bytes instead of declaring it
    # unverified; tools/qa/pin_refresh.py moves the digest in its own commit.
    Gap("tests/test_native_archive_rebuild.py", "KPKG_SHA256", "",
        "sha256:scratch/native_build_baseline/build/dist/"
        "org.kde.plasma.canopyclassic-0.1.0-dev-baseline.tar.gz"),
    # tests/test_wallpaper_selection.py: the approved preview wallpaper.
    Gap("tests/test_wallpaper_selection.py", "MANIFEST_WALLPAPER_SHA256", "",
        "sha256:prototype/classic/assets/approved/wallpaper/"
        "canopy-wave-preview.png",
        declared=True),
    # tools/check_wallpaper.py: the same master wallpaper, pinned again in the
    # checker that the wallpaper tests import.
    Gap("tools/check_wallpaper.py", "APPROVED_SHA256", "",
        "sha256:prototype/classic/assets/approved/wallpaper/"
        "Canopy_Classic_Master_Wallpaper_1920x1080.png",
        declared=True),
    # tests/test_c100_settings_launch_wiring.py: the settings-target route pins
    # the rendered half of SettingsPanel.qml with the same projection and the
    # same boundary ("visible: opened") as the PinKind table
    # RENDERED_VISUAL_SHA256 in tests/test_nd041_native_settings_controls_wiring.py.
    # The audit recomputes that table once, for its owning module; this copy is
    # rostered here and recomputed through the same owned function, so the two
    # cannot disagree about the merged bytes.
    Gap("tests/test_c100_settings_launch_wiring.py", "RENDERED_VISUAL_SHA256", "",
        "rendered-half-sha256:prototype/classic/SettingsPanel.qml"),
    # tests/test_classic_build_gate_split.py: the split's fidelity table freezes
    # one digest per preserved case -- the SHA-256 of that case's canonical
    # source as defined in tools/build/tests/test_classic_build_gate.py.  The
    # audit recomputes each one through the census that froze it
    # (``_inventory``), so these are projected rather than rostered unverified:
    # a digest table the audit cannot see is the MAIN_CPP_SHA256 failure again.
    *(
        Gap("tests/test_classic_build_gate_split.py", "BEFORE_SOURCE_SHA256",
            name, pin_audit.SPLIT_FIDELITY
            + ":tests/test_classic_build_gate_split.py#" + name)
        for name in (
            "GreenTests.test_full_gate_selftest_covers_all_negative_controls",
            "GreenTests.test_png_generator_and_strict_parser",
            "GreenTests.test_synthetic_bundle_is_green",
            "NegativeControlTests.test_binary_manifest_hash_mismatch",
            "NegativeControlTests.test_capability_marker_missing",
            "NegativeControlTests.test_manifest_path_traversal",
            "NegativeControlTests.test_missing_selftest_marker",
            "NegativeControlTests.test_reproducibility_hash_mismatch",
            "NegativeControlTests.test_uniform_screenshot",
            "NegativeControlTests.test_untouched_log_hash_mismatch",
            "NegativeControlTests.test_wrong_screenshot_resolution",
            "NegativeControlTests.test_wrong_source_sha",
            "NegativeControlTests.test_wrong_toolchain_record",
            "PinContractTests.test_build_rejects_stale_pin_before_any_build",
            "PinContractTests.test_correct_pin_passes",
            "PinContractTests.test_gate_cli_requires_explicit_source_pin",
            "PinContractTests.test_malformed_pin_fails_closed",
            "PinContractTests.test_no_hardcoded_integration_sha_in_build_script",
            "PinContractTests.test_no_hardcoded_integration_sha_in_gate",
            "PinContractTests.test_stale_pin_fails_closed",
            "RealEvidenceTests.test_real_evidence_if_supplied",
        )
    ),
)

GAP: dict[tuple[str, str, str], Gap] = {gap.key: gap for gap in _GAP}

# Name-matching constants that are not pins of a file.  Frozen so a new one
# cannot slip in unexamined: either it is a placeholder fixture, which this
# test refuses to treat as a pin, or it is a real pin and belongs in GAP.
NON_PINS: dict[tuple[str, str], str] = {
    ("tests/test_c100_classic_keyboard_accessibility.py", "SHA"):
        "synthetic placeholder digest ('a' * 40) for gate fixtures",
    ("tests/test_c100_performance_cold_warm_benchmark.py", "SOURCE_SHA"):
        "synthetic placeholder digest ('1' * 40) for benchmark fixtures",
    ("tests/test_c100_performance_cold_warm_benchmark.py", "BINARY_SHA"):
        "synthetic placeholder digest ('2' * 64) for benchmark fixtures",
    ("tests/test_c100_performance_launch_latency.py", "SHA"):
        "synthetic placeholder digest ('a' * 64) for latency fixtures",
    ("tests/test_classic_keyboard_accessibility_gate.py", "SHA"):
        "synthetic placeholder digest ('a' * 40) for gate fixtures",
    ("tests/test_keyboard_gate_contention.py", "SHA"):
        "synthetic placeholder digest ('a' * 40) for contention fixtures",
    ("tests/test_five_dock_centering.py", "HISTORICAL_CI_EXPORT_SHA256S"):
        "historical exported-manifest digests, documented as not the gate "
        "because software antialiasing makes them runner-dependent",
    ("tools/protected_asset_guard.py", "SHA256_RE"):
        "compiled validation pattern, not a digest",
}

UNVERIFIED = frozenset(gap.key for gap in _GAP if gap.how == "unverified")


# ---------------------------------------------------------------------------
# Independent discovery
# ---------------------------------------------------------------------------

def _python_sources(root: Path):
    """Yield ``(module, text)`` for files that could carry a pin.

    A recorded pin is a literal digest, so a file without a 40- or 64-digit
    hex run cannot carry one; parsing the other 430 test modules would only
    cost time.
    """

    candidates, tests = [], root / TESTS_DIR
    if tests.is_dir():
        candidates.extend(sorted(tests.rglob("*.py")))
    candidates.extend(root / relative for relative in TOOL_TABLES
                      if (root / relative).is_file())
    for path in candidates:
        text = path.read_text(encoding="utf-8-sig")
        if not (HEX_RUN.search(text) or SHA_ASSIGN.search(text)):
            continue
        yield path.relative_to(root).as_posix(), text


def _digest_table(value) -> str | None:
    """Return the table's digest shape, or None when it is not a pin table."""

    if not isinstance(value, dict) or not value:
        return None
    shapes = set()
    for key, entry in value.items():
        if not isinstance(key, str):
            return None
        if isinstance(entry, str) and HEX64.match(entry):
            shapes.add("sha256")
        elif isinstance(entry, str) and HEX40.match(entry):
            shapes.add("sha1")
        elif (isinstance(entry, tuple) and len(entry) == 2
              and isinstance(entry[0], str) and HEX64.match(entry[0])
              and isinstance(entry[1], int)):
            shapes.add("sha256+bytes")
        else:
            return None
    return "+".join(sorted(shapes))


def _scalar_digest(value) -> str | None:
    if isinstance(value, str) and HEX64.match(value):
        return "sha256"
    if isinstance(value, str) and HEX40.match(value):
        return "sha1"
    return None


def _assignments(tree: ast.Module):
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, ast.AnnAssign):
            targets = [node.target]
        else:
            continue
        for target in targets:
            if isinstance(target, ast.Name):
                yield target.id, node.value


def discover(root: Path = REPO
             ) -> tuple[dict[tuple[str, str], tuple[str, dict]], list]:
    """Read every pin table out of ``root`` without importing anything.

    Returns ``(pins, non_pins)`` where ``pins`` maps
    ``(module, table) -> (shape, {entry: recorded})`` and ``non_pins`` lists
    ``(module, name)`` for name-matching constants that are not pins.
    """

    pins: dict[tuple[str, str], tuple[str, dict]] = {}
    non_pins: list[tuple[str, str]] = []
    for module, text in _python_sources(root):
        try:
            tree = ast.parse(text)
        except SyntaxError as error:
            raise AssertionError("cannot parse %s: %s" % (module, error))
        for name, value_node in _assignments(tree):
            named, is_table_literal = bool(PIN_NAME.search(name)), isinstance(value_node, ast.Dict)
            if not named and not is_table_literal:
                continue
            try:
                value = ast.literal_eval(value_node)
            except (ValueError, TypeError, SyntaxError):
                if named:
                    non_pins.append((module, name))
                continue
            table = _digest_table(value) if isinstance(value, dict) else None
            if table is not None:
                pins[(module, name)] = (table, dict(value))
                continue
            scalar = _scalar_digest(value)
            if scalar is not None and named:
                pins[(module, name)] = (scalar, {"": value})
            elif named:
                non_pins.append((module, name))
    return pins, non_pins


def manifest_pins(root: Path = REPO) -> dict[tuple[str, str], tuple[str, dict]]:
    """Read the approved asset manifest the same way ``check_exact`` does."""

    path = root / MANIFEST
    if not path.is_file():
        raise AssertionError("approved manifest missing: " + MANIFEST)
    document = json.loads(path.read_text(encoding="utf-8"))
    icons = document.get("icons") or []
    entries = {"icons[%d]" % index: icon for index, icon in enumerate(icons)}
    entries["wallpaper"] = document.get("wallpaper") or {}
    table = {}
    for label, entry in entries.items():
        digest = entry.get("sha256") if isinstance(entry, dict) else None
        if not isinstance(digest, str) or not HEX64.match(digest):
            raise AssertionError("%s %s has no sha256" % (MANIFEST, label))
        table[label] = digest
    return {(MANIFEST, MANIFEST_TABLE): ("sha256", table)}


def flatten(pins: dict[tuple[str, str], tuple[str, dict]]
            ) -> dict[tuple[str, str, str], str]:
    """``{(module, table, entry): digest}`` for comparison with the audit.

    Byte-counted tables record ``(digest, bytes)``; the digest is what the
    audit compares, so only that half is flattened.
    """

    flat = {}
    for (module, table), (_, entries) in pins.items():
        for entry, recorded in entries.items():
            flat[(module, table, entry)] = (
                recorded[0] if isinstance(recorded, tuple) else recorded)
    return flat


def audit_pins(report: pin_audit.AuditReport
               ) -> dict[tuple[str, str, str], str]:
    """The audit's inventory, with its JSON table normalised to a stable name.

    ``PinKind.table`` for the manifest is a display label ("icons[] +
    wallpaper"); this module keys the manifest by its file name instead so the
    comparison does not depend on the tool's prose.
    """

    pins = {}
    for pin in report.pins:
        table = MANIFEST_TABLE if pin.module == MANIFEST else pin.table
        pins[(pin.module, table, pin.entry)] = pin.recorded
    return pins


def closure_failure_text(discovered, audited, roster) -> str | None:
    """Name every pin either side had that the other lacked, with its remedy.

    ``discovered`` is the tree's inventory, ``audited`` the tool's, ``roster``
    the frozen ``GAP`` keys.  Returns None when the three close exactly.  The
    remedy text is built by the audit so a roster entry is printed in the same
    format ``GAP`` is written in -- the pin, the module and line that declares
    it, the file its digest pins, and the exact ``Gap(...)`` line to add or
    delete.  A key with no remedy is how this failure came to blame the PR
    that added a correct pin.
    """

    return pin_audit.closure_failure_text(
        discovered, audited, roster, root=REPO, declared_at=declared_at,
        roster_detail={gap.key: (gap.how, gap.reason, gap.declared)
                       for gap in GAP.values()})


@functools.lru_cache(maxsize=64)
def declared_at(key: tuple[str, str, str]) -> int | None:
    """The line that declares a pin, so the remedy can send a reader to it."""

    module, table, _ = key
    path = REPO / module
    if not path.is_file():
        return None
    tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    for name, value_node in _assignments(tree):
        if name == table:
            return value_node.lineno
    return None


# ---------------------------------------------------------------------------
# Recomputing a gap pin the way its owning test does
# ---------------------------------------------------------------------------

def projection(how: str) -> str | None:
    """Compute a recorded digest; None when the source is not in the tree.

    The vocabulary and the arithmetic live in the audit so a roster entry this
    test prints is the same one the test later verifies.
    """

    return pin_audit.projection(how, REPO)


# ---------------------------------------------------------------------------
# The comparison
# ---------------------------------------------------------------------------

_TREE: "tuple[dict, dict] | None" = None
_REPORT: "pin_audit.AuditReport | None" = None


def tree() -> tuple[dict, dict]:
    """The tree's own inventory, read once per test module."""

    global _TREE
    if _TREE is None:
        pins, non_pins = discover(REPO)
        pins.update(manifest_pins(REPO))
        _TREE = (pins, non_pins)
    return _TREE


def report() -> pin_audit.AuditReport:
    """The audit's inventory, run once per test module."""

    global _REPORT
    if _REPORT is None:
        _REPORT = pin_audit.audit(REPO)
    return _REPORT


class InventoryTests(unittest.TestCase):
    """The audit's inventory must equal the tree's, entry for entry."""

    @classmethod
    def setUpClass(cls):
        cls.pins, cls.non_pins = tree()
        cls.mine, cls.report = flatten(cls.pins), report()
        cls.theirs, cls.roster = audit_pins(cls.report), set(GAP)

    def test_audit_completed_without_errors(self):
        self.assertEqual(self.report.errors, [])

    def test_audit_recomputes_every_pin_it_reports(self):
        self.assertEqual(self.report.stale, [])
        self.assertEqual(self.report.missing, [])
        self.assertEqual(len(self.report.matched), len(self.report.pins))

    def test_tool_invents_no_pin(self):
        """Every reported pin must exist in the tree, under the same key."""

        invented = sorted(set(self.theirs) - set(self.mine))
        self.assertEqual(invented, [], "audit reports pins that do not exist: "
                         + repr(invented))
        for key, recorded in sorted(self.theirs.items()):
            with self.subTest(pin=key):
                self.assertIn(key, self.mine)
                self.assertEqual(recorded, self.mine[key],
                                 "recorded digest differs from the tree")

    def test_tool_audits_every_entry_of_the_tables_it_claims(self):
        """A table reported by the audit must be reported completely."""

        audited_tables = sorted({(key[0], key[1]) for key in self.theirs})
        self.assertTrue(audited_tables)
        for module, table in audited_tables:
            with self.subTest(table=(module, table)):
                self.assertIn((module, table), self.pins)
                mine = {entry for (mod, tab, entry) in self.mine
                        if (mod, tab) == (module, table)}
                theirs = {entry for (mod, tab, entry) in self.theirs
                          if (mod, tab) == (module, table)}
                self.assertEqual(theirs, mine,
                                 "%s:%s audited %d of %d entries"
                                 % (module, table, len(theirs), len(mine)))

    def test_inventory_closes_exactly(self):
        text = closure_failure_text(self.mine, self.theirs, self.roster)
        self.assertIsNone(text, text)

    def test_counts_match_not_just_the_tables(self):
        """The totals are derived, because a hand-edited total goes stale.

        A literal here makes the honest one-line addition -- a pin plus its
        ``Gap`` entry -- fail until a third, unrelated number is also changed.
        That is how a correct pin came to look like a broken PR.  The
        identities below hold for every inventory; the floors keep a deletion
        from passing as "smaller now".
        """

        self.assertEqual(len(self.mine), len(self.theirs) + len(self.roster))
        self.assertGreaterEqual(len(self.mine), 72)
        self.assertGreaterEqual(len(self.theirs), 50)
        # The floor moved down by exactly one because one gap became a pin this
        # audit recomputes: MAIN_CPP_SHA256 left the roster, and the committed
        # blob id beside it (MAIN_CPP_GIT_BLOB_SHA1, previously not even
        # discovered) became a recomputed pin too.  Total pins rose by one, so
        # the identity above still holds and no pin was dropped.
        self.assertGreaterEqual(len(self.roster), 22)
        # One table per (module, table) key: no table is half-reported.
        self.assertEqual(len(self.pins),
                         len({(module, table) for (module, table, _)
                              in self.mine}))
        self.assertGreaterEqual(len(self.pins), 20)
        self.assertGreaterEqual(len({module for module, _ in self.pins}), 15)

    def test_gap_is_exactly_what_the_audit_does_not_recompute(self):
        missed = set(self.mine) - set(self.theirs)
        self.assertEqual(sorted(missed), sorted(self.roster))
        self.assertEqual(len(missed), len(self.roster))

    def test_main_cpp_whole_file_pins_are_audited_not_rostered(self):
        """A pin the audit skips is a pin that can go stale silently.

        ``test_c100_dock_intent_wiring`` was red in CI on one assertion while
        ``pin_audit.py check`` printed 48/48, because its main.cpp digest sat
        in ``GAP``: rostered, recomputed by this census, invisible to the gate
        the merge reads.  Both halves are checked here, so re-rostering either
        one fails this line instead of a PR author's afternoon.
        """

        for table in ("MAIN_CPP_SHA256", "MAIN_CPP_GIT_BLOB_SHA1"):
            key = ("tests/test_c100_dock_intent_wiring.py", table,
                   "prototype/classic/main.cpp")
            with self.subTest(table=table):
                self.assertIn(key, self.mine)
                self.assertIn(key, self.theirs)
                self.assertNotIn(key, self.roster)

    def test_gap_entries_carry_a_reason_or_a_projection(self):
        for gap in GAP.values():
            with self.subTest(pin=gap.key):
                kind = gap.how.partition(":")[0]
                self.assertIn(kind, pin_audit.ROSTER_PROJECTIONS,
                              "roster entry names a projection nothing "
                              "verifies: " + gap.how)
                if gap.how == "unverified":
                    self.assertTrue(gap.reason.strip(),
                                    "unverified pin needs a reason")
                else:
                    self.assertNotEqual(gap.how, "")

    def test_tool_disclosure_names_the_same_declared_pins(self):
        """``NOT_AUDITED`` must not drift from what this test calls declared."""

        declared = {(module, constant)
                    for module, constant, *_ in pin_audit.NOT_AUDITED}
        mine = {(gap.module, gap.table) for gap in GAP.values()
                if gap.declared}
        self.assertEqual(declared, mine)

    def test_manifest_table_is_audited_completely(self):
        mine = {entry for (module, table, entry) in self.mine
                if module == MANIFEST}
        theirs = {entry for (module, table, entry) in self.theirs
                  if module == MANIFEST}
        self.assertEqual(len(mine), 9)
        self.assertEqual(theirs, mine)

    def test_name_matching_non_pins_are_frozen(self):
        found = set(self.non_pins)
        self.assertEqual(found, set(NON_PINS),
                         "name-matching constants that are not pins changed: "
                         "added %s, removed %s"
                         % (sorted(found - set(NON_PINS)),
                            sorted(set(NON_PINS) - found)))
        for key, reason in sorted(NON_PINS.items()):
            with self.subTest(constant=key):
                self.assertTrue(reason.strip())


class RecomputeTests(unittest.TestCase):
    """Every gap pin is recomputed with its owning test's projection."""

    @classmethod
    def setUpClass(cls):
        cls.pins, _ = tree()
        cls.mine = flatten(cls.pins)

    def test_every_gap_pin_is_recomputed_or_reported_unverified(self):
        unverified = set()
        for key, gap in sorted(GAP.items()):
            with self.subTest(pin=key):
                self.assertIn(key, self.mine, "rostered pin is not in the tree")
                recorded = self.mine[key]
                computed = projection(gap.how)
                if computed is None:
                    unverified.add(key)
                    self.assertIn(key, UNVERIFIED,
                                  "pin lost its source but is not declared "
                                  "unverified: " + repr(gap.reason))
                    self.assertTrue(gap.reason.strip())
                else:
                    self.assertNotIn(key, UNVERIFIED)
                    self.assertEqual(computed, recorded,
                                     "recorded pin is stale: " + gap.how)
        self.assertEqual(unverified, set(UNVERIFIED))

    def test_unverified_set_is_exactly_the_two_out_of_tree_sources(self):
        self.assertEqual(
            sorted(UNVERIFIED),
            [("tests/test_classic_default_owner_icons_optin_128c973.py",
              "SOURCE_ZIP_SHA256", ""),
             ("tests/test_five_dock_centering.py",
              "V3_PACK_MANIFEST_SHA256", "")])

    def test_dock_blob_pins_recompute_from_committed_bytes(self):
        """The two pins the audit omits are real and current."""

        for table, relative in (
                ("DOCK_TILE_GIT_BLOB_SHA1", "prototype/classic/DockTile.qml"),
                ("APPROVED_MANIFEST_GIT_BLOB_SHA1",
                 "prototype/classic/assets/approved/manifest.json")):
            with self.subTest(table=table):
                gap = GAP[("tests/test_classic_dock_frozen.py", table, "")]
                self.assertEqual(projection(gap.how),
                                 self.mine[("tests/test_classic_dock_frozen.py",
                                            table, "")])


class NewTableTests(unittest.TestCase):
    """A pin table added tomorrow must be caught, by name."""

    def _copy_with(self, extra: str):
        directory = tempfile.mkdtemp(prefix="pin-audit-live-")
        target = Path(directory) / "tests" / "test_classic_status_a11y.py"
        target.parent.mkdir(parents=True)
        source = (REPO / "tests" / "test_classic_status_a11y.py").read_text(
            encoding="utf-8")
        target.write_text(source + extra, encoding="utf-8")
        return Path(directory)

    def test_new_table_in_a_copied_test_file_is_named(self):
        tomorrow = ("\nTOMORROW_VISUAL_SHA256 = {\n"
                    "    'Tomorrow.qml': '" + "0" * 64 + "',\n}\n")
        root = self._copy_with(tomorrow)
        pins, _ = discover(root)
        found = {(module, table, entry) for (module, table), (_, entries)
                 in pins.items() for entry in entries}
        self.assertIn(("tests/test_classic_status_a11y.py",
                       "TOMORROW_VISUAL_SHA256", "Tomorrow.qml"), found)

        # Against the real inventory the new table is unknown to both the
        # audit and the roster, so the closure check fails and names it.
        mine, _ = tree()
        audited = audit_pins(report())
        text = closure_failure_text(set(flatten(mine)) | found, audited,
                                    set(GAP))
        self.assertIsNotNone(text)
        self.assertIn("TOMORROW_VISUAL_SHA256", text)
        self.assertIn("Tomorrow.qml", text)
        self.assertIn("test_classic_status_a11y.py", text)

    def test_new_entry_in_a_known_table_shifts_the_count(self):
        """One extra key in an audited table is a count mismatch, not a match."""

        real, _ = tree()
        _, table = real[("tests/test_classic_status_a11y.py",
                         "BASE_VISUAL_PROJECTION_SHA256")]
        grown = dict(table, **{"Tomorrow.qml": "0" * 64})
        tomorrow = ("\nBASE_VISUAL_PROJECTION_SHA256 = "
                    + repr(grown) + "\n")
        root = self._copy_with(tomorrow)
        pins, _ = discover(root)
        discovered = pins[("tests/test_classic_status_a11y.py",
                           "BASE_VISUAL_PROJECTION_SHA256")][1]
        self.assertEqual(len(discovered), 6)
        self.assertIn("Tomorrow.qml", discovered)

        audited = audit_pins(report())
        text = closure_failure_text(set(flatten(real)) | set(flatten(pins)),
                                    audited, set(GAP))
        self.assertIsNotNone(text)
        self.assertIn("Tomorrow.qml", text)
        self.assertNotIn("TOMORROW_VISUAL_SHA256", text)


if __name__ == "__main__":
    unittest.main()
