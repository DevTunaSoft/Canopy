"""C100: the two state reachability claims #1066 found, measured against the tip.

#1066 recounted the state matrix with a tool and reported that states built the
same evening are unreachable in the product: the settings host-status rows can
only ever show ``absent`` because ``main.cpp`` never injects ``hostStatus`` into
``SettingsPanel.qml``, and ``probeAudio()`` emits ``audio_card`` but never
``volume``. A state that cannot be reached is worse than a missing one: it looks
implemented and is gated at source level.

This module measures both claims instead of trusting either narration:

* the **real** read-only probe
  (:mod:`canopy_features.quick_controls.host_status_provider`) is driven over a
  temporary fixture tree, and the audio reading is inspected field by field;
* the **compiled** audio probe's inputs and detail shape are read out of the
  ``probeAudio()`` body in ``main.cpp`` (one bounded file read, one detail slot);
* the **real** ``QuickControlsOverlay.qml`` sentence function is executed under
  ``node`` with the view the compiled probe actually produces and with a view
  carrying a volume detail. The second is the negative control for the volume
  state: the sentence only says "Volume" while the state is on, so an assertion
  about that sentence is false with the state off;
* the settings panel's status source is measured structurally: which property
  the panel declares, which properties ``main.cpp`` injects into it, and
  whether the probe is reachable to any panel through the engine's root context.
  Panel and host must agree: a property injected into a panel that does not
  declare it is a silent no-op, and a declared status property that is never fed
  is the dead-row defect.

What this suite cannot do is stated, not papered over: there is no Qt runtime
here (no PySide6/PyQt6, no ``qmlscene``, no built ``CANOPY_CLASSIC_BINARY``), so
no settings row is ever instantiated and no compiled fixture is run. The
settings sentences are therefore asserted absent as *artifacts*, and the report
that cites this suite must not call them rendered.
"""
from __future__ import annotations

import contextlib
import dataclasses
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from canopy_features.quick_controls import host_status_provider as provider

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
MAIN = (CLASSIC / "main.cpp").read_text(encoding="utf-8")
PANEL = (CLASSIC / "SettingsPanel.qml").read_text(encoding="utf-8")
QUICK = (CLASSIC / "QuickControlsOverlay.qml").read_text(encoding="utf-8")

# One real ALSA card line in the kernel's own format.
CARD_LINE = " 0 [PCH            ]: HDA-Intel - HDA Intel PCH\n"
SINK_NAME = "alsa_output.pci-0000_00_1f.3.analog-stereo\n"

# The four settings states and the sentence #1042 gives each of them. The
# observed sentence is the audio domain's, because the probe's only audio
# observation is a card.
SETTINGS_SENTENCES = {
    "absent": "Unavailable — no host status source is connected",
    "unreadable": "Unavailable — host status could not be read",
    "unreported": "Unavailable — no sound device was observed",
    "observed": "Sound card present · ",
}


def cpp_function_body(source: str, signature: str) -> str:
    """The braces-delimited body of one C++ member, comments excluded by start."""
    start = source.index(signature)
    opening = source.index("{", start)
    depth = 0
    for index in range(opening, len(source)):
        char = source[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return source[opening:index + 1]
    raise AssertionError("unbalanced body for " + signature)


def settings_initial_block() -> str:
    """The QVariantMap main.cpp hands to the settings panel at creation."""
    start = MAIN.index("// Classic settings panel:")
    end = MAIN.index("settingsOverlay = qobject_cast", start)
    return MAIN[start:end]


def panel_declares_host_status() -> bool:
    return re.search(r"property\s+var\s+hostStatus\b", PANEL) is not None


def host_injects_settings_status() -> bool:
    block = settings_initial_block()
    return ("initial.insert(QStringLiteral(\"hostStatus\")" in block
            or 'setProperty("hostStatus"' in block)


def panel_has_status_sentence() -> bool:
    return "function hostStateSentence(" in PANEL


def settings_rebinds_status_on_view_changed() -> bool:
    """The settings panel re-reads the probe when a host refresh lands.

    Mirrors the lifecycle the quick controls already prove: the injected object
    is cleared and re-set, which re-runs every live ``view()`` binding. A panel
    that is injected once and never rebound keeps the first snapshot forever.
    """
    start = MAIN.index("// Classic settings panel:")
    end = MAIN.index("settingsOverlay = qobject_cast", start)
    block = MAIN[start:end]
    tail = MAIN[end:MAIN.index("CANOPY_SETTINGS_PANEL_REGISTERED", end)]
    block += tail
    return ("&hostStatusBackend" in block
            and "::viewChanged" in block
            and 'setProperty("hostStatus"' in block
            and "settingsOverlay->setProperty" in block)


def status_backend_view_body() -> str:
    """The compiled probe's view(), which every panel consumes."""
    start = MAIN.index("class QuickControlsHostStatusBackend")
    return cpp_function_body(
        MAIN[start:], "Q_INVOKABLE QVariantMap view(const QString &domain) const")


def probe_is_on_the_root_context() -> bool:
    """The probe is reachable to any panel, injected or not."""
    return ('QStringLiteral("canopyHostStatus"), &hostStatusBackend)' in MAIN)


@contextlib.contextmanager
def fixture_tree(cards: str = CARD_LINE, sink: str | None = None):
    """A declared-path tree the real probe can read without touching the host."""
    with tempfile.TemporaryDirectory() as root:
        base = Path(root)
        for relative in ("proc/asound", "proc/net", "sys/class/net",
                         "sys/class/power_supply"):
            (base / relative).mkdir(parents=True, exist_ok=True)
        (base / "proc" / "asound" / "cards").write_text(cards, encoding="utf-8")
        sink_path = None
        if sink is not None:
            sink_path = base / "proc" / "default-sink"
            sink_path.write_text(sink, encoding="utf-8")
        yield base, sink_path


def paths_for(base: Path, sink_path: Path | None) -> provider.HostPaths:
    return provider.HostPaths(
        proc_route=str(base / "proc" / "net" / "route"),
        sys_class_net=str(base / "sys" / "class" / "net"),
        proc_asound_cards=str(base / "proc" / "asound" / "cards"),
        sys_power_supply=str(base / "sys" / "class" / "power_supply"),
        default_sink=None if sink_path is None else str(sink_path),
    )


def js_function(source: str, name: str) -> str:
    """One top-level QML function, from its declaration to its 4-space close.

    Nested blocks are indented further, so the first line that closes at the
    member indent is the end of the function. Regex literals with ``{m,n}``
    quantifiers keep the nesting balanced; only line indentation is trusted.
    """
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


def render_quick_sentences(views):
    """Run QuickControlsOverlay.qml's own sentence function under node."""
    node = shutil.which("node")
    if node is None:
        return None
    program = "\n".join((
        js_function(QUICK, "labelForStatus"),
        js_function(QUICK, "observedSentence"),
        "const views = " + json.dumps(views) + ";",
        "console.log(JSON.stringify(views.map(v => observedSentence(v.domain,"
        " v.view))));",
    ))
    with tempfile.TemporaryDirectory() as root:
        script = Path(root) / "sentences.js"
        script.write_text(program, encoding="utf-8")
        completed = subprocess.run(
            [node, str(script)], capture_output=True, text=True,
            encoding="utf-8", timeout=60, check=False)
    if completed.returncode != 0:
        raise AssertionError("node refused the panel function: "
                             + completed.stderr.strip()[:400])
    return json.loads(completed.stdout)


class TheCompiledAudioProbeCannotCarryVolume(unittest.TestCase):
    """Probe inputs and detail shape, read from the compiled probe itself."""

    def setUp(self):
        self.body = cpp_function_body(MAIN, "Reading probeAudio() const")

    def test_the_probe_reads_exactly_one_declared_file(self):
        self.assertEqual(self.body.count("readBounded("), 1)
        self.assertEqual(self.body.count("listBounded("), 0)
        self.assertEqual(
            re.findall(r'QStringLiteral\("(/[^"]*)"\)', self.body),
            ["/proc/asound/cards"],
            "probeAudio's inputs changed: a volume source must be declared and "
            "must publish kind volume, or the state stays unreachable")

    def test_the_probe_emits_one_detail_and_it_is_the_card(self):
        kinds = re.findall(r'detailKind = QStringLiteral\("([a-z_]+)"\)',
                           self.body)
        self.assertEqual(kinds, ["audio_card"])
        self.assertEqual(self.body.count("detailValue ="), 1,
                         "the Reading carries one detail slot, so a volume "
                         "detail cannot coexist with the card detail")
        self.assertNotIn('QStringLiteral("volume")', self.body)

    def test_the_probe_has_no_client_socket_or_privileged_escape(self):
        lowered = self.body.lower()
        for banned in ("qprocess", "pactl", "wpctl", "libpulse", "pulseaudio",
                       "pipewire", "qdbus", "socket", "sudo", "pkexec"):
            with self.subTest(token=banned):
                self.assertNotIn(banned, lowered)


class TheProviderAudioReadingCarriesNoVolume(unittest.TestCase):
    """The real probe, driven on a fixture tree, field by field."""

    def test_a_readable_card_is_available_and_carries_no_volume_number(self):
        with fixture_tree() as (base, sink_path):
            status = provider.probe(paths=paths_for(base, sink_path))
        audio = status.audio
        self.assertTrue(audio.available)
        value = audio.value
        assert isinstance(value, provider.AudioValue)
        self.assertEqual(value.card_index, 0)
        self.assertEqual(value.card_name, "PCH")
        self.assertIsNone(value.default_sink)
        self.assertEqual(audio.notes, ("no-default-sink",))
        payload = json.dumps(dict(audio.to_dict()))
        self.assertNotIn("volume", payload.lower(),
                         "the provider must not invent a volume fact")

    def test_a_declared_sink_name_is_a_name_not_a_volume(self):
        with fixture_tree(sink=SINK_NAME) as (base, sink_path):
            status = provider.probe(paths=paths_for(base, sink_path))
        audio = status.audio
        self.assertTrue(audio.available)
        value = audio.value
        assert isinstance(value, provider.AudioValue)
        self.assertEqual(value.default_sink, SINK_NAME.strip())
        self.assertEqual(audio.notes, ())
        self.assertNotIn("volume",
                         json.dumps(dict(audio.to_dict())).lower())

    def test_the_audio_value_type_has_no_volume_field(self):
        self.assertEqual(
            tuple(field.name for field in dataclasses.fields(provider.AudioValue)),
            ("card_index", "card_name", "default_sink"),
            "a volume field must be published with a reader, not added blind")

    def test_no_privileged_read_would_have_helped_but_a_client_would(self):
        # The module names the non-privileged read it cannot perform. Pinned
        # because "we cannot know the volume" is only honest with the reason.
        doc = provider.__doc__ or ""
        for token in ("libpulse", "pa_context_get_sink_info_by_name",
                      "pactl get-sink-volume", "socket"):
            with self.subTest(token=token):
                self.assertIn(token, doc)


class ThePanelWouldRenderVolumeIfTheProbeEmittedIt(unittest.TestCase):
    """The real quick-controls sentence function, executed under node.

    This is the negative control the volume state needs: the same function,
    same inputs except one field, and the volume clause appears only when the
    probe emits ``detail_kind == "volume"``.
    """

    CARD_VIEW = {"domain": "audio",
                 "view": {"status": "unknown", "detail_kind": "audio_card",
                          "detail_value": "PCH"}}
    VOLUME_VIEW = {"domain": "audio",
                   "view": {"status": "muted", "detail_kind": "volume",
                            "detail_value": 42}}

    def setUp(self):
        rendered = render_quick_sentences([self.CARD_VIEW, self.VOLUME_VIEW])
        if rendered is None:
            self.skipTest("node is not installed; the panel function "
                          "was not executed on this machine")
        self.rendered: list = rendered

    def test_the_card_view_says_nothing_about_volume(self):
        self.assertEqual(self.rendered[0], "Sound card present · PCH")
        self.assertNotIn("Volume", self.rendered[0])

    def test_the_volume_view_says_volume_only_when_the_state_is_on(self):
        self.assertEqual(self.rendered[1], "Muted · Volume 42%")
        self.assertEqual(len(set(self.rendered)), 2,
                         "the sentence must differ with the volume state; "
                         "otherwise the assertion cannot fail with it off")


class TheSettingsPanelAndTheHostAgreeOnOneStatusSource(unittest.TestCase):

    def test_the_panel_declares_the_status_it_renders(self):
        # This was an absence assertion until #1042 landed: the panel declared
        # nothing, so the four settings sentences could honestly be called
        # unreachable. Now it declares the property and renders the sentences,
        # which means the same test must assert presence — an absence assertion
        # left in place would fail on the fix and pass on the defect.
        self.assertTrue(panel_declares_host_status(),
                        "SettingsPanel lost `property var hostStatus`: its four "
                        "status rows read it through hostStatusAdapter() and "
                        "would fall back to the root-context probe, making the "
                        "declared property dead")
        self.assertTrue(panel_has_status_sentence(),
                        "the panel declares a status property but renders no "
                        "host-state sentence: a row that can only ever be blank")

    def test_the_host_injects_no_property_the_panel_does_not_declare(self):
        self.assertTrue(panel_declares_host_status())
        self.assertTrue(
            host_injects_settings_status(),
            "a declared status property that is never injected is the dead-row "
            "defect: the panel can only ever show one state")
        self.assertTrue(
            settings_rebinds_status_on_view_changed(),
            "the injected probe is rebound on viewChanged exactly as "
            "overlayPriority is; without the rebind the panel keeps the first "
            "snapshot forever and a status that changes never reaches the row")

    def test_the_probe_reaches_any_panel_through_the_root_context(self):
        # The compiled probe is registered on the engine's root context before
        # the settings component is created, so a panel that guards on
        # ``typeof canopyHostStatus`` already has an adapter. This is why the
        # four rows cannot be described as permanently ``absent`` once #1042
        # lands: they resolve the context property, not only an injected one.
        registered = MAIN.index(
            'QStringLiteral("canopyHostStatus"), &hostStatusBackend)')
        created = MAIN.index("qrc:/Canopy/Classic/SettingsPanel.qml")
        self.assertLess(registered, created)

    def test_the_absent_state_cannot_happen_while_the_probe_is_registered(self):
        # ``absent`` is the panel's "no adapter" branch. The probe is a root
        # context property, so the branch needs the host to unregister a probe
        # it always registers: no product input reaches it. Making it reachable
        # would take a fault-injection point, not a wiring change.
        self.assertTrue(probe_is_on_the_root_context())
        self.assertEqual(MAIN.count('QStringLiteral("canopyHostStatus")'), 1,
                         "a second registration (for example a null pointer "
                         "that clears the property) would make absent reachable "
                         "and must be declared, not slipped in")
        self.assertNotIn("setContextProperty(QStringLiteral(\"canopyHostStatus\"),"
                         " QVariant())", MAIN)

    def test_the_unreadable_state_cannot_happen_because_the_view_is_total(self):
        # ``unreadable`` is the panel's "adapter answered nothing usable"
        # branch. The compiled view() has exactly two exits, both a
        # QVariantMap, and never throws: a trusted adapter cannot produce it.
        body = status_backend_view_body()
        self.assertNotIn("throw", body)
        self.assertEqual(body.count("return"), 2)
        self.assertIn("return result;", body)
        self.assertIn("QStringLiteral(\"invalid-domain\")", body)

    def test_the_four_settings_sentences_each_have_a_reader(self):
        # Presence is no longer the defect: #1042 gives every state a sentence
        # and the panel renders it. What must still be proven is that the
        # sentence is *selected by the state*, not printed unconditionally —
        # so this asserts both the text and that hostStateSentence() branches
        # on each of the four state keys.
        sentence = js_function(PANEL, "hostStateSentence")
        for state, text in SETTINGS_SENTENCES.items():
            with self.subTest(state=state):
                self.assertIn(
                    text, PANEL,
                    "the sentence for %r is missing; the state has no text and "
                    "the row would render blank" % state)
        # Three of the four states are consulted by name inside the function;
        # `unreported` is the else-branch and reaches the row through
        # hostUnreportedSentence(key), which is where its sentence lives.
        for key in ("hostStateAbsent", "hostStateUnreadable", "hostStateObserved"):
            with self.subTest(key=key):
                self.assertIn(
                    key, sentence,
                    "hostStateSentence() no longer consults %s: the four states "
                    "collapse onto one sentence" % key)
        self.assertIn("hostUnreportedSentence(key)", sentence,
                      "the unreported branch no longer names its own sentence: "
                      "a silent probe would render as a blank row")
        self.assertIn("hostStateUnreported", PANEL,
                      "the panel no longer declares the unreported state")

    def test_the_settings_state_ledger(self):
        # #1009's rule: a claim needs a test that drives the transition and an
        # assertion that is false with the state off.
        #
        #   observed / unreported -- now reachable: the panel declares
        #     hostStatus, main.cpp injects the probe into it, rebinds it on
        #     viewChanged, and hostStateSentence() selects a distinct sentence
        #     for each. The drivers are the tests above plus
        #     test_the_probe_reaches_any_panel_through_the_root_context.
        #
        #   absent -- needs the adapter to be missing, and the probe is always
        #     registered on the root context and always injected, so the
        #     declared property is always a trusted adapter. Unreachable
        #     without unregistering a probe the host always registers.
        #   unreadable -- needs the adapter to throw or answer a non-object, and
        #     view() is total.
        #
        # Both failure states are fail-closed branches, not product states: an
        # assertion about them stays true with the state off, so #1009 forbids
        # claiming them.
        panel_can_render = panel_declares_host_status() and panel_has_status_sentence()
        adapter_reachable = (host_injects_settings_status()
                             or probe_is_on_the_root_context())
        ledger = {
            "absent": False,
            "unreadable": False,
            "observed": bool(panel_can_render and adapter_reachable),
            "unreported": bool(panel_can_render and adapter_reachable),
        }
        self.assertEqual(
            ledger,
            {"absent": False, "unreadable": False,
             "observed": True, "unreported": True},
            "reachability changed: re-derive the ledger and prove each state "
            "with a driver whose assertion is false with the state off")
        self.assertEqual({state for state, ok in ledger.items() if ok},
                         {"observed", "unreported"})


if __name__ == "__main__":
    unittest.main()
