# Settings panel page surface — price spike (2026-12-06)

**SPIKE, NOT MERGED.** Branch `spike/settings-panel-page-20261206` (branch only,
no PR). Base `88ef6674`, the live `origin/integration/canopy-plasma6-20261127`
tip at the start of this work (the local ref still pointed at `d329855d`).
Worktree `C:/Users/X1/scratch/wt-settings-page-spike-20261206`. No VM, no guest
run, no `.github/`, no `DockTile.qml`, no `Main.qml` dock block, no lander.

This document prices the owner's two promises so the choice is a number:

- **(1)** the panel grows a page surface that *shows* the target;
- **(2)** the panel stays as it is and *says* the page opens in System Settings.

## The price list

| Option | QML lines | C++ lines | First open, guest scale | Items per panel | Target visible in the panel |
|---|---|---|---|---|---|
| **(2)** honest sentence, no surface | +10 / −2 in one file | 0 | +0 ms (proved: no new items) | 111 → 111 | **no** — the page is named, not shown |
| **(1a)** page surface as built, read-only status | +329 / −3 in one file | 0 | 67.5 → **~73 ms** (+5–6, bound ~84) `ESTIMATE_NOT_RUN_GUEST` | 111 → **139** (+28) | **yes**: page name, status, provenance, page id |
| **(1b)** 1a + interface / Wi-Fi name | 1a + 60–120 incl. tests | contract + compiled mapping | not measured | +a few | more text, still read-only |
| **(1c)** 1a + editable Network page | not costable | new privileged adapter | not measured | — | yes — a separate project, not a surface change |

**Recommendation.** (1a) is the right *surface* at a real but small price: one
afternoon of QML, +5–6 ms on a 67.5 ms first open, no C++, no second panel. But
(1a) cannot show the Network *page's settings* — only a read-only status
summary — because the shell publishes no page data and has no NetworkManager
client. If the owner's promise is "the panel shows the page's settings", price
(1c) separately and ship (2) now. If the promise is "the panel shows the
target's state instead of only naming it", (1a) is priced and ready to build.

## 1. Where a page surface lives, and the smallest shape

`prototype/classic/SettingsPanel.qml` at the base tip is 1255 lines. The card is
a `Rectangle` (base lines 945–1255) holding, top to bottom:

| Region | Base lines | What it is |
|---|---|---|
| `heading`, `subheading` | 957–979 | title plus one sentence |
| `rowsViewport` (`Flickable`) | 981–1180 | the content rectangle |
| `rowsColumn` + `Repeater` over `keys` | 996–1179 | 8 domain rows, 40 px each |
| `message` | 1182–1211 | one status sentence |
| `systemButton` | 1213–1253 | "Open system Settings" |

**The 9 rows are an index, not a page.** Eight rows come from
`keys = [reduced_motion, network, audio, power, session, shell_pack,
notifications, theme]`; each is one `Rectangle` with a title, one bounded
disclosure sentence and either a value control or a badge. The ninth row is the
action button. There is no per-target model, no navigation state and no content
region: `Repeater` over a fixed string list is the whole model.

The smallest shape that shows *one* target page as content, implemented in the
spike:

1. **One region, shared rectangle.** A `Loader` (`canopySettingsPageSurface`)
   anchors to the same top/left/right/bottom as `rowsViewport`; the index is
   `visible: !pageShown`, so neither shrinks the other.
2. **One inline component.** `Component { id: pageComponent ... }` in the same
   document: header row (back button, page title, module id), a separator, a
   `Repeater` over facts, one note, one target-named action. No second QML
   document, no CMake `QML_FILES` entry, no new context property.
3. **One model, from sources that already exist.** `settingsTarget`
   (`{argv, module, title}`) is already a construction input; `pageDomain()`
   maps `kcm_networkmanagement` → `network`; `pageFacts()` reads the existing
   read-only `canopyHostStatus.view(domain)` and accepts only an *observed*
   reading with bounded `status_label` and `source`. `pageNote()` states the
   ceiling. A module with no mapped domain yields no facts and says so.
4. **One build, kept.** `pageBuilt` latches after the Loader's first
   `onLoaded`; back and close only hide the page, so a reopen does not pay
   again.
5. **One entry rule.** `openPanel()` sets `pageShown = pageTargetExists`, so a
   published page opens as the page; a target-less panel never activates the
   Loader.

The index gains one visible affordance while a page target exists ("Show
Network page"), because a page you cannot return to is not a surface. That
button adds 26 px above the rows, which pushes the eighth row ("Appearance")
below the 540×468 fold — the `Flickable` scrolls, but this is a real visual
delta that visual sign-off must see.

### What the page can honestly show today — and what it cannot

`QuickControlsHostStatusBackend::view()` in `main.cpp` publishes exactly
`domain`, `status`, `status_label`, `source`, `observed`, `availability`,
`detail_kind`, `detail_value`. `detail_*` is contract-restricted to audio volume
(`status_contracts.py:181–182` rejects any other domain's detail). The Python
probe's `NetworkValue` carries `connected`, `interface` and `signal`, but the
interface is **not published** to QML.

So the Network page built here shows: heading `Network`, module
`kcm_networkmanagement`, `Status — Connected`, `Read from — host-status`, and
`Read-only summary. Changes are made in System Settings.` That is the whole
truth available without new plumbing. Joined network names, addresses, Wi-Fi
selection and enable/disable are not in the tree: the only NetworkManager
reference outside docs is a *connectivity recheck plan* in
`canopy_features/quick_controls/native_controls.py`, not a client. The panel's
own header says "no privileged host change is performed", so an editable page
is an owner decision about a new privileged adapter, not a QML task.

## 2. Cost in lines

`git diff HEAD --shortstat` against the base: **1 file changed, 329
insertions(+), 3 deletions(-)**, `prototype/classic/SettingsPanel.qml` only.
0 C++ lines, 0 new files, 0 CMake lines, 0 new context properties, 0 new
signals. 47 of the 329 added lines are comments and 18 are blank: **264 lines
of QML** carry the shape.

| Part | Lines | Reused for a second page? |
|---|---|---|
| page state + functions (`pageShown`, `pageBuilt`, `pageTargetExists`, `pageDomain`, `pageModule`, `pageFacts`, `pageNote`, `showPage`, `hidePage`) | 81 | mostly yes; per page add a `pageDomain` case and its fact mapping (~5–15) |
| Loader + page component (header, facts, note, back, action, focus rings, a11y) | 187 | **yes, once** — this is the surface |
| index return chip | 42 | yes, unchanged |
| integration edits (heading/subheading text, rows visibility, `openPanel`, one button hidden) | 19 | yes |

The marginal cost of the *second* page is therefore small (a `pageDomain` case
plus the facts it can quote); the 187-line surface is the one-time bill, and it
is mostly panel-consistent chrome (focus rings, tab handlers, `Accessible.name`)
rather than page logic.

## 3. The one-panel invariant still holds

- `prototype/classic/main.cpp` is **unmodified** by this spike.
- The SettingsPanel document still has exactly one construction site:
  `component.createWithInitialProperties(...)` inside the `LazyHostPanel`
  factory (`main.cpp:7881` at the base tip). The other call at 7763 belongs to
  QuickControlsOverlay, as before.
- `tests/test_classic_lazy_host_panels.py::LazyPanelSourceContractTests` —
  **6/6 OK** on the spike, including the negative controls that fail if a
  second eager construction site appears or a panel is read before its first
  open.
- The page is a child item tree under the one panel root, not a second panel:
  one `FocusScope` (`canopySettingsPanel`), one overlay registration, one
  `overlayId`.

## 4. First open

### What the guest already measured

From `docs/evidence/classic-startup-postmerge-20261206.md` §1.1 (8 alternating
cycles per panel, 8/8):

| | eager (pre-#1164) | lazy (merged) | paired |
|---|---|---|---|
| Settings, first open | 8.0 ms | **67.5 ms** | +62.5 ms, 8/8 |
| Settings, reopen (existing panel) | 0.0 ms | 1.5 ms | +1.5 ms, 5/8 |

Construction at first open = first open − reopen = **66.0 ms**. The **118 ms**
figure in circulation is **Quick Controls'** first open, not Settings'; the
Settings panel's first open is 67.5 ms. Any costing that adds to 118 ms is
adding to the wrong panel.

### What the surface adds, measured

No VM was allowed, so this is measured on the host as a synthetic paired probe
(`probe_main.cpp` + `run_paired.py`, Qt 6.12 offscreen, Windows, source QML
compiled per fresh engine). Absolute values are not the guest's cached build;
only the paired deltas are read. Four arms, adjacent runs, alternating order, 9
invocations × 5 runs per arm:

| arm | document | target | median create | median open | median reopen | items |
|---|---|---|---|---|---|---|
| A | base | page | 72.88 | 2.54 | 1.56 | 111 |
| B | spike | page | 74.48 | **7.90** | 1.96 | **139** |
| C | spike | none | 60.75 | 2.06 | 1.32 | 116 |
| D | base | none | 57.96 | 1.97 | 1.26 | 111 |

Paired medians, three independent 9-invocation batches (all retained:
`batch1.log`, `batch2.log`, `batch3.log`; batch 1 predates the stub's row-title
map, batch 2 predates the `pageBuilt` latch, batch 3 is the measured artifact):

| pair | open delta | reopen delta | create delta |
|---|---|---|---|
| B − A (page target) | **+5.11 (9/9)** [batch 3]; **+5.67 (9/9)** [batch 2], **+5.91 (9/9)** [batch 1] | +0.07 (3/9) | +0.30 (4/9); earlier +4.97 (3/9), −2.58 (6/9) |
| C − D (no target) | +0.10 (3/9) | +0.15 (4/9) | −1.15 (5/9) |

Readings:

- **Page build is real and reproducible:** 27/27 paired invocations positive,
  +5.1 to +5.9 ms. That is the Loader's one-time creation of 28 items.
- **Construction is unchanged within noise.** The added source does not move
  create time (sign counts 4/9, 3/9, 6/9 across batches).
- **A target-less panel pays nothing:** no open delta, no reopen delta; its only
  structural change is the invisible return chip (+5 items, 111 → 116).
- **Reopen does not rebuild the page:** +0.07 ms.

### The number to decide with

Settings first open today is 67.5 ms, of which 66.0 ms is construction and
1.5 ms attach. The surface adds one Loader build of 28 items. In this probe the
whole panel constructs in ~58–75 ms — the same order as the guest's 66.0 ms —
and the page build is +5–6 ms, so:

**67.5 → ~73 ms first open (+5–6 ms), `ESTIMATE_NOT_RUN_GUEST`.** If instead
the 28 added items cost linearly against the panel's 111 (they do not appear
to), the bound is +25 % of 66.0 ≈ +16.5 ms, i.e. ~84 ms. Reopen and target-less
opens are unchanged. The panel's total first-open bill remains under the
Quick Controls panel's 118 ms in every reading.

## 5. Option (2), priced and quoted

The panel already has the page's name (`settingsPageLabel()` → `Network`) and
the executor (`openSystemSettings()` → `kcm_networkmanagement`). Option (2) is
two strings, no surface, no new item:

> **Network opens in the System Settings app**

as the card's second line (replacing "Preferences are saved locally; unavailable
settings stay disabled" when a page target exists), and the bottom button
becomes:

> **Open Network in System Settings**

Cost: **10 insertions / 2 deletions in `SettingsPanel.qml`** (6 and 2 of them
non-comment), 0 C++, 0 new items (111 → 111), 0 new AT-SPI nodes, 0 ms open
delta. Rendered artifact: `option2-view.png`.

What (2) cannot do that (1a) can: it cannot show whether the host is connected,
or which source produced the fact, without leaving the panel. What (1a) cannot
do that (2) also cannot do: change anything on the page. Both end in the same
system process for any real change.

## 6. Shape verdict

- The **surface shape is right**: an in-document `Loader` in the index's own
  rectangle, one model built only from already-published read-only data, one
  latch so only the first open pays. No second document, no second panel, no
  C++.
- The **promise in (1) is wrong as stated**. "The panel shows the target" is
  honest only as "the panel shows a read-only status page". Showing the KCM's
  settings needs published page data, and editing them needs a NetworkManager
  client the tree does not have; the panel's declared contract forbids
  privileged host changes. A priced "no" for (1c) in this architecture.
- **Cheapest honest step now:** (2) — 10 lines, no pins outside the two string
  digests, immediate. Add (1a) when the owner wants the status in-window and
  accepts a visual sign-off for the page card and the index chip.

## 7. Red pins: expected, and not touched

Four tests fail on the spike, all on `SettingsPanel.qml` digests and only on
digests. Pins were **not** refreshed in the spike, per the task's rule.

| Test | Pin (expected) | Computed on the spike |
|---|---|---|
| `test_classic_status_a11y::test_visual_inputs_are_byte_frozen` | `4d9b70c0…` | `376898612f98…` |
| `test_c100_pin_roster::test_recorded_rendered_halves_recompute_from_the_files` | `4ca07a75…` | `341dfdfb1413…` |
| `test_c100_settings_launch_wiring::test_rendered_visual_half_is_unchanged` | `4ca07a75…` | `341dfdfb1413…` |
| `test_nd041_native_settings_controls_wiring::test_rendered_halves_are_byte_identical_to_base_tip` | `4ca07a75…` | `341dfdfb1413…` |

Everything else that names this panel passes on the spike: lazy host panels
6/6, settings keyboard 33/33, settings reachability 29 (2 skipped), settings
target binding 18/18, settings launch targets 52/52, settings targets 42/42,
overlay focus 24/24, overlay arbitration 32 (2 skipped), overlay event coverage
24/24, overlay order source 20/20, state reachability wiring 16/16, power
vocabulary 22/22, quick-controls row semantics 15/15, pin audit 31/31.

Base-panel blob SHA-256 `68671902…`, spike blob SHA-256 `1167977b…`.

## 8. What was not run, and must not be read as passed

- **AT-SPI on the guest: `NOT_RUN`.** No VM. `target_visible_in_panel` therefore
  stays **unmeasured** in this spike; the page has 7 new `Accessible.name`
  nodes (page title, module id, one composed fact row, note, back, action,
  chip) plus the heading's name made dynamic, and the screenshot proves the
  text is painted — it does not prove what AT-SPI exposes.
- **Compiled guest build: `NOT_RUN`.** Timing is `SYNTHETIC_OFFSCREEN_HOST`.
- **Full Python suite: `NOT_RUN`.** Only the settings/overlay/pin modules that
  name this panel were run.
- **Visual acceptance: not claimed.** The page card, the index chip and the
  hidden bottom button are visible changes and need owner visual sign-off.

## 9. Reproduce

```bash
# probe (host, offscreen)
cmake -S docs/evidence/settings-panel-page-spike-20261206 -B <build> -G Ninja \
      -DCMAKE_PREFIX_PATH=C:/msys64/ucrt64   # using probe_CMakeLists.txt as CMakeLists.txt
python run_paired.py 9 5

# one screenshot
QT_QPA_PLATFORM=offscreen ./settings_page_probe --qml <worktree>/prototype/classic/SettingsPanel.qml \
      --target page --runs 2 --grab page.png
```

The probe stubs the preference store (every row unavailable, as on a host with
no store), the host-status backend (one observed `network` reading), the argv
launcher and the announcer. `--target none|home|page` chooses the published
map; `--hide-page` steps back to the index before grabbing.

Artifacts (`sha256sum`):

| File | SHA-256 |
|---|---|
| `page-target-view.png` | `8d6b5eebcfac258e83361d3e60fa3801f35d7c920e493b20e76e971f2210a61f` |
| `index-with-target-view.png` | `b34ea2b5ce0a6b63bba6b85f683f54a37e9e91d88fb174afb3df2f8f347c1b01` |
| `option2-view.png` | `8c08c800618ea3085b8de2f0f59d32f89e3e395ebe314ad2d3aee14a04bd9726` |
| `paired.json` | `69294c5d88ae63cd68e17959cc8b9884b4eb9208b4651b54290194dc97f1d069` |
| `probe_main.cpp` | `ddc0be092301cdb3b0ce4b304999a43210e56e49532cc734114e208b1ddd4253` |
| `probe_CMakeLists.txt` | `ba06598218ece217d175f7d7620db945e7578d27fbf4f61b4619913462421554` |
| `run_paired.py` | `16a342c5ee0ee7232e7151bcc57a47e65e10aed7e1eb2484811463d823756e9c` |
| `batch1.log` | `217e10e56a3e661d5a94ce52dadc7eefa7ce1a9b3a5d26c045307b6acbb968e5` |
| `batch2.log` | `78951c837f83f76c439a7fcd7531b712ffd28ae7121374c859ebcb9e842e4e39` |
| `batch3.log` | `d268da7c7276bc2aed22398b9bc608fb98262aa40ae1b4563d2e00365bd9bced` |
