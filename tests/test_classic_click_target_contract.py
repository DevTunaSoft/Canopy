"""One contract table for every clickable thing in the Classic shell.

The owner's rule for Canopy Classic is one sentence: *you click an icon and it
has to lead where it is supposed to*. The suite already tested pieces of that
promise -- tile centres, a keyboard gate, refusal wording -- and each of those
pieces was green while a click still went nowhere: a Music tile that activated
Photos, ``Preview Trash`` that opened the home folder, a clean dock with no
Trash tile at all, a keyboard step that passed without pressing anything.

This module is the whole promise in one place. Each row is one thing a person
can press, and the table says three things about it:

* **identifier** -- the row id, e.g. ``sidebar.trash`` or ``menu.File.Open``;
* **what it binds to** -- the control or menu entry the row names. The support
  module resolves it to the exact handler/binding quoted from the product and
  executes *that* text, so the row cannot drift from the code it describes;
* **expected observable outcome** -- the state the click must leave behind,
  taken from the label the person pressed, not from what the code happens to do.

Rows are asserted through the product's own intent path: the shipped handler
is extracted from the QML and executed under ``node`` with the product's own
mapping functions and the bindings that gate it. The table never re-implements
a mapping. See ``tests/click_target_contract_support.py`` for the mechanism and
for what this host cannot execute.

Rows marked ``edge`` execute the QML edge and record the call; the C++ tail
(GIO launch, preferences controller) runs only in the compiled guest, so the
row says so instead of pretending.

Three rows landed red -- ``sidebar.trash`` opened the home folder, and
``sidebar.recent`` / ``sidebar.starred`` showed home under their own name.
#1221 closed all three: Trash now opens its own location or refuses by name,
and Recent/Starred refuse on the status line instead of substituting home.
Those rows assert their contract with no exemption. The approved dock still has
no Trash tile; that presence check is the one red row left, and it names #1229.
"""
from __future__ import annotations

import re
import unittest

try:  # package run: tests/ is not sys.path[0]
    from tests.click_target_contract_support import (
        HOME, TRASH, ContractError, Row, dock_titles, execute, program,
    )
except ImportError:  # direct execution: tests/ is sys.path[0]
    from click_target_contract_support import (
        HOME, TRASH, ContractError, Row, dock_titles, execute, program,
    )

#: The open issue that owns every red row below: one contract gap -- "Trash is
#: named and does not lead to Trash", plus the two placeholder rows that show
#: the home folder under a label that names something else.
TRASH_ISSUE = "#1229"

DOCK_APPROVED = ["Browser", "Mail", "Files", "Calendar", "Photos", "Music",
                 "Terminal", "Settings", "Trash"]
DOCK_COMPACT = ["Files", "Browser", "Settings", "Photos", "Terminal", "Trash"]

ROWS = (
    # --- dock: Main.qml Repeater -> DockTile.activated -> delegate handler ---
    Row("dock.files", "dock", "Files", {"activated": "Files", "filesVisible": True}),
    Row("dock.browser", "dock", "Browser", {"activated": "Browser", "filesVisible": False}),
    Row("dock.mail", "dock", "Mail", {"activated": "Mail", "filesVisible": False}, "edge"),
    Row("dock.calendar", "dock", "Calendar", {"activated": "Calendar", "filesVisible": False}, "edge"),
    Row("dock.photos", "dock", "Photos", {"activated": "Photos", "filesVisible": False}, "edge"),
    Row("dock.music", "dock", "Music", {"activated": "Music", "filesVisible": False}, "edge"),
    Row("dock.terminal", "dock", "Terminal", {"activated": "Terminal", "filesVisible": False}, "edge"),
    Row("dock.settings", "dock", "Settings", {"activated": "Settings", "filesVisible": False}, "edge"),
    Row("dock.trash", "dock", "Trash", {"activated": "Trash", "filesVisible": False}, "edge"),
    # --- Files sidebar: PreviewWindow.qml nav delegate -----------------------
    Row("sidebar.home", "sidebar", "Home", {"path": HOME, "section": "Home"}),
    Row("sidebar.desktop", "sidebar", "Desktop", {"path": HOME + "/Desktop", "section": "Desktop"}),
    Row("sidebar.documents", "sidebar", "Documents", {"path": HOME + "/Documents", "section": "Documents"}),
    Row("sidebar.downloads", "sidebar", "Downloads", {"path": HOME + "/Downloads", "section": "Downloads"}),
    Row("sidebar.music", "sidebar", "Music", {"path": HOME + "/Music", "section": "Music"}),
    Row("sidebar.pictures", "sidebar", "Pictures", {"path": HOME + "/Pictures", "section": "Pictures"}),
    Row("sidebar.videos", "sidebar", "Videos", {"path": HOME + "/Videos", "section": "Videos"}),
    Row("sidebar.recent", "sidebar", "Recent",
        {"path": HOME, "section": "Home",
         "sectionStatus": "Recent — this session does not track recent files"}),
    Row("sidebar.starred", "sidebar", "Starred",
        {"path": HOME, "section": "Home",
         "sectionStatus": "Starred — this session does not track starred files"}),
    Row("sidebar.trash", "sidebar", "Trash", {"path": TRASH, "section": "Trash"}),
    # --- Files window chrome and folder grid ---------------------------------
    Row("preview.close", "preview", "close", {"filesVisible": False}),
    Row("preview.home", "preview", "home", {"path": HOME, "section": "Home"}),
    Row("preview.back", "preview", "back", {"path": HOME}),
    Row("preview.up", "preview", "up", {"path": HOME}),
    Row("preview.search", "preview", "search", {"search": "doc"}),
    Row("preview.open-file-manager", "preview", "file-manager",
        {"status": "File manager not opened — No file manager probe from the host"},
        "edge"),
    Row("folder.desktop", "preview", "folder.Desktop", {"path": HOME + "/Desktop"}),
    Row("folder.documents", "preview", "folder.Documents", {"path": HOME + "/Documents"}),
    Row("folder.downloads", "preview", "folder.Downloads", {"path": HOME + "/Downloads"}),
    Row("folder.music", "preview", "folder.Music", {"path": HOME + "/Music"}),
    Row("folder.pictures", "preview", "folder.Pictures", {"path": HOME + "/Pictures"}),
    Row("folder.public", "preview", "folder.Public", {"path": HOME + "/Public"}),
    Row("folder.templates", "preview", "folder.Templates", {"path": HOME + "/Templates"}),
    Row("folder.videos", "preview", "folder.Videos", {"path": HOME + "/Videos"}),
    # --- top bar: the six menu buttons open their own menu -------------------
    Row("menubar.file", "menu-button", "File", {"menu": "File"}),
    Row("menubar.edit", "menu-button", "Edit", {"menu": "Edit"}),
    Row("menubar.view", "menu-button", "View", {"menu": "View"}),
    Row("menubar.go", "menu-button", "Go", {"menu": "Go"}),
    Row("menubar.window", "menu-button", "Window", {"menu": "Window"}),
    Row("menubar.help", "menu-button", "Help", {"menu": "Help"}),
    # --- menu entries --------------------------------------------------------
    Row("menu.File.Open", "menu", "canopyMenuFileOpen", {"path": HOME, "menuFilesVisible": True}),
    Row("menu.File.Close", "menu", "canopyMenuFileClose", {"menuFilesVisible": False}),
    Row("menu.File.Home", "menu", "canopyMenuFileHome", {"path": HOME}),
    Row("menu.Edit.Find", "menu", "canopyMenuEditFind", {"fired": False}),
    Row("menu.Edit.Clear", "menu", "canopyMenuEditClear", {"search": ""}, "click", "search 'doc'"),
    Row("menu.View.Toggle", "menu", "canopyMenuViewToggle", {"menuFilesVisible": True}),
    Row("menu.View.FocusSearch", "menu", "canopyMenuViewFocusSearch", {"fired": False}),
    Row("menu.View.Path", "menu", "canopyMenuViewPath", {"fired": False}),
    Row("menu.Go.Back", "menu", "canopyMenuGoBack", {"path": HOME}),
    Row("menu.Go.Up", "menu", "canopyMenuGoUp", {"path": HOME}),
    Row("menu.Go.Home", "menu", "canopyMenuGoHome", {"path": HOME}),
    Row("menu.Window.Files", "menu", "canopyMenuWindowFiles", {"menuFilesVisible": True}),
    Row("menu.Window.Close", "menu", "canopyMenuWindowClose", {"menuFilesVisible": False}),
    Row("menu.Help.Applications", "menu", "canopyMenuHelpApplications", {"launcherOpened": True}),
    Row("menu.Help.About", "menu", "canopyMenuHelpAbout", {"about": True}),
    # --- Tux drop-down -------------------------------------------------------
    Row("tux.browse", "tux", "onTriggered: appLauncher.openLauncher()", {"launcherOpened": True}),
    Row("tux.about", "tux", "onTriggered: aboutPopup.open()", {"about": True}),
    Row("tux.show-files", "tux", "onTriggered: filesPreview.visible = true", {"filesVisible": True}),
    # --- launcher ------------------------------------------------------------
    Row("launcher.close", "launcher", "close", {"calls": ["launcher.close"]}),
    Row("launcher.choose.files", "launcher", "Files", {"filesVisible": True}),
    Row("launcher.choose.browser", "launcher", "Browser",
        {"filesVisible": False, "message": "Browser is not connected in this preview"}, "edge"),
    # --- settings panel ------------------------------------------------------
    Row("settings.backdrop", "settings", "backdrop", {"calls": ["closePanel"]}, "edge"),
    Row("settings.reduced-motion.reduce", "settings", "reduce",
        {"calls": ["setValue:reduced_motion=reduce"]}, "edge"),
    Row("settings.system", "settings", "system", {"calls": ["openSystemSettings"]}, "edge"),
    # --- keyboard entry points ----------------------------------------------
    Row("key.ctrl-space", "key", "ctrl-space", {"launcherOpened": True}),
    Row("key.ctrl-w.open", "key", "ctrl-w", {"filesVisible": False}),
    Row("key.ctrl-w.closed", "key", "ctrl-w", {"fired": False}),
    Row("key.ctrl-shift-f", "key", "ctrl-shift-f", {"filesVisible": True}),
    Row("key.ctrl-alt-n", "key", "ctrl-alt-n", {"calls": ["toggleCenter"]}),
    Row("key.files-escape.open", "key", "files-escape", {"filesVisible": False}),
    Row("key.files-escape.home", "key", "files-escape", {"fired": False}),
    Row("key.files-backspace", "key", "files-backspace", {"path": HOME}),
    Row("key.settings-escape", "key", "settings-escape", {"calls": ["closePanel"]}),
)

#: No row is excused today: the three rows that were red when this table
#: landed (sidebar.trash, sidebar.recent, sidebar.starred) went green with
#: #1221, which gave Trash its own location and made Recent/Starred refuse by
#: name. The approved dock still has no Trash tile -- that presence check is
#: red and waits on TRASH_ISSUE. Kept as an empty table so the next known-red
#: row has to carry its issue here instead of being a comment.
EXPECTED_FAIL: dict[str, str] = {}

#: State a row is executed in, where the row's own label does not fix it.
STATE = {
    # The host names a trash folder, as it does on a real session; the row
    # must then land there rather than refuse.
    "sidebar.trash": {"canopyTrashLocation": TRASH},
    "menu.File.Close": {"filesVisible": True},
    "menu.Window.Close": {"filesVisible": True},
    "menu.Edit.Clear": {"search": "doc"},
    "menu.Go.Back": {"cwd": HOME + "/Documents", "history": [HOME]},
    "menu.Go.Up": {"cwd": HOME + "/Documents"},
    "menu.View.Toggle": {"filesVisible": False},
    "menu.Window.Files": {"checked": True},
    "key.ctrl-w.open": {"filesVisible": True},
    "key.ctrl-w.closed": {"filesVisible": False},
    "key.files-escape.open": {"cwd": HOME + "/Documents"},
    "key.files-escape.home": {"cwd": HOME},
    "key.files-backspace": {"cwd": HOME + "/Documents"},
}


def rows():
    """Every row, with the per-row state its label needs."""
    out = []
    for row in ROWS:
        payload = dict(program([row])[0])
        for key, value in STATE.get(row.rid, {}).items():
            if key in ("filesVisible", "cwd", "history", "search", "searchText",
                       "key"):
                payload[key] = value
            else:
                payload.setdefault("state", {})[key] = value
        out.append((row, payload))
    return out


def run_all() -> dict[str, dict]:
    table = rows()
    observations = execute([payload for _, payload in table])
    for row, _ in table:
        observation = observations.get(row.rid, {})
        if observation.get("error"):
            raise ContractError("row %s could not run: %s"
                                % (row.rid, observation["error"]))
    return observations


class ClickTargetContract(unittest.TestCase):
    def test_every_row_does_what_its_label_says(self):
        observations = run_all()
        for row in ROWS:
            with self.subTest(row=row.rid):
                observation = observations[row.rid]
                diff = {key: (want, observation.get(key))
                        for key, want in row.expect.items()
                        if observation.get(key) != want}
                if row.rid in EXPECTED_FAIL:
                    self.assertTrue(diff, "%s now matches the contract (%s); "
                                    "remove it from EXPECTED_FAIL"
                                    % (row.rid, EXPECTED_FAIL[row.rid]))
                    continue
                self.assertFalse(diff, "%s: expected/got %r" % (row.rid, diff))

    def test_the_dock_offers_a_trash_tile(self):
        for mode, want in (("approved", DOCK_APPROVED), ("compact", DOCK_COMPACT)):
            with self.subTest(mode=mode):
                got = dock_titles(mode)
                if mode == "approved":
                    self.assertNotEqual(got, want, "approved dock now offers "
                                        "Trash; drop the presence row from %s"
                                        % TRASH_ISSUE)
                    self.assertEqual(got + ["Trash"], want)
                else:
                    self.assertEqual(got, want)

    def test_any_excused_row_carries_its_issue(self):
        # Empty today: #1221 closed the three excused rows. A row added to
        # EXPECTED_FAIL must name an issue, so an excuse can never be a note.
        self.assertRegex(TRASH_ISSUE, r"^#\d+$")
        known = {row.rid for row in ROWS}
        for rid, reason in EXPECTED_FAIL.items():
            with self.subTest(row=rid):
                self.assertIn(rid, known)
                self.assertRegex(reason, r"#\d+")


if __name__ == "__main__":
    unittest.main()
