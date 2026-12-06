"""Every Classic panel reports that it opened, in one shape.

#1072 found the acceptance runbook telling an operator to wait for a
``CLASSIC_OVERLAY_EVENT`` line that could not exist for the launcher or the
notification centre: only ``SettingsPanel.qml`` and
``QuickControlsOverlay.qml`` declared ``overlayStackEvent``. #1033 gave all
four the same signal. This test locks that contract so the runbook step
cannot silently become unprovable again.

It scans all four panels, not only the two the issue named, because losing
the signal in any one of them makes one acceptance step impossible. It also
pins the operator-facing grep line: the host derives the rank from
``classicOverlayOrder()`` in ``main.cpp``; a panel passes no rank of its own.

This is a source/contract test. It does not start Qt, open a window, or claim
a guest result. The runtime proof is the grep line in the guest log.
"""
from __future__ import annotations

from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
MAIN = CLASSIC / "main.cpp"

# file -> the overlay id its own events must name.
PANELS = {
    "SettingsPanel.qml": "settings",
    "QuickControlsOverlay.qml": "quick_controls",
    "LauncherOverlay.qml": "launcher",
    "NotificationCenter.qml": "notifications",
}
# The two panels that already reported events before #1072. Their vocabulary
# is the reference; the test reads it instead of inventing new words.
REFERENCE_PANELS = ("SettingsPanel.qml", "QuickControlsOverlay.qml")

SIGNAL_NAME = "overlayStackEvent"
SIGNAL_ARGS = "string action, string overlay, string target"
EVENT_LINE = "CLASSIC_OVERLAY_EVENT"


def normalized(source: str) -> str:
    return source.replace("\r\n", "\n")


def code_only(source: str) -> str:
    """Drop comments, keeping line structure, so a comment cannot pass a check."""
    text = normalized(source)
    out: list[str] = []
    index = 0
    in_string = False
    in_line = False
    in_block = False
    while index < len(text):
        char = text[index]
        following = text[index + 1] if index + 1 < len(text) else ""
        if in_line:
            if char == "\n":
                in_line = False
                out.append(char)
            index += 1
            continue
        if in_block:
            if char == "*" and following == "/":
                in_block = False
                index += 2
                continue
            if char == "\n":
                out.append(char)
            index += 1
            continue
        if in_string:
            out.append(char)
            if char == "\\" and index + 1 < len(text):
                out.append(text[index + 1])
                index += 2
                continue
            if char == '"':
                in_string = False
            index += 1
            continue
        if char == "/" and following == "/":
            in_line = True
            index += 2
            continue
        if char == "/" and following == "*":
            in_block = True
            index += 2
            continue
        if char == '"':
            in_string = True
        out.append(char)
        index += 1
    return "".join(out)


def signals(code: str) -> list[str]:
    return re.findall(r"\bsignal\s+" + SIGNAL_NAME + r"\s*\(([^)]*)\)", code)


def overlay_id(code: str) -> str | None:
    match = re.search(
        r'readonly\s+property\s+string\s+overlayId\s*:\s*"([^"]+)"', code)
    return match.group(1) if match else None


def event_calls(code: str) -> list[tuple[str, str, str]]:
    """(action, overlay argument, target argument) for every emit site."""
    pattern = re.compile(
        SIGNAL_NAME + r"\(\s*\"([^\"]*)\"\s*,\s*([^,]*?)\s*,\s*([^)]*)\)")
    return [(m.group(1), m.group(2).strip(), m.group(3).strip())
            for m in pattern.finditer(code)]


def function_body(code: str, name: str) -> str:
    match = re.search(r"\bfunction\s+" + re.escape(name) + r"\s*\(", code)
    if not match:
        raise AssertionError("missing function " + name)
    brace = code.index("{", match.end())
    depth = 0
    for index in range(brace, len(code)):
        if code[index] == "{":
            depth += 1
        elif code[index] == "}":
            depth -= 1
            if depth == 0:
                return code[brace + 1:index]
    raise AssertionError("unbalanced function " + name)


def all_functions(code: str) -> dict[str, str]:
    found: dict[str, str] = {}
    for match in re.finditer(r"\bfunction\s+([A-Za-z_]\w*)\s*\(", code):
        name = match.group(1)
        brace = code.index("{", match.end())
        depth = 0
        for index in range(brace, len(code)):
            if code[index] == "{":
                depth += 1
            elif code[index] == "}":
                depth -= 1
                if depth == 0:
                    found[name] = code[brace + 1:index]
                    break
    return found


def dismiss_bodies(code: str) -> dict[str, str]:
    return {name: body for name, body in all_functions(code).items()
            if name.startswith("dismiss")}


def close_reasons(code: str) -> set[str]:
    """Reason words this panel can name, read from code, not from comments."""
    called = set(re.findall(r'dismiss\w*\(\s*"([a-z]+)"\s*\)', code))
    default = default_reason(code)
    return called | ({default} if default else set())


def default_reason(code: str) -> str | None:
    # Scoped to the dismiss function: NotificationCenter also carries an
    # unrelated `reason` property for its host-source state.
    for body in dismiss_bodies(code).values():
        match = re.search(r'\breason\s*=\s*"([a-z]+)"', body)
        if match:
            return match.group(1)
    return None


def overlay_order(main_source: str) -> list[str]:
    code = code_only(main_source)
    match = re.search(
        r"static\s+const\s+QStringList\s*&\s*classicOverlayOrder\(\)\s*\{(.*?)\}",
        code, re.S)
    if not match:
        raise AssertionError("main.cpp has no classicOverlayOrder()")
    order = re.findall(r'QStringLiteral\("([a-z_]+)"\)', match.group(1))
    if not order:
        raise AssertionError("classicOverlayOrder() names no overlays")
    return order


def rank_of(order: list[str], overlay: str) -> int:
    return order.index(overlay) + 1 if overlay in order else 0


def names_own_overlay(argument: str, overlay: str) -> bool:
    """True when an emit argument is this panel's id, by property or literal."""
    return argument in ("overlayId", '"%s"' % overlay)


def unquoted(argument: str) -> str:
    return argument[1:-1] if len(argument) >= 2 and argument[0] == argument[-1] == '"' else argument


def audit(sources: dict[str, str]) -> list[str]:
    """Every way a panel can lose or contradict the observable open/close pair."""
    problems: list[str] = []
    for name, expected_id in PANELS.items():
        source = sources.get(name, "")
        code = code_only(source)
        declared = signals(code)
        if len(declared) != 1:
            problems.append(
                "%s: expected one %s signal, found %d"
                % (name, SIGNAL_NAME, len(declared)))
        elif " ".join(declared[0].split()) != SIGNAL_ARGS:
            problems.append(
                "%s: signal arguments %r != %r"
                % (name, " ".join(declared[0].split()), SIGNAL_ARGS))
        actual_id = overlay_id(code)
        if actual_id != expected_id:
            problems.append(
                "%s: overlayId %r != expected %r"
                % (name, actual_id, expected_id))
            continue
        calls = event_calls(code)
        opens = [call for call in calls if call[0] == "open"]
        closes = [call for call in calls if call[0] == "close"]
        if not any(names_own_overlay(call[1], expected_id) and call[2] == '""'
                   for call in opens):
            problems.append(
                "%s: no open event with its own overlay id and empty target"
                % name)
        own_closes = [call for call in closes
                      if names_own_overlay(call[1], expected_id)]
        if not own_closes:
            problems.append(
                "%s: no close event with its own overlay id" % name)
        for call in own_closes:
            if call[2] != "reason":
                problems.append(
                    "%s: close for %s passes %r, not the reason variable"
                    % (name, expected_id, call[2]))
        if not opens and not closes:
            problems.append("%s: emits neither open nor close" % name)
        # The emit must live in the state transition it reports, after the
        # boolean moves, so an event cannot describe a state that never was.
        try:
            claim = function_body(code, "claimOverlayFocus")
        except AssertionError:
            problems.append("%s: no claimOverlayFocus()" % name)
            claim = ""
        if "opened = true" not in claim:
            problems.append("%s: claimOverlayFocus() does not set opened" % name)
        elif 'overlayStackEvent("open"' not in claim:
            problems.append(
                "%s: claimOverlayFocus() sets opened but emits no open" % name)
        dismiss_functions = [
            body for name_, body in all_functions(code).items()
            if name_.startswith("dismiss") and "opened = false" in body]
        close_emits = [
            body for body in dismiss_functions
            if 'overlayStackEvent("close"' in body]
        if not close_emits:
            problems.append(
                "%s: no dismiss function sets opened=false and emits close"
                % name)
        # A rank is the host's number; no panel may pass one by hand.
        for action, overlay_arg, target_arg in calls:
            for label, argument in (("overlay", overlay_arg),
                                    ("target", target_arg)):
                if re.fullmatch(r"-?\d+", unquoted(argument)):
                    problems.append(
                        "%s: literal rank %s in %s event"
                        % (name, unquoted(argument), action))
                    break
        if re.search(SIGNAL_NAME + r"\([^)]*\brank\b", code):
            problems.append("%s: names rank in an event call" % name)
    return problems


def vocabulary_problems(sources: dict[str, str]) -> list[str]:
    problems: list[str] = []
    reference: set[str] = set()
    for name in REFERENCE_PANELS:
        reference |= close_reasons(code_only(sources[name]))
    if not reference:
        return ["reference panels declare no close reason"]
    expected_default = default_reason(code_only(sources[REFERENCE_PANELS[0]]))
    for name in PANELS:
        code = code_only(sources[name])
        reasons = close_reasons(code)
        invented = reasons - reference
        if invented:
            problems.append(
                "%s: close reason(s) %s not used by %s"
                % (name, sorted(invented), ", ".join(REFERENCE_PANELS)))
        if default_reason(code) != expected_default:
            problems.append(
                "%s: default close reason %r != %r"
                % (name, default_reason(code), expected_default))
        if "topmost" not in reasons:
            problems.append("%s: never names the topmost close reason" % name)
        if not re.search(r'dismiss\w*\(\s*"topmost"\s*\)', code):
            problems.append(
                "%s: no dismiss call passes \"topmost\" when Escape reaches it"
                % name)
    return problems


def load_sources() -> dict[str, str]:
    return {name: (CLASSIC / name).read_text(encoding="utf-8")
            for name in PANELS}


class OverlayEventCoverage(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.sources = load_sources()
        cls.codes = {name: code_only(source)
                     for name, source in cls.sources.items()}
        cls.main_source = MAIN.read_text(encoding="utf-8")
        cls.order = overlay_order(cls.main_source)

    def test_signal_declared_once_in_every_panel(self) -> None:
        for name in PANELS:
            with self.subTest(panel=name):
                self.assertEqual(
                    len(signals(self.codes[name])), 1,
                    "%s must declare exactly one %s" % (name, SIGNAL_NAME))

    def test_signal_signature_is_identical_in_every_panel(self) -> None:
        seen = {}
        for name in PANELS:
            with self.subTest(panel=name):
                declared = signals(self.codes[name])
                self.assertEqual(len(declared), 1)
                seen[name] = " ".join(declared[0].split())
                self.assertEqual(seen[name], SIGNAL_ARGS)
        self.assertEqual(len(set(seen.values())), 1,
                         "panels disagree on the signal signature")

    def test_every_panel_declares_its_expected_overlay_id(self) -> None:
        for name, expected in PANELS.items():
            with self.subTest(panel=name):
                self.assertEqual(overlay_id(self.codes[name]), expected)

    def test_every_panel_emits_open_with_its_id(self) -> None:
        for name, expected in PANELS.items():
            with self.subTest(panel=name):
                self.assertEqual(overlay_id(self.codes[name]), expected)
                self.assertIn(("open", "overlayId", '""'),
                              event_calls(self.codes[name]))

    def test_every_panel_emits_close_with_its_id_and_reason(self) -> None:
        for name, expected in PANELS.items():
            with self.subTest(panel=name):
                self.assertEqual(overlay_id(self.codes[name]), expected)
                self.assertIn(("close", "overlayId", "reason"),
                              event_calls(self.codes[name]))

    def test_open_and_close_are_never_emitted_alone(self) -> None:
        for name in PANELS:
            with self.subTest(panel=name):
                calls = event_calls(self.codes[name])
                actions = {call[0] for call in calls}
                self.assertIn("open", actions,
                              "%s emits no open event" % name)
                self.assertIn("close", actions,
                              "%s emits no close event" % name)

    def test_open_emit_sits_after_opened_becomes_true(self) -> None:
        for name in PANELS:
            with self.subTest(panel=name):
                claim = function_body(self.codes[name], "claimOverlayFocus")
                self.assertIn("opened = true", claim)
                self.assertLess(claim.index("opened = true"),
                                claim.index('overlayStackEvent("open"'),
                                "open is emitted before the panel is open")

    def test_close_emit_sits_after_opened_becomes_false(self) -> None:
        for name in PANELS:
            with self.subTest(panel=name):
                bodies = [body for fn, body in all_functions(self.codes[name]).items()
                          if fn.startswith("dismiss") and "opened = false" in body]
                self.assertTrue(bodies, "%s has no dismiss transition" % name)
                body = bodies[0]
                self.assertLess(
                    body.index("opened = false"),
                    body.index('overlayStackEvent("close"'),
                    "close is emitted before the panel is closed")

    def test_close_reason_vocabulary_matches_the_other_panels(self) -> None:
        self.assertEqual(vocabulary_problems(self.sources), [])

    def test_every_panel_defaults_close_reason_to_peer(self) -> None:
        for name in PANELS:
            with self.subTest(panel=name):
                self.assertEqual(default_reason(self.codes[name]), "peer")

    def test_escape_close_reason_is_topmost(self) -> None:
        for name in PANELS:
            with self.subTest(panel=name):
                self.assertTrue(
                    re.search(r'dismiss\w*\(\s*"topmost"\s*\)',
                              self.codes[name]),
                    "%s must report topmost when Escape reached it" % name)

    def test_no_literal_rank_in_any_event(self) -> None:
        for name in PANELS:
            with self.subTest(panel=name):
                code = self.codes[name]
                for action, overlay_arg, target_arg in event_calls(code):
                    self.assertFalse(re.fullmatch(r"-?\d+", unquoted(overlay_arg)),
                                     "%s: numeric overlay in %s" % (name, action))
                    self.assertFalse(re.fullmatch(r"-?\d+", unquoted(target_arg)),
                                     "%s: numeric target in %s" % (name, action))
                self.assertNotRegex(
                    code, SIGNAL_NAME + r"\([^)]*\brank\b",
                    "%s: event carries a hand-written rank" % name)

    def test_host_derives_rank_from_the_single_order(self) -> None:
        logger = self.main_source[self.main_source.index(EVENT_LINE):]
        logger = logger[:logger.index("}")]
        self.assertIn("classicOverlayRank(overlay)", logger)
        self.assertIn('"overlay=" + overlay', logger)
        self.assertIn('"target=" + target', logger)
        self.assertIn('"rank="', logger)
        for name, overlay in PANELS.items():
            with self.subTest(panel=name):
                self.assertIn(overlay, self.order)

    def test_host_wiring_is_name_agnostic(self) -> None:
        # The host connects by signal presence, not by a list of panels that
        # happen to declare it. A negative list here is how #1072 happened.
        code = code_only(self.main_source)
        signature = re.search(
            r"static\s+bool\s+applyClassicOverlayOrder\s*\([^)]*\)\s*\{", code)
        self.assertIsNotNone(signature,
                             "main.cpp has no applyClassicOverlayOrder()")
        start = signature.end() - 1
        depth = 0
        body = ""
        for index in range(start, len(code)):
            if code[index] == "{":
                depth += 1
            elif code[index] == "}":
                depth -= 1
                if depth == 0:
                    body = code[start + 1:index]
                    break
        self.assertTrue(body, "applyClassicOverlayOrder() has no body")
        self.assertRegex(
            body,
            r'indexOfSignal\(\s*"overlayStackEvent\(QString,QString,QString\)"')
        self.assertIn("SIGNAL(overlayStackEvent(QString,QString,QString))", body)
        for overlay in PANELS.values():
            with self.subTest(overlay=overlay):
                mapping = re.search(
                    r'\{"[^"]+",\s*"%s"\}' % re.escape(overlay), code)
                self.assertIsNotNone(
                    mapping, "main.cpp has no overlay item for " + overlay)
        # No branch may skip the connect for a named panel.
        for name in PANELS:
            with self.subTest(panel=name):
                self.assertNotRegex(
                    body,
                    r"(?:!=|==)\s*\"%s\"[^\n]*connect" % re.escape(
                        PANELS[name]))

    def test_operator_grep_line_shape_for_all_four(self) -> None:
        for name, overlay in PANELS.items():
            with self.subTest(panel=name):
                rank = rank_of(self.order, overlay)
                self.assertGreater(rank, 0)
                line = "%s open overlay=%s target= rank= %d" % (
                    EVENT_LINE, overlay, rank)
                self.assertRegex(line, r"^CLASSIC_OVERLAY_EVENT open overlay=\w+ "
                                       r"target= rank= \d+$")

    def test_launcher_grep_line_is_exact(self) -> None:
        self.assertEqual(rank_of(self.order, "launcher"), 2)
        self.assertEqual(
            "%s open overlay=launcher target= rank= %d"
            % (EVENT_LINE, rank_of(self.order, "launcher")),
            "CLASSIC_OVERLAY_EVENT open overlay=launcher target= rank= 2")

    def test_notification_centre_grep_line_is_exact(self) -> None:
        self.assertEqual(rank_of(self.order, "notifications"), 5)
        self.assertEqual(
            "%s open overlay=notifications target= rank= %d"
            % (EVENT_LINE, rank_of(self.order, "notifications")),
            "CLASSIC_OVERLAY_EVENT open overlay=notifications target= rank= 5")

    def test_audit_is_clean_on_the_four_panels(self) -> None:
        self.assertEqual(audit(self.sources), [])

    # -- negative controls: prove the scan fails when a panel loses a half ----
    def mutated(self, name: str, old: str, new: str) -> dict[str, str]:
        sources = dict(self.sources)
        self.assertIn(old, sources[name])
        sources[name] = sources[name].replace(old, new, 1)
        return sources

    def test_negative_control_missing_signal_in_launcher(self) -> None:
        sources = self.mutated(
            "LauncherOverlay.qml",
            "signal overlayStackEvent(string action, string overlay, string target)", "")
        problems = audit(sources)
        self.assertTrue(any("LauncherOverlay.qml" in p and "signal" in p
                            for p in problems), problems)

    def test_negative_control_missing_open_in_notification_centre(self) -> None:
        sources = self.mutated(
            "NotificationCenter.qml",
            'overlayStackEvent("open", overlayId, "")', "")
        problems = audit(sources)
        self.assertTrue(any("NotificationCenter.qml" in p and "open event" in p
                            for p in problems), problems)

    def test_negative_control_missing_close_in_launcher(self) -> None:
        sources = self.mutated(
            "LauncherOverlay.qml",
            'overlayStackEvent("close", overlayId, reason)', "")
        problems = audit(sources)
        self.assertTrue(any("LauncherOverlay.qml" in p and "close event" in p
                            for p in problems), problems)

    def test_negative_control_literal_rank_is_rejected(self) -> None:
        sources = self.mutated(
            "LauncherOverlay.qml",
            'overlayStackEvent("open", overlayId, "")',
            'overlayStackEvent("open", overlayId, "2")')
        problems = audit(sources)
        self.assertTrue(any("literal rank" in p for p in problems), problems)

    def test_negative_control_invented_reason_is_rejected(self) -> None:
        sources = self.mutated(
            "LauncherOverlay.qml", 'reason = "peer"', 'reason = "escape"')
        problems = vocabulary_problems(sources)
        self.assertTrue(any("escape" in p for p in problems), problems)

    def test_negative_control_dropped_signal_in_a_reference_panel(self) -> None:
        # The scan covers all four, not only the two the issue named.
        sources = self.mutated(
            "SettingsPanel.qml",
            "signal overlayStackEvent(string action, string overlay, string target)", "")
        problems = audit(sources)
        self.assertTrue(any("SettingsPanel.qml" in p and "signal" in p
                            for p in problems), problems)


if __name__ == "__main__":
    unittest.main()
