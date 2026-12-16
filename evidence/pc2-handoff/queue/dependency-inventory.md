# Dependency inventory — Ubuntu 26.04 LTS (`resolute`) / Kubuntu 26.04 native Plasma 6 guest

**Retrieval date:** 2026-12-14 (PST). All versions and license statements below were retrieved on that date.
**Repository evidence:** `C:/Users/X2/CDX-src` @ `6cd4f264cd82fce4232f619fb40d2d73a3d504da` (confirmed with read-only `git rev-parse HEAD`).
**Required context docs read:** `docs/CI_DEPENDENCY_MANIFEST.md` and `docs/BETA_READINESS_20261214.md`. Both state that no authoritative KF6/Plasma 6 package/version/license inventory exists in the repo and that CI does not install or compile against KF6/Plasma 6. This file is the external, citable inventory they call for; it changes none of those claims about the tree.

## 0. Scope, method, status key

- **Target:** Ubuntu 26.04 LTS / Kubuntu 26.04. Canonical codename is `resolute` ("Resolute Raccoon"), released 2026-04-23, per the official release notes [S1].
- **Method:** authoritative pages (`packages.ubuntu.com`, Launchpad, `ubuntu.com`/`documentation.ubuntu.com`, upstream license pages) retrieved with the web-search tool, which returned the actual page content. Direct `curl` and the real-browser tool both failed in this environment (curl timeouts; browser harness `ModuleNotFoundError: No module named 'cdp_use'`), so no page was fetched interactively. Secondary mirrors (ubuntu.pkgs.org, ubuntuupdates.org) are used only as corroboration and are labelled as such.
- **No version below is invented.** Where a value could not be confirmed against an authoritative page it is written `UNRESOLVED`.
- **Status key:** `REQUIRED` (hard CMake configure/build need), `CI-GATE` (needed for a specific CI gate but not for the product compile), `OPTIONAL` (QUIET/fail-closed fallback), `RUNTIME-ONLY` (desktop/compositor environment, no CMake dependency), `NOT-USED-BY-BUILD` (no reference in any CMakeLists or CI script).

## 1. What this repo actually requires from CMake / CI

Evidence: `prototype/classic/CMakeLists.txt` at the pin, all three `find_package` sites in every `CMakeLists.txt` in the tree, `tools/ci/run_qt_tests.sh`, `.github/workflows/classic-qt.yml`, `.github/workflows/rust.yml`. A tree-wide search of every `CMakeLists.txt` found only `Qt6`, `PkgConfig` and `Threads` — **no `find_package(KF6)`, `find_package(Plasma)`, ECM or KF6 CMake target anywhere.**

| Requirement | Repo evidence | Classification |
|---|---|---|
| CMake >= 3.21 | `cmake_minimum_required(VERSION 3.21)`; both CI configure steps call `cmake -G Ninja` | `REQUIRED` |
| C++17 compiler (`g++`) | `project(... LANGUAGES CXX)`, `CMAKE_CXX_STANDARD 17` | `REQUIRED` |
| Qt6 >= 6.4, components `Quick` + `QuickControls2` | `find_package(Qt6 6.4 REQUIRED COMPONENTS Quick QuickControls2)` | `REQUIRED` |
| `cargo` on `PATH` | `find_program(CANOPY_CARGO_EXECUTABLE cargo REQUIRED)` inside `if(CANOPY_RUST_LAUNCH)`; option defaults **ON** (`option(CANOPY_RUST_LAUNCH ... ON)`). `-DCANOPY_RUST_LAUNCH=OFF` removes the need entirely. | `REQUIRED` for the default build; optional when explicitly disabled |
| Qt6 `Test` component | `find_package(Qt6 6.4 QUIET COMPONENTS Test)` — optional to CMake, but `tools/ci/run_qt_tests.sh --require-toolchain` fails the `qt-evidence` job when `Qt6Test_DIR` is absent | `OPTIONAL` for the product; `CI-GATE` for tests |
| Threads / libc (`gcc_s util rt m dl c`) | `find_package(Threads REQUIRED)` and `INTERFACE_LINK_LIBRARIES` in the Rust-ON block | `REQUIRED` (system, comes with GCC/glibc) |
| Qt6 `DBus` | `find_package(Qt6 6.4 QUIET COMPONENTS DBus)`; comment states a fail-closed stub is compiled when absent | `OPTIONAL` |
| `gio-unix-2.0` dev headers (GIO / GLib) | `find_package(PkgConfig QUIET)` + `pkg_check_modules(GIO_UNIX QUIET ...)`; absence compiles a disabled-launch fallback. The CI fixture steps grep `CANOPY_GIO_ENABLED` and require a real GIO launch. | `OPTIONAL` for compile; `CI-GATE` for the GIO fixtures |
| Qt Svg (`libqt6svg6`, `qt6-svg-dev`) | Installed by `classic-qt.yml`; **not** a `find_package` in CMakeLists | `OPTIONAL` / runtime asset support |
| Xvfb, ccache, pkg-config, Python 3 | CI only: `xvfb-run` for headless runtime, ccache launcher, `pkg-config --exists Qt6Core` toolchain probe, Python for test harnesses | `CI-GATE` / convenience |
| **KF6 (`libkf6coreaddons-dev` etc.) and Plasma 6** | No reference in any `CMakeLists.txt` or `tools/ci` script. `CANOPY_HERMES_AUTHORITY.md` and `docs/PLASMA6_PIVOT.md` declare them as the target desktop stack, not a build dependency. | `RUNTIME-ONLY` / `NOT-USED-BY-BUILD` |

## 2. Candidate versions — required toolchain (Ubuntu 26.04 / `resolute`)

Retrieved 2026-12-14. `universe` is enabled on the Kubuntu/Ubuntu desktop image; packages in `main` are noted.

| Package | Repo role | Ubuntu 26.04 candidate | Authoritative source URL | License identifier (SPDX) | License source |
|---|---|---|---|---|---|
| `cmake` | `REQUIRED` (>= 3.21) | **4.2.3-2ubuntu2** (main) | https://packages.ubuntu.com/resolute/cmake ; https://packages.ubuntu.com/resolute/amd64/cmake | BSD-3-Clause | https://cmake.org/licensing/ |
| `cmake-data` | pulled in by cmake | **4.2.3-2ubuntu2** (main) | https://ubuntu.pkgs.org/26.04/ubuntu-main-amd64/cmake-data_4.2.3-2ubuntu2_all.deb.html (corroborating) | BSD-3-Clause | https://cmake.org/licensing/ |
| `ninja-build` | `REQUIRED` generator (`-G Ninja`) | **1.13.2-1** (universe) | https://packages.ubuntu.com/search?keywords=ninja-build (resolute row); https://packages.ubuntu.com/resolute/ninja-build | Apache-2.0 | https://github.com/ninja-build/ninja/blob/master/COPYING |
| `g++` (C++17 compiler) | `REQUIRED` | **4:15.2.0-5ubuntu1** (main, from `gcc-defaults` 1.230ubuntu1) → GCC 15.2.0 | https://packages.ubuntu.com/resolute/g++ | GPL-3.0-or-later (compiler); runtime libs GPL-3.0-or-later WITH GCC-exception-3.1 | https://gcc.gnu.org/ ; https://www.gnu.org/licenses/gcc-exception-3.1.en.html ; https://spdx.org/licenses/preview/GPL-3.0-with-GCC-exception |
| `gcc` | pulled in by build-essential | **4:15.2.0-5ubuntu1** (main) | https://packages.ubuntu.com/resolute/gcc ; https://www.ubuntuupdates.org/package/core/resolute/main/base/gcc (corroborating) | GPL-3.0-or-later | as above |
| `g++-16` (optional alternate compiler) | not selected by repo | **16-20260322-1ubuntu1** (universe, dated snapshot) | https://packages.ubuntu.com/g++-16 (resolute row) | GPL-3.0-or-later | as above |
| `cargo` | `REQUIRED` (default Rust-ON build) | **1.93.1ubuntu1** (main, from `rust-defaults` 1.93.1ubuntu1) | https://launchpad.net/ubuntu/resolute/amd64/cargo ; https://launchpad.net/ubuntu/resolute/+source/rust-defaults | MIT OR Apache-2.0 | https://rust-lang.org/policies/licenses/ ; https://github.com/rust-lang/rust |
| `rustc` | paired with cargo | **1.93.1ubuntu1** (main) | https://packages.ubuntu.com/search?keywords=rustc (resolute row) | MIT OR Apache-2.0 | as above |
| `rustc-1.97` / `cargo-1.97` (archive backport) | not selected by repo | **1.97.1+dfsg~26.04-0ubuntu1~26.04.1** (universe/security); Ubuntu for Developers lists 1.93 as the 26.04 default | https://packages.ubuntu.com/search?keywords=rustc ; https://packages.ubuntu.com/resolute/cargo-1.97 ; https://documentation.ubuntu.com/ubuntu-for-developers/reference/availability/rust | MIT OR Apache-2.0 | as above |
| `build-essential` | convenience super-set of compiler/tools | **12.12ubuntu2.26.04.2** (main/security; `12.12ubuntu2` on ports arches) | https://packages.ubuntu.com/resolute/build-essential | metapackage (no license of its own) | — |

**Toolchain conflict to resolve before compiling:** `rust/rust-toolchain.toml` pins `channel = "1.100.1"` with `clippy`/`rustfmt`, and `.github/workflows/rust.yml` refuses to build unless `rustc --version` equals that pin. No Rust 1.100.1 candidate exists in the verified Ubuntu 26.04 archive (verified maxima: default 1.93.1, backport 1.97.1). On the guest, apt `cargo` ignores `rust-toolchain.toml`, so a CMake build with apt cargo uses 1.93.1; the separate Rust CI lane needs a rustup-installed 1.100.1. Status for the repo-pinned toolchain from Ubuntu packages: **UNRESOLVED**.

## 3. Qt 6 (Ubuntu 26.04 candidates)

| Package | Repo role | Ubuntu 26.04 candidate | Authoritative source URL | License identifier (SPDX) | License source |
|---|---|---|---|---|---|
| `qt6-base-dev` | `REQUIRED` (provides Qt6Core/Quick/DBus/Test CMake packages) | **6.10.2+dfsg-7** (universe) | https://packages.ubuntu.com/resolute/qt6-base-dev | LGPL-3.0-only / GPL-2.0-only / GPL-3.0-only (open-source options; commercial licence also available; some modules GPL-only) | https://doc.qt.io/qt-6/licensing.html ; https://www.qt.io/development/open-source-lgpl-obligations |
| `qt6-declarative-dev` | `REQUIRED` (Quick + QuickControls2 headers/CMake targets) | **6.10.2+dfsg-3** (universe) | https://packages.ubuntu.com/resolute/qt6-declarative-dev ; https://launchpad.net/ubuntu/resolute/+package/qt6-declarative-dev | as above | as above |
| `qml6-module-qtquick-controls` | runtime QML module used by QML files | **6.10.2+dfsg-3** (universe) | https://packages.ubuntu.com/resolute/qt6-declarative-dev (dependency list) ; https://launchpad.net/ubuntu/+source/qt6-declarative | as above | as above |
| `libqt6quickcontrols2-6` | matching Quick Controls 2 library | **6.10.2+dfsg-3** (universe) | https://packages.ubuntu.com/resolute/qt6-declarative-dev (dependency list) | as above | as above |
| `qt6-svg-dev` / `libqt6svg6` | `OPTIONAL` (SVG assets; CI installs `libqt6svg6`) | `qt6-svg-dev` **6.10.2-2** (universe). `libqt6svg6` binary version not separately fetched: **UNRESOLVED** (same `qt6-svg` 6.10.2-2 source) | https://packages.ubuntu.com/search?keywords=qt6-svg-dev (resolute row) ; https://launchpad.net/ubuntu/resolute/+package/qt6-svg-dev | as above | as above |
| `qt6-base-dev-tools`, `qt6-declarative-dev-tools`, QML module set | `OPTIONAL`/CI convenience | **6.10.2+dfsg-7** (base tools) and **6.10.2+dfsg-3** (declarative tools/modules) | https://packages.ubuntu.com/resolute/qt6-base-dev-tools ; https://packages.ubuntu.com/resolute/qt6-declarative-dev | as above | as above |

**Naming note:** there is no Ubuntu binary package literally named `qt6-quickcontrols2` (that is an Arch/Fedora name). On Ubuntu the Quick Controls 2 CMake target comes from `qt6-declarative-dev`, the QML runtime module is `qml6-module-qtquick-controls`, and the shared library is `libqt6quickcontrols2-6` — all from source `qt6-declarative` 6.10.2+dfsg-3 [S6]. The task's `qt6-quickcontrols2` requirement is satisfied by that mapping, not by a same-named package.

## 4. KF6 packages (Ubuntu 26.04 candidates) — present in the distro, unused by this build

| Package | Ubuntu 26.04 candidate | Authoritative source URL | License identifier (SPDX) | License source |
|---|---|---|---|---|
| `libkf6coreaddons-dev` | **6.24.0-0ubuntu1** (universe; `resolute-updates` **6.24.0-0ubuntu1.1**) | https://packages.ubuntu.com/search?keywords=libkf6coreaddons-dev (resolute row) ; https://packages.ubuntu.com/resolute/libkf6coreaddons6 | LGPL-2.1-only OR LGPL-3.0-only OR LicenseRef-KDE-Accepted-LGPL (KDE Framework library policy; compatibility alternatives LGPL-2.1-or-later / BSD-2-Clause / MIT) | https://community.kde.org/Policies/Licensing_Policy |
| `libkf6config-dev`, `libkf6i18n-dev`, `libkf6widgetsaddons-dev`, `libkf6windowsystem-dev`, `libkf6xmlgui-dev`, `libkf6coreaddons6`, `libkf6configcore6`, `libkf6i18n6` | **UNRESOLVED** — individual candidate versions were not fetched from an authoritative page. (Runtime packages are present: e.g. `plasma-workspace` depends on `libkf6configcore6 >= 6.16.0`, `libkf6windowsystem6 >= 6.19.0`.) | https://packages.ubuntu.com/resolute/plasma-workspace (dependency list) | same KDE policy as above | https://community.kde.org/Policies/Licensing_Policy |

The repo's `docs/CI_DEPENDENCY_MANIFEST.md` and `docs/BETA_READINESS_20261214.md` correctly describe KF6 as unresolved *in the repository*; the table above resolves the one package explicitly named in the task (`libkf6coreaddons-dev`) from the distribution and leaves the rest explicitly unresolved rather than guessing. **No KF6 package is needed to configure or compile `prototype/classic` at this pin.**

## 5. Plasma 6 components (Ubuntu 26.04 candidates) — runtime, not build dependencies

| Package | Ubuntu 26.04 candidate | Authoritative source URL | License identifier (SPDX) | License source |
|---|---|---|---|---|
| `plasma-workspace` (provides `plasmashell`, session) | **4:6.6.4-0ubuntu2** (universe); `resolute-updates` pocket exists. The `6.6.7` value in guest evidence corresponds to the Kubuntu PPA backport `4:6.6.7-0ubuntu0.1~ubuntu26.04~ppa1`, **not** the default archive candidate. | https://packages.ubuntu.com/resolute/plasma-workspace ; https://launchpad.net/ubuntu/resolute/+package/plasma-workspace | Mixed: GPL-2.0-or-later; LGPL-2.1-only OR LGPL-3.0-only OR LicenseRef-KDE-Accepted-LGPL; LGPL-2.1-or-later; LGPL-2.0-or-later; BSD-2-Clause/3-Clause; MIT; CC0-1.0 | https://lxr.kde.org/source/plasma/plasma-workspace/LICENSES/ ; https://community.kde.org/Policies/Licensing_Policy |
| `kwin-x11` / `kwin-wayland` / `libkwin6` / `kwin-dev` | **4:6.6.4-0ubuntu1** (universe) | https://packages.ubuntu.com/resolute/kwin-x11 ; https://packages.ubuntu.com/resolute/kwin-wayland ; https://packages.ubuntu.com/resolute/devel/kwin-dev | mixed KDE/GPL/LGPL as above | as above |
| `plasmashell` as a standalone binary package | **UNRESOLVED** — `plasmashell` is shipped inside `plasma-workspace`; no standalone candidate version was verified | https://packages.ubuntu.com/resolute/plasma-workspace | as above | as above |

The repo's historical guest notes (Plasma/KWin 6.6.4 / 6.6.7) are consistent with the archive candidate 6.6.4, but those notes are runtime observations, not provenance; the URLs in this section are the provenance.

## 6. GIO / libglib2.0 (Ubuntu 26.04 candidate)

| Package | Repo role | Ubuntu 26.04 candidate | Authoritative source URL | License identifier (SPDX) | License source |
|---|---|---|---|---|---|
| `libglib2.0-dev` (provides `gio-unix-2.0.pc`) | `OPTIONAL` at compile; `CI-GATE` for GIO fixtures | **2.88.0-1ubuntu0.1** (main/security+updates; release base **2.88.0-1**) | https://packages.ubuntu.com/resolute/libglib2.0-dev ; https://launchpad.net/ubuntu/+source/glib2.0/2.88.0-1ubuntu0.1 | LGPL-2.1-or-later | https://docs.gtk.org/glib/ ; https://gitlab.gnome.org/GNOME/glib |

This matches the historical Linux-guest `GIO_UNIX=2.88.0` observation recorded in `docs/CI_DEPENDENCY_MANIFEST.md`, but here it is tied to the distribution source package rather than to a runtime probe.

## 7. Additional CI/runtime candidates

| Package | Candidate | Source URL | Notes |
|---|---|---|---|
| `xvfb` | **2:21.1.22-1ubuntu1** (universe); `resolute-updates` **2:21.1.22-1ubuntu1.2**; Launchpad lists release amd64 **2:21.1.18-1ubuntu1** — pocket-dependent, use `apt-cache policy` on the guest | https://packages.ubuntu.com/resolute/xvfb ; https://launchpad.net/ubuntu/resolute/+package/xvfb | `CI-GATE`; license not fetched — **UNRESOLVED** |
| `pkg-config`, `python3`, `ccache` | **UNRESOLVED** — not individually fetched from an authoritative page | — | `CI-GATE`/convenience; no source-file dependency |

## 8. First-party license note

`docs/CI_DEPENDENCY_MANIFEST.md` records that the repo's own package template declares `GPL-2.0-or-later` for `org.kde.plasma.canopyclassic`. That is a first-party metadata string, not a third-party dependency license, and no repo file was modified here.

## 9. Top uncertainties (carry forward into the guest build)

1. **Rust pin mismatch.** `rust-toolchain.toml` pins 1.100.1; the verified Ubuntu 26.04 archive offers 1.93.1 (default) and 1.97.1 (backport). No apt candidate satisfies the pin — decide whether the guest uses rustup 1.100.1 or builds with apt cargo 1.93.1 and treats the Rust CI lane as out of scope.
2. **Incomplete KF6 dev-package inventory.** Only `libkf6coreaddons-dev` 6.24.0-0ubuntu1 was resolved authoritatively; the remaining `libkf6*-dev` versions are `UNRESOLVED`. They are not build inputs at this pin, so this does not block a Classic compile, but it does block a complete KF6 license inventory.
3. **Pocket/mirror drift and partial fetch.** `resolute` vs `resolute-updates`/`security` show different candidates (KF6 coreaddons .1, GLib .1, Xvfb .2, build-essential .26.04.2). This document records both where seen; the exact guest candidate must be re-read with `apt-cache policy` after that guest's own `apt-get update`. Direct page fetch was unavailable here, so every version came from search-rendered authoritative pages rather than an interactive browser session.

**Bottom line:** the Classic product build needs CMake 4.2.3, g++ 15.2.0, Qt 6.10.2 (base+declarative), Ninja 1.13.2 and — with the default option — cargo 1.93.1, all resolvable from Ubuntu 26.04 `resolute`. Qt6 Test, DBus, GIO/GLib, Svg, Xvfb and ccache are optional or CI-only. KF6 and Plasma 6 are present in the distribution (KF6 coreaddons 6.24.0, Plasma/ KWin 6.6.4) but are **not** CMake build dependencies of this repo.

## Sources

- [S1] Ubuntu 26.04 LTS release notes — https://documentation.ubuntu.com/release-notes/26.04/
- [S2] Ubuntu for Developers — Available Rust versions — https://documentation.ubuntu.com/ubuntu-for-developers/reference/availability/rust
- [S3] KDE Community — Policies/Licensing Policy — https://community.kde.org/Policies/Licensing_Policy
- [S4] KDE `plasma-workspace` LICENSES/ — https://lxr.kde.org/source/plasma/plasma-workspace/LICENSES/
- [S5] Qt 6 Licensing — https://doc.qt.io/qt-6/licensing.html ; Qt LGPL/GPL obligations — https://www.qt.io/development/open-source-lgpl-obligations
- [S6] Launchpad source package `qt6-declarative` (Quick Controls 2 binary mapping) — https://launchpad.net/ubuntu/+source/qt6-declarative
- [S7] CMake licensing — https://cmake.org/licensing/
- [S8] GCC license pages — https://gcc.gnu.org/ ; https://www.gnu.org/licenses/gcc-exception-3.1.en.html ; https://spdx.org/licenses/preview/GPL-3.0-with-GCC-exception
- [S9] Rust licenses — https://rust-lang.org/policies/licenses/ ; https://github.com/rust-lang/rust
- [S10] Ninja COPYING — https://github.com/ninja-build/ninja/blob/master/COPYING
- [S11] GLib license — https://docs.gtk.org/glib/
- [S12] Ubuntu package pages for `resolute`: https://packages.ubuntu.com/resolute/qt6-base-dev , https://packages.ubuntu.com/resolute/qt6-declarative-dev , https://packages.ubuntu.com/resolute/cmake , https://packages.ubuntu.com/resolute/ninja-build , https://packages.ubuntu.com/resolute/g++ , https://packages.ubuntu.com/resolute/gcc , https://packages.ubuntu.com/resolute/libglib2.0-dev , https://packages.ubuntu.com/resolute/libkf6coreaddons6 , https://packages.ubuntu.com/resolute/plasma-workspace , https://packages.ubuntu.com/resolute/kwin-x11 , https://packages.ubuntu.com/resolute/build-essential
- [S13] Launchpad `resolute` package/source pages: https://launchpad.net/ubuntu/resolute/+package/qt6-declarative-dev , https://launchpad.net/ubuntu/resolute/amd64/cargo , https://launchpad.net/ubuntu/resolute/+source/rust-defaults , https://launchpad.net/ubuntu/resolute/+package/xvfb , https://launchpad.net/ubuntu/+source/glib2.0/2.88.0-1ubuntu0.1
