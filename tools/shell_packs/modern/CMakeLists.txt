cmake_minimum_required(VERSION 3.21)

# A second, standalone top-level project by design. It compiles the existing
# Modern shell pack descriptor as a qrc resource into an offscreen executable
# and never edits prototype/classic/**, pins, baselines or workflows.
project(canopy_modern_spike VERSION 0.1 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

find_package(Qt6 6.4 REQUIRED COMPONENTS Quick QuickControls2)
# QTP0001 NEW puts the module at qrc:/qt/qml/Canopy/Modern/..., the path the
# self-test loads. QTP0004 stays OLD: no per-subdirectory qmldir is needed.
qt_policy(SET QTP0001 NEW)
qt_standard_project_setup()

qt_add_executable(canopy-modern-spike
    main.cpp
    TaskbarModel.cpp
    TaskbarModel.h
)
qt_add_qml_module(canopy-modern-spike
    URI Canopy.Modern
    VERSION 1.0
    QML_FILES
        ui/Main.qml
        ui/SpikeControls.qml
    SOURCES
        TaskbarModel.cpp
        TaskbarModel.h
)
target_link_libraries(canopy-modern-spike PRIVATE Qt6::Quick Qt6::QuickControls2)
set_target_properties(canopy-modern-spike PROPERTIES WIN32_EXECUTABLE OFF)

install(TARGETS canopy-modern-spike RUNTIME DESTINATION bin)

include(CTest)
if(BUILD_TESTING)
    enable_testing()
    find_package(Qt6 QUIET COMPONENTS Test QuickTest)
    add_subdirectory(tests)
endif()
