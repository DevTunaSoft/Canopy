# ADR-0010: A bounded Plasma/Containment vertical slice is source-contract PASS, native NOT_RUN

Status: prepared, 2026-12-16. Base: `e6ff12b795836a126257467c4dba42cb03f647dd`.
Branch: `feat/cup01-native-containment-slice-20261216`. Trunk:
`integration/canopy-plasma6-20261127` (never `main`).

## Context

`scratch/req_cup01_native_containment_20261216.md` audits CUP-01 at the live
head and returns **FAIL** for installed containment/panel/session integration.
The only installed Plasma package is a `Plasma/Applet` panel launcher; the
2026-12-03 containment attempt was rejected by plasmashell with
`The root item of .../contents/ui/main.qml must be of type ContainmentItem`,
and stock Plasma was restored with
`plugin=org.kde.plasma.folder`. `docs/ARCHITECTURE.md` and
`tests/test_c100_plasmoid_launcher_contract.py` assert that absence today.

The requirement's smallest step names two honest options: retype the applet
package, **or add a second package**. Retyping in place would break
`test_c100_plasmoid_launcher_contract.py`, which pins the launcher applet's
`Plasma/Applet` identity, its `PANEL_LAUNCHER_APPLET` role and its refusal of a
containment type — and that module is outside this task's ownership (one new
test module only). The additive package is therefore the smallest reversible
slice that moves the fact from "rejected as containment" to "type-correct
containment root" without erasing a working launcher baseline.

## Decision

Add a **second, distinct `Plasma/Containment` KPackage** whose root is
`ContainmentItem`, with minimal inert wiring and an explicit stock-Plasma
fallback. Keep the launcher applet, its plugin id, its templates and its CI
shard byte-for-byte unchanged. Prepare the slice at source-contract scope only:
no VM, no build, no install, no config mutation, no native or visual claim.

This ADR records a **prepared vertical slice**, not CUP-01 completion. Root-type
correctness in source text is not a loaded containment.

## Files owned (all new)

| Path | Purpose |
|---|---|
| `tools/native/templates/containment-metadata.json.template` | `KPackageStructure: Plasma/Containment`, `X-Plasma-ContainmentType: Desktop`, distinct plugin id, fallback and non-claim tokens |
| `tools/native/templates/containment-main.qml` | `ContainmentItem` root, `org.kde.plasma.plasmoid` import, inert, no process/shell/poll |
| `tools/native/containment_slice.py` | Pure staging + fail-closed verification; pure fallback-line helper |
| `tests/test_c100_native_containment_slice.py` | The one new test module: positive and negative source-contract controls |
| `docs/decisions/ADR-0010-native-containment-vertical-slice.md` | This evidence/decision record |

No prototype/classic/Main.qml, shell-pack Main.qml, icon registry,
persistence consumer, protected artwork/pins, workflow or existing test module
was touched.

## Status ledger

Statuses use only PASS / FAIL / BLOCKED / NOT_RUN / SYNTHETIC / CI-SCOPED.

| Aspect | Status | Evidence / limit |
|---|---|---|
| `KPackageStructure` is `Plasma/Containment` | PASS — SYNTHETIC | new metadata template; staged JSON checked by `verify_containment_package` |
| Root item is `ContainmentItem`, plasmoid import kept | PASS — SYNTHETIC | new QML template; drift to `PlasmoidItem` is a negative control |
| Fail-closed verification and negative controls | PASS — SYNTHETIC | `test_c100_native_containment_slice.py` rejects root-type and structure drift |
| Launcher applet and its CI shard unchanged | PASS — targeted unit module | `test_c100_plasmoid_launcher_contract.py` run at this head |
| Containment loads in a Plasma 6 guest at exact head | NOT_RUN | no VM: exclusive lease owned by another worker; no native claim |
| One host/compositor, startup, teardown, fallback, original layout at head | NOT_RUN | requires the owner-gated Plasma 6/KWin guest run (req doc steps 2, 4, 5) |
| Native or final visual acceptance | NOT_RUN | source-contract evidence only; no screenshot, no session, no visual verdict |
| CI scope of the new module | CI-SCOPED | Python unit module; says nothing about a real desktop |

## Stock-Plasma fallback

The slice never edits Plasma config and never starts or stops a service. Its
metadata declares `X-Canopy-Fallback: STOCK_PLASMA;org.kde.plasma.folder`, and
its QML header records the exact recovery that cleared the 2026-12-03 failure.
Restoring the stock desktop containment is an explicit operator action:

```
[Containments][1]
plugin=org.kde.plasma.folder
```

`containment_slice.fallback_config_line(1)` emits those two lines, and the test
module reads them back from this ADR so the documented fallback cannot drift
from the code. The existing `install.sh` / `uninstall.sh` snapshot-and-restore
pattern remains the model for a later, owner-gated lifecycle gate; this slice
does not claim it works for the new containment.

## Non-claims

No installed containment, no loaded shell, no KWin session control, no wallpaper
ownership, no applet hosting, no second compositor, no process launch, no
release, no visual acceptance and no native PASS. A source-contract PASS is a
statement about bytes in this tree only.

## Verification

Commands and results are recorded in the report
`C:/Users/X1/canopy-work/report_CDX-IMPL-CUP01_e6ff12b_attempt3_20261216.md`.

## Next gate (owner-gated, not performed here)

Req doc steps 2–5: user-scope `kpackagetool6 --type Plasma/Containment --install`
at the exact head, set `[Containments][1] plugin`, restart
`plasma-plasmashell.service`, require no `must be of type ContainmentItem`
error, prove a hosted panel plus applet and survival across a restart, extend
snapshot/restore to `[Containments][1]`, then run native acceptance at the
exact merged head. Until then this ADR's native column stays NOT_RUN.
