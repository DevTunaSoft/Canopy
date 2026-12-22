cmake_minimum_required(VERSION 3.21)
project(canopy_classic_spike VERSION 0.1 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
find_package(Qt6 6.4 REQUIRED COMPONENTS Quick QuickControls2)
find_package(Qt6 6.4 QUIET COMPONENTS Test)
find_package(PkgConfig QUIET)
if(PkgConfig_FOUND)
    pkg_check_modules(GIO_UNIX QUIET IMPORTED_TARGET gio-unix-2.0)
endif()
qt_standard_project_setup()
qt_add_executable(canopy-classic-spike main.cpp LauncherModel.cpp LauncherModel.h WindowActivationState.cpp WindowActivationState.h RoundedDockIconProvider.cpp RoundedDockIconProvider.h SystemAppLauncher.cpp SystemAppLauncher.h LaunchOutcome.h SafeUriOpen.cpp SafeUriOpen.h DockActivation.cpp DockActivation.h)
qt_add_qml_module(canopy-classic-spike
    URI Canopy.Classic
    VERSION 1.0
    QML_FILES Main.qml Theme.qml ClockLabel.qml LauncherOverlay.qml DockTile.qml PreviewWindow.qml Wallpaper.qml FolderTile.qml ShellMenuBar.qml ShellMenuPopupSet.qml WindowActivationIndicators.qml QuickControlsOverlay.qml NotificationCenter.qml SettingsPanel.qml
    SOURCES FileModel.cpp FileModel.h
            NotificationBackend.cpp NotificationBackend.h
            LauncherBackend.cpp LauncherBackend.h
)
# Classic notification stream: Qt DBus only (no Widgets, no shell, no process).
# Qt6DBus is optional at configure time; without it NotificationBackend still
# compiles and reports the honest unavailable state instead of failing the build.
# The module is optional and QUIET on purpose. The CI image installs
# qt6-base-dev, which ships the Qt6DBus CMake package, and the compiled binary
# already loads libQt6DBus.so.6 through Qt6::Gui. A build without the dev
# module (or a platform where QtDBus is not built) must compile the fail-closed
# stub instead of failing to link, so nothing here is REQUIRED and no CI step
# installs a package it did not install before.
find_package(Qt6 6.4 QUIET COMPONENTS DBus)
if(Qt6DBus_FOUND)
    target_compile_definitions(canopy-classic-spike PRIVATE CANOPY_HAVE_QTDBUS=1)
    target_link_libraries(canopy-classic-spike PRIVATE Qt6::DBus)
    message(STATUS "Qt6 DBus present: notification transport compiled (binding is contract-gated)")
else()
    message(STATUS "Qt6 DBus absent: notification stream reports unavailable")
endif()
qt_add_resources(canopy-classic-spike "canopy-original-art"
    PREFIX "/Canopy/Classic"
    FILES assets/approved/manifest.json
          assets/approved/wallpaper/Canopy_Classic_Master_Wallpaper_1920x1080.png
          assets/owner_icons_20261126/manifest.json
          assets/wallpapers/blue-current.svg
          assets/ui/folder-blue.svg
          assets/brand/penguin-launcher.svg
          assets/icons/files.svg assets/icons/browser.svg
          assets/icons/photos.svg assets/icons/settings.svg
          assets/icons/terminal.svg assets/icons/trash.svg
          assets/icons/browser-installed.png
)
# Ordered file-manager backend probe. Qt Core only: no GIO, no shell and no
# process while probing. Compiled into the host target (not the QML module) so
# main.cpp can expose it as the canopyFileManagerBackend context property.
target_sources(canopy-classic-spike PRIVATE
    FileManagerBackend.cpp
    FileManagerBackend.h
)
# Ordered terminal backend probe. Same shape as the file-manager probe and the
# same Qt Core-only contract: no GIO, no shell, no process while probing. It is
# the fallback for the Terminal dock intent when no desktop entry resolves, and
# it is compiled into the host target so main.cpp can own it directly.
target_sources(canopy-classic-spike PRIVATE
    TerminalBackend.cpp
    TerminalBackend.h
    LaunchObservation.cpp
    LaunchObservation.h
)
# Opt-in native host-event source: compiled observer of real platform/GIO/GDBus
# signals. It is wired only by --native-host-events; no QML/asset input changes.
target_sources(canopy-classic-spike PRIVATE
    NativeHostEventSource.cpp
    NativeHostEventSource.h
    NativeHostEventContract.h
)
if(TARGET PkgConfig::GIO_UNIX)
    target_compile_definitions(canopy-classic-spike PRIVATE CANOPY_HAVE_GIO=1)
    target_link_libraries(canopy-classic-spike PRIVATE Qt6::Quick Qt6::QuickControls2 PkgConfig::GIO_UNIX)
    message(STATUS "gio-unix-2.0 dev package present: CANOPY_HAVE_GIO=1 (native app launching compiled)")
else()
    message(STATUS "gio-unix-2.0 dev package absent: native app launching compiles as a disabled fallback")
    target_link_libraries(canopy-classic-spike PRIVATE Qt6::Quick Qt6::QuickControls2)
endif()
# The launch-refusal boundary: the sheet the decision is computed from, and the
# call into rust/canopy-launch's plan entry. Its OFF-build fold
# (SystemAppLauncherRefusalMirror.cpp) is added below only when the option is
# OFF, so the shipped target compiles one owner of the rule.
target_sources(canopy-classic-spike PRIVATE
    DockLaunchRefusal.cpp
    DockLaunchRefusal.h
)
# Single-instance guard (pure Qt Core; no display needed). Compiled into the
# host and into a separate offline QTest binary that runs two real processes.
target_sources(canopy-classic-spike PRIVATE
    SingleInstanceGuard.cpp
    SingleInstanceGuard.h
)
# The dock refusal sentence table: pure, so the compiled shell and its offline
# truth-table test share the very same arms (tests/DockRefusalTextTest.cpp).
target_sources(canopy-classic-spike PRIVATE
    DockRefusalText.cpp
    DockRefusalText.h
)
if(Qt6Test_FOUND)
    enable_testing()
    add_executable(canopy-single-instance-test
        tests/SingleInstanceGuardTest.cpp
        SingleInstanceGuard.cpp
        SingleInstanceGuard.h
    )
    target_include_directories(canopy-single-instance-test PRIVATE ${CMAKE_CURRENT_SOURCE_DIR})
    target_link_libraries(canopy-single-instance-test PRIVATE Qt6::Core Qt6::Test)
    add_test(NAME canopy_single_instance_guard COMMAND canopy-single-instance-test)
    set_tests_properties(canopy_single_instance_guard PROPERTIES
        ENVIRONMENT "QT_QPA_PLATFORM=offscreen")
else()
    message(STATUS "Qt6 Test absent: single-instance guard unit test not built")
endif()
install(TARGETS canopy-classic-spike RUNTIME DESTINATION bin)

# Offscreen unit test for the SafeUriOpen gate. Separate target: it links only
# SafeUriOpen and SystemAppLauncher, so it does not need the QML module or the
# main.cpp entry point. Run with QT_QPA_PLATFORM=offscreen.
#
# It compiles the launcher itself, so it must also compile everything the
# launcher's own translation unit needs: LaunchOutcome.h is the outcome type it
# returns, and LaunchObservation.cpp is the process observation it calls under
# CANOPY_HAVE_GIO. Omitting them still links on a host with no gio-unix-2.0 dev
# package (that build compiles those calls out) and fails only on the
# GIO-enabled CI job with undefined LaunchObservation symbols, so the membership
# is pinned by tests/test_launch_outcome_target_membership.py.
find_package(Qt6 QUIET COMPONENTS Test)
if(Qt6Test_FOUND)
    qt_add_executable(canopy-safe-uri-open-test SafeUriOpenTest.cpp SafeUriOpen.cpp SafeUriOpen.h SystemAppLauncher.cpp SystemAppLauncher.h LaunchOutcome.h LaunchObservation.cpp LaunchObservation.h DockLaunchRefusal.cpp DockLaunchRefusal.h SystemAppLauncherRefusalMirror.cpp SystemAppLauncherRefusalMirror.h DockRefusalText.cpp DockRefusalText.h)
    target_link_libraries(canopy-safe-uri-open-test PRIVATE Qt6::Core Qt6::Test)
    set_target_properties(canopy-safe-uri-open-test PROPERTIES WIN32_EXECUTABLE OFF)
    if(TARGET PkgConfig::GIO_UNIX)
        target_compile_definitions(canopy-safe-uri-open-test PRIVATE CANOPY_HAVE_GIO=1)
        target_link_libraries(canopy-safe-uri-open-test PRIVATE PkgConfig::GIO_UNIX)
    endif()
    enable_testing()
    add_test(NAME canopy-safe-uri-open-test COMMAND canopy-safe-uri-open-test)
    set_tests_properties(canopy-safe-uri-open-test PROPERTIES ENVIRONMENT "QT_QPA_PLATFORM=offscreen")
else()
    message(STATUS "Qt6 Test component absent: canopy-safe-uri-open-test not built")
endif()

# Offline QTest for the ordered file-manager backend probe. It compiles the
# production FileManagerBackend.cpp unchanged and drives it against throwaway
# PATH directories that hold fake commands: present, absent and
# present-but-not-executable. No desktop, file manager or session is touched.
if(Qt6Test_FOUND)
    qt_add_executable(canopy-file-manager-backend-test
        tests/FileManagerBackendTest.cpp
        FileManagerBackend.cpp
        FileManagerBackend.h
    )
    target_include_directories(canopy-file-manager-backend-test PRIVATE ${CMAKE_CURRENT_SOURCE_DIR})
    target_link_libraries(canopy-file-manager-backend-test PRIVATE Qt6::Core Qt6::Test)
    set_target_properties(canopy-file-manager-backend-test PROPERTIES WIN32_EXECUTABLE OFF)
    add_test(NAME canopy-file-manager-backend-test COMMAND canopy-file-manager-backend-test)
    set_tests_properties(canopy-file-manager-backend-test PROPERTIES ENVIRONMENT "QT_QPA_PLATFORM=offscreen")
endif()

# Offline QTest for both launch observations the dock uses. Same
# throwaway-PATH pattern as the file-manager probe, plus the cases the dock
# depends on: a child that exits inside the observation window is Accepted
# (never Started), one that survives it is Started with its pid, and the GIO
# route's name-based observation (a process named like the launched entry that
# is still there when the window closes) is Started, while one that already
# exited or predates the request is not. No terminal, display, desktop entry or
# application is involved.
if(Qt6Test_FOUND)
    # A renamable standalone sleeper: copying it to canopyfixture/canopygone/
    # canopyearly keeps the process name the observation tests assert on.
    # /bin/sleep on Ubuntu 26.04 is a uutils multicall applet and rejects a
    # renamed copy, so it cannot serve as this fixture.
    add_executable(canopy-test-sleeper tests/fixtures/StandaloneSleep.cpp)
    qt_add_executable(canopy-terminal-backend-test
        tests/TerminalBackendTest.cpp
        TerminalBackend.cpp
        TerminalBackend.h
        LaunchObservation.cpp
        LaunchObservation.h
        LaunchOutcome.h
    )
    target_include_directories(canopy-terminal-backend-test PRIVATE ${CMAKE_CURRENT_SOURCE_DIR})
    target_link_libraries(canopy-terminal-backend-test PRIVATE Qt6::Core Qt6::Test)
    add_dependencies(canopy-terminal-backend-test canopy-test-sleeper)
    target_compile_definitions(canopy-terminal-backend-test PRIVATE
        CANOPY_TEST_SLEEPER_PATH=\"$<TARGET_FILE:canopy-test-sleeper>\")
    set_target_properties(canopy-terminal-backend-test PROPERTIES WIN32_EXECUTABLE OFF)
    add_test(NAME canopy-terminal-backend-test COMMAND canopy-terminal-backend-test)
    set_tests_properties(canopy-terminal-backend-test PROPERTIES ENVIRONMENT "QT_QPA_PLATFORM=offscreen")
endif()

# Opt-in Rust launch-allowlist boundary. DEFAULT OFF, and that is the point:
# with the option off this block emits nothing at all - no cargo process, no
# imported target, no link flags, no artifact - so the default build is the
# build it was before this block existed. Nothing in the click path calls Rust;
# the staticlib is linked only into the probe binary below, and
# canopy-classic-spike does not link it.
# The real-registry witness for the capability fallback, and the click that
# proves it. The offline refusal probe compares two folds over synthetic
# sheets; this one asks the shipped SystemAppLauncher against the desktop
# registry of the machine it runs on, so "the Calendar tile is refused before a
# handler is installed and offered and launched after" is a measurement rather
# than an inference. It is not a CTest: its answer depends on what the image
# ships, and the two directions are pinned on the guest with --expect=.
# It is declared here, outside the Rust block, so one target name exists in both
# arms; the Rust definition and link are added inside the ON block and the
# mirror is added inside the OFF block below.
qt_add_executable(canopy-capability-registry-probe
    tests/CapabilityRegistryProbe.cpp
    SystemAppLauncher.cpp SystemAppLauncher.h
    LaunchOutcome.h LaunchObservation.cpp LaunchObservation.h
    DockLaunchRefusal.cpp DockLaunchRefusal.h
    DockRefusalText.cpp DockRefusalText.h
    SafeUriOpen.cpp SafeUriOpen.h
)
target_include_directories(canopy-capability-registry-probe PRIVATE ${CMAKE_CURRENT_SOURCE_DIR})
target_link_libraries(canopy-capability-registry-probe PRIVATE Qt6::Core)
if(TARGET PkgConfig::GIO_UNIX)
    target_compile_definitions(canopy-capability-registry-probe PRIVATE CANOPY_HAVE_GIO=1)
    target_link_libraries(canopy-capability-registry-probe PRIVATE PkgConfig::GIO_UNIX)
endif()
set_target_properties(canopy-capability-registry-probe PROPERTIES WIN32_EXECUTABLE OFF)

# Rust launch-allowlist boundary. DEFAULT ON, because an option no build path
# turns on is an option CI never exercises. With it ON the shipped launcher's
# table IS rust/canopy-launch: SystemAppLauncher.cpp's Rust branch reads it
# through the C face, the C++ literal below it is not compiled, and
# canopy-rust-launch-table-probe is the behavioural witness. With it OFF this
# block emits nothing at all - no cargo process, no imported target, no link
# flags, no compile definition, no artifact, no ctest entry - so
# `-DCANOPY_RUST_LAUNCH=OFF` configures exactly the tree that predates this
# block.
#
# option() never overwrites an existing cache entry, and .github/workflows/
# classic-qt.yml restores build/classic (with its CMakeCache.txt) by a key whose
# prefix does not include prototype/classic's sources. A tree configured before
# this default flipped therefore keeps CANOPY_RUST_LAUNCH:BOOL=OFF, and every
# job that reuses it would silently skip the Rust table - the exact failure this
# default exists to end. The marker below makes the change one-time and
# self-healing: while it is absent the stale cache entry is dropped so the new
# default applies; once it is present an explicit -DCANOPY_RUST_LAUNCH=OFF is
# honoured again (a tree that wants OFF configures once to establish the
# default, then once more with OFF).
if(NOT DEFINED CANOPY_RUST_LAUNCH_DEFAULT_ESTABLISHED)
    if(DEFINED CANOPY_RUST_LAUNCH AND NOT CANOPY_RUST_LAUNCH)
        message(NOTICE
            "CANOPY_RUST_LAUNCH was OFF in this build tree's cache; the new "
            "default is ON, so the stale entry is dropped. Configure once more "
            "with -DCANOPY_RUST_LAUNCH=OFF to keep it off in this tree.")
        unset(CANOPY_RUST_LAUNCH CACHE)
    endif()
    set(CANOPY_RUST_LAUNCH_DEFAULT_ESTABLISHED ON CACHE INTERNAL
        "the ON default for CANOPY_RUST_LAUNCH has been applied to this tree")
endif()
option(CANOPY_RUST_LAUNCH "Build rust/canopy-launch as a staticlib and its C++ probe" ON)

if(CANOPY_RUST_LAUNCH)
    if(MSVC)
        message(FATAL_ERROR
            "CANOPY_RUST_LAUNCH=ON builds a windows-gnu staticlib; an MSVC "
            "classic build cannot link it. Use the UCRT64 toolchain.")
    endif()
    find_program(CANOPY_CARGO_EXECUTABLE cargo REQUIRED)
    set(CANOPY_RUST_TARGET "" CACHE STRING
        "Rust target triple for the staticlib; empty builds rustc's host")

    set(_canopy_rust_capi "${CMAKE_CURRENT_SOURCE_DIR}/../../rust/canopy-launch-capi")
    set(_canopy_rust_target_dir "${CMAKE_CURRENT_BINARY_DIR}/rust-launch")
    if(CANOPY_RUST_TARGET)
        set(_canopy_rust_release "${_canopy_rust_target_dir}/${CANOPY_RUST_TARGET}/release")
        set(_canopy_rust_target_arg --target "${CANOPY_RUST_TARGET}")
    else()
        set(_canopy_rust_release "${_canopy_rust_target_dir}/release")
        set(_canopy_rust_target_arg "")
    endif()
    set(_canopy_rust_archive "${_canopy_rust_release}/libcanopy_launch_capi.a")

    file(GLOB_RECURSE _canopy_rust_sources CONFIGURE_DEPENDS
        "${_canopy_rust_capi}/src/*.rs"
        "${CMAKE_CURRENT_SOURCE_DIR}/../../rust/canopy-launch/src/*.rs")
    add_custom_command(
        OUTPUT "${_canopy_rust_archive}"
        COMMAND ${CMAKE_COMMAND} -E env "CARGO_TARGET_DIR=${_canopy_rust_target_dir}"
                "${CANOPY_CARGO_EXECUTABLE}" build --release --locked
                --manifest-path "${_canopy_rust_capi}/Cargo.toml" ${_canopy_rust_target_arg}
        DEPENDS ${_canopy_rust_sources}
                "${_canopy_rust_capi}/Cargo.toml" "${_canopy_rust_capi}/Cargo.lock"
        COMMENT "Building canopy-launch staticlib (CANOPY_RUST_LAUNCH=ON)"
        VERBATIM)

    add_library(canopy_rust_launch STATIC IMPORTED GLOBAL)
    set_target_properties(canopy_rust_launch PROPERTIES
        IMPORTED_LOCATION "${_canopy_rust_archive}"
        INTERFACE_INCLUDE_DIRECTORIES "${_canopy_rust_capi}/include")
    add_custom_target(canopy_rust_launch_build DEPENDS "${_canopy_rust_archive}")
    add_dependencies(canopy_rust_launch canopy_rust_launch_build)
    # Measured per platform with `cargo rustc -- --print native-static-libs`,
    # not copied from the spike: the archive's own report is the authority.
    if(WIN32)
        set_property(TARGET canopy_rust_launch APPEND PROPERTY INTERFACE_LINK_LIBRARIES
            kernel32 ntdll userenv ws2_32 dbghelp synchronization)
    else()
        find_package(Threads REQUIRED)
        set_property(TARGET canopy_rust_launch APPEND PROPERTY INTERFACE_LINK_LIBRARIES
            gcc_s util rt Threads::Threads m ${CMAKE_DL_LIBS} c)
    endif()

    add_executable(canopy-rust-launch-probe tests/RustLaunchProbe.cpp)
    target_link_libraries(canopy-rust-launch-probe PRIVATE canopy_rust_launch)
    set_target_properties(canopy-rust-launch-probe PROPERTIES WIN32_EXECUTABLE OFF)
    enable_testing()
    add_test(NAME canopy-rust-launch-probe COMMAND canopy-rust-launch-probe)

    # The launch-refusal one-owner proof. `canopy::launch::refuse()` is the entry
    # the shipped launcher calls for every refusal it answers; this target links
    # it with the OFF build's C++ fold and compares the two over one matrix of
    # sheets - every row world of every table row, times every capability world a
    # label can be handed. The mirror is in this target and NOT in
    # canopy-classic-spike, so the ship has one owner and the comparison still
    # exists. Qt Core only for DockRefusalText, which is the sentence's mirror.
    add_executable(canopy-rust-launch-refusal-probe
        tests/LaunchRefusalProbe.cpp
        DockLaunchRefusal.cpp DockLaunchRefusal.h
        SystemAppLauncherRefusalMirror.cpp SystemAppLauncherRefusalMirror.h
        DockRefusalText.cpp DockRefusalText.h
    )
    target_include_directories(canopy-rust-launch-refusal-probe PRIVATE
        ${CMAKE_CURRENT_SOURCE_DIR})
    target_compile_definitions(canopy-rust-launch-refusal-probe PRIVATE
        CANOPY_RUST_LAUNCH=1
        "CANOPY_CLASSIC_LAUNCHER_CPP=\"${CMAKE_CURRENT_SOURCE_DIR}/SystemAppLauncher.cpp\""
        "CANOPY_CLASSIC_CMAKE=\"${CMAKE_CURRENT_SOURCE_DIR}/CMakeLists.txt\"")
    target_link_libraries(canopy-rust-launch-refusal-probe PRIVATE
        Qt6::Core canopy_rust_launch)
    set_target_properties(canopy-rust-launch-refusal-probe PROPERTIES WIN32_EXECUTABLE OFF)
    add_test(NAME canopy-rust-launch-refusal-probe COMMAND canopy-rust-launch-refusal-probe)

    # The dock path's one-owner proof. `canopy::dock::decide()` is the entry the
    # shipped dock calls for every click; this target links it with the OFF
    # build's C++ mirror and compares the two over the same 19,512-world matrix
    # rust/canopy-launch's differential test runs against the Python oracle.
    # The mirror is in this target and NOT in canopy-classic-spike, so the ship
    # has one owner and the comparison still exists. No Qt: it is the fold and
    # the archive, nothing else.
    #
    # It also reads the shipped sources, so "the product path asks the fold" and
    # "the mirror is not in the ship" are assertions, not prose. The paths are
    # passed in because a probe that guesses where its subject lives would pass
    # by looking at nothing.
    add_executable(canopy-rust-launch-activation-probe
        tests/DockActivationProbe.cpp
        DockActivation.cpp DockActivation.h
        DockActivationMirror.cpp DockActivationMirror.h
    )
    target_include_directories(canopy-rust-launch-activation-probe PRIVATE
        ${CMAKE_CURRENT_SOURCE_DIR})
    target_compile_definitions(canopy-rust-launch-activation-probe PRIVATE
        CANOPY_RUST_LAUNCH=1
        "CANOPY_CLASSIC_MAIN_CPP=\"${CMAKE_CURRENT_SOURCE_DIR}/main.cpp\""
        "CANOPY_CLASSIC_CMAKE=\"${CMAKE_CURRENT_SOURCE_DIR}/CMakeLists.txt\"")
    target_link_libraries(canopy-rust-launch-activation-probe PRIVATE canopy_rust_launch)
    set_target_properties(canopy-rust-launch-activation-probe PROPERTIES WIN32_EXECUTABLE OFF)
    add_test(NAME canopy-rust-launch-activation-probe COMMAND canopy-rust-launch-activation-probe)

    # With the option ON the shipped launcher reads this table: the definition
    # selects SystemAppLauncher.cpp's Rust branch and the archive supplies the
    # one call it makes. Off, neither the definition nor the archive exists.
    target_compile_definitions(canopy-classic-spike PRIVATE CANOPY_RUST_LAUNCH=1)
    target_link_libraries(canopy-classic-spike PRIVATE canopy_rust_launch)

    # The behavioural witness for the sentence above: it prints what the
    # shipped launcher answers for every label and, on this side of the option,
    # checks the table call and the launcher agree id for id. Compiled without
    # the definition (see rust/canopy-launch/README.md) the same file prints the
    # C++ literal; the two dumps must be byte-identical, which is what makes
    # "the option only changes where the table is declared" a measurement.
    add_executable(canopy-rust-launch-table-probe
        tests/RustLaunchTableProbe.cpp
        SystemAppLauncher.cpp SystemAppLauncher.h
        LaunchOutcome.h LaunchObservation.cpp LaunchObservation.h
        DockLaunchRefusal.cpp DockLaunchRefusal.h
        DockRefusalText.cpp DockRefusalText.h
        SafeUriOpen.cpp SafeUriOpen.h)
    target_include_directories(canopy-rust-launch-table-probe PRIVATE
        ${CMAKE_CURRENT_SOURCE_DIR})
    target_compile_definitions(canopy-rust-launch-table-probe PRIVATE CANOPY_RUST_LAUNCH=1)
    target_link_libraries(canopy-rust-launch-table-probe PRIVATE Qt6::Core canopy_rust_launch)
    if(TARGET PkgConfig::GIO_UNIX)
        target_compile_definitions(canopy-rust-launch-table-probe PRIVATE CANOPY_HAVE_GIO=1)
        target_link_libraries(canopy-rust-launch-table-probe PRIVATE PkgConfig::GIO_UNIX)
    endif()
    set_target_properties(canopy-rust-launch-table-probe PROPERTIES WIN32_EXECUTABLE OFF)
    add_test(NAME canopy-rust-launch-table-probe COMMAND canopy-rust-launch-table-probe)

    # The real-registry probe's ON arm: it asks the same plan entry the shipped
    # launcher asks, so its answer on a guest is the answer the dock would give.
    target_compile_definitions(canopy-capability-registry-probe PRIVATE CANOPY_RUST_LAUNCH=1)
    target_link_libraries(canopy-capability-registry-probe PRIVATE canopy_rust_launch)

    # The crates' own tests. Both are their own workspace root, so the Rust CI
    # job's `cargo test --workspace` in rust/ never sees them and their unit
    # and source-parity tests were executed by nothing. Registering the
    # same `cargo test` as a CTest test puts them on the gate that already runs
    # (tools/ci/run_qt_tests.sh -> ctest) without a .github/ change and without
    # a new workspace member, which the dependency allowlist would reject.
    #
    # No CANOPY_RUST_TARGET here on purpose: the tests execute on the build
    # host, so a cross --target would produce binaries this host cannot run.
    # --locked keeps both crates' committed Cargo.lock authoritative.
    set(_canopy_rust_launch_crate "${CMAKE_CURRENT_SOURCE_DIR}/../../rust/canopy-launch")
    add_test(NAME canopy-rust-launch-crate-tests
        COMMAND ${CMAKE_COMMAND} -E env "CARGO_TARGET_DIR=${_canopy_rust_target_dir}/crate-tests"
                "${CANOPY_CARGO_EXECUTABLE}" test --locked
                --manifest-path "${_canopy_rust_launch_crate}/Cargo.toml")
    set(_canopy_rust_capi_crate "${CMAKE_CURRENT_SOURCE_DIR}/../../rust/canopy-launch-capi")
    add_test(NAME canopy-rust-launch-capi-crate-tests
        COMMAND ${CMAKE_COMMAND} -E env "CARGO_TARGET_DIR=${_canopy_rust_target_dir}/capi-tests"
                "${CANOPY_CARGO_EXECUTABLE}" test --locked
                --manifest-path "${_canopy_rust_capi_crate}/Cargo.toml")
endif()

# With the option OFF there is no Rust entry, so the shipped binary folds the
# facts through the C++ mirror - the only arrangement in which that file is
# compiled into a product. With it ON the ship has one owner and the mirror is
# built only into canopy-dock-activation-probe, where it is the comparison arm.
if(NOT CANOPY_RUST_LAUNCH)
    target_sources(canopy-classic-spike PRIVATE
        DockActivationMirror.cpp
        DockActivationMirror.h
        SystemAppLauncherRefusalMirror.cpp
        SystemAppLauncherRefusalMirror.h
    )
    # The real-registry probe's OFF arm folds through the same mirror the ship
    # uses, so its answer is the OFF product's answer, not a second fold.
    target_sources(canopy-capability-registry-probe PRIVATE
        SystemAppLauncherRefusalMirror.cpp
        SystemAppLauncherRefusalMirror.h
    )
endif()

# Offline truth table for every user-visible dock refusal sentence. These are
# the honesty acceptance tests: each one builds the condition that would make a
# sentence's stated cause false and asserts the sentence is not produced. It
# links only the pure composer and Qt Core/Test: no GIO, no display, no session.
if(Qt6Test_FOUND)
    qt_add_executable(canopy-dock-refusal-text-test
        tests/DockRefusalTextTest.cpp
        DockRefusalText.cpp
        DockRefusalText.h
    )
    target_include_directories(canopy-dock-refusal-text-test PRIVATE ${CMAKE_CURRENT_SOURCE_DIR})
    target_link_libraries(canopy-dock-refusal-text-test PRIVATE Qt6::Core Qt6::Test)
    set_target_properties(canopy-dock-refusal-text-test PROPERTIES WIN32_EXECUTABLE OFF)
    add_test(NAME canopy-dock-refusal-text-test COMMAND canopy-dock-refusal-text-test)
    set_tests_properties(canopy-dock-refusal-text-test PROPERTIES ENVIRONMENT "QT_QPA_PLATFORM=offscreen")
endif()
