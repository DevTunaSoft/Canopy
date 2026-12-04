"""The shell consumes `canopy-status probe`, and says which path answered.

#1092 put the host-status document in the Rust binary,
`StatusSnapshot.to_dict()`: audio/network/power rows with six keys each and a
`source` token. `prototype/classic/main.cpp` used to answer the same three rows
(plus session) by reading `/proc/net/route`, `/proc/asound/cards` and battery
sysfs itself, with its own bounds logic -- the duplicate reader that produced
#1070 (a truncated route table reported the host offline) and #1078 (a volume
detail no probe could emit). This module tests the consumer that replaces it.

Two kinds of evidence, kept apart on purpose:

* **executed** -- the document reader and the run classifier are compiled from
  the *exact bytes* of `main.cpp` (between the `CANOPY_STATUS_PROBE_DOCUMENT`
  markers) by the system C++ compiler and driven over every named outcome. The
  real `canopy-status` binary is driven over fixture trees for the document the
  reader must accept. No Qt is needed and none is installed here;
* **source contract** -- the argv-only spawn, the single deadline and byte cap,
  the fallback order and the provenance tokens are read out of the same file.

What is NOT claimed: the Qt `QProcess` call itself is never executed here (no
Qt runtime on this host, and the guest is out of scope for this change), and no
window, overlay or row is instantiated. A test that needs a compiler or a built
binary skips with the exact reason instead of inventing output.
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from canopy_features.quick_controls import status_contracts
from canopy_features.system.quick_controls_state import STATUS_LABELS

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
MAIN = (CLASSIC / "main.cpp").read_text(encoding="utf-8")
CRATE = ROOT / "rust" / "canopy-status"

BEGIN = "// BEGIN CANOPY_STATUS_PROBE_DOCUMENT"
END = "// END CANOPY_STATUS_PROBE_DOCUMENT"
ROW_FIELDS = ("detail_kind", "detail_value", "domain", "observed", "status",
              "status_label")
DOMAINS = ("audio", "network", "power")


def block() -> str:
    """The Qt-free probe-document layer, exactly as it ships."""
    start = MAIN.index(BEGIN)
    end = MAIN.index(END, start)
    return MAIN[start:end]


def backend_class() -> str:
    start = MAIN.index("class QuickControlsHostStatusBackend final : public QObject")
    end = MAIN.index("\n};\n", start)
    return MAIN[start:end]


def cpp_function_body(source: str, signature: str) -> str:
    start = source.index(signature)
    opening = source.index("{", start)
    depth = 0
    for index in range(opening, len(source)):
        if source[index] == "{":
            depth += 1
        elif source[index] == "}":
            depth -= 1
            if depth == 0:
                return source[opening:index + 1]
    raise AssertionError("unbalanced body for " + signature)


# ---------------------------------------------------------------------------
# The document, built the way the Rust serializer builds it.
# ---------------------------------------------------------------------------

def row(domain, status, observed, detail_kind=None, detail_value=None):
    return {
        "detail_kind": detail_kind,
        "detail_value": detail_value,
        "domain": domain,
        "observed": observed,
        "status": status,
        "status_label": STATUS_LABELS[status],
    }


def healthy_rows():
    return {
        "audio": row("audio", "unknown", False),
        "network": row("network", "connected", True),
        "power": row("power", "discharging", True),
    }


def document(rows=None, source="host-status-file"):
    return json.dumps(
        {"domains": healthy_rows() if rows is None else rows,
         "source": source},
        sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


# ---------------------------------------------------------------------------
# The compiler harness: the shipped block, compiled and driven by stdin.
# ---------------------------------------------------------------------------

HARNESS = r"""
#include <cstddef>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>

#include "canopy_probe_block.h"

int main(int argc, char **argv) {
    if (argc >= 2 && std::strcmp(argv[1], "classify") == 0) {
        CanopyProbeRun run;
        run.started = argc > 2 && std::strcmp(argv[2], "1") == 0;
        run.timed_out = argc > 3 && std::strcmp(argv[3], "1") == 0;
        run.over_cap = argc > 4 && std::strcmp(argv[4], "1") == 0;
        run.normal_exit = argc > 5 && std::strcmp(argv[5], "1") == 0;
        run.exit_code = argc > 6 ? std::atoi(argv[6]) : 0;
        std::printf("outcome=%s\n",
                    canopy_probe_outcome_token(canopy_classify_probe_run(&run)));
        return 0;
    }
    std::string input;
    char buffer[1024];
    std::size_t got = 0;
    while ((got = std::fread(buffer, 1, sizeof(buffer), stdin)) > 0)
        input.append(buffer, got);
    CanopyStatusDocument document;
    const CanopyProbeOutcome outcome =
        canopy_parse_status_document(input.data(), input.size(), &document);
    std::printf("outcome=%s\n", canopy_probe_outcome_token(outcome));
    if (outcome != CANOPY_PROBE_OK)
        return 0;
    const CanopyStatusRow *rows[3] = {&document.audio, &document.network,
                                      &document.power};
    for (int index = 0; index < 3; ++index) {
        std::printf("row=%s|%s|%d|%s|%d\n", rows[index]->domain,
                    rows[index]->status, rows[index]->observed ? 1 : 0,
                    rows[index]->detail_kind, rows[index]->detail_value);
    }
    std::printf("source=%s\n", document.source);
    return 0;
}
"""


def compiler():
    """``(path, None)`` for a C++ compiler that actually works, else a reason.

    The MSYS2 prefixes are checked after PATH because this development host has
    toolchains that are not on PATH. A candidate is only accepted after it
    compiles a one-line program: a half-installed toolchain must be reported as
    "no compiler", not as a failure of the block under test.
    """
    candidates = [shutil.which(name) for name in
                  ("g++", "clang++", "c++", "g++.exe", "clang++.exe")]
    candidates += [r"C:/msys64/ucrt64/bin/g++.exe",
                   r"C:/msys64/mingw64/bin/g++.exe"]
    reasons = []
    for candidate in candidates:
        if not candidate or not Path(candidate).is_file():
            continue
        usable, reason = _probe_compiler(candidate)
        if usable:
            return candidate, None
        reasons.append("%s: %s" % (candidate, reason))
    if not reasons:
        return None, "no C++ compiler on PATH; the extracted probe-document " \
                     "block was not compiled"
    return None, "no working C++ compiler (" + "; ".join(reasons) + ")"


def _probe_compiler(candidate):
    work = Path(tempfile.mkdtemp(prefix="canopy-probe-cc-"))
    source = work / "probe.cpp"
    source.write_text("int main() { return 0; }\n", encoding="utf-8")
    binary = work / ("probe.exe" if os.name == "nt" else "probe")
    try:
        completed = subprocess.run(
            [candidate, "-o", str(binary), str(source)], capture_output=True,
            text=True, encoding="utf-8", timeout=180, check=False)
    except (OSError, subprocess.SubprocessError) as error:
        return False, str(error)
    if completed.returncode != 0 or not binary.is_file():
        return False, (completed.stderr or completed.stdout or "no output")[:200]
    return True, None


_COMPILED = {}


def compiled_harness():
    """``(path, None)`` or ``(None, reason)``; compiled once per process.

    A missing toolchain skips. A toolchain that compiles a trivial program but
    refuses the shipped block is a failure, not a skip: those bytes are in the
    product.
    """
    if "value" in _COMPILED:
        return _COMPILED["value"]
    target, reason = compiler()
    if target is None:
        _COMPILED["value"] = (None, reason)
        return _COMPILED["value"]
    work = Path(tempfile.mkdtemp(prefix="canopy-probe-consumer-"))
    (work / "canopy_probe_block.h").write_text(block() + "\n", encoding="utf-8")
    (work / "harness.cpp").write_text(HARNESS, encoding="utf-8")
    binary = work / ("harness.exe" if os.name == "nt" else "harness")
    completed = subprocess.run(
        [target, "-std=c++17", "-O1", "-o", str(binary), str(work / "harness.cpp")],
        capture_output=True, text=True, encoding="utf-8", timeout=300, check=False)
    if completed.returncode != 0 or not binary.is_file():
        raise AssertionError(
            "the shipped probe-document block did not compile:\n"
            + (completed.stderr or completed.stdout or "no output")[:4000])
    _COMPILED["value"] = (str(binary), None)
    return _COMPILED["value"]


def run_harness(*arguments, stdin=b""):
    binary, reason = compiled_harness()
    if binary is None:
        raise unittest.SkipTest(reason)
    completed = subprocess.run(
        [binary, *arguments], input=stdin, capture_output=True, timeout=60,
        check=False)
    return completed.stdout.decode("utf-8", "replace")


def parse_document(raw):
    """Feed one document to the compiled reader; return its printed lines."""
    output = run_harness("parse", stdin=raw)
    lines = output.splitlines()
    outcome = None
    rows = {}
    source = None
    for line in lines:
        key, _, value = line.partition("=")
        if key == "outcome":
            outcome = value
        elif key == "row":
            domain, status, observed, kind, number = value.split("|")
            rows[domain] = (status, observed == "1", kind, int(number))
        elif key == "source":
            source = value
    return outcome, rows, source


def classify(**facts):
    arguments = ["classify",
                 "1" if facts.get("started", True) else "0",
                 "1" if facts.get("timed_out", False) else "0",
                 "1" if facts.get("over_cap", False) else "0",
                 "1" if facts.get("normal_exit", True) else "0",
                 str(facts.get("exit_code", 0))]
    return run_harness(*arguments).strip().partition("=")[2]


class ProbeDocumentTests(unittest.TestCase):
    """The compiled reader, one assertion per named failure."""

    def test_healthy_document_yields_three_rows_and_the_probe_source(self):
        outcome, rows, source = parse_document(document())
        self.assertEqual(outcome, "probe-ok")
        self.assertEqual(tuple(rows), DOMAINS)
        self.assertEqual(rows["network"], ("connected", True, "", -1))
        self.assertEqual(rows["power"], ("discharging", True, "", -1))
        self.assertEqual(rows["audio"], ("unknown", False, "", -1))
        self.assertEqual(source, "host-status-file")

    def test_a_refused_row_stays_unknown_with_its_provenance(self):
        # A desktop with no battery: the probe's own refusal, not a failure.
        rows = healthy_rows()
        rows["power"] = row("power", "unknown", False)
        outcome, parsed, source = parse_document(document(rows))
        self.assertEqual(outcome, "probe-ok")
        self.assertEqual(parsed["power"], ("unknown", False, "", -1))
        self.assertEqual(source, "host-status-file")

    def test_an_extra_field_is_refused(self):
        # #1073: a field the panels do not read is not a harmless extra.
        payload = healthy_rows()
        payload["power"]["percent"] = 87
        outcome, rows, source = parse_document(document(payload))
        self.assertEqual(outcome, "probe-contract")
        self.assertEqual(rows, {})
        self.assertIsNone(source)

    def test_a_missing_field_is_refused(self):
        for field in ROW_FIELDS:
            with self.subTest(field=field):
                payload = healthy_rows()
                del payload["audio"][field]
                outcome, rows, _ = parse_document(document(payload))
                self.assertEqual(outcome, "probe-contract")
                self.assertEqual(rows, {})

    def test_a_field_outside_the_status_vocabulary_is_refused(self):
        payload = healthy_rows()
        payload["power"]["status"] = "full"
        payload["power"]["status_label"] = "Full"
        outcome, _, _ = parse_document(document(payload))
        self.assertEqual(outcome, "probe-contract")

    def test_a_label_that_does_not_name_the_status_is_refused(self):
        payload = healthy_rows()
        payload["network"]["status_label"] = "On battery"
        outcome, _, _ = parse_document(document(payload))
        self.assertEqual(outcome, "probe-contract")

    def test_observed_must_agree_with_status(self):
        payload = healthy_rows()
        payload["network"]["observed"] = False
        outcome, _, _ = parse_document(document(payload))
        self.assertEqual(outcome, "probe-contract")

    def test_a_duplicate_key_is_refused(self):
        raw = document().replace(
            b'"domain":"network"', b'"domain":"network","domain":"network"', 1)
        outcome, _, _ = parse_document(raw)
        self.assertEqual(outcome, "probe-contract")

    def test_a_detail_value_without_a_kind_is_refused(self):
        payload = healthy_rows()
        payload["audio"]["detail_value"] = 40
        outcome, _, _ = parse_document(document(payload))
        self.assertEqual(outcome, "probe-contract")

    def test_bounded_audio_volume_is_accepted(self):
        # `StatusRecord`'s only detail; the reader maps it, so a future probe
        # that measures volume needs no consumer change.
        payload = healthy_rows()
        payload["audio"] = row("audio", "muted", True, "volume", 40)
        outcome, rows, _ = parse_document(document(payload))
        self.assertEqual(outcome, "probe-ok")
        self.assertEqual(rows["audio"], ("muted", True, "volume", 40))

    def test_volume_outside_audio_is_refused(self):
        payload = healthy_rows()
        payload["power"] = row("power", "charging", True, "volume", 40)
        outcome, _, _ = parse_document(document(payload))
        self.assertEqual(outcome, "probe-contract")

    def test_volume_outside_its_bound_is_refused(self):
        payload = healthy_rows()
        payload["audio"] = row("audio", "muted", True, "volume", 101)
        outcome, _, _ = parse_document(document(payload))
        self.assertIn(outcome, ("probe-contract", "probe-unparsable"))

    def test_a_foreign_source_token_is_refused(self):
        for source in ("host-events", "untrusted", "", "host-status"):
            with self.subTest(source=source):
                outcome, _, _ = parse_document(document(source=source))
                self.assertEqual(outcome, "probe-contract")

    def test_a_missing_domain_is_refused(self):
        payload = healthy_rows()
        del payload["audio"]
        outcome, _, _ = parse_document(document(payload))
        self.assertEqual(outcome, "probe-contract")

    def test_a_domain_outside_the_contract_is_refused(self):
        payload = healthy_rows()
        payload["session"] = row("network", "connected", True)
        outcome, _, _ = parse_document(document(payload))
        self.assertEqual(outcome, "probe-contract")

    def test_trailing_bytes_are_unparsable(self):
        outcome, _, _ = parse_document(document() + b"{}")
        self.assertEqual(outcome, "probe-unparsable")

    def test_an_empty_document_is_unparsable(self):
        outcome, _, _ = parse_document(b"")
        self.assertEqual(outcome, "probe-unparsable")

    def test_a_document_that_is_not_json_is_unparsable(self):
        for raw in (b"{}", b"not json", b'{"domains":'):
            with self.subTest(raw=raw):
                outcome, _, _ = parse_document(raw)
                self.assertEqual(outcome, "probe-unparsable")

    def test_a_missing_top_level_member_is_refused(self):
        # Valid JSON, but not this document: `domains` is absent.
        outcome, rows, _ = parse_document(b'{"source":"host-status-file"}')
        self.assertEqual(outcome, "probe-contract")
        self.assertEqual(rows, {})

    def test_an_embedded_nul_is_unparsable(self):
        outcome, _, _ = parse_document(document() + b"\x00")
        self.assertEqual(outcome, "probe-unparsable")

    def test_a_document_over_the_cap_is_oversized(self):
        raw = document()
        outcome, _, _ = parse_document(raw + b" " * (status_contracts.MAX_JSON_BYTES))
        self.assertEqual(outcome, "probe-oversized")

    def test_a_document_exactly_at_the_cap_is_accepted(self):
        raw = document()
        padded = raw + b" " * (status_contracts.MAX_JSON_BYTES - len(raw))
        self.assertEqual(len(padded), status_contracts.MAX_JSON_BYTES)
        outcome, rows, _ = parse_document(padded)
        self.assertEqual(outcome, "probe-ok")
        self.assertEqual(len(rows), 3)


class ProbeRunTests(unittest.TestCase):
    """The compiled classifier: each named outcome, and its precedence."""

    def test_an_absent_binary_is_named(self):
        self.assertEqual(classify(started=False), "probe-absent")

    def test_a_non_zero_exit_is_named(self):
        self.assertEqual(classify(exit_code=2), "probe-exit")

    def test_a_signal_death_is_a_non_zero_exit(self):
        self.assertEqual(classify(normal_exit=False, exit_code=0), "probe-exit")

    def test_a_timeout_is_named(self):
        self.assertEqual(classify(timed_out=True, exit_code=0), "probe-timeout")

    def test_oversized_output_is_named(self):
        self.assertEqual(classify(over_cap=True), "probe-oversized")

    def test_a_clean_zero_exit_is_ok(self):
        self.assertEqual(classify(exit_code=0), "probe-ok")

    def test_a_killed_child_is_named_by_why_it_was_killed(self):
        # A timed-out or over-cap child was killed, so its exit status is an
        # artefact of the kill and must not be read as the reason.
        self.assertEqual(classify(timed_out=True, over_cap=True, exit_code=0),
                         "probe-timeout")
        self.assertEqual(classify(over_cap=True, normal_exit=False, exit_code=1),
                         "probe-oversized")


def probe_binary():
    override = os.environ.get("CANOPY_STATUS_BIN")
    if override:
        return Path(override)
    name = "canopy-status.exe" if os.name == "nt" else "canopy-status"
    for profile in ("release", "debug"):
        candidate = CRATE / "target" / profile / name
        if candidate.is_file():
            return candidate
    return CRATE / "target" / "debug" / name


BINARY = probe_binary()
BUILD_HINT = (f"canopy-status is not built ({BINARY}); run cargo build in "
              "rust/canopy-status or point CANOPY_STATUS_BIN at an existing one")


@unittest.skipUnless(BINARY.is_file(), BUILD_HINT)
class TheRealProbeSpeaksTheReadersContract(unittest.TestCase):
    """The real binary, the exact argv the shell uses, a fixture tree."""

    def tree(self, **files):
        handle = tempfile.TemporaryDirectory(prefix="canopy-probe-consumer-")
        self.addCleanup(handle.cleanup)
        root = Path(handle.name)
        for relative, text in files.items():
            path = root / relative.replace("__", "/")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="ascii", newline="\n")
        return root

    def run_probe(self, *arguments):
        # `probe` is the shell's whole argument list; `--root` only points the
        # probe at the test's fixture tree.
        return subprocess.run([str(BINARY), "probe", *arguments],
                              capture_output=True, timeout=60, check=False)

    def healthy(self):
        return self.tree(
            proc__net__route=(
                "Iface\tDestination\tGateway\tFlags\tRefCnt\tUse\tMetric\tMask"
                "\tMTU\tWindow\tIRTT\n"
                "eth0\t00000000\t0102A8C0\t0003\t0\t0\t100\t00000000\t0\t0\t0\n"),
            proc__asound__cards=" 0 [PCH            ]: HDA-Intel - HDA Intel PCH\n",
            sys__class__power_supply__BAT0__type="Battery\n",
            sys__class__power_supply__BAT0__capacity="87\n",
            sys__class__power_supply__BAT0__status="Discharging\n")

    def test_the_shells_argv_produces_a_document_the_reader_accepts(self):
        completed = self.run_probe("--root", str(self.healthy()))
        self.assertEqual(completed.returncode, 0,
                         completed.stderr.decode("ascii", "replace"))
        outcome, rows, source = parse_document(completed.stdout.rstrip(b"\n"))
        self.assertEqual(outcome, "probe-ok")
        self.assertEqual(rows["network"], ("connected", True, "", -1))
        self.assertEqual(rows["power"], ("discharging", True, "", -1))
        self.assertEqual(source, "host-status-file")

    def test_the_probe_source_is_the_readers_constant(self):
        constant = re.search(r'CANOPY_STATUS_SOURCE = "([a-z-]+)"', block())
        self.assertIsNotNone(constant)
        self.assertIn(constant.group(1), status_contracts.TRUSTED_SOURCES)
        completed = self.run_probe("--root", str(self.healthy()))
        document_json = json.loads(completed.stdout.decode("ascii"))
        self.assertEqual(document_json["source"], constant.group(1))

    def test_the_documents_rows_are_the_contract_rows(self):
        completed = self.run_probe("--root", str(self.healthy()))
        document_json = json.loads(completed.stdout.decode("ascii"))
        self.assertEqual(tuple(document_json["domains"]), DOMAINS)
        for domain, entry in document_json["domains"].items():
            with self.subTest(domain=domain):
                self.assertEqual(tuple(sorted(entry)), tuple(sorted(ROW_FIELDS)))
                self.assertEqual(entry["domain"], domain)

    def test_a_refused_row_is_unknown_and_still_a_valid_document(self):
        # No inputs at all: three refusals, exit 0, a document the reader takes.
        completed = self.run_probe("--root", str(self.tree()))
        self.assertEqual(completed.returncode, 0)
        outcome, rows, source = parse_document(completed.stdout.rstrip(b"\n"))
        self.assertEqual(outcome, "probe-ok")
        for domain in DOMAINS:
            with self.subTest(domain=domain):
                self.assertEqual(rows[domain], ("unknown", False, "", -1))
        self.assertEqual(source, "host-status-file")

    def test_a_truncated_route_table_is_unknown_not_disconnected(self):
        # #1070: a prefix of a route table is not a route table.
        root = self.tree(
            proc__net__route="0 " * 6000,
            proc__net__dev="Inter-|   Receive  |  Transmit\n")
        completed = self.run_probe("--root", str(root))
        document_json = json.loads(completed.stdout.decode("ascii"))
        network = document_json["domains"]["network"]
        self.assertEqual(network["status"], "unknown")
        self.assertFalse(network["observed"])

    def test_a_child_failure_is_not_a_document(self):
        # The binary exits 2 for an argument it refuses: a real non-zero exit.
        completed = self.run_probe("--human")
        self.assertEqual(completed.returncode, 2)
        self.assertEqual(completed.stdout, b"")

    def test_the_document_fits_the_readers_byte_cap(self):
        completed = self.run_probe("--root", str(self.healthy()))
        cap = re.search(r"CANOPY_STATUS_MAX_BYTES = (\d+)", block())
        self.assertIsNotNone(cap)
        self.assertLessEqual(len(completed.stdout), int(cap.group(1)))


class TheShellConsumesOneChildProbe(unittest.TestCase):
    """Source contract of the consumer, never skipped."""

    def setUp(self):
        self.backend = backend_class()
        self.refresh = cpp_function_body(self.backend, "Q_INVOKABLE void refresh()")

    def test_refresh_runs_one_child_probe_and_falls_back_once(self):
        self.assertEqual(self.refresh.count("readCanopyStatusDocument(&document)"), 1)
        for reader in ("probeNetwork()", "probeAudio()", "probePower()",
                       "probeSession()"):
            with self.subTest(reader=reader):
                self.assertEqual(self.refresh.count(reader), 1)
        self.assertIn("emit viewChanged();", self.refresh)

    def test_the_child_is_addressed_by_argv_and_never_by_a_shell(self):
        runner = MAIN[MAIN.index("static CanopyProbeOutcome readCanopyStatusDocument"):
                      MAIN.index("// Read-only host status backend")]
        self.assertEqual(runner.count("QProcess probe;"), 1)
        self.assertIn('setProgram(QStringLiteral("canopy-status"))', runner)
        self.assertIn('setArguments({QStringLiteral("probe")})', runner)
        for shell in ("/bin/sh", "sh -c", "cmd.exe", "system(", "popen",
                      "startDetached", "startCommand"):
            with self.subTest(shell=shell):
                self.assertNotIn(shell, runner)

    def test_the_child_is_read_under_one_deadline_and_one_cap(self):
        runner = MAIN[MAIN.index("static CanopyProbeOutcome readCanopyStatusDocument"):
                      MAIN.index("// Read-only host status backend")]
        self.assertIn("CANOPY_PROBE_TIMEOUT_MS", runner)
        self.assertIn("CANOPY_STATUS_MAX_BYTES", runner)
        self.assertEqual(runner.count("probe.kill();"), 2,
                         "a timed-out and an oversized child are both killed")
        self.assertIn("QProcess::nullDevice()", runner,
                      "child stderr must not reach a row")

    def test_only_the_closed_outcome_tokens_exist(self):
        tokens = set(re.findall(r'return "(probe-[a-z]+)"', block()))
        self.assertEqual(tokens, {
            "probe-ok", "probe-absent", "probe-exit", "probe-timeout",
            "probe-oversized", "probe-unparsable", "probe-contract"})

    def test_the_two_provenance_tokens_are_the_two_paths(self):
        self.assertIn('CANOPY_STATUS_SOURCE = "host-status-file"', block())
        self.assertIn('QStringLiteral("host-status")', self.backend)
        self.assertIn('QStringLiteral("none")', self.backend)
        # The probe token is never written by the shell: it is read from the
        # document, so a row cannot claim a producer that did not answer.
        self.assertNotIn('QStringLiteral("host-status-file")', self.backend)

    def test_the_probe_rows_take_their_source_from_the_document(self):
        self.assertIn("rowFromDocument(document.network, document.source)",
                      self.refresh)
        self.assertIn("rowFromDocument(document.audio, document.source)",
                      self.refresh)
        self.assertIn("rowFromDocument(document.power, document.source)",
                      self.refresh)

    def test_the_cpp_readers_are_kept_for_the_fallback(self):
        for reader in ("Reading probeNetwork() const", "Reading probeAudio() const",
                       "Reading probePower() const", "Reading probeSession() const",
                       "static QString readBounded(", "static QStringList listBounded("):
            with self.subTest(reader=reader):
                self.assertIn(reader, self.backend)
        for path in ("/proc/net/route", "/proc/asound/cards",
                     "/sys/class/power_supply"):
            with self.subTest(path=path):
                self.assertIn(path, self.backend)

    def test_the_fallback_mapper_only_sets_provenance(self):
        # Parity with today's rows: the fallback row is the in-process reading
        # untouched, plus one provenance token.
        body = cpp_function_body(self.backend, "static Reading inProcessRow(Reading reading)")
        self.assertEqual(body.count("reading.source"), 1)
        for untouched in ("reading.status =", "reading.detailKind =",
                          "reading.detailValue =", "reading.available ="):
            with self.subTest(field=untouched):
                self.assertNotIn(untouched, body)

    def test_the_block_is_qt_free_and_allocates_nothing(self):
        text = block()
        for token in ("QString", "QByteArray", "QProcess", "new ", "malloc",
                      "std::string", "std::vector", "fopen", "open("):
            with self.subTest(token=token):
                self.assertNotIn(token, text)

    def test_the_byte_cap_is_the_python_contracts_cap(self):
        cap = re.search(r"CANOPY_STATUS_MAX_BYTES = (\d+)", block())
        self.assertEqual(int(cap.group(1)), status_contracts.MAX_JSON_BYTES)

    def test_the_source_token_is_the_rust_probes_token(self):
        rust = (CRATE / "src" / "snapshot.rs").read_text(encoding="utf-8")
        self.assertIn('pub const SOURCE: &str = "host-status-file";', rust)
        self.assertIn('CANOPY_STATUS_SOURCE = "host-status-file"', block())

    def test_the_session_row_is_documented_as_in_process(self):
        # The document has three domains; session is not one of them, so the
        # row must not borrow the probe's provenance.
        self.assertNotIn('"session"', block())
        self.assertIn("m_session = inProcessRow(probeSession());", self.refresh)


if __name__ == "__main__":
    unittest.main()
