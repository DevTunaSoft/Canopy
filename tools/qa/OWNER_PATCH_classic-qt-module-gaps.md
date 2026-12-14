# Owner-gated follow-up: #876's two Qt module gaps

> Applied status: the two patches below were applied under explicit owner
> authorization for PR #1370, together with the protected pin move for the
> LF-normalized Theme.qml. The historical rationale is retained verbatim.

`.github/` is owner-gated, and `prototype/classic/Theme.qml` is a protected
asset (`tools/protected_asset_guard.py`). This branch does not edit `.github/`,
but it does fully rewrite `Theme.qml`: the #876 carrier replaces the original
899-byte single-palette file with an 11363-byte light/dark-palette and
reduced-motion implementation, and moves that file's protected-asset pin in
`tools/protected_asset_guard.py` (899 bytes / `f79ab1eb...` to 11363 bytes /
`44e33eed...`) by hand under `docs/PIN_WORKFLOW.md`. That rewrite is a separate
owner-only decision already carried on this branch; it is neither one of the two
module-gap patches below nor permission to make any further protected-asset
edit. The two halves below are the complete remaining fix for #876 on the CI
runner (`ubuntu-24.04`, Qt **6.4.2**), and they only work together; both remain
owner-gated and are deliberately not applied on this branch.

The reserved-word failure that used to be first in the log is already fixed on
this branch (`b167349c`, digest re-recorded in `8b63bd3c`). What is left is
that `Theme.qml` cannot be *loaded* by 6.4.2 at all.

## What fails, and why it is silent

`Theme.qml` opens with three imports:

```qml
import QtQuick
import QtCore
import Qt.labs.settings
```

1. **`import QtCore` — the QML module does not exist before Qt 6.5.** Qt 6.5
   added a QML module named `QtCore` that fronts QtCore's permission types
   (`QBluetoothPermission`, `QCalendarPermission`, `QContactsPermission`,
   `QLocationPermission`, ...). On 6.4.2 there is no such module, so the
   engine reports it as unavailable and never creates the root object.
2. **`import Qt.labs.settings` — the QML module is not installed on the
   runner.** Ubuntu's `qt6-declarative-dev` ships the C++ library only; the
   QML plugin is the separate package `qml6-module-qt-labs-settings`, which
   `.github/workflows/classic-qt.yml` does not install. The same gap makes
   `Settings { }` unresolved.

Neither failure prints anything useful: `main.cpp` sets `*.warning=false` and
returns 1 from `if (engine.rootObjects().isEmpty())`, so `--self-test-overlays`
exits 1 after four startup lines with no message. That is why this looked like
a test defect rather than a missing package.

## Why `import QtCore` is unused

`Theme.qml` names no type that module provides:

* the only Qt object types it instantiates are `Item`, `Connections` and
  `SystemPalette` (all reachable through `import QtQuick` on line 1, which
  re-exports the QtQml types) and `Settings` (from `Qt.labs.settings`, line 3,
  used twice);
* `Qt.platform.os` on line 94 resolves through the QML engine's `Qt` global,
  which needs no module import;
* no permission type appears anywhere in `prototype/classic`.

So deleting line 2 changes nothing the file can observe: no token, colour
value, geometry, binding or signal moves. It is 15 bytes (13 characters plus
CRLF): `11363` bytes / `sha256 44e33eed8cfea216761df994c0fb6ecbeae6e2057606453d446d9eb120d70fc3`
becomes `11348` bytes /
`sha256 981b52917e750f4c8b56f50a0ba4a2f32e852fe3835e41affee2d0dec8ee554b`.

Evidence for that claim is static, not compiled: the `plugins.qmltypes` of a
Qt 6.12 install lists only the permission types under `QtCore`, and
`tests/test_c100_qml_tree_integrity.py` models `QtCore` as providing no type
the tree names. There is no compiled run of the patched file in this branch —
the edit is owner-gated and deliberately not applied here. The 11363-byte
baseline above is the carrier's full `Theme.qml` rewrite already on this branch
(899 bytes at trunk); this owner patch removes only line 2 and is not applied.

## Patch 1 — install the QML module (`.github/workflows/classic-qt.yml`)

One package added to the existing install list:

```diff
diff --git a/.github/workflows/classic-qt.yml b/.github/workflows/classic-qt.yml
--- a/.github/workflows/classic-qt.yml
+++ b/.github/workflows/classic-qt.yml
@@ -44,7 +44,7 @@ jobs:
             qml6-module-qtquick qml6-module-qtquick-controls \
             qml6-module-qtquick-layouts qml6-module-qtquick-window \
             qml6-module-qtquick-templates qml6-module-qtqml \
-            qml6-module-qtqml-workerscript
+            qml6-module-qtqml-workerscript qml6-module-qt-labs-settings
 
       - name: Resolve incremental build cache identity
         id: qt-build-cache-key
```

This patch applies byte-exactly (`git apply --check` on this branch's tree).
Note that the cache key hashes the workflow file's own bytes, so this edit
invalidates the restored build tree once, by design; `sources_hash` does not
move.

## Patch 2 — drop the unused import (`prototype/classic/Theme.qml`)

Delete line 2. The file is CRLF, so a hand edit of that one line is the
reliable route; if the fenced block below is extracted with LF endings, apply
it with `git apply --ignore-whitespace` (`--ignore-space-at-eol` is not a git
option; verified: the LF copy fails a plain `git apply --check` and passes
with `--ignore-whitespace`).

```diff
diff --git a/prototype/classic/Theme.qml b/prototype/classic/Theme.qml
--- a/prototype/classic/Theme.qml
+++ b/prototype/classic/Theme.qml
@@ -1,5 +1,4 @@
 import QtQuick
-import QtCore
 import Qt.labs.settings
 
 // Single instance: shared visual constants without timers, services or effects.
```

`Theme.qml` is a protected asset, so **the same commit must also move its pin**
in `tools/protected_asset_guard.py` (from `44e33eed...`, 11363 bytes, to
`981b5291...`, 11348 bytes) — and only the owner may move a protected pin, per
`docs/PIN_WORKFLOW.md`. Until the pin moves, `python
tools/protected_asset_guard.py verify --root .` fails closed on `Theme.qml`,
so the code change and the pin move are one commit and are never split.

## What breaks if only one half is applied

* **Workflow only** (module installed, `import QtCore` kept): `Qt.labs.settings`
  resolves, then the file still dies on `import QtCore` — 6.4.2 has no such
  module — so the root object is never created and `--self-test-overlays` still
  exits 1 after four startup lines. The qt job stays red with the same silent
  symptom.
* **Theme.qml only** (`import QtCore` removed, package not installed): the file
  now passes the Qt version gate and fails one line later, on `Settings { }`,
  because the QML plugin is absent even though `qt6-declarative-dev` is
  installed. Same silent exit 1.
* **Both, without the third leg** (already in this branch): the binary loads on
  6.4.2, but `foundation` would have kept reporting `Settings` and
  `SystemPalette` as tree defects — that false failure was in the integrity
  test's static type table, fixed here (`tests/test_c100_qml_tree_integrity.py`
  now models `Qt.labs.settings` and `QtCore`, and `SystemPalette` as a `QtQuick`
  type), so the three fixes together are what make both jobs honest.

## Verification after applying

```sh
xvfb-run -a ./build/classic/canopy-classic-spike --self-test-overlays   # must exit 0
python3 tools/protected_asset_guard.py verify --root .                  # green only with the pin move
python3 -m unittest tests.test_c100_qml_tree_integrity                  # green either way, at this commit
```

The first command is the one that fails today with no message; the third is
already green on this branch and stays green whether or not the two patches
are applied, because it reads the QML source and never loads Qt.
