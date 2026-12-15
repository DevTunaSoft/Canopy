"""Guard: the two hidden host panels are built on first open, not at startup.

Why this test exists
--------------------
``QuickControlsOverlay.qml`` (1239 lines) and ``SettingsPanel.qml`` (1083)
used to be constructed in ``prototype/classic/main.cpp`` before
``app.exec()``. Both are ``visible: opened`` with ``opened: false``, so
neither could be seen before the first frame; the spike that measured the
startup path (``docs/evidence/classic-startup-qml-engine-20261206.md``) priced
their construction at 19 ms + 21 ms of a 226 ms first frame. They are now
built by a ``LazyHostPanel`` factory on the first open, with no QML edit at
all.

That change has three ways to be quietly wrong, and this guard checks each:

1. **A pointer read before the first open.** A fixture (or a later caller)
   that reads ``quickControlsOverlay`` / ``settingsOverlay`` before anything
   built it would dereference null, or skip its checks and "pass" on an absent
   panel. Every entry point must go through the lazy accessor and every
   fixture must force creation explicitly.
2. **Fail-soft.** With an eager panel a construction failure ended the process
   before the window appeared. A lazy build must still fail loudly: the
   existing ``QUICK_CONTROLS_FAIL`` / ``SETTINGS_PANEL_FAIL`` diagnostic plus a
   non-zero exit, never a shortcut that silently does nothing.
3. **A second registry.** The startup ordering pass now skips exactly the two
   deferred panels, and each factory re-runs that same pass so the created item
   takes its rank, z and the open/close/focus logger from the one table.

What the compiled half asserts, exactly
---------------------------------------
The two compiled self-tests for these panels are already partly red on this
Windows host **before this change**, and this change does not own that debt:
``--self-test-quick-controls-host`` ends at
``QUICK_CONTROLS_HOST_FIXTURE_FAIL: row 3 Unavailable - no session status was
observed`` and ``--self-test-settings`` ends at
``SETTINGS_FIXTURE_FAIL: row 0 (Reduced motion) states "Saved in the XDG
config directory; approved preview visuals do not change", which is neither a
refusal nor a save``. This guard
therefore asserts the paths it *is* responsible for - the panel opened through
the shortcut, the QML bridge and the dock tile - and accepts the recorded
refusal text as the honest outcome on this host instead of pretending it is a
pass. Any other refusal text is a failure here.

Honesty contract
----------------
* No Qt 6 toolchain (g++ plus qmake6): skip, and the message names the missing
  toolchain. Nothing is claimed about the compiled lazy build on that host.
* Toolchain present but the measured binary absent: FAIL, naming the artifact.
* A compiled fixture produces neither its PASS marker nor the recorded
  refusal: FAIL. There is no "unknown" outcome.
"""

from __future__ import annotations

import os
from pathlib import Path
import re
import tempfile
import unittest

try:
    from tests.test_c100_subprocess_bounds import run_bounded
except ImportError:  # imported from inside tests/
    from test_c100_subprocess_bounds import run_bounded

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.qt_toolchain_support import qt_toolchain
except ImportError:  # pragma: no cover - only the direct-script path
    from qt_toolchain_support import qt_toolchain

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
MAIN = CLASSIC / "main.cpp"

BINARY_CANDIDATES = (
    "build-startup/canopy-classic-spike.exe",
    "build/classic/canopy-classic-spike.exe",
    "build/canopy-classic-spike.exe",
)

# The exact text each pre-existing Windows-host refusal produces today. These
# are recorded on purpose: those self-tests are red independently of this
# change, and a guard that demanded green would ask this change to fix
# something it does not own.
RECORDED_QUICK_HOST_REFUSAL = (
    "QUICK_CONTROLS_HOST_FIXTURE_FAIL: row 3 Unavailable - "
    "no session status was observed")
RECORDED_SETTINGS_REFUSAL = (
    "SETTINGS_FIXTURE_FAIL: row 0 (Reduced motion) states "
    "\"Saved in the XDG config directory; approved preview visuals "
    "do not change\", which is neither a refusal nor a save")

TIMEOUT_S = 180.0

# The four stages the warm-up must publish, two per panel: without them the
# evidence claim could not be reproduced from a run.
WARM_MARKS = ("settings_warm_begin", "settings_warm_end",
              "quick_controls_warm_begin", "quick_controls_warm_end")

# The arguments every compiled fixture is invoked with: the spike refuses to
# run without an approved art dir, and the panels need the system-apps path.
FIXTURE_ARGS = ("--enable-system-apps", "--approved-art-dir",
                str(CLASSIC / "assets" / "approved"))

# The registration line the mutation table inserts its bait before: a plain
# statement in main(), so an eager build placed above it must be caught.
MARKER = ('    qInfo() << "CANOPY_QUICK_CONTROLS_REGISTERED: hidden '
          'until requested, "')

# The pointer read and the shortcut press in --self-test-quick-controls-host,
# in the order the contract requires, and swapped, for the mutation that moves
# the read above the press.
PRESS_ORIGINAL = chr(10).join([
    '        if (!QMetaObject::invokeMethod(quickControlsShortcut, "activated",',
    '                                       Qt::DirectConnection)) {',
    '            qCritical() << "QUICK_CONTROLS_HOST_FIXTURE_FAIL: opener not invokable";',
    '            return 1;',
    '        }',
    '        QQuickItem *quickControlsOverlay = quickControlsPanel.get();'])
PRESS_SWAPPED = chr(10).join([
    '        QQuickItem *quickControlsOverlay = quickControlsPanel.get();',
    '        if (!quickControlsOverlay) {',
    '            qCritical() << "QUICK_CONTROLS_HOST_FIXTURE_FAIL: overlay missing after first open";',
    '            return 1;',
    '        }',
    '        if (!QMetaObject::invokeMethod(quickControlsShortcut, "activated",',
    '                                       Qt::DirectConnection)) {',
    '            qCritical() << "QUICK_CONTROLS_HOST_FIXTURE_FAIL: opener not invokable";',
    '            return 1;',
    '        }'])


def normalized(source: str) -> str:
    return source.replace("\r\n", "\n")


def code_only(source: str) -> str:
    """Blank full-line ``//`` comments, keeping every offset."""
    lines = []
    for line in normalized(source).split("\n"):
        if line.lstrip().startswith("//"):
            lines.append(" " * len(line))
        else:
            lines.append(line)
    return "\n".join(lines)


def shape_of(source: str) -> str:
    """Blank comments and string/char bodies, keeping every offset.

    ``main.cpp`` contains braces inside JSON literals and escaped quotes, so
    structure has to be read from a shape where those are blanked.
    """
    text = normalized(source)
    out: list[str] = []
    index = 0
    length = len(text)
    in_line = False
    in_block = False
    quote = ""
    while index < length:
        char = text[index]
        if in_line:
            if char == "\n":
                in_line = False
                out.append(char)
            else:
                out.append(" ")
            index += 1
            continue
        if in_block:
            if char == "*" and index + 1 < length and text[index + 1] == "/":
                out.append("  ")
                index += 2
                in_block = False
                continue
            out.append("\n" if char == "\n" else " ")
            index += 1
            continue
        if quote:
            if char == "\\" and index + 1 < length:
                out.append("  ")
                index += 2
                continue
            if char == quote:
                quote = ""
                out.append(char)
                index += 1
                continue
            out.append("\n" if char == "\n" else " ")
            index += 1
            continue
        if char == "/" and index + 1 < length:
            if text[index + 1] == "/":
                in_line = True
                out.append("  ")
                index += 2
                continue
            if text[index + 1] == "*":
                in_block = True
                out.append("  ")
                index += 2
                continue
        if char in "\"'":
            quote = char
            out.append(char)
            index += 1
            continue
        out.append(char)
        index += 1
    return "".join(out)


def brace_span(shape: str, opening: int, label: str) -> tuple[int, int]:
    """Return (body_start, body_end) offsets for the brace at ``opening``."""
    if opening < 0 or shape[opening] != "{":
        raise AssertionError(label + ": expected an opening brace")
    depth = 0
    for index in range(opening, len(shape)):
        if shape[index] == "{":
            depth += 1
        elif shape[index] == "}":
            depth -= 1
            if depth == 0:
                return opening + 1, index
    raise AssertionError(label + ": has an unbalanced body")


def span_after(code: str, shape: str, needle: str,
               label: str) -> tuple[int, int]:
    """The brace body that follows the first ``needle`` in ``code``."""
    start = code.index(needle)
    opening = shape.index("{", start)
    return brace_span(shape, opening, label)


class Source:
    """main.cpp as both readable code and brace-neutral shape."""

    def __init__(self, raw: str) -> None:
        self.raw = normalized(raw)
        self.code = code_only(self.raw)
        self.shape = shape_of(self.raw)
        assert len(self.code) == len(self.shape) == len(self.raw)

    def body(self, span: tuple[int, int]) -> str:
        return self.code[span[0]:span[1]]

    def function(self, signature: str) -> str:
        return self.body(span_after(self.code, self.shape, signature,
                                    signature))

    def main(self) -> str:
        return self.function("int main(int argc, char *argv[])")

    def factory_bodies(self) -> dict[str, str]:
        bodies: dict[str, str] = {}
        for match in re.finditer(r"(\w+Panel)\.setFactory\s*\(", self.shape):
            opening = self.shape.index("{", match.end() - 1)
            bodies[match.group(1)] = self.body(
                brace_span(self.shape, opening, match.group(1)))
        return bodies


def enclosing_brace(shape: str, position: int) -> int:
    """Offset of the innermost unmatched ``{`` before ``position``."""
    depth = 0
    index = position - 1
    while index >= 0:
        if shape[index] == "}":
            depth += 1
        elif shape[index] == "{":
            if depth == 0:
                return index
            depth -= 1
        index -= 1
    return -1


LAMBDA_BEFORE_BRACE = re.compile(
    r"\]\s*(\([^()]*\))?\s*(->\s*[^{;]+)?\s*\{?\s*$")


def startup_build_sites(source: "Source") -> list[str]:
    """Every panel build in main() that can run before app.exec()."""
    sites: list[str] = []
    body_span = span_after(source.code, source.shape,
                           "int main(int argc, char *argv[])", "main()")
    body_start, body_end = body_span
    for match in re.finditer(r"(quickControls|settings)Panel\.get\(\)",
                             source.code[body_start:body_end]):
        position = body_start + match.start()
        line = source.code.count("\n", 0, position) + 1
        where = "line %d (%s)" % (line, match.group(0))
        guard = enclosing_brace(source.shape, position)
        if guard <= body_start:
            sites.append(where)
            continue
        prefix = source.shape[max(body_start, guard - 120):guard]
        if LAMBDA_BEFORE_BRACE.search(prefix):
            continue  # a deferred callback: the factory runs when it is called
        if "args.contains(" in prefix:
            continue  # a self-test or capture fixture, after the window is up
        sites.append(where)
    return sites


def lazy_contract_violations(source_text: str) -> list[str]:
    """Every way main.cpp breaks the build-on-first-open contract."""
    source = Source(source_text)
    code = source.code
    body = source.main()
    problems: list[str] = []

    for variable in ("quickControlsPanel", "settingsPanel"):
        if "LazyHostPanel %s;" % variable not in body:
            problems.append("main() has no `LazyHostPanel %s;`" % variable)
        if "%s.setFactory(" % variable not in body:
            problems.append("main() never calls %s.setFactory()" % variable)

    factories = source.factory_bodies()
    if set(factories) != {"quickControlsPanel", "settingsPanel"}:
        problems.append(
            "expected exactly the two panel factories, found %r"
            % sorted(factories))
    # 1. Nothing may instantiate a panel outside its factory: that is what
    #    "lazy" means, and it is why no QML file had to change.
    instantiate = re.compile(r"\.\s*createWithInitialProperties\s*\(")
    outside = body
    for factory in factories.values():
        outside = outside.replace(factory, "")
    if instantiate.search(outside):
        problems.append(
            "main() instantiates a panel outside its LazyHostPanel factory, "
            "so it is not built on first open")
    for variable in ("quickControlsPanel", "settingsPanel"):
        factory = factories.get(variable, "")
        if "createWithInitialProperties" not in factory:
            problems.append("%s factory does not instantiate the panel"
                            % variable)
        if "applyClassicOverlayOrder" not in factory:
            problems.append(
                "%s factory does not run the one ordering pass, so the "
                "created item would lose its rank, z and event logger"
                % variable)

    # 2. A failure is loud: the holder ends the process non-zero, and the
    #    factory is one-shot so a failure is reported, not retried.
    holder = source.function("QQuickItem *get()")
    if "QCoreApplication::exit(EXIT_FAILURE);" not in holder:
        problems.append(
            "LazyHostPanel::get() does not end the process non-zero when the "
            "factory fails; a first open would silently do nothing")
    if "m_factory = nullptr;" not in holder:
        problems.append(
            "LazyHostPanel::get() does not clear the factory, so a failed "
            "build would be retried on every keypress")

    # 3. Every entry point resolves the panel through its holder.
    for name in ("Q_INVOKABLE bool open()", "Q_INVOKABLE bool toggle()"):
        entry = source.function(name)
        if "ensureOverlay();" not in entry:
            problems.append(
                "QuickControlsBridge::%s uses m_overlay without building it "
                "first" % name)
        elif entry.index("ensureOverlay();") > entry.index("m_overlay"):
            problems.append(
                "QuickControlsBridge::%s reads m_overlay before "
                "ensureOverlay()" % name)
    dock_class = source.function(
        "class SettingsDockLaunchBridge final : public QObject")
    if "ensurePanel() && QMetaObject::invokeMethod(m_panel" not in dock_class:
        problems.append(
            "SettingsDockLaunchBridge does not resolve the panel through its "
            "provider before invoking openPanel")
    if "PanelProvider" not in dock_class:
        problems.append("SettingsDockLaunchBridge takes no panel provider")

    # 4. Registration stays eager: the keyboard must work from frame one.
    if "quickControlsBridge.setProvider(" not in body:
        problems.append("the QML bridge is never given the lazy provider")
    if body.index("settingsPanel.setFactory(") > body.index(
            "settingsOpener = new QAction(window);"):
        problems.append(
            "the settings shortcut is registered before the panel factory, so "
            "a press can race the registration")
    for marker in ('QKeySequence(QStringLiteral("Ctrl+Alt+Q"))',
                   'QKeySequence(QStringLiteral("Ctrl+Alt+S"))'):
        if marker not in body:
            problems.append("shortcut registration lost: " + marker)

    # 4b. Nothing builds a panel before the event loop: a get() is only
    #     legitimate inside a deferred callback (a lambda) or inside a
    #     fixture/capture block that runs after the window is up. An eager
    #     get() in the startup path is the regression that would silently undo
    #     this change while every other check still passed.
    for where in startup_build_sites(source):
        problems.append(
            "main() builds a panel before the event loop at %s"
            % where)

    # 5. Fixtures force creation before they read a pointer.
    quick_fixture = source.body(span_after(
        source.code, source.shape,
        'if (args.contains(QStringLiteral("--self-test-quick-controls")))',
        "--self-test-quick-controls"))
    if "quickControlsPanel.get()" not in quick_fixture:
        problems.append(
            "--self-test-quick-controls reads the panel without building it")
    elif quick_fixture.index("quickControlsPanel.get()") > quick_fixture.index(
            "quickControlsOverlay->"):
        problems.append(
            "--self-test-quick-controls dereferences before it builds")

    host_fixture = source.body(span_after(
        source.code, source.shape,
        'if (args.contains(QStringLiteral("--self-test-quick-controls-host")))',
        "--self-test-quick-controls-host"))
    press = host_fixture.find('invokeMethod(quickControlsShortcut, "activated"')
    build = host_fixture.find("quickControlsPanel.get()")
    if press < 0 or build < 0:
        problems.append(
            "--self-test-quick-controls-host lost its shortcut press or its "
            "lazy accessor")
    elif press > build:
        problems.append(
            "--self-test-quick-controls-host reads the panel before pressing "
            "the shortcut, so it would test a null and pass for the wrong "
            "reason")
    if "quickControlsPanel.built()" not in host_fixture:
        problems.append(
            "--self-test-quick-controls-host does not prove the panel was "
            "absent before its first open")

    settings_fixture = source.body(span_after(
        source.code, source.shape,
        'if (args.contains(QStringLiteral("--self-test-settings")))',
        "--self-test-settings"))
    if "settingsPanel.built()" not in settings_fixture:
        problems.append(
            "--self-test-settings does not prove the panel was absent before "
            "its first open")
    if "settingsPanel.get()" not in settings_fixture:
        problems.append(
            "--self-test-settings reads the panel without building it")
    elif settings_fixture.index("settingsPanel.get()") > settings_fixture.index(
            "settingsOverlay->"):
        problems.append(
            "--self-test-settings dereferences before it builds")

    # 6. Exactly the two deferred panels are skipped by the startup pass.
    deferred = source.function("static bool classicOverlayBuiltOnFirstOpen")
    listed = set(re.findall(r'QStringLiteral\("([a-z_]+)"\)', deferred))
    if listed != {"quick_controls", "settings"}:
        problems.append(
            "classicOverlayBuiltOnFirstOpen() lists %r; only the two host "
            "panels may be absent at startup" % sorted(listed))
    order = source.function("static bool applyClassicOverlayOrder(")
    if "if (!item)" not in order:
        problems.append("applyClassicOverlayOrder() lost its missing-item check")
    elif "classicOverlayBuiltOnFirstOpen(id)" not in order.split(
            "if (!item)", 1)[1][:400]:
        problems.append(
            "applyClassicOverlayOrder() no longer asks whether a missing item "
            "is one of the deferred panels")

    # 7. The deferred panels still take their rank and z from the one table.
    for overlay in ("quick_controls", "settings"):
        if 'classicOverlayZ(QStringLiteral("%s"))' % overlay not in code:
            problems.append(
                "%r does not take its z from classicOverlayZ()" % overlay)
    if code.count('QMetaObject::invokeMethod(settingsOverlay, "openPanel"') != 3:
        problems.append(
            "the settings open entries (Ctrl+Alt+S action, the capture fixture "
            "and the per-entry-point fixture) no longer all go through "
            "settingsOverlay")
    return problems


def warmup_violations(source_text: str) -> list[str]:
    """Every way main.cpp breaks the after-the-first-frame warm-up contract.

    ``HostPanelWarmer`` is the third option between building the panels before
    ``app.exec()`` (which charged the first frame) and building them inside the
    first open (which charged the keystroke). It has four ways to be quietly
    wrong: a second construction site, a build before the event loop, the
    heavier panel first, or a claim with no stage to measure it.
    """
    source = Source(source_text)
    body = source.main()
    warmer = source.function("class HostPanelWarmer final : public QObject")
    step = source.function("void step(bool postponed)")
    arm = source.function("void arm(int firstDelayMs, int gapMs)")
    problems: list[str] = []
    if "panel->get()" not in step:
        problems.append("HostPanelWarmer::step() does not build through "
                        "LazyHostPanel::get(), the only build site")
    if "built()" not in step or step.index("built()") > step.index("panel->get()"):
        problems.append("HostPanelWarmer::step() builds without asking built(), "
                        "so an open that arrived first would be built twice")
    if re.search(r"QQmlComponent|createWithInitialProperties|setFactory", warmer):
        problems.append("HostPanelWarmer constructs or registers a panel; the "
                        "factories must stay the only construction path")
    if "&QQuickWindow::frameSwapped" not in arm or "get()" in arm:
        problems.append("HostPanelWarmer::arm() must only watch frameSwapped; "
                        "it must never build")
    if "QEvent::KeyPress" not in warmer or "QEvent::MouseButtonPress" not in warmer:
        problems.append("HostPanelWarmer does not yield to user input")
    if body.count("panelWarmer.arm(") != 1:
        problems.append("main() arms the warm-up %d times, expected once"
                        % body.count("panelWarmer.arm("))
    adds = re.findall(r"panelWarmer\.add\(&(\w+Panel)", body)
    if adds != ["settingsPanel", "quickControlsPanel"]:
        problems.append("the warm-up order is %r; the cheaper panel (settings) "
                        "must go first" % (adds,))
    for mark in WARM_MARKS:
        if '"%s"' % mark not in body:
            problems.append("startup stage %r is missing" % mark)
    return problems


class LazyPanelSourceContractTests(unittest.TestCase):
    """The structural half: main.cpp can only build these panels on demand."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.raw = MAIN.read_text(encoding="utf-8")

    def test_the_lazy_contract_holds(self) -> None:
        problems = lazy_contract_violations(self.raw)
        self.assertEqual(
            [], problems,
            "prototype/classic/main.cpp breaks the build-on-first-open "
            "contract:\n" + "\n".join(problems))

    # One mutation table instead of five near-identical tests: every mutation
    # and every expected message is kept, at a third of the suite-cost lines.
    # Each entry is (name, mutate(raw) -> raw, substring the guard must emit).
    MUTATIONS = (
        ("a removed built() guard",
         lambda raw: raw.replace(
             "if (settingsPanel.built()) {", "if (false) {", 1),
         "does not prove the panel was absent"),
        ("an eager instantiation in main()",
         lambda raw: raw.replace(
             MARKER,
             Source(raw).factory_bodies()["settingsPanel"].replace(
                 "QQmlComponent component(",
                 "QQmlComponent eagerComponent(").replace(
                 "component.createWithInitialProperties",
                 "eagerComponent.createWithInitialProperties")
             + chr(10) + MARKER, 1),
         "outside its LazyHostPanel factory"),
        ("a get() in the startup path",
         lambda raw: raw.replace(
             MARKER, "    quickControlsPanel.get();" + chr(10) + MARKER, 1),
         "builds a panel before the event loop"),
        ("a removed fail-loud exit",
         lambda raw: raw.replace(
             "QCoreApplication::exit(EXIT_FAILURE);", "", 1),
         "end the process non-zero"),
        ("a pointer read before the shortcut press",
         lambda raw: raw.replace(PRESS_ORIGINAL, PRESS_SWAPPED, 1),
         "reads the panel before pressing the shortcut"),
    )

    def test_each_mutation_of_the_contract_is_reported(self) -> None:
        # Five negative controls, one test: a removed `built()` check, an eager
        # instantiation left in main(), a get() in the startup path, a removed
        # fail-loud exit, and a pointer read moved above the shortcut press.
        for name, mutate, expected in self.MUTATIONS:
            with self.subTest(name):
                mutated = mutate(self.raw)
                self.assertNotEqual(mutated, self.raw, "mutation did not apply")
                problems = lazy_contract_violations(mutated)
                self.assertTrue(
                    any(expected in problem for problem in problems),
                    "the guard did not notice %s: %r" % (name, problems))

    def test_the_warm_up_contract_holds(self) -> None:
        problems = warmup_violations(self.raw)
        self.assertEqual(
            [], problems,
            "prototype/classic/main.cpp breaks the after-the-first-frame "
            "warm-up contract:\n" + "\n".join(problems))

    def test_each_mutation_of_the_warm_up_contract_is_reported(self) -> None:
        # Negative controls for the warm-up half. Each mutation is a plausible
        # way to recover the first-open cost and lose the invariant that makes
        # it safe: build twice, build outside the factory, build the wrong
        # panel first.
        for name, old, new, expected in (
            ("a build that never asks built()",
             "        if (entry.panel->built()) {",
             "        if (false) {",
             "would be built twice"),
            ("a second construction site",
             "            m_stage->mark(entry.beginMark);",
             "            new QQmlComponent(nullptr);",
             "only construction path"),
            ("the heavier panel first",
             'panelWarmer.add(&settingsPanel, "settings",',
             'panelWarmer.add(&quickControlsPanel, "settings",',
             "cheaper panel"),
        ):
            with self.subTest(name):
                mutated = self.raw.replace(old, new, 1)
                self.assertNotEqual(mutated, self.raw, "mutation did not apply")
                problems = warmup_violations(mutated)
                self.assertTrue(
                    any(expected in problem for problem in problems),
                    "the guard did not notice %s: %r" % (name, problems))


def find_binary() -> Path | None:
    override = os.environ.get("CANOPY_CLASSIC_BINARY")
    if override:
        candidate = Path(override)
        return candidate if candidate.is_file() else None
    for relative in BINARY_CANDIDATES:
        candidate = ROOT / relative
        if candidate.is_file():
            return candidate
    return None


def normalize_dashes(text: str) -> str:
    """The child writes its em dash in the console codepage, not UTF-8."""
    return (text.replace("\u2014", "-")
                .replace("\ufffd", "-")
                .replace("\x97", "-"))


class CompiledLazyPanelTests(unittest.TestCase):
    """The runtime half: every entry point still opens the panel it names."""

    @classmethod
    def setUpClass(cls) -> None:
        toolchain = qt_toolchain(require_qmake=True)
        if toolchain is None:
            raise unittest.SkipTest(
                "Qt 6 toolchain absent (g++ and qmake6 not found): the "
                "compiled lazy-panel fixtures cannot run and are not claimed")
        cls.qt_bin = Path(toolchain[0]).resolve().parent
        cls.binary = find_binary()
        if cls.binary is None:
            raise AssertionError(
                "measured artifact missing: built canopy-classic-spike(.exe) "
                "not found; looked for " + ", ".join(BINARY_CANDIDATES)
                + ". Build it with: PATH=/c/msys64/ucrt64/bin:$PATH cmake -S "
                  "prototype/classic -B build-startup -G Ninja "
                  "-DCMAKE_BUILD_TYPE=Release && cmake --build build-startup")
        cls.work = Path(tempfile.mkdtemp(prefix="canopy-lazy-panels-"))

    @classmethod
    def tearDownClass(cls) -> None:
        work = getattr(cls, "work", None)
        if work is not None:
            import shutil
            shutil.rmtree(work, ignore_errors=True)

    def run_fixture(self, arguments: list[str],
                    extra_env: dict[str, str] | None = None) -> tuple[int, str]:
        environment = dict(os.environ)
        environment["PATH"] = f"{self.qt_bin}{os.pathsep}{environment.get('PATH', '')}"
        environment.setdefault("QT_QPA_PLATFORM", "offscreen")
        environment.setdefault("QT_FORCE_STDERR_LOGGING", "1")
        environment["LOCALAPPDATA"] = str(self.work / "LocalAppData")
        environment["XDG_DATA_HOME"] = str(self.work / "data")
        environment.update(extra_env or {})
        # The binary under test launches applications, so its child can spawn:
        # a plain subprocess.run(timeout=) leaves grandchildren running past the
        # deadline (the tree-bound contract in test_c100_subprocess_tree_bound).
        completed = run_bounded(
            [str(self.binary)] + arguments, TIMEOUT_S,
            cwd=str(self.binary.parent), env=environment,
            text=True, errors="replace", encoding="utf-8")
        return completed.returncode, normalize_dashes(
            completed.stdout + completed.stderr)

    def test_quick_controls_panel_is_built_by_the_fixture_and_works(self) -> None:
        code, output = self.run_fixture([
            "--enable-system-apps",
            "--approved-art-dir", str(CLASSIC / "assets" / "approved"),
            "--self-test-quick-controls",
        ])
        self.assertEqual(0, code, output[-2000:])
        self.assertIn("QUICK_CONTROLS_FIXTURE_PASS", output)
        self.assertNotIn("QUICK_CONTROLS_FIXTURE_FAIL", output)

    def test_the_shortcut_builds_and_opens_the_quick_controls_panel(self) -> None:
        _code, output = self.run_fixture([
            "--enable-system-apps",
            "--approved-art-dir", str(CLASSIC / "assets" / "approved"),
            "--self-test-quick-controls-host",
        ])
        # Paths this change owns: the panel exists because the shortcut was
        # pressed, and it opened.
        for forbidden in (
                "overlay missing after first open",
                "panel built before its first open",
                "controller not wired",
                "status probe not wired",
                "opener not invokable",
                "overlay did not open"):
            self.assertNotIn("QUICK_CONTROLS_HOST_FIXTURE_FAIL: " + forbidden,
                             output, output[-2000:])
        self.assertIn("CLASSIC_OVERLAY_EVENT open overlay=quick_controls", output)
        if "QUICK_CONTROLS_HOST_SELF_TEST_PASS" not in output:
            # The pre-existing Windows-host refusal, unchanged by this work and
            # not this guard's to fix. Any other text is a failure.
            self.assertIn(RECORDED_QUICK_HOST_REFUSAL, output, output[-2000:])

    def test_the_dock_tile_builds_and_opens_the_settings_panel(self) -> None:
        _code, output = self.run_fixture([
            "--enable-system-apps",
            "--approved-art-dir", str(CLASSIC / "assets" / "approved"),
            "--self-test-settings",
        ])
        for forbidden in (
                "panel missing after first open",
                "panel built before its first open",
                "dock activation not invokable",
                "dock Settings intent did not open panel",
                "dock Settings used the launcher",
                "Ctrl+Alt+S not registered on the window",
                "shortcut did not open panel",
                "opener did not open panel",
                "panel or opener missing"):
            self.assertNotIn("SETTINGS_FIXTURE_FAIL: " + forbidden,
                             output, output[-2000:])
        self.assertIn("SETTINGS_DOCK_FIXTURE_PASS", output)
        self.assertIn("SETTINGS_SHORTCUT_FIXTURE_PASS", output)
        if "SETTINGS_FIXTURE_PASS" not in output:
            # The pre-existing Windows-host refusal: row 0's canonical saved
            # disclosure is not in the self-test's accepted save vocabulary.
            self.assertIn(RECORDED_SETTINGS_REFUSAL, output, output[-2000:])

    def test_an_open_that_arrives_before_the_warm_up_wins_and_builds_once(self) -> None:
        # The click lands at 0 ms, i.e. long before the 120 ms idle deadline, so
        # the open has to win: either the warmer sees built() and stands down,
        # or it runs first and the open only opens. Never two builds.
        _code, output = self.run_fixture(
            list(FIXTURE_ARGS),
            {"CANOPY_STARTUP_TIMING": "1",
             "CANOPY_STARTUP_OPEN_PANEL": "settings",
             "CANOPY_STARTUP_OPEN_DELAY_MS": "0"})
        self.assertIn("CANOPY_HOST_PANEL_ALREADY_BUILT: settings", output)
        self.assertNotIn("CANOPY_HOST_PANEL_WARM_BEGIN: settings", output)
        for stage in ("settings_created", "quick_controls_created"):
            self.assertEqual(
                1, output.count("CANOPY_STARTUP_STAGE " + stage),
                "%s ran more than once:\n%s" % (stage, output[-2000:]))

    def test_a_quiet_window_warms_both_panels_after_the_first_frame(self) -> None:
        _code, output = self.run_fixture(
            list(FIXTURE_ARGS),
            {"CANOPY_STARTUP_TIMING": "1",
             "CANOPY_STARTUP_OPEN_PANEL": "settings",
             "CANOPY_STARTUP_OPEN_DELAY_MS": "1200"})
        self.assertNotIn("CANOPY_HOST_PANEL_WARM_LEFT_LAZY", output)
        frame = re.search(r"CANOPY_STARTUP_STAGE frame\.first (\d+)", output)
        self.assertIsNotNone(frame, output[-2000:])
        for mark in WARM_MARKS:
            found = re.search(r"CANOPY_STARTUP_STAGE %s (\d+)" % mark, output)
            self.assertIsNotNone(found, "%s missing:\n%s" % (mark, output[-2000:]))
            self.assertGreater(int(found.group(1)), int(frame.group(1)),
                               "%s ran before the first frame" % mark)


if __name__ == "__main__":
    unittest.main()
