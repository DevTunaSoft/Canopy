"""C100: the Rust mixer and the Python provider must publish one document.

``#1093`` put a mixer in the Python host adapter and measured what each client
costs: ``pactl`` needs **two** forks (it has no single subcommand returning the
level and the mute flag together), ``wpctl`` needs **one**. This change puts the
same reading in the Rust probe, with ``wpctl`` first so a modern host pays one
fork, and keeps ``#1093``'s outcome names verbatim:

    muted, unmuted, no-mixer, mixer-error, mixer-timeout, volume-unparsable,
    no-default-sink, volume-too-large, volume-out-of-range, mute-unreadable,
    no-audio-cards.

Two implementations is a second authority unless the documents are proven
identical, so every one of the eleven outcomes is driven through both sides
against the same scripted answers and compared field for field. A mismatch
fails naming the field and the outcome.

Where the Python side comes from
--------------------------------
The producer under test is ``canopy_features.quick_controls.host_status_provider``
(with ``#1093`` merged). On a tree where that change is not present, the test
loads the *committed* module from ``#1093``'s branch (``git show``) rather than
copying it, so no second implementation is written here. When neither is
available the test skips with a message naming exactly what is missing -- it is
never a silent pass, and it never compares against a re-implementation.

What is not measured
--------------------
A live PulseAudio or PipeWire host. Every answer is a fixture, in both
languages, and no ``wpctl``/``pactl`` is executed. The one deliberate policy
difference (``wpctl`` installed but answering a gap) is asserted, not skipped:
see :meth:`TheDocumentIsIdentical.test_a_wpctl_gap_is_not_second_guessed`.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path

from canopy_features.quick_controls import host_status_producer as producer
from canopy_features.quick_controls import status_contracts as contracts
from canopy_features.system.quick_controls_state import Observation
from tools.ci import status_probe

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_bounded
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_bounded

ROOT, REFERENCE = (
    Path(__file__).resolve().parents[1],
    "canopy_features/quick_controls/host_status_provider.py",
)
REFERENCE_REFS = (
    "feat/audio-volume-probe-20261204",
    "origin/feat/audio-volume-probe-20261204",
)
SOURCE, CARDS, NO_CARDS = (
    "host-status-file",
    " 0 [PCH            ]: HDA-Intel - HDA Intel PCH\n",
    "--- no soundcards ---\n",
)

# Real output shapes, copied from the two clients' documented formats: these
# are fixtures, never a live reading.
PACTL_UNMUTED = (
    "Volume: front-left: 26214 /  40% / -23.88 dB,   "
    "front-right: 27525 /  42% / -23.85 dB\n        balance 0.00\n"
)
PACTL_MUTED = "Volume: mono: 1 / 42% / -1.00 dB\n"
PACTL_OVER = "Volume: front-left: 100000 / 153% / 6.00 dB\n"
PACTL_MUTE_YES, PACTL_MUTE_NO, PACTL_NO_SINK, WPCTL_UNMUTED, WPCTL_MUTED, PACTL, WPCTL = (
    "Mute: yes\n",
    "Mute: no\n",
    "Failure: No such entity\n",
    "Volume: 0.42\n",
    "Volume: 0.42 [MUTED]\n",
    "/usr/bin/pactl",
    "/usr/bin/wpctl",
)

VOLUME_STATES = frozenset({
    "muted",
    "unmuted",
    "no-mixer",
    "mixer-error",
    "mixer-timeout",
    "volume-unparsable",
    "no-default-sink",
    "volume-too-large",
    "volume-out-of-range",
    "mute-unreadable",
    "no-audio-cards",
})

LAUNCHES, STATE_LINE = re.compile(r"launches=(\d+)"), re.compile(r"state=(\S+) client=(\S+)")


def _binary():
    """The binary this module measures, resolved once with its provenance."""
    return PROBE.path


# Resolved once at import, by the same authority the status contract uses.
PROBE = status_probe.resolve(ROOT)
BINARY, BUILD_HINT = _binary(), PROBE.reason


def _reference():
    """The Python producer under test, and where it came from.

    The tree wins when it already carries ``#1093``; otherwise the committed
    file from that branch is loaded, so this test compares against the real
    implementation rather than a paraphrase of it.
    """
    import canopy_features.quick_controls.host_status_provider as local
    if hasattr(local, "probe_volume"):
        return local, "this tree"
    for ref in REFERENCE_REFS:
        completed = subprocess.run(
            ["git", "-C", str(ROOT), "show", f"{ref}:{REFERENCE}"],
            capture_output=True, text=True, check=False, timeout=120)
        if completed.returncode != 0 or "def probe_volume" not in completed.stdout:
            continue
        module, module.__file__ = types.ModuleType("canopy_volume_reference"), f"{ref}:{REFERENCE}"
        sys.modules[module.__name__] = module
        try:
            exec(compile(completed.stdout, module.__file__, "exec"),
                 module.__dict__)
        except Exception:  # pragma: no cover - broken branch, not this test
            del sys.modules[module.__name__]
            continue
        return module, ref
    return None, None


class _Launcher:
    """A launcher that records argv and refuses an unplanned extra launch."""

    def __init__(self, *results):
        self.results, self.calls = list(results), []

    def __call__(self, argv, *, timeout_s, max_bytes):
        self.calls.append({"argv": tuple(argv), "timeout_s": timeout_s,
                           "max_bytes": max_bytes})
        if not self.results:
            raise AssertionError(
                "the Python probe made an unplanned extra launch: %r" % (argv,))
        return self.results.pop(0)

    @property
    def launches(self):
        return len(self.calls)


def _resolver(mapping):
    def resolve(name):
        return mapping.get(name)
    return resolve


def _as_bytes(value):
    return value if isinstance(value, bytes) else value.encode()


def _launch(returncode=0, output=b"", stderr=b"", timed_out=False,
            oversized=False):
    return REFERENCE_MODULE._Launch(returncode, output, stderr, timed_out,
                                    oversized)


def _python_reading(binaries, results):
    """Drive #1093's client over one scripted host."""
    launcher = _Launcher(*results)
    client = REFERENCE_MODULE.MixerClient(resolver=_resolver(binaries),
                                          launcher=launcher)
    return client.read(), launcher


def _python_audio_row(reading):
    """The audio StatusRecord a consumer publishes from one reading."""
    snapshot = producer.compose(source=SOURCE,
                                volume_percent=reading.percent,
                                network_connected=True,
                                battery_charging=False)
    observations = ()
    if reading.available:
        observations = (Observation("audio", reading.state, SOURCE),)
    status = contracts.from_snapshot(snapshot, observations=observations)
    return dict(status.record("audio").to_dict())


def _python_unavailable_row():
    """The audio row when no mixer reading exists at all (no audio cards)."""
    snapshot = producer.compose(source=SOURCE, volume_percent=None,
                                network_connected=True,
                                battery_charging=False)
    status = contracts.from_snapshot(snapshot)
    return dict(status.record("audio").to_dict())


class MixerFixture:
    """A throwaway mixer directory, in the shape `canopy-status` reads.

    ``bin/<client>`` declares a client installed; ``launch/<nnn>/...`` is the
    answer the *n*-th fork receives.
    """

    def __init__(self):
        self._directory = tempfile.TemporaryDirectory(prefix="canopy-mixer-")
        self.root = Path(self._directory.name)
        (self.root / "bin").mkdir()

    def install(self, *names):
        for name in names:
            (self.root / "bin" / self._executable(name)).write_bytes(b"")
        return self

    def answer(self, index, *, code=0, stdout=b"", stderr=b"", timed_out=False,
               oversized=False):
        base = self.root / "launch" / f"{index:03d}"
        base.mkdir(parents=True)
        (base / "code").write_text(str(code), encoding="ascii")
        (base / "stdout").write_bytes(stdout)
        (base / "stderr").write_bytes(stderr)
        (base / "timed-out").write_text("1" if timed_out else "0",
                                        encoding="ascii")
        (base / "oversized").write_text("1" if oversized else "0",
                                        encoding="ascii")
        return self

    @staticmethod
    def _executable(name):
        return name + ".exe" if os.name == "nt" else name

    def cleanup(self):
        self._directory.cleanup()


class Tree:
    """A throwaway file tree the Rust probe reads instead of the host."""

    def __init__(self, cards=CARDS):
        self._directory = tempfile.TemporaryDirectory(prefix="canopy-tree-")
        self.root = Path(self._directory.name)
        for relative in ("proc/asound", "proc/net", "sys/class/net",
                         "sys/power_supply"):
            (self.root / relative).mkdir(parents=True)
        if cards is not None:
            (self.root / "proc" / "asound" / "cards").write_text(
                cards, encoding="ascii", newline="\n")
        # A route table and battery so the other rows are decided, not refused.
        (self.root / "proc" / "net" / "route").write_text(
            "Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask"
            "\t\tMTU\tWindow\tIRTT\n"
            "eth0\t00000000\t0102A8C0\t0003\t0\t0\t100\t00000000\t0\t0\t0\n",
            encoding="ascii", newline="\n")
        (self.root / "sys" / "power_supply" / "BAT0").mkdir()
        (self.root / "sys" / "power_supply" / "BAT0" / "type").write_text(
            "Battery\n", encoding="ascii")
        (self.root / "sys" / "power_supply" / "BAT0" / "capacity").write_text(
            "50\n", encoding="ascii")
        (self.root / "sys" / "power_supply" / "BAT0" / "status").write_text(
            "Discharging\n", encoding="ascii")

    def paths(self):
        """The Python provider's declared paths for this tree."""
        return REFERENCE_MODULE.HostPaths(
            proc_route=str(self.root / "proc" / "net" / "route"),
            sys_class_net=str(self.root / "sys" / "class" / "net"),
            proc_asound_cards=str(self.root / "proc" / "asound" / "cards"),
            sys_power_supply=str(self.root / "sys" / "power_supply"),
        )

    def cleanup(self):
        self._directory.cleanup()


def _rust_probe(tree, mixer):
    # The shipped binary has a live mixer path that forks wpctl/pactl, so its
    # child is not a proven leaf even when --mixer-fixture skips that path.
    return run_bounded(
        [str(BINARY), "probe", "--root", str(tree.root),
         "--mixer-fixture", str(mixer.root)],
        60, text=False, label="canopy-status probe for volume parity")


def _rust_volume(mixer):
    return run_bounded(
        [str(BINARY), "volume", "--mixer-fixture", str(mixer.root)],
        60, text=False, label="canopy-status volume for volume parity")


def _assert_same_fields(outcome, field, rust, python):
    """Field-for-field comparison that names the field that differs."""
    if set(rust) != set(python):
        raise AssertionError(
            f"{outcome}: field set differs: rust={sorted(rust)} "
            f"python={sorted(python)}")
    for name in sorted(rust):
        if rust[name] != python[name]:
            raise AssertionError(
                f"{outcome}: field {name!r} differs: "
                f"rust={rust[name]!r} python={python[name]!r}")


REFERENCE_MODULE, REFERENCE_ORIGIN = _reference()
REFERENCE_HINT = (
    "the Python mixer producer is not available: this tree has no "
    "probe_volume and neither does " + ", ".join(REFERENCE_REFS) +
    "; the parity comparison was NOT run")


class StatusBinaryProvenanceTests(unittest.TestCase):
    """A parity that compares nothing must say so, and only for no cargo."""

    def test_the_binary_the_parity_measures_is_present_and_current(self):
        problems = status_probe.contract_problems(PROBE)
        self.assertEqual(
            problems, [],
            f"the volume parity did not run ({PROBE.kind}): {PROBE.reason}")


@unittest.skipUnless(PROBE.ok, BUILD_HINT)
@unittest.skipUnless(REFERENCE_MODULE is not None, REFERENCE_HINT)
class TheDocumentIsIdentical(unittest.TestCase):
    """Eleven outcomes, two implementations, one document."""

    @classmethod
    def setUpClass(cls):
        if REFERENCE_MODULE is None:  # pragma: no cover - decorator guard
            raise unittest.SkipTest(REFERENCE_HINT)
        cls.provenance = REFERENCE_ORIGIN

    def test_the_vocabulary_is_the_same_eleven_names(self):
        """The eleven names live in two Python sets, and both are checked.

        `#1093` has ten mixer states (`VOLUME_STATES`) and reaches the eleventh
        name, `no-audio-cards`, from the card probe's closed `REASONS` set: no
        card means no sink, so the mixer is never asked. Rust keeps all eleven
        in one `VolumeState` enum for the audio row, so the check is that the
        Rust set is exactly the union -- not that one set equals the other.
        """
        published = set(REFERENCE_MODULE.VOLUME_STATES)
        self.assertIn("no-audio-cards", REFERENCE_MODULE.REASONS)
        self.assertNotIn("no-audio-cards", published,
                         "no-audio-cards moved into the volume vocabulary")
        self.assertEqual(
            VOLUME_STATES - {"no-audio-cards"}, published,
            "the ten mixer names drifted between the implementations")
        self.assertEqual(VOLUME_STATES,
                         published | {"no-audio-cards"},
                         "the Rust vocabulary is not the published union")

    def test_every_outcome_is_identical_field_for_field(self):
        for outcome in sorted(VOLUME_STATES):
            with self.subTest(outcome=outcome):
                self._compare(outcome)

    def _compare(self, outcome):
        """Drive one outcome through both implementations and compare."""
        if outcome == "no-audio-cards":
            self._compare_no_cards()
            return

        mixer = MixerFixture()
        self.addCleanup(mixer.cleanup)
        tree = Tree()
        self.addCleanup(tree.cleanup)
        binaries, results = self._script(outcome, mixer)

        reading, launcher = _python_reading(binaries, results)
        self.assertEqual(reading.state, outcome,
                         f"{outcome}: the Python producer disagreed with the fixture")

        rust_probe = _rust_probe(tree, mixer)
        self.assertEqual(rust_probe.returncode, 0,
                         rust_probe.stderr.decode("ascii", "replace"))
        document = json.loads(rust_probe.stdout.decode("ascii"))
        rust_row, rust_stderr = (
            document["domains"]["audio"],
            rust_probe.stderr.decode("ascii", "replace"),
        )
        self.assertIn(f"probe audio volume={outcome}", rust_stderr,
                      f"{outcome}: the Rust probe named another outcome")

        _assert_same_fields(outcome, "audio row",
                            rust_row, _python_audio_row(reading))

        rust_volume = _rust_volume(mixer)
        self.assertEqual(rust_volume.returncode, 0)
        rust_reading = json.loads(rust_volume.stdout.decode("ascii"))
        _assert_same_fields(outcome, "reading",
                            rust_reading, json.loads(json.dumps(
                                dict(reading.to_dict()))))
        # Byte-for-byte, not just field-for-field: both sides serialize the
        # same three keys in the same order with the same separators.
        self.assertEqual(
            rust_volume.stdout.decode("ascii").strip(),
            json.dumps(dict(reading.to_dict()), sort_keys=True,
                       separators=(",", ":"), ensure_ascii=True),
            f"{outcome}: the reading documents are not byte-identical")

        rust_launches = int(LAUNCHES.search(
            rust_volume.stderr.decode("ascii")).group(1))
        self.assertEqual(rust_launches, launcher.launches,
                         f"{outcome}: fork count differs: "
                         f"rust={rust_launches} python={launcher.launches}")

    def _compare_no_cards(self):
        """`no-audio-cards` is the card probe's outcome on both sides.

        No mixer client is consulted, so there is no reading document to
        compare -- only the row and the named outcome. That is the case where
        one field (the volume reading) cannot exist on either side.
        """
        tree = Tree(cards=NO_CARDS)
        self.addCleanup(tree.cleanup)
        mixer = MixerFixture()
        self.addCleanup(mixer.cleanup)

        audio = REFERENCE_MODULE.probe(paths=tree.paths()).audio
        self.assertEqual(audio.reason, "no-audio-cards",
                         "the Python provider did not name the card gap")

        rust_probe = _rust_probe(tree, mixer)
        self.assertEqual(rust_probe.returncode, 0)
        document = json.loads(rust_probe.stdout.decode("ascii"))
        self.assertIn("probe audio volume=no-audio-cards",
                      rust_probe.stderr.decode("ascii"))
        _assert_same_fields("no-audio-cards", "audio row",
                            document["domains"]["audio"],
                            _python_unavailable_row())

        # Neither side may have forked: there is no sink to ask about.
        rust_volume = _rust_volume(mixer)
        self.assertIn("launches=0", rust_volume.stderr.decode("ascii"),
                      "the Rust probe asked a mixer a host with no cards has")

    def _script(self, outcome, mixer):
        """The same scripted host for both sides: binaries and launch answers."""
        pactl = {"pactl": PACTL}
        scripts = {
            "muted": (pactl, [("volume", PACTL_MUTED), ("mute", PACTL_MUTE_YES)]),
            "unmuted": (pactl, [("volume", PACTL_UNMUTED), ("mute", PACTL_MUTE_NO)]),
            "no-mixer": ({}, []),
            "mixer-error": (pactl, [("error", b"boom\n")]),
            "mixer-timeout": (pactl, [("timeout", b"")]),
            "volume-unparsable": (pactl, [("text", b"hello\n")]),
            "no-default-sink": (pactl, [("error", PACTL_NO_SINK.encode())]),
            "volume-too-large": (pactl, [("oversized", PACTL_UNMUTED.encode())]),
            "volume-out-of-range": (pactl, [("volume", PACTL_OVER)]),
            "mute-unreadable": (pactl, [("volume", PACTL_UNMUTED),
                                        ("text", b"garbled\n")]),
        }
        binaries, steps = scripts[outcome]
        for name in binaries:
            mixer.install(name)
        results = []
        for index, (kind, payload) in enumerate(steps):
            if kind == "timeout":
                mixer.answer(index, timed_out=True)
                results.append(_launch(0, b"", b"", True))
            elif kind == "oversized":
                mixer.answer(index, oversized=True, stdout=payload)
                results.append(_launch(0, payload, b"", False, True))
            elif kind == "error":
                code = 1 if payload is PACTL_NO_SINK.encode() else 2
                mixer.answer(index, code=code, stderr=payload)
                results.append(_launch(code, b"", payload))
            elif kind == "wpctl":
                mixer.answer(index, stdout=_as_bytes(payload))
                results.append(_launch(0, _as_bytes(payload)))
            else:
                mixer.answer(index, stdout=_as_bytes(payload))
                results.append(_launch(0, _as_bytes(payload)))
        return binaries, results


@unittest.skipUnless(PROBE.ok, BUILD_HINT)
@unittest.skipUnless(REFERENCE_MODULE is not None, REFERENCE_HINT)
class TheForkCostIsMeasured(unittest.TestCase):
    """What each path costs, measured on both implementations."""

    def test_one_fork_for_wpctl_and_two_for_pactl(self):
        # The measurement `#1093` published, reproduced on both sides.
        for client, path, answers, expected in (
            ("wpctl", WPCTL, [("wpctl", WPCTL_UNMUTED)], 1),
            ("pactl", PACTL, [("volume", PACTL_UNMUTED),
                              ("mute", PACTL_MUTE_NO)], 2),
        ):
            with self.subTest(client=client):
                mixer = MixerFixture().install(client)
                self.addCleanup(mixer.cleanup)
                results = []
                for index, (kind, payload) in enumerate(answers):
                    mixer.answer(index, stdout=payload.encode())
                    results.append(_launch(0, payload.encode()))
                tree = Tree()
                self.addCleanup(tree.cleanup)

                _, launcher = _python_reading({client: f"/usr/bin/{client}"},
                                              results)
                rust = _rust_volume(mixer)
                rust_launches = int(LAUNCHES.search(
                    rust.stderr.decode("ascii")).group(1))
                self.assertEqual(launcher.launches, expected,
                                 f"{client}: the Python client changed its cost")
                self.assertEqual(rust_launches, expected,
                                 f"{client}: the Rust client costs {rust_launches}")

    def test_on_a_host_with_both_clients_the_orders_differ_by_one_fork(self):
        """The whole point of putting `wpctl` first.

        A single positional fixture cannot serve both orders -- Python asks
        `pactl` first, Rust asks `wpctl` first -- so each implementation is
        measured against a fixture written in *its* first client's spelling.
        Both describe the same sink: 42%, audible.
        """
        python_mixer = MixerFixture().install("pactl", "wpctl")
        self.addCleanup(python_mixer.cleanup)
        python_mixer.answer(0, stdout=PACTL_UNMUTED.encode())
        python_mixer.answer(1, stdout=PACTL_MUTE_NO.encode())
        reading, launcher = _python_reading(
            {"pactl": PACTL, "wpctl": WPCTL},
            [_launch(0, PACTL_UNMUTED.encode()),
             _launch(0, PACTL_MUTE_NO.encode())])
        self.assertEqual(reading.state, "unmuted")
        self.assertEqual(reading.percent, 42)
        self.assertEqual(launcher.launches, 2)

        rust_mixer = MixerFixture().install("pactl", "wpctl")
        self.addCleanup(rust_mixer.cleanup)
        rust_mixer.answer(0, stdout=WPCTL_UNMUTED.encode())
        rust = _rust_volume(rust_mixer)
        document = json.loads(rust.stdout.decode("ascii"))
        self.assertEqual(document, {"client": "wpctl", "percent": 42,
                                    "state": "unmuted"})
        self.assertIn("launches=1", rust.stderr.decode("ascii"),
                      "Rust must not fall through to pactl when wpctl answered")
        # Same fact, one fork cheaper.
        self.assertEqual(document["percent"], reading.percent)
        self.assertEqual(document["state"], reading.state)

    def test_a_wpctl_gap_is_not_second_guessed(self):
        """The one host the two implementations cannot describe identically.

        Both clients installed, `wpctl` failing, `pactl` answering. `#1093`
        asks `pactl` first, so it never sees the broken `wpctl` and reports
        `unmuted 42%`; this change asks `wpctl` first and stops at its answer,
        so it reports `mixer-error` after one fork. That is the deliberate
        price of the cheaper order, and both behaviours are asserted here so
        the difference is a decision with a test rather than a surprise. The
        *names* stay shared even where the decision is not.
        """
        python_mixer = MixerFixture().install("pactl", "wpctl")
        self.addCleanup(python_mixer.cleanup)
        python_mixer.answer(0, stdout=PACTL_UNMUTED.encode())
        python_mixer.answer(1, stdout=PACTL_MUTE_NO.encode())
        reading, launcher = _python_reading(
            {"pactl": PACTL, "wpctl": WPCTL},
            [_launch(0, PACTL_UNMUTED.encode()),
             _launch(0, PACTL_MUTE_NO.encode())])
        self.assertEqual(reading.state, "unmuted",
                         "the Python client changed which client it asks first")
        self.assertEqual(reading.percent, 42)
        self.assertEqual(launcher.launches, 2,
                         "the Python client must pay two forks for pactl")

        rust_mixer = MixerFixture().install("pactl", "wpctl")
        self.addCleanup(rust_mixer.cleanup)
        rust_mixer.answer(0, code=1, stderr=b"Could not connect to PipeWire\n")
        rust = _rust_volume(rust_mixer)
        document = json.loads(rust.stdout.decode("ascii"))
        self.assertEqual(document["state"], "mixer-error")
        self.assertEqual(document["client"], "wpctl")
        self.assertIn("launches=1", rust.stderr.decode("ascii"))

        self.assertNotEqual(document["state"], reading.state,
                            "if these ever agree, this divergence is stale")
        self.assertIn(document["state"], VOLUME_STATES)
        self.assertIn(reading.state, VOLUME_STATES)


@unittest.skipUnless(PROBE.ok, BUILD_HINT)
class TheRowNeverClaimsAnUnreadVolume(unittest.TestCase):
    """The Rust side alone: a gap publishes no percentage, ever."""

    def test_every_gap_leaves_both_detail_fields_null(self):
        for outcome, answer in (
            ("mixer-error", {"code": 2, "stderr": b"boom\n"}),
            ("mixer-timeout", {"timed_out": True}),
            ("volume-too-large", {"oversized": True,
                                  "stdout": PACTL_UNMUTED.encode()}),
            ("volume-unparsable", {"stdout": b"hello\n"}),
            ("volume-out-of-range", {"stdout": PACTL_OVER.encode()}),
        ):
            with self.subTest(outcome=outcome):
                mixer = MixerFixture().install("pactl")
                self.addCleanup(mixer.cleanup)
                mixer.answer(0, **answer)
                tree = Tree()
                self.addCleanup(tree.cleanup)
                completed = _rust_probe(tree, mixer)
                row = json.loads(completed.stdout.decode("ascii"))[
                    "domains"]["audio"]
                self.assertIsNone(row["detail_kind"])
                self.assertIsNone(row["detail_value"])
                self.assertEqual(row["status"], "unknown")
                self.assertFalse(row["observed"])

    def test_a_measured_volume_is_the_only_thing_that_sets_the_detail(self):
        mixer = MixerFixture().install("wpctl")
        self.addCleanup(mixer.cleanup)
        mixer.answer(0, stdout=WPCTL_MUTED.encode())
        tree = Tree()
        self.addCleanup(tree.cleanup)
        row = json.loads(_rust_probe(tree, mixer).stdout.decode("ascii"))[
            "domains"]["audio"]
        self.assertEqual(row["status"], "muted")
        self.assertEqual(row["status_label"], "Muted")
        self.assertEqual(row["detail_kind"], "volume")
        self.assertEqual(row["detail_value"], 42)
        self.assertTrue(row["observed"])


if __name__ == "__main__":
    unittest.main()
