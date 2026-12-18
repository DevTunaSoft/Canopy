# QML TestCases are compiled QML components, not a second C++ executable: each
# test loads the same source file the qrc module compiles for the spike. Register
# each through qmltestrunner so `ctest -N` and the executed set agree exactly.

find_program(CANOPY_MODERN_QMLTESTRUNNER NAMES qmltestrunner qmltestrunner6)
if(NOT CANOPY_MODERN_QMLTESTRUNNER)
    message(FATAL_ERROR
        "BUILD_TESTING=ON needs qmltestrunner; set -DBUILD_TESTING=OFF to skip")
endif()

set(_canopy_modern_qml_env
    "QT_QPA_PLATFORM=offscreen"
    "QT_ASSUME_STDERR_HAS_CONSOLE=1"
    "QT_FORCE_STDERR_LOGGING=1"
)

function(canopy_modern_add_qml_test name input)
    add_test(NAME ${name}
             COMMAND ${CANOPY_MODERN_QMLTESTRUNNER} -input ${input})
    set_tests_properties(${name} PROPERTIES
        ENVIRONMENT "${_canopy_modern_qml_env}"
        TIMEOUT 120)
endfunction()

canopy_modern_add_qml_test(canopy-modern-qml-taskbar
    "${CMAKE_CURRENT_SOURCE_DIR}/tst_taskbar.qml")
canopy_modern_add_qml_test(canopy-modern-qml-accessibility
    "${CMAKE_CURRENT_SOURCE_DIR}/tst_accessibility.qml")
