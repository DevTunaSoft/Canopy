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
qt_add_executable(canopy-classic-spike main.cpp LauncherModel.cpp LauncherModel.h WindowActivationState.cpp WindowActivationState.h RoundedDockIconProvider.cpp RoundedDockIconProvider.h SystemAppLauncher.cpp SystemAppLauncher.h LaunchOutcome.h SafeUriOpen.cpp SafeUriOpen.h)
qt_add_qml_module(canopy-classic-spike
    URI Canopy.Classic
    VERSION 1.0
    QML_FILES Main.qml Theme.qml ClockLabel.qml LauncherOverlay.qml DockTile.qml PreviewWindow.qml Wallpaper.qml FolderTile.qml ShellMenuBar.qml ShellMenuPopupSet.qml WindowActivationIndicators.qml QuickControlsOverlay.qml NotificationCenter.qml SettingsPanel.qml
    SOURCES FileModel.cpp FileModel.h LauncherBackend.cpp LauncherBackend.h
)
qt_add_resources(canopy-classic-spike "canopy-original-art"
    PREFIX "/Canopy/Classic"
    FILES assets/approved/manifest.json
          assets/owner_icons_20261126/manifest.json
          assets/wallpapers/blue-current.svg
          assets/ui/folder-blue.svg
          assets/brand/penguin-launcher.svg
          assets/icons/files.svg assets/icons/browser.svg
          assets/icons/photos.svg assets/icons/settings.svg
          assets/icons/terminal.svg assets/icons/trash.svg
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
else()
    message(STATUS "gio-unix-2.0 dev package absent: native app launching compiles as a disabled fallback")
    target_link_libraries(canopy-classic-spike PRIVATE Qt6::Quick Qt6::QuickControls2)
endif()
# Single-instance guard (pure Qt Core; no display needed). Compiled into the
# host and into a separate offline QTest binary that runs two real processes.
target_sources(canopy-classic-spike PRIVATE
    SingleInstanceGuard.cpp
    SingleInstanceGuard.h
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
    qt_add_executable(canopy-safe-uri-open-test SafeUriOpenTest.cpp SafeUriOpen.cpp SafeUriOpen.h SystemAppLauncher.cpp SystemAppLauncher.h LaunchOutcome.h LaunchObservation.cpp LaunchObservation.h)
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
    set_target_properties(canopy-terminal-backend-test PROPERTIES WIN32_EXECUTABLE OFF)
    add_test(NAME canopy-terminal-backend-test COMMAND canopy-terminal-backend-test)
    set_tests_properties(canopy-terminal-backend-test PROPERTIES ENVIRONMENT "QT_QPA_PLATFORM=offscreen")
endif()
