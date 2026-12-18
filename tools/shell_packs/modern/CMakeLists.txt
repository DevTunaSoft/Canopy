cmake_minimum_required(VERSION 3.21)

project(canopy_modern_spike LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

find_package(Qt6 6.4 REQUIRED COMPONENTS Quick QuickControls2)
find_package(Qt6 6.4 QUIET COMPONENTS Test QuickTest)

qt_standard_project_setup()
qt_policy(SET QTP0001 NEW)
qt_policy(SET QTP0004 NEW)

# A library backing target is deliberate: an executable-backed qt_add_qml_module
# creates no plugin, so qmltestrunner (a separate process) could not import
# Canopy.Modern. The backing library plus generated plugin gives the compiled
# QML tests a real module to load.
qt_add_library(canopy-modern-module SHARED)
set_target_properties(canopy-modern-module PROPERTIES WINDOWS_EXPORT_ALL_SYMBOLS ON)
qt_add_qml_module(canopy-modern-module
    URI Canopy.Modern
    VERSION 1.0
    OUTPUT_DIRECTORY "${CMAKE_CURRENT_BINARY_DIR}/Canopy/Modern"
    QML_FILES
        ui/Main.qml
        ui/ModernShellWindow.qml
    SOURCES
        TaskbarModel.cpp
        TaskbarModel.h
)
target_link_libraries(canopy-modern-module PUBLIC Qt6::Quick Qt6::QuickControls2)

qt_add_executable(canopy-modern-spike main.cpp)
target_link_libraries(canopy-modern-spike PRIVATE
    canopy-modern-module Qt6::Quick Qt6::QuickControls2)

qt_add_resources(canopy-modern-spike "canopy-modern-ui"
    PREFIX "/qt/qml/Canopy/Modern"
    FILES
        ui/Main.qml
        ui/ModernShellWindow.qml
)

# Compiled-offscreen QML tests. The module import path is the binary dir; the
# exact case counts are parsed from the txt log by the verification wrapper,
# because a QTest that runs zero cases still exits zero.
enable_testing()
find_program(CANOPY_QMLTESTRUNNER qmltestrunner)
foreach(qml_test tst_taskbar tst_accessibility)
    if(CANOPY_QMLTESTRUNNER)
        add_test(NAME canopy-modern-${qml_test}
            COMMAND ${CANOPY_QMLTESTRUNNER}
                -o "${CMAKE_CURRENT_BINARY_DIR}/${qml_test}.txt,txt"
                -import "${CMAKE_CURRENT_BINARY_DIR}"
                -input "${CMAKE_CURRENT_SOURCE_DIR}/tests/${qml_test}.qml")
    else()
        add_test(NAME canopy-modern-${qml_test}
            COMMAND ${CMAKE_COMMAND} -E false)
    endif()
    set_tests_properties(canopy-modern-${qml_test} PROPERTIES
        ENVIRONMENT "QT_QPA_PLATFORM=offscreen;QT_FORCE_STDERR_LOGGING=1;PATH=${CMAKE_CURRENT_BINARY_DIR}\\;$ENV{PATH}")
endforeach()

install(TARGETS canopy-modern-spike RUNTIME DESTINATION bin)
