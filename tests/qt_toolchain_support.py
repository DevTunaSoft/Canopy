"""One Qt 6 toolchain probe for the compiled-input tests.

Seven modules carried their own copy of the same g++/qmake discovery: five
identical bodies and two that additionally refuse to fall back to the g++
install prefix when qmake is missing. Two behaviours, one function.

``require_qmake=True`` reproduces the stricter pair exactly: no qmake means no
toolchain, so those modules keep skipping where they used to skip.

The compiler is the one installed beside the *qmake* that answered, not the
first ``g++`` on ``PATH``.  Usually those are the same binary; when they are
not, the link fails and the failure looks like a missing libstdc++ helper:

    crt2.o:crtexe.c:(.xdata+0x54): undefined reference to `_gnu_exception_handler'

It is not a missing helper, and no link flag repairs it (``-static-libgcc``
does not).  The probe passes ``-L<Qt libs>`` and the driver appends its own
support directory after that; ``ld`` resolves ``-lmingw32`` to the *first*
match, so a driver from one prefix paired with Qt ``lib/`` from another links a
``crt2.o`` from prefix A against ``libmingw32.a`` from prefix B, and the CRT
symbols crt2.o references are not in the archive ld picked.  The driver has to
match the Qt install.  ``tests/test_safe_uri_open_gate_matrix.py`` already
derived its compiler from the Qt prefix for the same reason; this function now
does too, so the seven modules that share it cannot reach the mismatch.

The probe waits for qmake's answer, never for a duration.  ``qmake -query``
prints once, on exit, so a working child is silent for its whole (normally
~50 ms) run: the exit status is the signal and the bound in
``QMAKE_DEADLINE_SECONDS`` is a wedge detector, not a schedule.  The fixed
thirty-second bound this used to carry was a schedule -- a saturated host that
made the query take longer raised ``TimeoutExpired`` from inside a
``skipUnless`` decorator, so every module that probes the toolchain errored at
import instead of running.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import shlex
import shutil

from tests.load_safety import HANG_GUARD_SECONDS, ChildWentSilent, run_guarded

#: How long ``qmake -query`` may stay silent before it is called wedged.  Ten
#: minutes is four orders of magnitude above the idle cost, so a loaded host
#: that is still working finishes and only a real hang is killed.  The window
#: is named in the failure, so the verdict says what was waited for and how
#: long it got -- it is not a claim about how long the work "should" take.
QMAKE_DEADLINE_SECONDS = HANG_GUARD_SECONDS


class QmakeDidNotAnswer(RuntimeError):
    """``qmake -query <flag>`` produced no answer inside its stated deadline."""

    def __init__(self, qmake, flag, deadline_seconds):
        self.qmake = str(qmake)
        self.flag = flag
        self.deadline_seconds = deadline_seconds
        super().__init__(
            "waited %g s for `%s -query %s` and got nothing; the Qt 6 "
            "toolchain probe is wedged, not slow (an idle answer takes ~0.05 s)"
            % (deadline_seconds, self.qmake, flag))


#: Driver filenames, in preference order, inside a Qt install's ``bin/``.
DRIVER_NAMES = ("g++.exe", "g++")

#: Symbols the mingw-w64 CRT support archive (``libmingw32.a``) defines.  A
#: link that asks for one of these and does not get it is linking a ``crt2.o``
#: from one prefix against an archive from another -- see the docstring above.
MINGW_CRT_SUPPORT_SYMBOLS = frozenset({
    "_gnu_exception_handler",
    "__mingw_initltssuo_force",
    "__mingw_initltsdyn_force",
    "__mingw_initltsdrot_force",
    "__mingw_oldexcpt_handler",
    "__mingw_oldvectored_handler",
    "_MINGW_INSTALL_DEBUG_MATHERR",
})

#: ``undefined reference to `sym'``, for both the backtick-quote and the
#: apostrophe-quote forms ld has used.  ``unresolved external symbol`` is the
#: MSVC spelling and is not matched: these probes never build with cl.exe.
_UNDEFINED = re.compile(r"undefined reference to [`'\"]([^`'\"]+)[`'\"]")


def _driver_beside(qmake):
    """The C++ driver installed in the same ``bin/`` directory as *qmake*.

    A Qt install lives in one prefix with the compiler that built it.  Pairing
    that prefix's ``lib/`` with a driver from a different prefix is the
    mismatch described above, so the sibling wins over ``PATH``.  Returns None
    when the prefix ships no driver (a distribution that packages Qt apart from
    its compiler), which is when ``PATH`` is the only answer.
    """
    folder = Path(qmake).resolve().parent
    for name in DRIVER_NAMES:
        candidate = folder / name
        if candidate.is_file():
            return str(candidate)
    return None


def _qmake_query(qmake, flag, *, silence_seconds=QMAKE_DEADLINE_SECONDS):
    """Ask qmake one question and wait for its answer, not a clock.

    A queued host delays the answer; a wedged qmake never gives one, and the
    two are told apart by the silence window rather than by a wall-clock guess.
    """
    try:
        result = run_guarded([qmake, "-query", flag],
                             silence_seconds=silence_seconds)
    except ChildWentSilent:
        raise QmakeDidNotAnswer(qmake, flag, silence_seconds) from None
    return result.stdout.strip()


def qt_toolchain(require_qmake: bool = False):
    """Return ``(g++, include dir, lib dir)``, or None when Qt 6 is absent."""
    qmake = os.environ.get("CANOPY_QT_QMAKE")
    if not qmake:
        for candidate in (shutil.which("qmake6"),
                          "C:/msys64/ucrt64/bin/qmake6.exe", "/usr/bin/qmake6"):
            if candidate and Path(candidate).is_file():
                qmake = candidate
                break
    if require_qmake and (not qmake or not Path(qmake).is_file()):
        return None

    gpp = os.environ.get("CANOPY_QT_GPP")
    if not gpp and qmake and Path(qmake).is_file():
        # The compiler that belongs to the Qt install we are about to link
        # against.  CANOPY_QT_GPP stays the override: a caller that names a
        # driver means it.
        gpp = _driver_beside(qmake)
    if not gpp:
        for candidate in (shutil.which("g++"), "C:/msys64/ucrt64/bin/g++.exe",
                          "/usr/bin/g++"):
            if candidate and Path(candidate).is_file():
                gpp = candidate
                break
    if not gpp or not Path(gpp).is_file():
        return None

    if qmake:
        includes = _qmake_query(qmake, "QT_INSTALL_HEADERS")
        libs = _qmake_query(qmake, "QT_INSTALL_LIBS")
    else:
        base = Path(gpp).resolve().parent.parent
        includes, libs = str(base / "include" / "qt6"), str(base / "lib")
    if not includes or not libs or not Path(includes).is_dir() \
            or not Path(libs).is_dir():
        return None
    return gpp, includes, libs


# ---------------------------------------------------------------------------
# Legible build failures
# ---------------------------------------------------------------------------

def toolchain_env(gpp, environ=None):
    """A child environment whose ``PATH`` starts with the driver's own ``bin/``.

    An MSYS2/UCRT64 ``g++`` started from a shell that does not have its prefix's
    ``bin`` on ``PATH`` dies before it can report anything: the loader cannot
    find the runtime DLLs, and the process exits non-zero with **no output on
    either stream**.  Every caller that compiles has to use this, or a working
    compiler looks like a silent failure -- which is how a compiled gate turns
    into a skip.
    """
    env = dict(os.environ if environ is None else environ)
    env["PATH"] = os.path.dirname(str(gpp)) + os.pathsep + env.get("PATH", "")
    return env


def undefined_references(output: str):
    """Every symbol *output* reports as undefined, in order, without repeats."""
    seen = []
    for symbol in _UNDEFINED.findall(output or ""):
        if symbol not in seen:
            seen.append(symbol)
    return seen


def _crt_archive_problem(symbols, compiler, libs):
    """Why the CRT symbols are missing, or '' when that is not what happened.

    Returns a sentence only when the evidence is on disk: the symbols asked for
    belong to the CRT support set, and the ``-L`` directory the caller passes
    holds a ``libmingw32.a`` -- the archive ``ld`` resolves ``-lmingw32`` to
    because it comes first on the search path.
    """
    if not symbols or not MINGW_CRT_SUPPORT_SYMBOLS.intersection(symbols):
        return ""
    if not compiler or not libs:
        return ""
    shadow = Path(libs) / "libmingw32.a"
    if not shadow.is_file():
        return ""
    sentence = (
        "These are mingw-w64 CRT support symbols.  ld resolves -lmingw32 to the"
        " first match on its search path, which is {shadow}, while crt2.o comes"
        " from {compiler}'s own support directory; that archive does not define"
        " them.  No link flag repairs this -- -static-libgcc does not.  The"
        " driver and the Qt lib directory are from different prefixes: use the"
        " g++ installed with this Qt".format(shadow=shadow, compiler=compiler))
    beside = Path(libs).resolve().parent / "bin"
    driver = next((beside / name for name in DRIVER_NAMES
                   if (beside / name).is_file()), None)
    if driver is not None:
        sentence += " ({driver})".format(driver=driver)
    return sentence + ", or set CANOPY_QT_GPP to it."


def build_failure_report(command, output, *, context,
                         compiler=None, libs=None, returncode=None, tail=4000):
    """A message naming the link line and every undefined symbol.

    A bare exit status or ``CalledProcessError`` tells the next person nothing:
    the interesting facts are the exact argv and the *symbol*, because the
    symbol is what distinguishes an absent toolchain (skip) from a present and
    mismatched one (fail and name it).  This is the message the compiled probes
    raise, so a link failure reads as a diagnosis rather than a stack trace.
    """
    argv = [str(part) for part in command]
    text = output or ""
    symbols = undefined_references(text)
    headline = context.rstrip(".") + "."
    lines = [headline,
             "  link line: " + shlex.join(argv),
             "  compiler:  " + (str(compiler) if compiler else "unknown")]
    if symbols:
        lines.append("  undefined symbol%s (%d): %s"
                     % ("s" if len(symbols) != 1 else "", len(symbols),
                        ", ".join(symbols)))
        problem = _crt_archive_problem(symbols, compiler, libs)
        if problem:
            lines.append("  " + problem)
    elif not text.strip():
        lines.append(
            "  the command printed nothing on either stream%s.  A driver that"
            " cannot load its own runtime exits exactly here, before it can"
            " say why; check that %s is on the child's PATH --"
            " tests.qt_toolchain_support.toolchain_env() puts it first."
            % (" (exit %s)" % returncode if returncode is not None else "",
               os.path.dirname(str(compiler)) if compiler else "the compiler"))
    else:
        lines.append("  undefined symbol: none -- the command failed above the"
                     " link stage, so read the compiler output below.")
    body = text.strip()
    if body:
        lines.append("  compiler output (last %d characters):" % tail)
        lines.extend("    " + line for line in body[-tail:].splitlines())
    return "\n".join(lines)


def default_compiler():
    """The first usable C++ driver from ``$CXX``, g++, clang++ or c++."""
    for name in (os.environ.get("CXX"), "g++", "clang++", "c++"):
        if not name:
            continue
        path = shutil.which(name)
        if path:
            return path
    return None


def node_engine():
    """The node executable the QML/JS harness runs on, or None."""
    for name in ("node", "nodejs"):
        found = shutil.which(name)
        if found:
            return found
    return None


def find_classic_binary(root, candidates):
    """``$CANOPY_CLASSIC_BINARY`` if it is a file, else the first built one.

    The override is checked first so a run can point at a binary the build did
    not produce; an override that names a missing file returns None instead of
    silently falling back to a stale candidate.
    """
    override = os.environ.get("CANOPY_CLASSIC_BINARY")
    if override:
        candidate = Path(override)
        return candidate if candidate.is_file() else None
    for relative in candidates:
        candidate = Path(root) / relative
        if candidate.is_file():
            return candidate
    return None
