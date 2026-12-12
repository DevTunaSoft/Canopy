"""The probe document names the contract version that produced it.

`canopy-status probe` is the document `#1104` wired the Classic quick controls
to. It now declares its contract version once, at the top level, as the small
integer `schema`; a consumer that does not implement that value refuses the
whole document instead of applying the rows it recognises.

This module measures the shipped binary, not a copy of it:

* a document the binary actually wrote carries `schema` exactly once, as an
  integer, equal to the `SCHEMA_VERSION` the crate source declares;
* no domain row carries a copy (the version is a document fact, not a row one);
* the document's other members are unchanged — `domains` and `source`.

The skip rule is `tools/ci/status_probe.py`'s (#1142), the single authority for
"is there evidence": a host with no cargo at all may skip, because it cannot
build the crate; a host with cargo and no binary is a failure that names the
build command, because rebuilding in the test would hide exactly the absentee
this contract exists to report.
"""
import json
import re
import tempfile
import unittest
from pathlib import Path

from tools.ci import status_probe

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_bounded
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_bounded

ROOT = Path(__file__).resolve().parents[1]
CRATE = ROOT / "rust" / "canopy-status"

# Resolved once at import: `ok` decides whether the contract runs, and the
# reason is the skip message only when this host cannot build at all.
PROBE = status_probe.resolve(ROOT)
BUILD_HINT = PROBE.reason

#: The version this module expects on the wire. The crate source is the
#: authority; `SCHEMA_VERSION` is read from it so the two cannot drift.
SCHEMA_VERSION = 1
SCHEMA_PATTERN = r"pub const SCHEMA_VERSION: u8 = (\d+);"


def _no_duplicates(pairs):
    seen = {}
    for key, value in pairs:
        if key in seen:
            raise AssertionError(f"duplicate field in probe output: {key}")
        seen[key] = value
    return seen


def declared_schema_version():
    """The version the crate source declares, as an integer."""
    source = (CRATE / "src" / "snapshot.rs").read_text(encoding="utf-8")
    match = re.search(SCHEMA_PATTERN, source)
    if match is None:
        raise AssertionError(
            "src/snapshot.rs no longer declares `pub const SCHEMA_VERSION: u8`")
    return int(match.group(1))


class StatusSchemaProvenanceTests(unittest.TestCase):
    """The skip is a state with a reason, not the default outcome."""

    def test_the_binary_is_evidence_not_an_absentee(self):
        problems = status_probe.contract_problems(PROBE)
        self.assertEqual(
            problems, [],
            f"the schema contract did not run ({PROBE.kind}): {PROBE.reason}")


@unittest.skipUnless(PROBE.ok, BUILD_HINT)
class StatusSchemaVersionTests(unittest.TestCase):
    """The shipped document carries the field the reader gates on."""

    @classmethod
    def setUpClass(cls):
        if not PROBE.ok:  # pragma: no cover - skipUnless already decided
            raise unittest.SkipTest(BUILD_HINT)
        cls.binary = PROBE.path

    def setUp(self):
        handle = tempfile.TemporaryDirectory(prefix="canopy-schema-")
        self.addCleanup(handle.cleanup)
        self.root = Path(handle.name)
        # An empty mixer fixture: the probe must not consult this host's PATH,
        # so every answer here is a fixture and a missing client is `no-mixer`.
        (self.root / "mixer" / "bin").mkdir(parents=True, exist_ok=True)

    def document(self):
        completed = run_bounded(
            [str(self.binary), "probe", "--root", str(self.root),
             "--mixer-fixture", str(self.root / "mixer")],
            60, text=False, label="canopy-status probe schema")
        self.assertEqual(completed.returncode, 0,
                         completed.stderr.decode("ascii", "replace"))
        text = completed.stdout.decode("ascii")
        return json.loads(text, object_pairs_hook=_no_duplicates), text

    def test_the_document_carries_the_schema_version_once(self):
        document, text = self.document()
        self.assertIn("schema", document, "the document declares no version")
        self.assertIs(type(document["schema"]), int,
                      "the version must be an integer, not a string or boolean")
        self.assertEqual(document["schema"], declared_schema_version())
        self.assertEqual(document["schema"], SCHEMA_VERSION)
        self.assertEqual(text.count('"schema"'), 1,
                         "the version is emitted once, not per row")

    def test_no_domain_row_carries_a_copy_of_the_version(self):
        document, _ = self.document()
        for domain, row in document["domains"].items():
            with self.subTest(domain=domain):
                self.assertNotIn("schema", row)
                self.assertEqual(row["domain"], domain)

    def test_the_other_members_are_unchanged(self):
        document, _ = self.document()
        self.assertEqual(set(document), {"schema", "domains", "source"})
        self.assertEqual(tuple(document["domains"]), ("audio", "network", "power"))
        self.assertEqual(document["source"], "host-status-file")


if __name__ == "__main__":  # pragma: no cover - direct-script path
    unittest.main()
