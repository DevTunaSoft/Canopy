"""Contract test for ``canopy-status probe``: the real binary, the real parser.

The probe is built (``cargo build`` in ``rust/canopy-status``) and run against a
throwaway fixture tree, then its stdout is fed to
``canopy_features.quick_controls.status_contracts`` — ``StatusRecord`` for each
row and ``StatusSnapshot`` for the document. The test fails when the probe
emits a missing field, an unknown field, or a confident status for a read it
could not complete.

The document also declares its contract version, once, as the top-level
integer ``schema``. A document without that member is refused as
``schema-absent``, and one that declares a version this reader does not
implement is refused by its own name — never half-read.

Nothing here reads the host's ``/proc``, ``/sys`` or ``/run``: every input is a
fixture file under a temporary root.  The binary is resolved once by
``tools/ci/status_probe.py``, which allows a skip only when this host has no
cargo at all: with cargo installed, an absent or stale binary fails and names
the build command, and on the Actions gate a missing toolchain is a defect
rather than a host fact.  The foundation job builds it through
``tools/ci/build_status_probe.py`` before this module runs.
"""
import json
import os
import tempfile
import unittest
from pathlib import Path

from canopy_features.quick_controls.status_contracts import (
    DOMAINS,
    MAX_JSON_BYTES,
    StatusContractError,
    StatusRecord,
    StatusSnapshot,
    TRUSTED_SOURCES,
)
from canopy_features.system.quick_controls_state import STATUS_LABELS
from tools.ci import status_probe

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_bounded
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_bounded

ROOT = Path(__file__).resolve().parents[1]
ROW_FIELDS = frozenset({
    "domain", "status", "status_label", "observed", "detail_kind",
    "detail_value",
})

#: The contract version this reader implements, from
#: ``rust/canopy-status/src/snapshot.rs`` (``SCHEMA_VERSION``).
SCHEMA_VERSION = 1
DOCUMENT_FIELDS = frozenset({"schema", "domains", "source"})


def schema_refusal(declared):
    """Name the refusal for a declared version, or ``None`` when it is ours.

    Mirrors ``snapshot::accept_schema`` in the Rust module: only the version
    this reader implements is admitted, and an older and a newer document keep
    different names instead of being collapsed into one.
    """
    if declared == SCHEMA_VERSION:
        return None
    return "schema-newer" if declared > SCHEMA_VERSION else "schema-older"


ROUTE = (
    "Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\t\tMTU"
    "\tWindow\tIRTT\n"
    "eth0\t00000000\t0102A8C0\t0003\t0\t0\t100\t00000000\t0\t0\t0\n"
)
CARDS = " 0 [PCH            ]: HDA-Intel - HDA Intel PCH\n"
MAX_ROUTE_BYTES = 8192


def _binary():
    """The binary this module measures, resolved once with its provenance."""
    return PROBE.path


# Resolved once at import: `ok` decides whether the contract runs, and the
# reason is the skip message when -- and only when -- this host cannot build.
PROBE = status_probe.resolve(ROOT)
BINARY = _binary()
BUILD_HINT = PROBE.reason


def _no_duplicates(pairs):
    seen = {}
    for key, value in pairs:
        if key in seen:
            raise StatusContractError(f"duplicate field in probe output: {key}")
        seen[key] = value
    return seen


def snapshot_from_probe(raw):
    """Parse a probe document with the contract's own classes.

    Missing or extra fields are refused here rather than silently dropped: an
    unknown field is a wire field no panel reads.
    """
    if type(raw) is not bytes:
        raise StatusContractError("probe output must be bytes")
    try:
        text = raw.decode("ascii")
    except UnicodeDecodeError:
        raise StatusContractError("probe output is not ASCII") from None
    try:
        document = json.loads(text, object_pairs_hook=_no_duplicates)
    except ValueError:
        raise StatusContractError("probe output is not JSON") from None
    if type(document) is not dict:
        raise StatusContractError("probe output is not an object")
    if "schema" not in document and set(document) == {"domains", "source"}:
        # The document #1104 shipped: it predates versioning, so it is refused
        # by the same gate, not admitted as "version 1 by default".
        raise StatusContractError("probe document refused: schema-absent")
    if set(document) != DOCUMENT_FIELDS:
        raise StatusContractError(
            f"probe document fields are not the contract: {sorted(document)}")
    # The version is read before any row: a document this reader does not
    # understand is refused whole, not half-read.
    schema = document["schema"]
    if type(schema) is not int or schema < 0:
        raise StatusContractError("probe schema is not a non-negative integer")
    refusal = schema_refusal(schema)
    if refusal is not None:
        raise StatusContractError(f"probe document refused: {refusal}")
    domains = document["domains"]
    if type(domains) is not dict or tuple(domains) != DOMAINS:
        raise StatusContractError(
            "probe domains are not the contract's three, in order")
    records = []
    for domain in DOMAINS:
        row = domains[domain]
        if type(row) is not dict:
            raise StatusContractError("probe domain row is not an object")
        if set(row) != ROW_FIELDS:
            raise StatusContractError(
                f"probe {domain} fields are not the contract: "
                f"{sorted(set(row) ^ ROW_FIELDS)}")
        if row["domain"] != domain:
            raise StatusContractError("probe row names the wrong domain")
        if type(row["observed"]) is not bool:
            raise StatusContractError("probe observed is not a boolean")
        records.append(StatusRecord(
            row["domain"], row["status"],
            detail_kind=row["detail_kind"], detail_value=row["detail_value"]))
    return StatusSnapshot(document["source"], tuple(records))


class _Tree:
    """A throwaway root; every input is written by the test."""

    def __init__(self):
        self._directory = tempfile.TemporaryDirectory(prefix="canopy-probe-")
        self.root = Path(self._directory.name)
        # An empty mixer fixture: the probe must not consult this host's PATH,
        # so every answer here is a fixture and a missing client is `no-mixer`.
        (self.root / "mixer" / "bin").mkdir(parents=True)

    def file(self, relative, text):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="ascii", newline="\n")
        return path

    def cleanup(self):
        self._directory.cleanup()


class StatusBinaryProvenanceTests(unittest.TestCase):
    """The skip is a state with a reason, not the default outcome.

    On the merged trunk this module reported ``OK (skipped=20)`` while cargo
    was installed and the binary was absent, so the Python half of the wire
    contract contributed nothing to `#1092`'s green CI.  This class fails in
    every state except "the binary is here" and the one honest "this host has
    no cargo", and it names the command that fixes the others.
    """

    def test_the_binary_is_evidence_not_an_absentee(self):
        problems = status_probe.contract_problems(PROBE)
        self.assertEqual(
            problems, [],
            f"the status contract did not run ({PROBE.kind}): {PROBE.reason}")


class ProvenanceVerdictTests(unittest.TestCase):
    """The pure verdicts, so the policy itself is falsifiable on any host."""

    @staticmethod
    def probe(kind, reason="reason"):
        return status_probe.ProbeBinary(Path("canopy-status"), kind, reason)

    def test_no_cargo_is_the_only_honest_skip(self):
        self.assertEqual(
            status_probe.contract_problems(self.probe(status_probe.SKIP_KIND), {}), [])
        for kind in ("absent", "stale", "override-missing", "crate-absent"):
            with self.subTest(kind=kind):
                problems = status_probe.contract_problems(self.probe(kind), {})
                self.assertEqual(problems, ["reason"])

    def test_a_gate_host_without_cargo_is_a_defect(self):
        for environ in ({"GITHUB_ACTIONS": "true"},
                        {status_probe.ENV_REQUIRE: "1"}):
            with self.subTest(environ=environ):
                problems = status_probe.contract_problems(
                    self.probe(status_probe.SKIP_KIND, "no cargo on this host"), environ)
                self.assertEqual(len(problems), 1)
                self.assertIn("gate host", problems[0])
                self.assertIn("no cargo on this host", problems[0])

    def test_an_override_naming_nothing_is_a_defect(self):
        with tempfile.TemporaryDirectory(prefix="canopy-probe-env-") as tmp:
            missing = Path(tmp) / status_probe.binary_name()
            resolved = status_probe.resolve(
                ROOT, environ={status_probe.ENV_OVERRIDE: str(missing)})
        self.assertEqual(resolved.kind, "override-missing")
        self.assertFalse(resolved.ok)
        self.assertEqual(len(status_probe.contract_problems(resolved, {})), 1)
        self.assertIn(status_probe.ENV_OVERRIDE, resolved.reason)

    def test_a_binary_older_than_its_sources_is_stale(self):
        with tempfile.TemporaryDirectory(prefix="canopy-probe-stale-") as tmp:
            root = Path(tmp)
            crate = status_probe.crate_path(root)
            (crate / "src").mkdir(parents=True)
            (crate / "Cargo.toml").write_text(
                "[package]\nname = 'canopy-status'\n", encoding="utf-8")
            source = crate / "src" / "main.rs"
            source.write_text("fn main() {}\n", encoding="utf-8")
            binary = crate.parent / "target" / "debug" / status_probe.binary_name()
            binary.parent.mkdir(parents=True)
            binary.write_bytes(b"built")
            old = source.stat().st_mtime - 60
            os.utime(binary, (old, old))
            stale = status_probe.resolve(root, environ={})
            self.assertEqual(stale.kind, "stale")
            self.assertEqual(len(status_probe.contract_problems(stale, {})), 1)
            self.assertIn("older than", stale.reason)
            os.utime(binary)
            fresh = status_probe.resolve(root, environ={})
        self.assertEqual(fresh.kind, "debug")
        self.assertTrue(fresh.ok)
        self.assertEqual(status_probe.contract_problems(fresh, {}), [])


class FoundationBuildsTheProbeTests(unittest.TestCase):
    """The gate that reports green must contain the step that builds this."""

    def test_the_foundation_gate_builds_the_binary_it_checks(self):
        from tools import check_foundation

        steps = {step.name: step for step in check_foundation.foundation_steps(ROOT)}
        build = steps.get("status-probe-build")
        self.assertIsNotNone(
            build, "the foundation gate no longer builds the probe it runs")
        self.assertIn("build_status_probe.py", " ".join(build.argv))
        self.assertLess(
            tuple(steps).index("status-probe-build"), tuple(steps).index("suite"),
            "the probe must be built before the shards import the contract")


@unittest.skipUnless(PROBE.ok, BUILD_HINT)
class StatusProbeContractTests(unittest.TestCase):
    binary = None

    @classmethod
    def setUpClass(cls):
        if not PROBE.ok:
            raise unittest.SkipTest(BUILD_HINT)
        cls.binary = BINARY

    def tree(self):
        tree = _Tree()
        self.addCleanup(tree.cleanup)
        return tree

    def healthy(self):
        tree = self.tree()
        tree.file("proc/net/route", ROUTE)
        tree.file("proc/net/dev", "Inter-|   Receive  |  Transmit\n")
        tree.file("proc/asound/cards", CARDS)
        tree.file("sys/class/power_supply/BAT0/type", "Battery\n")
        tree.file("sys/class/power_supply/BAT0/capacity", "87\n")
        tree.file("sys/class/power_supply/BAT0/status", "Discharging\n")
        return tree

    def run_probe(self, tree, *extra):
        # The shipped binary has a live mixer path that forks wpctl/pactl, so its
        # child is not a proven leaf even when --mixer-fixture skips that path.
        result = run_bounded(
            [str(self.binary), "probe", "--root", str(tree.root),
             "--mixer-fixture", str(tree.root / "mixer"), *extra],
            60, text=False, label="canopy-status probe")
        return result

    def probe(self, tree):
        result = self.run_probe(tree)
        self.assertEqual(result.returncode, 0, result.stderr.decode("ascii",
                                                                   "replace"))
        body = result.stdout
        self.assertTrue(body.endswith(b"\n"), "probe output is not one line")
        self.assertFalse(body[:-1].endswith(b"\n"), "probe emitted two documents")
        return body.rstrip(b"\n"), result.stderr.decode("ascii", "replace")

    def row(self, document, domain):
        return document["domains"][domain]

    # ---- the document itself ---------------------------------------------

    def test_healthy_host_round_trips_through_the_snapshot_contract(self):
        body, stderr = self.probe(self.healthy())
        snapshot = snapshot_from_probe(body)
        document = json.loads(body.decode("ascii"))
        # The contract's own serializer reproduces the binary byte for byte,
        # once the leading `schema` member is accounted for: the version is the
        # only difference between this document and StatusSnapshot.to_json_bytes.
        prefix = f'{{"schema":{SCHEMA_VERSION},'.encode("ascii")
        self.assertTrue(body.startswith(prefix), body[:32])
        self.assertEqual(body, prefix + snapshot.to_json_bytes()[1:])
        self.assertEqual(document, {**snapshot.to_dict(), "schema": SCHEMA_VERSION})
        self.assertEqual(
            tuple(record.domain for record in snapshot.records), DOMAINS)
        self.assertEqual(stderr.strip().splitlines(), [
            "canopy-status: probe audio volume=no-mixer",
            "canopy-status: probe network status=connected",
            "canopy-status: probe power status=discharging",
        ])

    def test_a_missing_field_is_refused(self):
        body, _ = self.probe(self.healthy())
        for domain, field in (("network", "detail_kind"),
                              ("audio", "observed"),
                              ("power", "status_label")):
            with self.subTest(domain=domain, field=field):
                document = json.loads(body.decode("ascii"))
                del document["domains"][domain][field]
                mutated = json.dumps(
                    document, sort_keys=True, separators=(",", ":"),
                    ensure_ascii=True).encode("ascii")
                with self.assertRaises(StatusContractError):
                    snapshot_from_probe(mutated)

    def test_an_unknown_field_is_refused(self):
        # `#1073`: a field the panels do not read is not a harmless extra.
        body, _ = self.probe(self.healthy())
        for extra, value in (("reason", "ok"), ("state", "present"),
                             ("notes", []), ("percent", 87)):
            with self.subTest(extra=extra):
                document = json.loads(body.decode("ascii"))
                document["domains"]["power"][extra] = value
                mutated = json.dumps(
                    document, sort_keys=True, separators=(",", ":"),
                    ensure_ascii=True).encode("ascii")
                with self.assertRaises(StatusContractError):
                    snapshot_from_probe(mutated)

    def mutated(self, body, change):
        document = json.loads(body.decode("ascii"))
        change(document)
        return json.dumps(document, sort_keys=True, separators=(",", ":"),
                          ensure_ascii=True).encode("ascii")

    def test_the_document_declares_its_schema_version_once(self):
        body, _ = self.probe(self.healthy())
        document = json.loads(body.decode("ascii"))
        self.assertIs(type(document["schema"]), int)
        self.assertEqual(document["schema"], SCHEMA_VERSION)
        self.assertEqual(body.count(b'"schema"'), 1,
                         "the version is a document fact, not a per-row field")
        for domain in DOMAINS:
            self.assertNotIn("schema", self.row(document, domain))

    def test_each_schema_refusal_keeps_its_own_name(self):
        self.assertIsNone(schema_refusal(SCHEMA_VERSION))
        self.assertEqual(schema_refusal(SCHEMA_VERSION - 1), "schema-older")
        self.assertEqual(schema_refusal(SCHEMA_VERSION + 1), "schema-newer")

    def test_a_document_without_a_schema_member_is_refused(self):
        # The document #1104 shipped: an unknown row cannot be told from a
        # missing one, so it is refused whole rather than half-read.
        body, _ = self.probe(self.healthy())
        with self.assertRaises(StatusContractError) as caught:
            snapshot_from_probe(self.mutated(body, lambda doc: doc.pop("schema")))
        self.assertIn("schema-absent", str(caught.exception))

    def test_a_newer_schema_is_refused_under_a_different_name(self):
        body, _ = self.probe(self.healthy())
        with self.assertRaises(StatusContractError) as caught:
            snapshot_from_probe(
                self.mutated(body, lambda doc: doc.update(schema=SCHEMA_VERSION + 1)))
        self.assertIn("schema-newer", str(caught.exception))
        self.assertNotIn("schema-absent", str(caught.exception))

    def test_a_schema_that_is_not_an_integer_is_not_a_version(self):
        body, _ = self.probe(self.healthy())
        for bad in ("1", 1.5, True, -1):
            with self.subTest(schema=bad):
                with self.assertRaises(StatusContractError):
                    snapshot_from_probe(
                        self.mutated(body, lambda doc, bad=bad: doc.update(schema=bad)))

    def test_an_out_of_vocabulary_status_is_refused_by_the_record(self):
        # "full" is now a published token; the hyphenated spelling is not, and
        # an unknown network word never becomes "offline".
        with self.assertRaises(StatusContractError):
            StatusRecord("power", "not-charging")
        with self.assertRaises(StatusContractError):
            StatusRecord("network", "offline")

    def test_every_label_is_the_contract_label(self):
        body, _ = self.probe(self.healthy())
        document = json.loads(body.decode("ascii"))
        for domain in DOMAINS:
            row = self.row(document, domain)
            with self.subTest(domain=domain):
                self.assertEqual(row["status_label"],
                                 STATUS_LABELS[row["status"]])
                self.assertEqual(row["observed"], row["status"] != "unknown")

    def test_the_source_is_a_trusted_provenance_token(self):
        body, _ = self.probe(self.healthy())
        document = json.loads(body.decode("ascii"))
        self.assertIn(document["source"], TRUSTED_SOURCES)

    def test_the_document_is_ascii_compact_and_within_the_cap(self):
        body, _ = self.probe(self.healthy())
        self.assertLessEqual(len(body), MAX_JSON_BYTES)
        # Compact separators, not "no spaces at all": the label text itself has
        # spaces. `to_json_bytes()` equality above is the exact check.
        self.assertNotIn(b'", "', body)
        self.assertNotIn(b'": "', body)
        self.assertNotIn(b"\n", body)
        self.assertTrue(body.decode("ascii").isascii())
        self.assertIn(b"\\u2014", body, "the unknown label is ASCII-escaped")

    # ---- refusals --------------------------------------------------------

    def test_a_truncated_route_table_is_unknown_not_disconnected(self):
        # `#1070`: a prefix of a route table is not a route table.
        tree = self.tree()
        tree.file("proc/net/route", ROUTE + "x" * MAX_ROUTE_BYTES)
        body, stderr = self.probe(tree)
        document = json.loads(body.decode("ascii"))
        network = self.row(document, "network")
        self.assertEqual(network["status"], "unknown")
        self.assertFalse(network["observed"])
        self.assertEqual(network["status_label"],
                         STATUS_LABELS["unknown"])
        self.assertNotEqual(network["status"], "disconnected")
        self.assertIn("canopy-status: probe network refused=truncated", stderr)

    def test_every_refused_domain_stays_unknown_and_is_named(self):
        body, stderr = self.probe(self.tree())
        snapshot = snapshot_from_probe(body)
        names = {"audio": "refused=file-absent",
                 "network": "refused=file-absent",
                 "power": "refused=file-absent"}
        for domain in DOMAINS:
            record = snapshot.record(domain)
            with self.subTest(domain=domain):
                self.assertEqual(record.status, "unknown")
                self.assertFalse(record.observed)
                self.assertIsNone(record.detail_kind)
                self.assertIsNone(record.detail_value)
                self.assertIn(f"probe {domain} {names[domain]}", stderr)

    def test_a_refused_document_is_not_a_process_failure(self):
        # A desktop with no battery is a valid document, not an error. It still
        # declares the contract version it was written under.
        result = self.run_probe(self.tree())
        self.assertEqual(result.returncode, 0)
        self.assertTrue(result.stdout.startswith(
            f'{{"schema":{SCHEMA_VERSION},"domains":{{'.encode("ascii")))

    def test_audio_without_a_mixer_never_claims_a_mute_state(self):
        # `#1078`: card presence cannot produce muted/unmuted. With no client
        # installed the row names `no-mixer` and publishes no volume at all.
        tree = self.healthy()
        body, stderr = self.probe(tree)
        audio = self.row(json.loads(body.decode("ascii")), "audio")
        self.assertEqual(audio["status"], "unknown")
        self.assertIsNone(audio["detail_kind"])
        self.assertIsNone(audio["detail_value"])
        self.assertNotIn(audio["status"], ("muted", "unmuted"))
        self.assertIn("canopy-status: probe audio volume=no-mixer", stderr)

    def test_a_full_battery_is_fully_charged_and_named(self):
        tree = self.tree()
        tree.file("sys/class/power_supply/BAT0/type", "Battery\n")
        tree.file("sys/class/power_supply/BAT0/status", "Full\n")
        body, stderr = self.probe(tree)
        power = self.row(json.loads(body.decode("ascii")), "power")
        self.assertEqual(power["status"], "full")
        self.assertEqual(power["status_label"], "Fully charged")
        self.assertTrue(power["observed"])
        self.assertIn("canopy-status: probe power status=full", stderr)

    def test_a_complete_table_with_no_default_route_is_disconnected(self):
        tree = self.tree()
        tree.file(
            "proc/net/route",
            "Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\t\tMTU"
            "\tWindow\tIRTT\n"
            "eth0\t0002A8C0\t00000000\t0001\t0\t0\t100\t00FFFFFF\t0\t0\t0\n")
        body, _ = self.probe(tree)
        network = self.row(json.loads(body.decode("ascii")), "network")
        self.assertEqual(network["status"], "disconnected")
        self.assertTrue(network["observed"])


if __name__ == "__main__":
    unittest.main()
