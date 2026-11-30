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
qt_add_executable(canopy-classic-spike main.cpp LauncherModel.cpp LauncherModel.h WindowActivationState.cpp WindowActivationState.h RoundedDockIconProvider.cpp RoundedDockIconProvider.h SystemAppLauncher.cpp SystemAppLauncher.h SafeUriOpen.cpp SafeUriOpen.h)
qt_add_qml_module(canopy-classic-spike
    URI Canopy.Classic
    VERSION 1.0
    QML_FILES Main.qml Theme.qml ClockLabel.qml LauncherOverlay.qml DockTile.qml PreviewWindow.qml Wallpaper.qml FolderTile.qml ShellMenuBar.qml ShellMenuPopupSet.qml WindowActivationIndicators.qml QuickControlsOverlay.qml NotificationCenter.qml SettingsPanel.qml
    SOURCES FileModel.cpp FileModel.h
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
# End-to-end duplicate-launch / stale-lock test driving the REAL host exe.
# Needs CANOPY_CLASSIC_SPIKE_EXE at runtime: set via the cache var
# CANOPY_E2E_SPIKE_EXE, or defaults to the canopy-classic-spike target in this build.
if(Qt6Test_FOUND)
    set(CANOPY_E2E_SPIKE_EXE "" CACHE FILEPATH "Built canopy-classic-spike executable for the E2E test")
    add_executable(canopy-single-instance-e2e-test tests/SingleInstanceE2ETest.cpp)
    target_link_libraries(canopy-single-instance-e2e-test PRIVATE Qt6::Core Qt6::Test)
    if(CANOPY_E2E_SPIKE_EXE)
        set(_canopy_e2e_exe "${CANOPY_E2E_SPIKE_EXE}")
    else()
        add_dependencies(canopy-single-instance-e2e-test canopy-classic-spike)
        set(_canopy_e2e_exe "$<TARGET_FILE:canopy-classic-spike>")
    endif()
    enable_testing()
    add_test(NAME canopy_single_instance_e2e
             COMMAND canopy-single-instance-e2e-test -o "${CMAKE_CURRENT_BINARY_DIR}/canopy-single-instance-e2e.txt,txt")
    set_tests_properties(canopy_single_instance_e2e PROPERTIES
        ENVIRONMENT "QT_QPA_PLATFORM=offscreen;CANOPY_CLASSIC_SPIKE_EXE=${_canopy_e2e_exe}")
endif()
install(TARGETS canopy-classic-spike RUNTIME DESTINATION bin)

# Offscreen unit test for the SafeUriOpen gate. Separate target: it links only
# SafeUriOpen and SystemAppLauncher, so it does not need the QML module or the
# main.cpp entry point. Run with QT_QPA_PLATFORM=offscreen.
find_package(Qt6 QUIET COMPONENTS Test)
if(Qt6Test_FOUND)
    qt_add_executable(canopy-safe-uri-open-test SafeUriOpenTest.cpp SafeUriOpen.cpp SafeUriOpen.h SystemAppLauncher.cpp SystemAppLauncher.h)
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
