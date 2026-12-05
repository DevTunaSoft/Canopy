"""One Qt 6 toolchain probe for the compiled-input tests.

Seven modules carried their own copy of the same g++/qmake discovery: five
identical bodies and two that additionally refuse to fall back to the g++
install prefix when qmake is missing. Two behaviours, one function.

``require_qmake=True`` reproduces the stricter pair exactly: no qmake means no
toolchain, so those modules keep skipping where they used to skip.
"""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess


def qt_toolchain(require_qmake: bool = False):
    """Return ``(g++, include dir, lib dir)``, or None when Qt 6 is absent."""
    gpp = os.environ.get("CANOPY_QT_GPP")
    if not gpp:
        for candidate in (shutil.which("g++"), "C:/msys64/ucrt64/bin/g++.exe",
                          "/usr/bin/g++"):
            if candidate and Path(candidate).is_file():
                gpp = candidate
                break
    if not gpp or not Path(gpp).is_file():
        return None
    qmake = os.environ.get("CANOPY_QT_QMAKE")
    if not qmake:
        for candidate in (shutil.which("qmake6"),
                          "C:/msys64/ucrt64/bin/qmake6.exe", "/usr/bin/qmake6"):
            if candidate and Path(candidate).is_file():
                qmake = candidate
                break
    if require_qmake and (not qmake or not Path(qmake).is_file()):
        return None
    if qmake:
        def query(flag):
            result = subprocess.run([qmake, "-query", flag],
                                    stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, timeout=30,
                                    check=False)
            return result.stdout.decode("utf-8", "replace").strip()

        includes, libs = query("QT_INSTALL_HEADERS"), query("QT_INSTALL_LIBS")
    else:
        base = Path(gpp).resolve().parent.parent
        includes, libs = str(base / "include" / "qt6"), str(base / "lib")
    if not includes or not libs or not Path(includes).is_dir() \
            or not Path(libs).is_dir():
        return None
    return gpp, includes, libs
