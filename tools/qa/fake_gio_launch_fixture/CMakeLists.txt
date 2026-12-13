cmake_minimum_required(VERSION 3.21)
project(canopy_fake_gio_launch_fixture LANGUAGES C CXX)

# Synthetic QA fixture only. Compiles the UNMODIFIED production launcher (and
# SafeUriOpen when the exported TIP provides it) against a fake GIO shim. Nothing
# here is linked into Canopy Classic, and no GLib/GIO dev package, desktop
# database or real application is required.

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

if(NOT DEFINED LAUNCHER_SRC_DIR OR "${LAUNCHER_SRC_DIR}" STREQUAL "")
  message(FATAL_ERROR "LAUNCHER_SRC_DIR must point at the exported unmodified SystemAppLauncher sources")
endif()
if(NOT EXISTS "${LAUNCHER_SRC_DIR}/SystemAppLauncher.cpp" OR
   NOT EXISTS "${LAUNCHER_SRC_DIR}/SystemAppLauncher.h")
  message(FATAL_ERROR "Exported SystemAppLauncher sources are missing from LAUNCHER_SRC_DIR")
endif()

# SafeUriOpen is optional: the integration base predates the gate. When the
# launcher includes it and the files are absent, the compile fails closed.
set(LAUNCHER_OPTIONAL_SOURCES "")
if(EXISTS "${LAUNCHER_SRC_DIR}/SafeUriOpen.cpp" AND EXISTS "${LAUNCHER_SRC_DIR}/SafeUriOpen.h")
  set(LAUNCHER_OPTIONAL_SOURCES
      "${LAUNCHER_SRC_DIR}/SafeUriOpen.cpp"
      "${LAUNCHER_SRC_DIR}/SafeUriOpen.h")
endif()
# The refusal boundary is optional the same way: the PR head has it, the
# integration base folds the rule inside the launcher. Exported with its mirror
# because DockLaunchRefusal.cpp includes the mirror header on the OFF arm.
if(EXISTS "${LAUNCHER_SRC_DIR}/DockLaunchRefusal.cpp" AND EXISTS "${LAUNCHER_SRC_DIR}/DockLaunchRefusal.h")
  list(APPEND LAUNCHER_OPTIONAL_SOURCES
      "${LAUNCHER_SRC_DIR}/DockLaunchRefusal.cpp"
      "${LAUNCHER_SRC_DIR}/DockLaunchRefusal.h")
  if(EXISTS "${LAUNCHER_SRC_DIR}/SystemAppLauncherRefusalMirror.cpp")
    list(APPEND LAUNCHER_OPTIONAL_SOURCES
        "${LAUNCHER_SRC_DIR}/SystemAppLauncherRefusalMirror.cpp"
        "${LAUNCHER_SRC_DIR}/SystemAppLauncherRefusalMirror.h")
  endif()
  # The sentence composer travels with the launcher: launcher.cpp includes it on
  # both arms and renders a refusal through it.
  if(EXISTS "${LAUNCHER_SRC_DIR}/DockRefusalText.cpp")
    list(APPEND LAUNCHER_OPTIONAL_SOURCES
        "${LAUNCHER_SRC_DIR}/DockRefusalText.cpp"
        "${LAUNCHER_SRC_DIR}/DockRefusalText.h")
  endif()
endif()

# LaunchObservation is the process observation the launcher reports its outcome
# from (a matching process name that is still alive when the window closes).
# Optional for the same reason as SafeUriOpen: the integration base predates it,
# and a base that has the header without its implementation fails at link.
set(LAUNCHER_OBSERVATION_SOURCES "")
if(EXISTS "${LAUNCHER_SRC_DIR}/LaunchObservation.cpp" AND EXISTS "${LAUNCHER_SRC_DIR}/LaunchObservation.h")
  set(LAUNCHER_OBSERVATION_SOURCES
      "${LAUNCHER_SRC_DIR}/LaunchObservation.cpp"
      "${LAUNCHER_SRC_DIR}/LaunchObservation.h")
endif()

find_package(Qt6 6.4 REQUIRED COMPONENTS Core)
qt_standard_project_setup()

set(FIXTURE_DIR "${CMAKE_CURRENT_SOURCE_DIR}")

add_library(gio_fake STATIC "${FIXTURE_DIR}/fake_gio/gio_shim.c")
target_include_directories(gio_fake PUBLIC "${FIXTURE_DIR}/fake_gio/include")

# Binary 1: six dock mappings, fallback order and four GIO refusal paths.
qt_add_executable(gio_fixture
  "${FIXTURE_DIR}/harness/system_app_launcher_fixture.cpp"
  "${LAUNCHER_SRC_DIR}/SystemAppLauncher.cpp"
  "${LAUNCHER_SRC_DIR}/SystemAppLauncher.h"
  ${LAUNCHER_OPTIONAL_SOURCES}
  ${LAUNCHER_OBSERVATION_SOURCES})
target_compile_definitions(gio_fixture PRIVATE CANOPY_HAVE_GIO=1)
target_include_directories(gio_fixture PRIVATE
  "${LAUNCHER_SRC_DIR}" "${FIXTURE_DIR}/fake_gio/include")
target_link_libraries(gio_fixture PRIVATE Qt6::Core gio_fake)

# Binary 2: the compiled-without-GIO refusal fallback (all seven labels false).
qt_add_executable(gio_fixture_fallback
  "${FIXTURE_DIR}/harness/system_app_launcher_fixture.cpp"
  "${LAUNCHER_SRC_DIR}/SystemAppLauncher.cpp"
  "${LAUNCHER_SRC_DIR}/SystemAppLauncher.h"
  ${LAUNCHER_OPTIONAL_SOURCES}
  ${LAUNCHER_OBSERVATION_SOURCES})
target_compile_definitions(gio_fixture_fallback PRIVATE NO_GIO_BUILD=1)
target_include_directories(gio_fixture_fallback PRIVATE "${LAUNCHER_SRC_DIR}")
target_link_libraries(gio_fixture_fallback PRIVATE Qt6::Core gio_fake)
