"""C100: the mixer producer behind ``detail_kind == "volume"``.

#1078 measured that ``detail_kind == "volume"`` had no producer: ``probeAudio()``
read one kernel file and emitted one detail kind, and no privileged call could
help because the volume lives behind a PulseAudio or PipeWire client. This
suite tests the producer that closes that gap,
:func:`canopy_features.quick_controls.host_status_provider.probe_volume`, and
the separation that keeps the card reading intact.

What is driven here, and what is not:

* every mixer outcome is driven through an injected resolver and launcher, so a
  fixture answer -- not this machine's audio -- decides the state;
* the launch machinery itself is exercised for real against
  ``sys.executable`` as the child, because the deadline, the byte cap and the
  "no shell" rule are process behaviour and cannot be faked;
* the row sentences are produced by the *real* ``QuickControlsOverlay.qml``
  sentence function under ``node``, with the view a consumer builds from the
  reading (skipped when node is absent);
* the reading is pushed through the real ``host_status_producer`` and
  ``status_contracts`` so the published detail is proven, not asserted by
  imitation.

Not measured here: a live PulseAudio or PipeWire host, the compiled shell's
``probeVolume()`` (the compiled probe is out of scope for this change), Mint or
any other distribution, and any screen-reader or visual acceptance. A real
``pactl``/``wpctl`` is never executed: no fixture claims a live reading.
"""
from __future__ import annotations

import contextlib
import dataclasses
import inspect
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

from canopy_features.quick_controls import host_status_producer as producer
from canopy_features.quick_controls import host_status_provider as provider
from canopy_features.quick_controls import status_contracts as contracts
from canopy_features.system.quick_controls_state import Observation

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required

ROOT = Path(__file__).resolve().parents[1]
QUICK = (ROOT / "prototype" / "classic" / "QuickControlsOverlay.qml").read_text(
    encoding="utf-8")

SOURCE = "host-status-file"
CARD_LINE = " 0 [PCH            ]: HDA-Intel - HDA Intel PCH\n"
NO_CARDS = "--- no soundcards ---\n"

# Real output shapes, copied from the two clients' documentation and the
# formats their parsers accept. They are fixtures, never a live host reading.
PACTL_UNMUTED = (
    "Volume: front-left: 26214 /  40% / -23.88 dB,   "
    "front-right: 27525 /  42% / -23.85 dB\n"
    "        balance 0.00\n")
PACTL_OVER = "Volume: front-left: 100000 / 153% / 6.00 dB\n        balance 0.00\n"
PACTL_MUTE_YES = "Mute: yes\n"
PACTL_MUTE_NO = "Mute: no\n"
PACTL_NO_SINK = "Failure: No such entity\n"
WPCTL_UNMUTED = "Volume: 0.42\n"
WPCTL_MUTED = "Volume: 1.00 [MUTED]\n"

PACTL = "/usr/bin/pactl"
WPCTL = "/usr/bin/wpctl"


def launch(returncode=0, output=b"", stderr=b"", timed_out=False,
           oversized=False):
    """One captured child result, exactly as :func:`provider._launch` returns."""
    return provider._Launch(returncode, output, stderr, timed_out, oversized)


class _Launcher:
    """A launcher that records argv and refuses an unplanned extra launch."""

    def __init__(self, *results):
        self.results = list(results)
        self.calls = []

    def __call__(self, argv, *, timeout_s, max_bytes):
        self.calls.append({"argv": tuple(argv), "timeout_s": timeout_s,
                           "max_bytes": max_bytes})
        if not self.results:
            raise AssertionError(
                "the probe made an unplanned extra launch: %r" % (argv,))
        return self.results.pop(0)

    @property
    def launches(self):
        return len(self.calls)

    @property
    def argv_vectors(self):
        return [call["argv"] for call in self.calls]


def _resolver(mapping):
    """A resolver over a fixed name -> path map that records every lookup."""
    calls = []

    def resolve(name):
        calls.append(name)
        return mapping.get(name)

    resolve.calls = calls
    return resolve


def _client(*results, binaries=None, resolver=None):
    """A client with a fixed resolver and queued launcher, plus its launcher."""
    launcher = _Launcher(*results)
    if resolver is None:
        resolver = _resolver({} if binaries is None else binaries)
    return provider.MixerClient(resolver=resolver, launcher=launcher), launcher


def _gap_client(*results):
    """A client whose only client is pactl, for the failure vocabulary."""
    return _client(*results, binaries={"pactl": PACTL})


@contextlib.contextmanager
def fixture_tree(cards=CARD_LINE):
    """A declared-path tree the real card probe can read without the host."""
    with tempfile.TemporaryDirectory() as root:
        base = Path(root)
        for relative in ("proc/asound", "proc/net", "sys/class/net",
                         "sys/power_supply"):
            (base / relative).mkdir(parents=True, exist_ok=True)
        (base / "proc" / "asound" / "cards").write_text(cards,
                                                        encoding="utf-8")
        yield base


def paths_for(base):
    """The audio-relevant declared paths of a fixture tree."""
    return provider.HostPaths(
        proc_route=str(base / "proc" / "net" / "route"),
        sys_class_net=str(base / "sys" / "class" / "net"),
        proc_asound_cards=str(base / "proc" / "asound" / "cards"),
        sys_power_supply=str(base / "sys" / "power_supply"),
    )


def card_reading(base=None):
    """The audio reading: the card fact the mixer must never be able to erase."""
    if base is None:
        with fixture_tree() as tree:
            return provider.probe(paths=paths_for(tree)).audio
    return provider.probe(paths=paths_for(base)).audio


def audio_view(volume, card_name="PCH"):
    """The view a consumer builds: the volume detail wins, the card stands in.

    This mirrors the compiled mapping literally -- a validated percentage makes
    ``detail_kind`` ``volume``, and when there is none the card detail is what
    the row already showed. It is the consumer rule under test, not a second
    producer.
    """
    if volume.available:
        return {"status": volume.state, "detail_kind": "volume",
                "detail_value": volume.percent}
    return {"status": "unknown", "detail_kind": "audio_card",
            "detail_value": card_name}


def _js_function(source, name):
    """One top-level QML function, from its declaration to its 4-space close."""
    lines = source.replace("\r\n", "\n").split("\n")
    starts = [index for index, line in enumerate(lines)
              if line.startswith("    function " + name + "(")]
    if len(starts) != 1:
        raise AssertionError("%s found %d times" % (name, len(starts)))
    block = [lines[starts[0]]]
    for line in lines[starts[0] + 1:]:
        block.append(line)
        if line == "    }":
            return "\n".join(block)
    raise AssertionError("unterminated function " + name)


def render_sentences(views):
    """Run the real quick-controls sentence function under node, or None."""
    node = shutil.which("node")
    if node is None:
        return None
    program = "\n".join((
        _js_function(QUICK, "labelForStatus"),
        _js_function(QUICK, "observedSentence"),
        "const views = " + json.dumps(views) + ";",
        "console.log(JSON.stringify(views.map(v => observedSentence(v.domain,"
        " v.view))));",
    ))
    with tempfile.TemporaryDirectory() as root:
        script = Path(root) / "sentences.js"
        script.write_text(program, encoding="utf-8")
        completed = run_required([node, str(script)], timeout=60,
                                 encoding="utf-8",
                                 label="node sentences.js")
    if completed.returncode != 0:
        raise AssertionError("node refused the panel function: "
                             + completed.stderr.strip()[:400])
    return json.loads(completed.stdout)


class PactlReadingTests(unittest.TestCase):
    """The preferred client: two subcommands, two bounded launches."""

    def test_pactl_present_is_read_in_two_bounded_launches(self):
        client, launcher = _gap_client(launch(0, PACTL_UNMUTED.encode()),
                                       launch(0, PACTL_MUTE_NO.encode()))
        reading = client.read()
        self.assertEqual(reading.state, "unmuted")
        self.assertEqual(reading.percent, 42)
        self.assertEqual(reading.client, "pactl")
        self.assertEqual(launcher.launches, 2)
        self.assertEqual(launcher.argv_vectors, [
            (PACTL, "get-sink-volume", "@DEFAULT_SINK@"),
            (PACTL, "get-sink-mute", "@DEFAULT_SINK@"),
        ])
        for call in launcher.calls:
            self.assertEqual(call["timeout_s"], provider.VOLUME_TIMEOUT_S)
            self.assertEqual(call["max_bytes"], provider.MAX_VOLUME_BYTES)

    def test_pactl_muted_reports_its_volume(self):
        client, launcher = _gap_client(launch(0, PACTL_UNMUTED.encode()),
                                       launch(0, PACTL_MUTE_YES.encode()))
        reading = client.read()
        self.assertEqual(reading.state, "muted")
        self.assertTrue(reading.muted)
        self.assertTrue(reading.available)
        self.assertEqual(reading.percent, 42,
                         "a muted sink still reports how loud it is set")
        self.assertEqual(launcher.launches, 2)

    def test_pactl_multi_channel_reports_the_loudest_channel(self):
        # 40% and 42% on one sink: one row number, and it must be the one the
        # user is turning down, not the channel that happens to print first.
        client, _launcher = _gap_client(launch(0, PACTL_UNMUTED.encode()),
                                        launch(0, PACTL_MUTE_NO.encode()))
        self.assertEqual(client.read().percent, 42)

    def test_pactl_over_amplification_is_named_not_clamped(self):
        client, _launcher = _gap_client(launch(0, PACTL_OVER.encode()))
        reading = client.read()
        self.assertEqual(reading.state, "volume-out-of-range")
        self.assertEqual(reading.client, "pactl")
        self.assertIsNone(reading.percent,
                          "153% must not become 100% or 153 on the wire")

    def test_pactl_missing_default_sink_is_its_own_state(self):
        client, _launcher = _gap_client(
            launch(1, b"", PACTL_NO_SINK.encode()))
        reading = client.read()
        self.assertEqual(reading.state, "no-default-sink")
        self.assertIsNone(reading.percent)

    def test_pactl_error_is_named(self):
        client, launcher = _gap_client(launch(2, b"", b"boom\n"))
        reading = client.read()
        self.assertEqual(reading.state, "mixer-error")
        self.assertEqual(launcher.launches, 1,
                         "a failed volume read is not retried")

    def test_pactl_empty_answer_is_unparsable(self):
        # The mixer exists and says nothing: a named gap, never a zero.
        client, _launcher = _gap_client(launch(0, b""))
        reading = client.read()
        self.assertEqual(reading.state, "volume-unparsable")
        self.assertIsNone(reading.percent)

    def test_pactl_garbage_answer_is_unparsable(self):
        client, _launcher = _gap_client(launch(0, b"hello there\n"))
        self.assertEqual(client.read().state, "volume-unparsable")

    def test_pactl_oversized_answer_is_refused_not_parsed(self):
        # The prefix is a perfect reading; accepting it would prove the cap is
        # cosmetic. The answer is refused and the whole row degrades by name.
        client, _launcher = _gap_client(
            launch(0, PACTL_UNMUTED.encode(), b"", False, True))
        reading = client.read()
        self.assertEqual(reading.state, "volume-too-large")
        self.assertIsNone(reading.percent)

    def test_pactl_mute_answer_that_cannot_be_read_withholds_the_number(self):
        client, launcher = _gap_client(launch(0, PACTL_UNMUTED.encode()),
                                       launch(0, b"garbled\n"))
        reading = client.read()
        self.assertEqual(reading.state, "mute-unreadable")
        self.assertIsNone(reading.percent,
                          "an unlabelled percentage has no sentence")
        self.assertEqual(launcher.launches, 2)

    def test_pactl_mute_launch_error_is_named(self):
        client, _launcher = _gap_client(launch(0, PACTL_UNMUTED.encode()),
                                        launch(3, b"", b"boom\n"))
        self.assertEqual(client.read().state, "mixer-error")


class WpctlFallbackTests(unittest.TestCase):
    """The fallback client answers volume and mute in one launch."""

    def test_wpctl_is_used_when_pactl_is_absent(self):
        client, launcher = _client(launch(0, WPCTL_UNMUTED.encode()),
                                   binaries={"wpctl": WPCTL})
        reading = client.read()
        self.assertEqual(reading.state, "unmuted")
        self.assertEqual(reading.percent, 42)
        self.assertEqual(reading.client, "wpctl")
        self.assertEqual(launcher.argv_vectors,
                         [(WPCTL, "get-volume", "@DEFAULT_AUDIO_SINK@")])

    def test_wpctl_reads_a_muted_sink_in_one_launch(self):
        client, launcher = _client(launch(0, WPCTL_MUTED.encode()),
                                   binaries={"wpctl": WPCTL})
        reading = client.read()
        self.assertEqual(reading.state, "muted")
        self.assertEqual(reading.percent, 100)
        self.assertEqual(launcher.launches, 1)

    def test_wpctl_replaces_a_pactl_gap(self):
        # A PipeWire host whose pulse shim answers nothing: the fallback is
        # tried once and its answer is the row's answer.
        client, launcher = _client(launch(3, b"", b"boom\n"),
                                   launch(0, WPCTL_UNMUTED.encode()),
                                   binaries={"pactl": PACTL, "wpctl": WPCTL})
        reading = client.read()
        self.assertEqual(reading.state, "unmuted")
        self.assertEqual(reading.percent, 42)
        self.assertEqual(reading.client, "wpctl")
        self.assertEqual(launcher.launches, 2,
                         "one failed pactl launch plus one wpctl launch")

    def test_wpctl_rounds_to_the_nearest_percent(self):
        for payload, expected in ((b"Volume: 0.425\n", 43),
                                  (b"Volume: 0.424\n", 42),
                                  (b"Volume: 0\n", 0),
                                  (b"Volume: 1.00\n", 100)):
            with self.subTest(payload=payload):
                client, _launcher = _client(launch(0, payload),
                                            binaries={"wpctl": WPCTL})
                reading = client.read()
                self.assertEqual(reading.percent, expected)
                self.assertEqual(reading.state, "unmuted")

    def test_wpctl_reporting_nothing_is_unparsable(self):
        client, _launcher = _client(launch(0, b""), binaries={"wpctl": WPCTL})
        self.assertEqual(client.read().state, "volume-unparsable")

    def test_wpctl_over_one_is_out_of_range(self):
        client, _launcher = _client(launch(0, b"Volume: 1.53\n"),
                                    binaries={"wpctl": WPCTL})
        reading = client.read()
        self.assertEqual(reading.state, "volume-out-of-range")
        self.assertIsNone(reading.percent)


class AbsentMixerIsTheCheapPath(unittest.TestCase):
    """A host with no mixer costs no child process and no repeated lookup."""

    def test_both_absent_is_named_no_mixer_and_forks_nothing(self):
        resolver = _resolver({})
        client, launcher = _client(binaries={}, resolver=resolver)
        reading = client.read()
        self.assertEqual(reading.state, "no-mixer")
        self.assertEqual(reading.client, "")
        self.assertIsNone(reading.percent)
        self.assertEqual(launcher.launches, 0, "absence must not fork")
        self.assertEqual(resolver.calls, ["pactl", "wpctl"],
                         "each client is looked up once, in order")

    def test_a_missing_binary_is_cached_so_refreshes_do_not_fork(self):
        resolver = _resolver({})
        client, launcher = _client(binaries={}, resolver=resolver)
        first = client.read()
        second = client.read()
        third = client.read()
        self.assertEqual(first.to_dict(), second.to_dict())
        self.assertEqual(second.to_dict(), third.to_dict())
        self.assertEqual(launcher.launches, 0,
                         "three refreshes on a mixerless host fork nothing")
        self.assertEqual(resolver.calls, ["pactl", "wpctl"],
                         "the absence is cached: no lookup per refresh")

    def test_a_binary_that_appears_needs_a_new_client(self):
        # The cache is deliberate, so it must be visible: a binary installed
        # mid-session is not picked up by a client that already decided.
        seen = []

        def resolver(name):
            seen.append(name)
            return PACTL if len(seen) > 2 else None

        client = provider.MixerClient(resolver=resolver,
                                      launcher=_Launcher())
        self.assertEqual(client.read().state, "no-mixer")
        self.assertEqual(client.read().state, "no-mixer")
        fresh = provider.MixerClient(
            resolver=_resolver({"pactl": PACTL}),
            launcher=_Launcher(launch(0, PACTL_UNMUTED.encode()),
                               launch(0, PACTL_MUTE_NO.encode())))
        self.assertEqual(fresh.read().state, "unmuted")


class LaunchBoundTests(unittest.TestCase):
    """The launch machinery itself: argv, no shell, deadline, byte cap.

    These drive a real child -- ``sys.executable`` -- because process
    behaviour cannot be faked by a fixture.
    """

    def test_launch_passes_each_argument_literally_without_a_shell(self):
        argument = "a;b c $(x) *"
        result = provider._launch(
            (sys.executable, "-c",
             "import sys;sys.stdout.write(sys.argv[1])", argument),
            timeout_s=provider.MAX_VOLUME_TIMEOUT_S, max_bytes=4096)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.output.decode("utf-8"), argument,
                         "a shell would split, substitute or glob this")
        self.assertFalse(result.timed_out)
        self.assertFalse(result.oversized)

    def test_launch_refuses_a_command_string(self):
        for argv in ("pactl get-sink-volume", ["pactl", "get-sink-volume"],
                     (sys.executable, "x\ny")):
            with self.subTest(argv=argv):
                with self.assertRaises(provider.HostStatusError):
                    provider._launch(argv, timeout_s=1.0, max_bytes=64)

    def test_launch_kills_a_child_that_exceeds_the_deadline(self):
        result = provider._launch(
            (sys.executable, "-c", "import time;time.sleep(30)"),
            timeout_s=0.25, max_bytes=4096)
        self.assertTrue(result.timed_out)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.output, b"")

    def test_launch_caps_captured_output_and_marks_it_oversized(self):
        result = provider._launch(
            (sys.executable, "-c",
             "import sys;sys.stdout.write('x'*100000)"),
            timeout_s=provider.MAX_VOLUME_TIMEOUT_S, max_bytes=64)
        self.assertTrue(result.oversized)
        self.assertEqual(len(result.output), 64)

    def test_launch_rejects_out_of_bounds_timeout_and_cap(self):
        argv = (sys.executable, "-c", "pass")
        for timeout_s in (0, -1, 0.0, provider.MAX_VOLUME_TIMEOUT_S + 1, True):
            with self.subTest(timeout_s=timeout_s):
                with self.assertRaises(provider.HostStatusError):
                    provider._launch(argv, timeout_s=timeout_s, max_bytes=64)
        for max_bytes in (0, -1, 65537, "64"):
            with self.subTest(max_bytes=max_bytes):
                with self.assertRaises(provider.HostStatusError):
                    provider._launch(argv, timeout_s=1.0, max_bytes=max_bytes)

    def test_the_launch_budget_is_enforced_in_code(self):
        client, launcher = _gap_client(launch(0, PACTL_UNMUTED.encode()),
                                       launch(0, PACTL_MUTE_YES.encode()))
        client.read()
        self.assertEqual(launcher.launches, provider.MAX_VOLUME_LAUNCHES)
        with self.assertRaises(provider.HostStatusError):
            client._run((PACTL, "get-sink-volume", "@DEFAULT_SINK@"))
        self.assertEqual(launcher.launches, provider.MAX_VOLUME_LAUNCHES,
                         "a refused third launch never reaches the child")

    def test_the_client_refuses_a_double_or_a_negative_deadline(self):
        for timeout_s in (0, -0.5, provider.MAX_VOLUME_TIMEOUT_S + 0.1, True):
            with self.subTest(timeout_s=timeout_s):
                with self.assertRaises(provider.HostStatusError):
                    provider.MixerClient(resolver=_resolver({}),
                                         launcher=_Launcher(),
                                         timeout_s=timeout_s)


class AudioVolumeValueTests(unittest.TestCase):
    """The value is frozen, closed and carries no client output."""

    def test_every_state_is_named_and_in_the_closed_vocabulary(self):
        cases = {
            "muted": _gap_client(launch(0, PACTL_UNMUTED.encode()),
                                 launch(0, PACTL_MUTE_YES.encode())),
            "unmuted": _gap_client(launch(0, PACTL_UNMUTED.encode()),
                                   launch(0, PACTL_MUTE_NO.encode())),
            "no-mixer": _client(binaries={}),
            "no-default-sink": _gap_client(
                launch(1, b"", PACTL_NO_SINK.encode())),
            "mixer-error": _gap_client(launch(2, b"", b"boom\n")),
            "mixer-timeout": _gap_client(launch(0, b"", b"", True)),
            "volume-too-large": _gap_client(
                launch(0, b"x" * 4096, b"", False, True)),
            "volume-unparsable": _gap_client(launch(0, b"hello\n")),
            "volume-out-of-range": _gap_client(launch(0, PACTL_OVER.encode())),
            "mute-unreadable": _gap_client(launch(0, PACTL_UNMUTED.encode()),
                                           launch(0, b"garbled\n")),
        }
        for state, (client, _launcher) in cases.items():
            with self.subTest(state=state):
                reading = client.read()
                self.assertEqual(reading.state, state)
                self.assertIn(reading.state, provider.VOLUME_STATES)
                self.assertEqual(set(reading.to_dict()),
                                 {"state", "percent", "client"})
                payload = json.dumps(dict(reading.to_dict()))
                self.assertNotIn("dB", payload)
                self.assertNotIn(PACTL, payload, "no path reaches the caller")

    def test_the_value_is_frozen_and_refuses_a_partial_reading(self):
        reading = provider.AudioVolume("muted", 42, "pactl")
        with self.assertRaises(dataclasses.FrozenInstanceError):
            reading.percent = 7
        for kwargs in (
                {"state": "loud", "percent": 42, "client": "pactl"},
                {"state": "muted", "percent": 101, "client": "pactl"},
                {"state": "muted", "percent": None, "client": "pactl"},
                {"state": "muted", "percent": 42, "client": ""},
                {"state": "mixer-error", "percent": 42, "client": "pactl"},
                {"state": "no-mixer", "percent": None, "client": "pactl"},
                {"state": "muted", "percent": 42, "client": "amixer"},
        ):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(provider.HostStatusError):
                    provider.AudioVolume(**kwargs)

    def test_probe_volume_returns_a_value_and_refuses_a_foreign_client(self):
        reading = provider.probe_volume(
            client=provider.MixerClient(
                resolver=_resolver({"pactl": PACTL}),
                launcher=_Launcher(launch(0, PACTL_UNMUTED.encode()),
                                   launch(0, PACTL_MUTE_YES.encode()))))
        self.assertIs(type(reading), provider.AudioVolume)
        self.assertEqual(reading.state, "muted")
        with self.assertRaises(provider.HostStatusError):
            provider.probe_volume(client=object())


def _probe_audio_source():
    """The audio probe's own body, so the separation is a fact, not a claim."""
    return inspect.getsource(provider._probe_audio)


class TheCardFactSurvivesEveryMixerFailure(unittest.TestCase):
    """The mixer cannot erase, replace or reword the card reading."""

    MIXER_FAILURES = {
        "no-mixer": ({"binaries": {}}, ()),
        "no-default-sink": ({"binaries": {"pactl": PACTL}},
                            (launch(1, b"", PACTL_NO_SINK.encode()),)),
        "mixer-error": ({"binaries": {"pactl": PACTL}},
                        (launch(2, b"", b"boom\n"),)),
        "mixer-timeout": ({"binaries": {"pactl": PACTL}},
                          (launch(0, b"", b"", True),)),
        "volume-too-large": ({"binaries": {"pactl": PACTL}},
                             (launch(0, b"x" * 4096, b"", False, True),)),
        "volume-unparsable": ({"binaries": {"pactl": PACTL}},
                              (launch(0, b"hello\n"),)),
    }

    def test_the_card_reading_is_identical_under_every_mixer_gap(self):
        with fixture_tree() as base:
            baseline = card_reading(base)
            self.assertTrue(baseline.available)
            self.assertEqual(baseline.value.card_index, 0)
            self.assertEqual(baseline.value.card_name, "PCH")
            for state, (kwargs, results) in self.MIXER_FAILURES.items():
                with self.subTest(state=state):
                    client, _launcher = _client(*results, **kwargs)
                    reading = client.read()
                    self.assertEqual(reading.state, state)
                    audio = card_reading(base)
                    self.assertEqual(audio.to_dict(), baseline.to_dict(),
                                     "a mixer gap changed the card fact")
                    self.assertEqual(audio.notes, baseline.notes)

    def test_no_audio_at_all_names_both_gaps_without_mixing_them(self):
        with fixture_tree(NO_CARDS) as base:
            audio = provider.probe(paths=paths_for(base)).audio
            self.assertFalse(audio.available)
            self.assertEqual(audio.reason, "no-audio-cards")
            client, _launcher = _client(binaries={})
            self.assertEqual(client.read().state, "no-mixer")

    def test_the_card_reading_never_consults_the_mixer(self):
        self.assertNotIn("MixerClient", _probe_audio_source())
        self.assertNotIn("launch", _probe_audio_source())
        self.assertEqual(
            tuple(field.name
                  for field in dataclasses.fields(provider.AudioValue)),
            ("card_index", "card_name", "default_sink"),
            "a mixer value must stay out of the kernel card reading")


class TheRowSentenceTests(unittest.TestCase):
    """The sentence the Sound row shows, produced by the real panel function."""

    def _sentences(self, views):
        rendered = render_sentences(
            [{"domain": "audio", "view": view} for view in views])
        if rendered is None:
            self.skipTest("node is not installed; the panel function was not "
                          "executed on this machine")
        return rendered

    def test_a_muted_sink_says_muted_and_keeps_its_volume(self):
        client, _launcher = _gap_client(launch(0, PACTL_UNMUTED.encode()),
                                        launch(0, PACTL_MUTE_YES.encode()))
        views = [audio_view(client.read())]
        self.assertEqual(self._sentences(views), ["Muted · Volume 42%"])

    def test_an_unmuted_sink_says_sound_on_and_keeps_its_volume(self):
        client, _launcher = _gap_client(launch(0, PACTL_UNMUTED.encode()),
                                        launch(0, PACTL_MUTE_NO.encode()))
        views = [audio_view(client.read())]
        self.assertEqual(self._sentences(views), ["Sound on · Volume 42%"])

    def test_a_silent_mixer_leaves_the_card_sentence(self):
        # The mixer exists and reports nothing: the row is still a card fact,
        # not an empty row and not "Volume 0%".
        client, _launcher = _gap_client(launch(0, b""))
        views = [audio_view(client.read())]
        self.assertEqual(self._sentences(views),
                         ["Sound card present · PCH"])

    def test_the_sentence_differs_only_by_the_state_the_mixer_reported(self):
        muted, _launcher = _gap_client(launch(0, PACTL_UNMUTED.encode()),
                                       launch(0, PACTL_MUTE_YES.encode()))
        unmuted, _launcher = _gap_client(launch(0, PACTL_UNMUTED.encode()),
                                         launch(0, PACTL_MUTE_NO.encode()))
        views = [audio_view(muted.read()), audio_view(unmuted.read())]
        sentences = self._sentences(views)
        self.assertEqual(len(set(sentences)), 2,
                         "the assertion cannot fail if the state does nothing")
        self.assertEqual(sentences[0].replace("Muted", "Sound on"),
                         sentences[1])


class ThePublishedContractChainTests(unittest.TestCase):
    """The reading reaches ``detail_kind == "volume"`` through the real gate."""

    def _records(self, reading, **facts):
        snapshot = producer.compose(source=SOURCE,
                                    volume_percent=reading.percent, **facts)
        observations = ()
        if reading.available:
            observations = (Observation("audio", reading.state, SOURCE),)
        status = contracts.from_snapshot(snapshot, observations=observations)
        return {record.domain: record for record in status.records}

    def test_a_muted_reading_publishes_the_volume_detail(self):
        client, _launcher = _gap_client(launch(0, PACTL_UNMUTED.encode()),
                                        launch(0, PACTL_MUTE_YES.encode()))
        record = self._records(client.read())["audio"]
        self.assertEqual(record.status, "muted")
        self.assertEqual(record.detail_kind, "volume")
        self.assertEqual(record.detail_value, 42)
        self.assertTrue(record.observed)
        sentence = render_sentences([{"domain": "audio", "view": {
            "status": record.status,
            "detail_kind": record.detail_kind,
            "detail_value": record.detail_value}}])
        if sentence is None:
            self.skipTest("node is not installed")
        self.assertEqual(sentence, ["Muted · Volume 42%"])

    def test_a_named_gap_publishes_no_detail_at_all(self):
        client, _launcher = _gap_client(launch(0, b"hello\n"))
        record = self._records(client.read(), network_connected=True)["audio"]
        self.assertEqual(record.status, "unknown")
        self.assertIsNone(record.detail_kind)
        self.assertIsNone(record.detail_value)

    def test_the_volume_never_reaches_the_wire_above_its_bound(self):
        # The contract refuses an out-of-range detail, so a clamped or
        # over-amplified number cannot be published by accident.
        with self.assertRaises(producer.ProducerError):
            producer.compose(source=SOURCE, volume_percent=153)


if __name__ == "__main__":
    unittest.main()
