"""Execute one row per clickable surface through the handler that ships.

The owner's rule for Canopy Classic is one sentence: a click leads where the
label says. This module is the machinery behind the table in
``tests/test_classic_click_target_contract.py``. It does not decide what a
click should do -- the table does. It answers only one question, the same way
for every row: *given this exact control, what does the shipped code actually
do when it is pressed?*

How a row is executed
---------------------
Every QML control's click path is a JavaScript handler attached to the
control's own signal (``onClicked``, ``onTriggered``, ``onActivated``,
``Keys.onPressed`` ...). This module locates that handler **by the source text
the table quotes**, extracts the block verbatim from
``prototype/classic/*.qml``, and runs it under ``node`` in a sandbox whose only
inhabitants are:

* the product's own functions, extracted verbatim from the same files
  (``navigate()``, ``navigateHomeFolder()``, ``goBack()``, ``launcher.choose()``
  ...), so the mapping under test is the shipped mapping, never a copy of it;
* the QML *bindings* a row depends on (``iconName: modelData.title``,
  ``enabled: filesPreview.visible``, ``visible: fileModel.currentPath !== ...``),
  evaluated as written, so a guard that makes a handler unreachable is
  observed as unreachable instead of being assumed;
* ``fileModel`` -- the one C++ boundary on the Files path. ``FileModel`` is a
  directory listing and a home jail, so the sandbox implements exactly that:
  a fixture tree that exists, ``navigate()`` refusing anything outside it, a
  bounded history, ``canGoBack``/``canGoUp``, ``setSearch``.

Nothing else is modelled. If a handler reaches the C++ host (a GIO launch, the
settings controller, the notification panel) the row is marked ``edge``: the
QML edge is executed and recorded, the tail is named as guest-only rather than
guessed. There is no Qt runtime on this host (no PySide6/PyQt6, no qmlscene),
so a row is never claimed to be a rendered click.

When a quoted handler or binding disappears, that is a contract failure too:
the control changed under a row that promised what it does, and the row says
so by name instead of silently skipping.
"""
from __future__ import annotations

import json
import re
import shutil
import tempfile
from collections import namedtuple

try:  # direct execution: tests/ is sys.path[0], the package is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"

#: The Files model's home, and every directory the fixture tree contains. The
#: Trash path is the location the product's own dock bridge opens, quoted from
#: ``main.cpp`` (``GenericDataLocation + "/Trash/files"``).
HOME = "/home/u"
FOLDERS = ("Desktop", "Documents", "Downloads", "Music", "Pictures",
           "Public", "Templates", "Videos")
TRASH = HOME + "/.local/share/Trash/files"
DIRS = (HOME,) + tuple(HOME + "/" + name for name in FOLDERS) + (TRASH,)

_CACHE: dict[str, str] = {}


class ContractError(AssertionError):
    """A quoted handler or binding is no longer in the source it came from."""


def qml(name: str) -> str:
    """One QML/CPP source, LF-normalised, read once per process."""
    if name not in _CACHE:
        path = CLASSIC / name
        if not path.is_file():
            raise ContractError("missing source: prototype/classic/%s" % name)
        _CACHE[name] = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    return _CACHE[name]


def _at(text: str, anchor: str) -> int:
    count = text.count(anchor)
    if count != 1:
        raise ContractError("quoted source %r appears %d times, expected once"
                            % (anchor, count))
    return text.index(anchor)


def _block(text: str, open_brace: int) -> str:
    """The balanced ``{...}`` starting at ``open_brace``, quotes respected."""
    depth = 0
    i = open_brace
    while i < len(text):
        char = text[i]
        if char == '"':
            i += 1
            while i < len(text):
                if text[i] == "\\":
                    i += 2
                    continue
                if text[i] == '"':
                    break
                i += 1
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return text[open_brace:i + 1]
        i += 1
    raise ContractError("unbalanced braces at offset %d" % open_brace)


def _snippet(text: str, index: int) -> str:
    """A handler body: a braced block, or one statement (possibly wrapped)."""
    while index < len(text) and text[index] in " \t\n":
        index += 1
    if index < len(text) and text[index] == "{":
        return _block(text, index)
    depth = 0
    i = index
    while i < len(text):
        char = text[i]
        if char == '"':
            i += 1
            while i < len(text):
                if text[i] == "\\":
                    i += 2
                    continue
                if text[i] == '"':
                    break
                i += 1
        elif char in "([":
            depth += 1
        elif char in ")]":
            depth -= 1
        elif char == "\n" and depth == 0:
            break
        i += 1
    return text[index:i].strip()


def handler_after(text: str, anchor: str, prop: str) -> str:
    """The ``prop:`` handler that follows ``anchor`` in the same control."""
    start = _at(text, anchor) + len(anchor)
    found = text.find(prop + ":", start)
    if found < 0:
        raise ContractError("%r has no %s handler" % (anchor, prop))
    return _snippet(text, found + len(prop) + 1)


def handler_containing(text: str, needle: str, prop: str) -> str:
    """The innermost ``prop:`` handler whose body contains ``needle``."""
    inside = _at(text, needle)
    found = text.rfind(prop + ":", 0, inside)
    if found < 0:
        raise ContractError("%r is not inside a %s handler" % (needle, prop))
    return _snippet(text, found + len(prop) + 1)


def function_text(text: str, signature: str) -> str:
    """``function name(args) {...}`` copied verbatim, signature included."""
    start = _at(text, signature)
    open_brace = text.index("{", start + len(signature))
    return text[start:open_brace] + _block(text, open_brace)


def block_after(text: str, anchor: str) -> str:
    """The ``{...}`` body of a construct named in full by ``anchor``."""
    start = _at(text, anchor) + len(anchor)
    open_brace = text.index("{", start - len(anchor))
    return _block(text, open_brace)


RUNNER = r"""
const chunks = [];
process.stdin.on("data", (chunk) => chunks.push(chunk));
process.stdin.on("end", () => {
  const rows = JSON.parse(Buffer.concat(chunks).toString("utf8"));
  const out = rows.map((row) => {
    try { return run(row); }
    catch (error) { return { id: row.id, error: String((error && error.message) || error) }; }
  });
  process.stdout.write(JSON.stringify(out));
});

function makeModel(row) {
  const spec = row.model;
  const dirs = new Set(spec.dirs);
  const model = {
    homePath: spec.home,
    currentPath: row.cwd || spec.home,
    fileManagerDockName: "Files",
    search: row.search || "",
    history: (row.history || []).slice(),
    calls: [],
    get canGoBack() { return this.history.length > 0; },
    get canGoUp() { return this.currentPath !== this.homePath; },
    navigate(path) {
      this.calls.push("navigate:" + path);
      if (typeof path !== "string" || path.length === 0) return false;
      if (!dirs.has(path)) return false;
      if (path === this.currentPath) return true;
      this.history.push(this.currentPath);
      this.currentPath = path;
      return true;
    },
    goBack() {
      this.calls.push("goBack");
      if (!this.history.length) return false;
      this.currentPath = this.history.pop();
      return true;
    },
    goUp() {
      this.calls.push("goUp");
      if (!this.canGoUp) return false;
      this.currentPath = this.currentPath.slice(0, this.currentPath.lastIndexOf("/")) || "/";
      return true;
    },
    setSearch(text) {
      if (text === this.search) return;
      this.search = text;
      this.calls.push("search:" + text);
    },
    isFileManagerDockName(name) { return name === "Files"; }
  };
  return model;
}

function run(row) {
  const model = makeModel(row);
  const rec = { activated: null, calls: [], menu: null, launcherOpened: false,
                about: false, filesVisible: !!row.filesVisible };
  const ctx = {};
  ctx.fileModel = model;
  ctx.searchField = { text: row.searchText || "" };
  // Status properties the root owns; an unqualified assignment to one that is
  // not declared here would land on the global object instead of the window.
  ctx.fileManagerStatus = "";
  ctx.selectionMessage = "";
  ctx.Qt = { Key_Escape: 16777216, Key_Backspace: 16777219 };
  ctx.preview = ctx;
  ctx.filesPreview = {
    visible: rec.filesVisible,
    navigate(path) { model.navigate(path); },
    requestClose() { rec.calls.push("preview.requestClose"); ctx.filesPreview.visible = false; }
  };
  // ``preview`` is this window: its own ``visible`` is the same property
  // Main.qml sees as ``filesPreview.visible``.
  Object.defineProperty(ctx, "visible", {
    get() { return ctx.filesPreview.visible; },
    set(value) { ctx.filesPreview.visible = value; }
  });
  ctx.closed = function () { rec.calls.push("preview.closed"); };
  const filesWindow = {
    visible: rec.filesVisible,
    navigate(path) { model.navigate(path); this.visible = true; },
    requestClose() { rec.calls.push("filesWindow.requestClose"); this.visible = false; },
    setSearch(text) { model.setSearch(text); },
    goBack() { return model.goBack(); },
    goUp() { return model.goUp(); },
    get canGoBack() { return model.canGoBack; },
    get canGoUp() { return model.canGoUp; },
    get searchQuery() { return model.search; },
    get currentPath() { return model.currentPath; }
  };
  ctx.shellMenus = {
    filesWindow: filesWindow,
    homePath: model.homePath,
    showLauncherRequested() { rec.launcherOpened = true; },
    aboutRequested() { rec.about = true; },
    openOwnedMenu(name) { rec.menu = name; return true; }
  };
  ctx.appLauncher = {
    openLauncher() { rec.launcherOpened = true; },
    toggleLauncher() { rec.launcherOpened = !rec.launcherOpened; },
    choose(name) { rec.calls.push("choose:" + name); }
  };
  ctx.aboutPopup = { open() { rec.about = true; } };
  ctx.notificationCenter = { toggleCenter() { rec.calls.push("toggleCenter"); } };
  ctx.settingsPanel = {
    closeTopmostOverlay() { rec.calls.push("closePanel"); return true; },
    setValue(key, value) { rec.calls.push("setValue:" + key + "=" + value); return true; },
    openSystemSettings() { rec.calls.push("openSystemSettings"); }
  };
  ctx.launcher = {
    opened: true,
    selectionMessage: "",
    closeTopmostOverlay() { rec.calls.push("launcher.close"); ctx.launcher.opened = false; return true; },
    closeLauncher() { return ctx.launcher.closeTopmostOverlay(); },
    openLauncher() { ctx.launcher.opened = true; }
  };
  ctx.event = { key: row.key || 0, accepted: false };
  // The preview host's own flags: native launch is off, no GIO bridge.
  ctx.canopySystemLaunchEnabled = false;
  ctx.canopySystemLauncher = null;
  ctx.__emit = function (name) { rec.activated = name; rec.calls.push("activated:" + name); };
  // Signals are engine plumbing, not product logic: they are recorded here.
  ctx.applicationSelected = function (name) { rec.calls.push("applicationSelected:" + name); };
  Object.assign(ctx, row.state || {});

  const defs = [];
  for (const fn of row.funcs || []) {
    const parts = fn.name.split(".");
    const target = parts.length > 1
      ? "ctx[" + JSON.stringify(parts[0]) + "]." + parts.slice(1).join(".")
      : "ctx[" + JSON.stringify(fn.name) + "]";
    defs.push(target + " = " + fn.text + ";");
  }
  for (const get of row.getters || []) {
    const name = JSON.stringify(get.name);
    defs.push(get.body === undefined
      ? "Object.defineProperty(ctx, " + name + ", { get: function () { return ("
        + get.expr + "); } });"
      : "Object.defineProperty(ctx, " + name + ", { get: function () {"
        + get.body + "} });");
  }
  if (row.prelude) defs.push(row.prelude);
  const handlers = row.handlers || [row.handler];
  handlers.forEach((body, index) => defs.push("ctx.__probe" + index + " = function () {" + body + "};"));
  const guard = row.guard ? "ctx.__guard = function () { return (" + row.guard + "); };" : "";
  with (ctx) { eval(defs.join("\n") + "\n" + guard); }
  // A method installed on the overlay root is also bare in its own scope,
  // exactly as the product's own functions call each other.
  for (const name of ["closeLauncher", "openLauncher", "toggleLauncher"]) {
    if (ctx.launcher && typeof ctx.launcher[name] === "function")
      ctx[name] = ctx.launcher[name].bind(ctx.launcher);
  }

  const disabled = row.guard ? ctx.__guard() === false : false;
  if (!disabled) handlers.forEach((body, index) => ctx["__probe" + index]());

  const observation = {
    id: row.id,
    fired: row.guard ? !disabled : true,
    path: model.currentPath,
    history: model.history.length,
    calls: rec.calls.concat(model.calls),
    activated: rec.activated,
    menu: rec.menu,
    about: rec.about,
    launcherOpened: rec.launcherOpened,
    filesVisible: ctx.filesPreview ? ctx.filesPreview.visible : rec.filesVisible,
    menuFilesVisible: filesWindow.visible,
    section: ctx.currentSection === undefined ? null : ctx.currentSection,
    sectionStatus: ctx.sectionStatus === undefined ? null : ctx.sectionStatus,
    selected: ctx.selectedFolder === undefined ? null : ctx.selectedFolder,
    search: model.search,
    status: ctx.fileManagerStatus === undefined ? null : ctx.fileManagerStatus,
    message: ctx.selectionMessage !== undefined
             ? ctx.selectionMessage : ctx.launcher.selectionMessage,
    overlayOpen: ctx.launcher.opened,
    accepted: ctx.event ? ctx.event.accepted : null
  };
  return observation;
}
"""


def engine() -> str:
    for name in ("node", "nodejs"):
        found = shutil.which(name)
        if found:
            return found
    raise ContractError("no JavaScript engine (node) on this host; the table "
                        "cannot execute the shipped handlers here")


def execute(rows: list[dict], timeout: int = 120) -> dict[str, dict]:
    """Run every row's handler in one engine call; return id -> observation."""
    payload = [dict(row, model={"home": HOME, "dirs": list(DIRS)}) for row in rows]
    with tempfile.TemporaryDirectory() as scratch:
        harness = Path(scratch) / "click_target_contract.js"
        harness.write_text(RUNNER, encoding="utf-8")
        result = run_required([engine(), str(harness)], timeout,
                              input=json.dumps(payload),
                              label="node click target contract")
    if result.returncode != 0:
        raise ContractError("click-target sandbox failed: "
                            + (result.stderr or "").strip()[:600])
    try:
        observations = json.loads(result.stdout)
    except json.JSONDecodeError as error:
        raise ContractError("sandbox emitted no JSON: %s" % error)
    return {item["id"]: item for item in observations}


def statement(text: str, anchor: str, prop: str | None = None) -> str:
    """A one-line handler, quoted verbatim and verified present exactly once."""
    _at(text, anchor)
    if prop is None:
        return anchor
    return anchor.split(prop + ":", 1)[1].strip()


_DOCK_CANDIDATES = {
    "approved": ("approvedDockCandidates", 8),
    "compact": ("previewDockCandidates", 6),
}


def dock_titles(mode: str) -> list[str]:
    """The dock tile titles Main.qml declares for ``approved`` or ``compact``.

    The titles are the declared candidate composition; which of them the dock
    actually draws is the population policy's answer at run time
    (``SystemAppLauncher::tileOffered``), not a second list. The count is still
    checked so a declaration cannot shrink by accident.
    """
    try:
        name, expected = _DOCK_CANDIDATES[mode]
    except KeyError:
        raise ContractError("unknown dock mode %r" % (mode,)) from None
    source = qml("Main.qml")
    try:
        start = source.index("readonly property var %s: [" % name)
    except ValueError:
        raise ContractError(
            "Main.qml no longer declares %s" % name) from None
    body = source[start:source.index("\n    ]", start)]
    titles = re.findall(r'\{\s*title:\s*"([^"]+)"\s*\}', body)
    if len(titles) != expected:
        raise ContractError("%s declares %d titles, expected %d"
                            % (name, len(titles), expected))
    return titles


def declaration(text: str, name: str) -> str:
    """The value a QML property declares for ``name``: block or expression.

    A binding may wrap onto deeper-indented continuation lines (a ternary, a
    ``&&`` chain), so those lines belong to the same value; a line at the same
    or shallower indent starts the next declaration and does not.
    """
    matches = list(re.finditer(
        r"(?:readonly\s+)?property\s+[\w.<>]+\s+" + re.escape(name) + r"\s*:", text))
    if len(matches) != 1:
        raise ContractError("property %r declared %d times, expected once"
                            % (name, len(matches)))
    start = matches[0].end()
    line_start = text.rfind("\n", 0, matches[0].start()) + 1
    indent = len(text[line_start:]) - len(text[line_start:].lstrip())
    body = text[start:]
    first = body.split("\n", 1)[0].strip()
    if first.startswith("{"):
        return _snippet(text, start)
    parts = [first]
    for line in body.split("\n")[1:]:
        stripped = line.strip()
        if not stripped or stripped.startswith("//"):
            continue
        if len(line) - len(line.lstrip()) <= indent:
            break
        parts.append(stripped)
    return " ".join(part for part in parts if part)


# ---------------------------------------------------------------------------
# Row -> payload. One function per surface; the table stays data.
# ---------------------------------------------------------------------------

Row = namedtuple("Row", "rid surface arg expect kind note")
Row.__new__.__defaults__ = ("click", "")

PREVIEW_FUNCS = ("navigate", "goBack", "goUp", "setSearch", "requestClose",
                 "navigateHomeFolder", "openInFileManager",
                 "canOpenInFileManager")
PREVIEW_BINDINGS = ("fileManagerBridgeReady", "fileManagerProbeReady",
                    "fileManagerBackendAvailable", "fileManagerDockName")
MAIN_SELECTED = "onApplicationSelected: function(applicationName)"


def _fns(text: str, names) -> list[dict]:
    return [{"name": name, "text": function_text(text, "function %s(" % name)}
            for name in names]


def _bindings(text: str, names) -> list[dict]:
    out = []
    for name in names:
        value = declaration(text, name)
        out.append({"name": name, "body": value[1:-1]} if value.startswith("{")
                   else {"name": name, "expr": value})
    return out


def _handler(value: str) -> str:
    """A declaration value used as a handler body (block, else one statement)."""
    return value if value.startswith("{") else value + ";"


def _defaults(text: str) -> str:
    """The window's declared starting state, taken from its own declarations."""
    return "ctx.currentSection = (%s); ctx.selectedFolder = (%s);" % (
        declaration(text, "currentSection"), declaration(text, "selectedFolder"))


def _preview(arg: str) -> dict:
    text = qml("PreviewWindow.qml")
    base = {"funcs": _fns(text, ("navigate", "goBack", "goUp", "setSearch",
                                 "requestClose", "navigateSection", "openTrash")),
            "getters": _bindings(text, ("canGoBack", "canGoUp", "trashPath")),
            "prelude": _defaults(text)}
    if arg.startswith("folder."):
        name = arg.split(".", 1)[1]
        return dict(base, handlers=[
            statement(text, "onClicked: preview.selectedFolder = folderName", "onClicked"),
            _handler(declaration_handler(text, "onSelectedFolderChanged"))],
            state={"folderName": name})
    if arg == "close":
        return dict(base, handlers=[statement(
            text, "onClicked: preview.visible = false", "onClicked")],
            files_visible=True)
    if arg == "home":
        return dict(base, cwd=HOME + "/Documents", handlers=[statement(
            text, 'onClicked: preview.navigateSection("Home")', "onClicked")])
    if arg == "back":
        return dict(base, cwd=HOME + "/Documents", history=[HOME], handlers=[
            statement(text, "onClicked: preview.goBack()", "onClicked")])
    if arg == "up":
        return dict(base, cwd=HOME + "/Documents", handlers=[
            statement(text, "onClicked: preview.goUp()", "onClicked")])
    if arg == "search":
        return dict(base, handlers=[
            statement(text, "onTextChanged: preview.setSearch(text)", "onTextChanged"),
            _handler(declaration_handler(text, "onSearchQueryChanged"))],
            state={"text": "doc"})
    if arg == "file-manager":
        return dict(funcs=_fns(text, ("openInFileManager", "canOpenInFileManager")),
                    getters=_bindings(text, PREVIEW_BINDINGS + (
                        "fileManagerUnavailableLine", "fileManagerRefusalToken")),
                    handlers=[
                        statement(text,
                                  "onClicked: preview.openInFileManager(preview.fileManagerDockName)",
                                  "onClicked")])
    raise ContractError("unknown preview target %r" % arg)


def declaration_handler(text: str, name: str) -> str:
    """A handler-shaped property (``onSelectedFolderChanged``) as one string."""
    matches = [m for m in re.finditer(r"\n    " + re.escape(name) + r":", text)]
    if len(matches) != 1:
        raise ContractError("%r declared %d times, expected once" % (name, len(matches)))
    return _snippet(text, matches[0].end())


def _dock(arg: str) -> dict:
    main, tile = qml("Main.qml"), qml("DockTile.qml")
    return {
        "state": {"modelData": {"title": arg}, "applicationName": arg},
        # The tile's own label drives the signal value: this is the binding
        # that once made a Music click activate Photos.
        "prelude": "ctx.tile = {iconName: (%s), activated: ctx.__emit};"
                   % statement(main, "iconName: modelData.title", "iconName"),
        "handlers": [statement(tile, "onClicked: tile.activated(tile.iconName)",
                               "onClicked"),
                     block_after(main, "onActivated: function(applicationName)")],
    }


def _sidebar(arg: str) -> dict:
    text = qml("PreviewWindow.qml")
    return {"funcs": _fns(text, ("navigate", "navigateSection", "openTrash",
                                 "setSearch")),
            "getters": _bindings(text, ("trashPath",)),
            "prelude": _defaults(text),
            "state": {"modelData": arg},
            "handlers": [statement(text, "onClicked: preview.navigateSection(modelData)",
                                   "onClicked")]}


def _menu(object_name: str) -> dict:
    text = qml("ShellMenuPopupSet.qml")
    anchor = 'objectName: "%s"' % object_name
    outcome = declaration_after(text, anchor, "outcome") or '""' 
    available = declaration_after(text, anchor, "available") or "true"
    explicit = declaration_after(text, anchor, "enabled")
    guard = explicit if explicit else '(%s) === "acts" && (%s)' % (outcome, available)
    payload = {"guard": guard}
    if '"acts"' in outcome or "acts" == outcome.strip('"'):
        payload["handlers"] = [handler_after(text, anchor, "onTriggered")]
    else:
        payload["handlers"] = []
    return payload


def declaration_after(text: str, anchor: str, prop: str) -> str | None:
    """The value of ``prop:`` in the control named by ``anchor``, if present."""
    start = _at(text, anchor) + len(anchor)
    found = text.find("\n", start)
    end = text.find("objectName:", start)
    window = text[start:end if end > 0 else len(text)]
    match = re.search(r"^\s*" + re.escape(prop) + r":\s*(.+)$", window, re.M)
    return match.group(1).strip() if match else None


def _tux(statement_text: str) -> dict:
    return {"handlers": [statement(qml("Main.qml"), statement_text, "onTriggered")]}


def _menu_button(name: str) -> dict:
    bar = qml("ShellMenuBar.qml")
    proxy = "function open() " + block_after(
        bar, 'function open() { return shellMenus.openOwnedMenu("%s", anchorItem) }' % name)
    return {"prelude": "ctx.anchorItem = null; ctx.actionMenu = {open: %s};" % proxy,
            "handlers": [statement(qml("Main.qml"),
                                   "onClicked: actionMenu.open()", "onClicked")]}


def _launcher(arg: str) -> dict:
    text = qml("LauncherOverlay.qml")
    if arg == "close":
        return {"funcs": [{"name": "launcher.closeLauncher",
                           "text": function_text(text, "function closeLauncher(")}],
                "handlers": [statement(text, "onClicked: launcher.closeLauncher()",
                                       "onClicked")]}
    # ``choose()`` is the overlay root's own function, reached as
    # ``launcher.choose()``; the two helpers it calls are bare in its scope.
    funcs = [{"name": "launcher.choose",
              "text": function_text(text, "function choose(")},
             {"name": "launcher.closeLauncher",
              "text": function_text(text, "function closeLauncher(")}]
    funcs += _fns(text, ("launchRefusalLine", "refusalToken"))
    return {"funcs": funcs,
            "state": {"modelData": {"title": arg}, "applicationName": arg},
            "handlers": [statement(text, "onClicked: launcher.choose(modelData.title)",
                                   "onClicked"),
                         block_after(qml("Main.qml"), MAIN_SELECTED)]}


def _settings(arg: str) -> dict:
    text = qml("SettingsPanel.qml")
    close = {"name": "settingsPanel.closePanel",
             "text": function_text(text, "function closePanel(")}
    if arg == "backdrop":
        return {"funcs": [close],
                "handlers": [statement(text, "onClicked: settingsPanel.closePanel()",
                                       "onClicked")]}
    if arg == "system":
        return {"handlers": [statement(text,
                                       "onClicked: settingsPanel.openSystemSettings()",
                                       "onClicked")]}
    return {"state": {"settingRow": {"modelData": "reduced_motion"},
                      "modelData": "reduce"},
            "handlers": [handler_containing(text, "settingsPanel.setValue(", "onClicked")]}


def _key(arg: str) -> dict:
    main, preview, settings = (qml("Main.qml"), qml("PreviewWindow.qml"),
                               qml("SettingsPanel.qml"))
    text = {"ctrl-space": ("onActivated: appLauncher.toggleLauncher()", None),
            "ctrl-w": ("onActivated: filesPreview.requestClose()", "Ctrl+W"),
            "ctrl-shift-f": ("onActivated: filesPreview.visible = true",
                             "Ctrl+Shift+F"),
            "ctrl-alt-n": ("onActivated: notificationCenter.toggleCenter()", None)}
    if arg in text:
        line, sequence = text[arg]
        payload = {"handlers": [statement(main, line, "onActivated")]}
        if sequence:
            payload["guard"] = declaration_after(
                main, 'sequence: "%s"' % sequence, "enabled")
        return payload
    if arg.startswith("files-"):
        key = 16777216 if arg.endswith("escape") else 16777219
        return {"funcs": _fns(preview, ("requestClose", "goUp", "goBack")),
                "getters": _bindings(preview, ("canGoBack", "canGoUp")),
                "handlers": [block_after(preview, "Keys.onPressed: function(event)")],
                "guard": declaration_after(preview, 'objectName: "canopyFileList"',
                                           "visible"),
                "key": key}
    if arg == "settings-escape":
        return {"funcs": [{"name": "settingsPanel.closePanel",
                           "text": function_text(settings, "function closePanel(")}],
                "handlers": [statement(settings,
                                       "Keys.onEscapePressed: settingsPanel.closePanel()",
                                       "Keys.onEscapePressed")]}
    raise ContractError("unknown keyboard entry point %r" % arg)


SURFACES = {"dock": _dock, "sidebar": _sidebar, "preview": _preview,
            "menu": _menu, "tux": _tux, "menu-button": _menu_button,
            "launcher": _launcher, "settings": _settings, "key": _key}


def program(rows) -> list[dict]:
    """Build one sandbox payload per row from the table's tuples."""
    payloads = []
    for row in rows:
        build = SURFACES[row.surface]
        payload = dict(build(row.arg), id=row.rid)
        payloads.append(payload)
    return payloads
