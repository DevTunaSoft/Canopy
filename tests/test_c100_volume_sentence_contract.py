"""C100: the volume the probe emits and the sentence a panel draws, one unit.

`#1105` moves the mixer into the Rust probe. `wpctl get-volume` prints a
**ratio** (`Volume: 0.42`) and `pactl get-sink-volume` prints a **percentage**
(`26214 / 42% / -22.61 dB`). The panel appends its own percent sign
(`return label + " · Volume " + value + "%"`). Two halves, each internally
correct, joined by an unasserted assumption: a probe that published the ratio,
or a panel that re-scaled a percentage, would render `Volume 0.42%` or
`Volume 4242%` and every existing test would still pass.

This module pins the join instead of describing it:

* the **probe's shape** is read from its own source at the pinned head of
  `#1105` (`fb540c17`, ``volume.rs`` and ``snapshot.rs``): ``detail_value`` is
  ``Option<u8>`` — a bare whole percent, no sign, ``null`` on every gap;
* the **panel's formatter** is the real ``observedSentence`` from
  ``prototype/classic/QuickControlsOverlay.qml``, executed under ``node`` with
  the same extractor ``tests/test_c100_state_reachability_wiring.py`` uses —
  no Python paraphrase of the sentence;
* every value the probe can emit (``0..=100``, muted and unmuted) and every
  pathological shape (``0.42``, ``42``, ``"42"``, ``"42%"``, null, empty,
  negative, over-range, NaN, Infinity) is run through the panel's trust gate
  and its sentence function;
* one ``detail_kind`` vocabulary is asserted against both the probe's
  serialisation and the panel's switch, so a rename cannot land on one side.

What is not measured
--------------------
No Rust toolchain is installed on this host (``cargo`` is absent), so the probe
half is a **source pin at a pinned commit**, not an executed binary, and no
live ``wpctl``/``pactl`` is queried. The panel half *is* executed. A source pin
fails when the probe's type, serializer or scaling changes; it cannot fail on a
runtime value that contradicts its own source.
"""
from __future__ import annotations

import functools
import json
import math
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_bounded
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_bounded

ROOT = Path(__file__).resolve().parents[1]
PANEL = ROOT / "prototype" / "classic" / "QuickControlsOverlay.qml"

#: Head of `#1105`, the commit this contract was written against. The branch
#: name is the fallback for a clone where the SHA is not fetched.
PROBE_COMMIT = "fb540c17abcca12f1ca1d5e4033ee2262c07b4dd"
PROBE_REFS = (
    PROBE_COMMIT,
    "feat/rust-volume-probe-20261204",
    "origin/feat/rust-volume-probe-20261204",
)
#: A `git show` of one file is a local object read; 30 s is a hang ceiling,
#: not a measurement, and the same bound the build-lock module gives a child.
GIT_SHOW_TIMEOUT_SECONDS = 30

VOLUME_RS = "rust/canopy-status/src/volume.rs"
SNAPSHOT_RS = "rust/canopy-status/src/snapshot.rs"

#: The label the panel draws for each status the probe pairs with a volume.
LABELS = {"muted": "Muted", "unmuted": "Sound on"}

#: The one list. The panel's switch is the wider vocabulary because it also
#: gates the compiled C++ probe; the Rust probe's audio row uses one kind.
DETAIL_KINDS = (
    "volume",
    "brightness",
    "battery",
    "interface",
    "audio_card",
    "desktop",
    "session_type",
)

#: Functions the sentence and its gate need, by name, in QML.
PANEL_FUNCTIONS = (
    "labelForStatus",
    "knownStatus",
    "disclosureForReason",
    "trustedDecision",
    "trustedAdapter",
    "trustedView",
    "observedSentence",
)

_NAN = float("nan")
_INF = float("inf")


# --------------------------------------------------------------------------
# Source access
# --------------------------------------------------------------------------
@functools.lru_cache(maxsize=None)
def probe_source(relative: str):
    """The probe file from this tree, or the pinned commit. Never a copy."""
    local = ROOT / relative
    if local.is_file():
        return local.read_text(encoding="utf-8"), "this tree"
    for ref in PROBE_REFS:
        completed = run_bounded(
            ["git", "-C", str(ROOT), "show", f"{ref}:{relative}"],
            GIT_SHOW_TIMEOUT_SECONDS, label="git show %s:%s" % (ref, relative))
        if completed.returncode == 0 and completed.stdout.strip():
            return completed.stdout, ref
    raise unittest.SkipTest(
        "cannot pin the volume sentence: %s is neither in this tree nor "
        "readable from %s; merge #1105 or fetch the commit"
        % (relative, ", ".join(PROBE_REFS)))


def braced_block(source: str, marker: str) -> str:
    """The braces-delimited body that starts at ``marker``."""
    start = source.index(marker)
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
    raise AssertionError("unbalanced body for " + marker)


def flat(text: str) -> str:
    """Whitespace-collapsed text, so an assertion survives re-indentation."""
    return re.sub(r"\s+", " ", text).strip()


# --------------------------------------------------------------------------
# The panel under node
# --------------------------------------------------------------------------
def qml_function(source: str, name: str) -> str:
    """One top-level QML function, by its own 4-space declaration.

    Same extractor as ``tests/test_c100_state_reachability_wiring.py``: the
    panel's text is executed, not re-written in Python.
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


def js_literal(value) -> str:
    """A JS literal for a case value, including the non-JSON numbers."""
    if isinstance(value, float) and math.isnan(value):
        return "NaN"
    if value == _INF:
        return "Infinity"
    if value == -_INF:
        return "-Infinity"
    return json.dumps(value, ensure_ascii=True)


ADAPTER_JS = """
function panelView(status, kind, value) {
    return {
        domain: "audio",
        status: status,
        status_label: labelForStatus(status),
        source: "canopy-status",
        observed: true,
        availability: "UNAVAILABLE",
        control: {
            allowed: false,
            reason: "no-host-interface",
            disclosure: "Unavailable — no host control interface"
        },
        settings: {
            allowed: false,
            reason: "bridge-disabled",
            disclosure: "Unavailable — host control bridge disabled"
        },
        detail_kind: kind,
        detail_value: value
    };
}
"""


def render_cases(cases):
    """Run the panel's trust gate and sentence function over ``cases``.

    Each case is ``(status, kind, value)``. Returns ``[(gate_accepted,
    sentence)]`` in order. ``None`` means node is not installed.
    """
    node = shutil.which("node")
    if node is None:
        return None
    source = PANEL.read_text(encoding="utf-8")
    literal = ", ".join(
        '{status: %s, kind: %s, value: %s}'
        % (json.dumps(status), json.dumps(kind), js_literal(value))
        for status, kind, value in cases)
    program = "\n".join(
        [qml_function(source, name) for name in PANEL_FUNCTIONS]
        + [ADAPTER_JS,
           "const cases = [" + literal + "];",
           "console.log(JSON.stringify(cases.map(function (c) {",
           "    const view = panelView(c.status, c.kind, c.value);",
           "    const gate = trustedView('audio', {view: function () "
           "{ return view; }}) !== null;",
           "    return [gate, observedSentence('audio', view)];",
           "})));"])
    with tempfile.TemporaryDirectory() as root:
        script = Path(root) / "volume_sentence.js"
        script.write_text(program, encoding="utf-8")
        completed = subprocess.run(
            [node, str(script)], capture_output=True, text=True,
            encoding="utf-8", timeout=120, check=False)
    if completed.returncode != 0:
        raise AssertionError("node refused the panel functions: "
                             + completed.stderr.strip()[:400])
    return [tuple(row) for row in json.loads(completed.stdout)]


class _Panel:
    """One node run for the whole module; skipped loudly without node."""

    rendered = None

    @classmethod
    def setUpClass(cls):
        valid = [(status, "volume", value)
                 for status in LABELS for value in range(101)]
        cls.rendered = render_cases(valid)
        if cls.rendered is None:
            raise unittest.SkipTest(
                "node is not installed; the panel's sentence function was "
                "not executed on this machine")
        cls.by_case = dict(zip(valid, cls.rendered))


def panel_cases(test, cases):
    """Render extra cases once per test class and hand back the results."""
    rendered = render_cases(cases)
    if rendered is None:
        raise unittest.SkipTest(
            "node is not installed; the panel function "
            "was not executed on this machine")
    return rendered


# --------------------------------------------------------------------------
# 1. What the probe publishes
# --------------------------------------------------------------------------
class TheProbePublishesAWholePercent(unittest.TestCase):
    """``detail_value`` read from the Rust probe at the pinned head."""

    @classmethod
    def setUpClass(cls):
        cls.volume, cls.volume_ref = probe_source(VOLUME_RS)
        cls.snapshot, cls.snapshot_ref = probe_source(SNAPSHOT_RS)

    def test_detail_value_is_a_u8_whole_percent_not_a_ratio(self):
        self.assertIn("pub percent: Option<u8>,", self.volume)
        body = flat(braced_block(
            self.volume,
            "pub fn detail_value(&self) -> Option<u8>"))
        self.assertEqual(
            body, "{ self.percent }",
            "detail_value changed shape: the panel needs a bare whole "
            "percent, so a ratio or a formatted string here is a unit break")

    def test_wpctl_prints_a_ratio_and_the_probe_scales_it_once(self):
        body = flat(braced_block(
            self.volume,
            "pub fn parse_wpctl_reading"))
        self.assertIn("let percent = (level * 100.0 + 0.5) as u8;", body)
        self.assertEqual(body.count("* 100.0"), 1,
                         "one scaling, exactly once: a second multiply is "
                         "4242%")
        self.assertIn("if percent > 100 {", body)
        self.assertIn("VolumeState::VolumeOutOfRange", body,
                      "over-amplification must be refused, never clamped or "
                      "published as 153%")

    def test_pactl_prints_a_percentage_and_the_probe_never_rescales_it(self):
        body = flat(braced_block(
            self.volume,
            "pub fn parse_pactl_volume"))
        self.assertIn("bytes[index] == b'%' {", body,
                      "the percentage between the slashes is the reading, "
                      "not the raw 0..65536 value")
        self.assertIn("Ok(highest as u8)", body)
        self.assertNotIn("* 100", body,
                         "pactl already prints percent; multiplying it again "
                         "renders 4200%")
        self.assertIn("if highest > 100 {", body)

    def test_both_clients_publish_the_same_unit(self):
        pactl = flat(braced_block(self.volume, "pub fn parse_pactl_volume"))
        wpctl = flat(braced_block(self.volume,
                                  "pub fn parse_wpctl_reading"))
        self.assertIn("Ok(highest as u8)", pactl,
                      "pactl's percent reaches the wire unscaled")
        self.assertIn("let percent = (level * 100.0 + 0.5) as u8;", wpctl,
                      "wpctl's ratio is scaled once, to the same percent")
        for body in (pactl, wpctl):
            self.assertIn("VolumeState::VolumeOutOfRange", body)

    def test_the_wire_value_is_a_bare_integer_with_no_percent_sign(self):
        body = flat(braced_block(
            self.snapshot,
            "fn detail_value(value: Option<u8>) -> String"))
        self.assertIn('Some(value) => value.to_string()', body)
        self.assertIn('None => "null".to_string()', body)
        self.assertNotIn("%", body)
        self.assertNotIn("format!", body,
                         "the wire value carries no unit; the panel is the "
                         "one place that appends it")
        self.assertIn("detail_value: Option<u8>,", self.snapshot)

    def test_every_gap_serialises_null_not_zero(self):
        body = flat(braced_block(
            self.snapshot,
            "fn new(domain: &'static str, outcome: Outcome)"))
        self.assertIn("detail_kind: None", body)
        self.assertIn("detail_value: None", body)
        gap = flat(braced_block(
            self.volume, "pub fn gap(state: VolumeState"))
        self.assertIn("percent: None", gap,
                      "a gap must not borrow 0, which is a real volume")
        self.assertIn('None => "null"',
                      flat(braced_block(
                          self.snapshot,
                          "fn detail_value(value: Option<u8>) -> String")))

    def test_a_muted_sink_keeps_its_percentage(self):
        available = flat(braced_block(
            self.volume,
            "pub const fn available(self) -> bool"))
        self.assertIn("VolumeState::Muted | VolumeState::Unmuted", available,
                      "the compiled sentence is `Muted · Volume 42%`, so a "
                      "muted sink keeps its level")
        self.assertIn("a_muted_sink_keeps_its_percentage", self.volume,
                      "the probe's own test for that rule disappeared")

    def test_a_partial_reading_is_refused_at_construction(self):
        body = flat(braced_block(self.volume, "pub fn new("))
        self.assertIn("_ => return Err(VolumeError::BadPercent)", body,
                      "muted with no percent, or a gap with one, must not "
                      "reach the wire")
        self.assertIn("if percent.is_some() {", body)

    def test_a_volume_row_is_muted_or_unmuted_and_never_unknown(self):
        body = flat(braced_block(self.snapshot, "fn status(self)"))
        self.assertIn("Outcome::Volume(VolumeState::Muted) => Status::Muted",
                      body)
        self.assertIn("Outcome::Volume(VolumeState::Unmuted) "
                      "=> Status::Unmuted", body)
        self.assertIn("_ => Status::Unknown", body,
                      "a gap carries no detail, so the panel never sees "
                      "`Unknown · Volume 42%`")

    def test_only_one_audio_detail_kind_is_published(self):
        body = flat(braced_block(
            self.volume,
            "pub fn detail_kind(&self) -> Option<&'static str>"))
        self.assertEqual(re.findall(r'Some\("([a-z_]+)"\)', body), ["volume"])
        production = self.volume.split("#[cfg(test)]", 1)[0]
        kinds = set(re.findall(r'Some\("([a-z_]+)"\)', production))
        self.assertEqual(kinds, {"volume"},
                         "the probe grew a second audio detail kind; the "
                         "panel switch and this list must learn it together")


# --------------------------------------------------------------------------
# 2. What the panel draws
# --------------------------------------------------------------------------
class ThePanelAppendsTheSignExactlyOnce(unittest.TestCase):
    """The formatter read from ``QuickControlsOverlay.qml`` itself."""

    @classmethod
    def setUpClass(cls):
        cls.source = PANEL.read_text(encoding="utf-8")
        cls.sentence = qml_function(cls.source, "observedSentence")
        cls.gate = qml_function(cls.source, "trustedView")

    def test_the_volume_clause_is_label_volume_value_percent(self):
        self.assertIn('return label + prefix + value + "%"', self.sentence)
        branch = self.sentence[self.sentence.index('kind === "volume" ?'):]
        self.assertEqual(branch.count('+ "%"'), 1,
                         "the volume branch appends the sign once; twice is "
                         "42%")

    def test_the_panel_never_scales_or_parses_the_value(self):
        for banned in ("* 100", "/ 100", "toFixed", "parseInt", "parseFloat",
                       "Number(", "Math.round"):
            with self.subTest(token=banned):
                self.assertNotIn(banned, self.sentence,
                                 "the panel must draw the probe's number, not "
                                 "re-derive it; scaling here is how 42 becomes "
                                 "4200%")

    def test_a_fraction_is_dropped_not_rounded(self):
        self.assertIn("Math.floor(value) === value", self.sentence,
                      "0.42 is a ratio, not a percent: dropping the detail "
                      "is honest, rounding it to 0% is not")

    def test_the_gate_and_the_sentence_share_one_bound(self):
        self.assertIn("value >= 0 && value <= 100", self.sentence)
        self.assertIn("value < 0 || value > 100", flat(self.gate))
        self.assertIn("Math.floor(value) !== value", flat(self.gate))
        self.assertEqual(self.sentence.count("<= 100"), 2,
                         "battery and volume/brightness share the 0..100 "
                         "bound; a different bound on one row is drift")


# --------------------------------------------------------------------------
# 3. The join, executed
# --------------------------------------------------------------------------
class EveryValueTheProbeCanEmitRenders(unittest.TestCase):
    """All 101 percentages, both statuses, through the real panel."""

    @classmethod
    def setUpClass(cls):
        _Panel.setUpClass()
        cls.rendered = _Panel.rendered
        cls.by_case = _Panel.by_case

    def test_all_two_hundred_and_two_rows_render_the_compiled_sentence(self):
        self.assertEqual(len(self.rendered), 202)
        for (status, kind, value), (gate, sentence) in zip(
                [(s, "volume", v) for s in LABELS for v in range(101)],
                self.rendered):
            with self.subTest(status=status, value=value):
                self.assertTrue(gate, "the gate refused an integer percent")
                self.assertEqual(
                    sentence, "%s · Volume %d%%" % (LABELS[status], value),
                    "the probe's integer percent and the panel's sentence "
                    "disagree at %d" % value)

    def test_forty_two_renders_muted_volume_42(self):
        self.assertEqual(self.by_case[("muted", "volume", 42)],
                         (True, "Muted · Volume 42%"))

    def test_an_unmuted_row_renders_sound_on_volume_42(self):
        self.assertEqual(self.by_case[("unmuted", "volume", 42)],
                         (True, "Sound on · Volume 42%"))

    def test_zero_is_a_volume_not_an_absence(self):
        gate, sentence = self.by_case[("muted", "volume", 0)]
        self.assertTrue(gate)
        self.assertEqual(sentence, "Muted · Volume 0%",
                         "0 is a measured level; only null is a gap")
        self.assertNotEqual(sentence, "Muted")

    def test_one_hundred_is_a_volume_and_never_clamped(self):
        self.assertEqual(self.by_case[("unmuted", "volume", 100)],
                         (True, "Sound on · Volume 100%"))

    def test_the_value_is_drawn_once_at_full_scale(self):
        for status in LABELS:
            with self.subTest(status=status):
                sentence = self.by_case[(status, "volume", 42)][1]
                self.assertEqual(sentence.count("42"), 1)
                self.assertEqual(sentence.count("%"), 1)
                self.assertNotIn("4200", sentence)
                self.assertNotIn("0.42", sentence)


class HostileValuesAreRefusedNotRendered(unittest.TestCase):
    """Every shape outside the probe's contract, through gate and sentence."""

    CASES = (
        ("ratio", 0.42),
        ("string-percent", "42"),
        ("string-with-sign", "42%"),
        ("null", None),
        ("empty-string", ""),
        ("negative", -1),
        ("over-hundred", 101),
        ("over-amplification", 153),
        ("absurd", 4242),
        ("boolean", True),
        ("nan", _NAN),
        ("infinity", _INF),
        ("negative-infinity", -_INF),
    )

    @classmethod
    def setUpClass(cls):
        cases = [("muted", "volume", value) for _, value in cls.CASES]
        cls.rendered = panel_cases(cls, cases)

    def test_no_hostile_value_ever_reaches_a_volume_clause(self):
        for (name, value), (gate, sentence) in zip(self.CASES, self.rendered):
            with self.subTest(case=name, value=repr(value)):
                self.assertFalse(gate,
                                 "the panel's gate accepted %r as a volume"
                                 % (value,))
                self.assertEqual(
                    sentence, "Muted",
                    "a refused detail still renders a sentence with a number: "
                    + sentence)
                self.assertNotIn("%", sentence)
                self.assertNotIn("NaN", sentence)
                self.assertNotIn("undefined", sentence)
                self.assertNotIn("null", sentence)

    def test_a_ratio_is_not_multiplied_by_a_hundred(self):
        ratio = dict(zip([n for n, _ in self.CASES], self.rendered))["ratio"]
        self.assertEqual(ratio, (False, "Muted"),
                         "0.42 is the ratio the client prints before scaling; "
                         "if the probe ever publishes it raw, the panel must "
                         "refuse it, not draw 0.42% or 42%")

    def test_a_string_percent_is_not_concatenated(self):
        by_name = dict(zip([n for n, _ in self.CASES], self.rendered))
        self.assertEqual(by_name["string-percent"], (False, "Muted"))
        self.assertEqual(by_name["string-with-sign"], (False, "Muted"),
                         "a probe that appends its own sign yields 42% at "
                         "the panel, which concatenates plain strings")

    def test_null_and_empty_are_the_gap_shape(self):
        by_name = dict(zip([n for n, _ in self.CASES], self.rendered))
        self.assertEqual(by_name["null"], (False, "Muted"))
        self.assertEqual(by_name["empty-string"], (False, "Muted"))

    def test_negative_and_out_of_range_are_refused(self):
        by_name = dict(zip([n for n, _ in self.CASES], self.rendered))
        for name in ("negative", "over-hundred", "over-amplification",
                     "absurd"):
            with self.subTest(case=name):
                self.assertEqual(by_name[name], (False, "Muted"))

    def test_nan_and_infinity_are_refused(self):
        by_name = dict(zip([n for n, _ in self.CASES], self.rendered))
        for name in ("nan", "infinity", "negative-infinity"):
            with self.subTest(case=name):
                self.assertEqual(by_name[name], (False, "Muted"))

    def test_the_gate_and_the_sentence_accept_exactly_the_same_values(self):
        cases = [(s, "volume", v) for s in LABELS for v in range(101)]
        cases += [("muted", "volume", value) for _, value in self.CASES]
        rendered = panel_cases(self, cases)
        for case, (gate, sentence) in zip(cases, rendered):
            with self.subTest(case=case):
                self.assertEqual(
                    gate, "Volume " in sentence,
                    "the gate and the sentence disagree about %r: one draws "
                    "what the other would have refused" % (case,))

    def test_a_normalised_gap_is_accepted_and_says_only_the_label(self):
        # The probe writes `detail_kind: null`; the panel's absence sentinel
        # is the empty string. The reader in between must translate (the
        # compiled consumer does: `available ? detailKind : QString()`).
        rendered = panel_cases(self, [("muted", "", None)])
        self.assertEqual(rendered, [(True, "Muted")],
                         "a gap row must render its status without a volume")


class TheDetailKindVocabularyCannotDrift(unittest.TestCase):
    """One list, asserted against the probe and the panel switch."""

    @classmethod
    def setUpClass(cls):
        cls.volume, _ = probe_source(VOLUME_RS)
        cls.gate = qml_function(PANEL.read_text(encoding="utf-8"),
                                "trustedView")

    def panel_kinds(self):
        return tuple(re.findall(r'kind !== "([a-z_]+)"', flat(self.gate)))

    def test_the_panel_switch_is_the_one_list(self):
        self.assertEqual(tuple(sorted(self.panel_kinds())),
                         tuple(sorted(DETAIL_KINDS)),
                         "the panel's accepted detail kinds changed; update "
                         "DETAIL_KINDS and the probe together")

    def test_the_probe_publishes_only_kinds_the_panel_accepts(self):
        probe_kinds = set(re.findall(
            r'Some\("([a-z_]+)"\)',
            braced_block(self.volume,
                         "pub fn detail_kind(&self) -> Option<&'static str>")))
        self.assertEqual(probe_kinds, {"volume"})
        self.assertLessEqual(probe_kinds, set(DETAIL_KINDS))

    def test_the_probe_and_the_panel_spell_volume_the_same(self):
        self.assertIn("volume", self.panel_kinds())
        for spelling in ("Volume", "volume_percent", "volume_pct",
                         "volume-percent", "percent"):
            with self.subTest(spelling=spelling):
                self.assertNotIn(spelling, self.panel_kinds())

    def test_an_unknown_spelling_is_refused_by_the_gate(self):
        cases = [("muted", spelling, 42)
                 for spelling in ("Volume", "volume_percent", "volume_pct",
                                  "volume-percent")]
        rendered = panel_cases(self, cases)
        for (_, spelling, _), (gate, sentence) in zip(cases, rendered):
            with self.subTest(spelling=spelling):
                self.assertFalse(gate)
                self.assertEqual(sentence, "Muted",
                                 "an unenumerated detail kind rendered a "
                                 "volume clause")

    def test_the_wire_absence_is_null_and_the_panel_sentinel_is_empty(self):
        serializer = flat(braced_block(
            probe_source(SNAPSHOT_RS)[0],
            "fn detail_kind(value: Option<&'static str>) -> String"))
        self.assertIn('None => "null".to_string()', serializer)
        self.assertIn('kind !== ""', flat(self.gate),
                      "the panel's absence sentinel must stay the empty "
                      "string the reader produces from the probe's null")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
