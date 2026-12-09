"""Private ``org.freedesktop.Notifications`` fake service for QA measurement.

This is a *test harness only*. It stands up a private D-Bus daemon on a Unix
socket under a temporary directory (never the system bus, never a listening TCP
port), registers a minimal service that implements the four methods a
notification centre needs, and exposes the raw ``Notify`` arguments it received
so a test can feed the real ``canopy_features.notifications.dbus_source``
translation.

Nothing here is imported by product code. The module is deliberately
dependency-free for Python: the service is a small C program linked against the
system ``libdbus-1`` and the client call uses ``gdbus``. That keeps the harness
compatible with this repository's "no new Python dependency" rule while still
exercising a real D-Bus round trip.

Requirements (reported by :func:`capabilities`):

* ``dbus-daemon``   - private message bus
* ``gdbus``         - client that sends ``Notify`` / ``CloseNotification``
* ``gcc``           - compiles the tiny service once
* ``pkg-config`` + ``dbus-1.pc`` - libdbus headers/libs

On a host with none of these, :func:`available` returns ``False`` and the
end-to-end tests skip with an explicit reason instead of pretending to pass.

The compiler is not simply "the first ``gcc`` on ``PATH``".  The ``dbus-1``
flags name one install prefix, and a linker driver from a different prefix
pairs its own startup files with that prefix's import library; the link then
fails on symbols the driver expects and the library does not define (this
host: a WinLibs mingw64 driver against a libdbus-1 built by another runtime).
So the driver is chosen
by *link probe*: the compiler installed beside the libdbus-1 that ``pkg-config``
reported, then ``PATH``'s ``gcc``, each tried with the real header and the real
symbol.  ``CC`` stays authoritative -- a caller that names a compiler means it.

No install location is assumed for the flags.  They come from ``pkg-config``;
when it cannot answer, the prefix is found on disk by looking for
``include/dbus-1.0/dbus/dbus.h`` under the compiler's own prefix, an
environment-named MSYS2 prefix and ``/usr`` / ``/usr/local``.  That is what
makes the same code select a driver on a distribution where every tool is
system-wide and no ``dbus-1.pc`` was packaged.  The module names one fixed
path, ``_HOST_TOOL_PREFIX``, and only as the last place to look for a binary.

Three verdicts, and the difference is the whole point of the probe:

``ready``
    A compiler linked the flags.  The tests run.
``unavailable``
    No compiler on this host links these flags, or libdbus-1/dbus-daemon are
    not installed at all.  :func:`skip_reason` states that in one sentence and
    the end-to-end tests skip with it -- a missing toolchain is a skip.
``broken``
    ``CC`` names a compiler (or a path) that cannot link.  That is a present
    toolchain with a missing artefact: the harness raises, naming the compiler,
    the link line and the undefined symbols, rather than passing or skipping.
"""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.parse import quote

__all__ = [
    "BUS_NAME",
    "OBJECT_PATH",
    "NotificationCall",
    "FakeNotificationServer",
    "HarnessError",
    "available",
    "capabilities",
    "skip_reason",
]

BUS_NAME = "org.freedesktop.Notifications"
OBJECT_PATH = "/org/freedesktop/Notifications"
INTERFACE = BUS_NAME

#: Driver filenames inside an install prefix's ``bin/``, in preference order.
_GCC_NAMES = ("gcc.exe", "gcc")

#: The MSYS2 prefix this Windows host installs, as the *last* place to look for
#: a binary.  It never contributes flags and never chooses the driver: those
#: come from ``pkg-config`` or from the layout found on disk, so a distribution
#: with system-wide tools does not depend on this path existing.
_HOST_TOOL_PREFIX = Path("C:/msys64/ucrt64")

#: The program the compiler probe builds.  It includes the real ``dbus-1``
#: header and references a real symbol, so a driver whose target does not match
#: the include/lib pair fails at the probe instead of at the service build --
#: which is the difference between "this toolchain cannot build the harness"
#: (skip) and "the fake service is broken" (fail).
_PROBE_SOURCE = """\
#include <dbus/dbus.h>
int main(void)
{
    DBusError error;
    dbus_error_init(&error);
    return 0;
}
"""

#: ``(compiler, flags) -> (links, output)``.  The answer is a property of the
#: host, and every test class asks for it, so it is probed once per process.
_LINK_PROBES = {}

#: ``$CC -> capabilities()``.  pkg-config alone costs most of a second, and the
#: verdict only changes when the caller changes ``CC``.
_CAPABILITIES = {}


class HarnessError(RuntimeError):
    """The private bus or fake service could not be started."""


def _first(*candidates):
    for candidate in candidates:
        if not candidate:
            continue
        if os.path.isabs(candidate):
            if Path(candidate).is_file():
                return candidate
        else:
            found = shutil.which(candidate)
            if found:
                return found
    return None


def _prefix_bin_dirs():
    """``bin/`` directories of the toolchain prefixes this environment names.

    MSYS2 exports ``MINGW_PREFIX`` (the prefix directory) and ``MSYSTEM``
    (the environment name); a distribution keeps its tools on ``PATH`` and
    names nothing.  ``_HOST_TOOL_PREFIX`` is the last resort, and it is only
    ever a place to look for *binaries*: the dbus-1 flags and the driver are
    never taken from it, so a host with system-wide tools does not depend on
    this path existing.
    """
    folders = []
    for variable in ("MINGW_PREFIX", "MSYSTEM_PREFIX"):
        value = os.environ.get(variable)
        if value:
            folders.append(Path(value) / "bin")
    msystem = os.environ.get("MSYSTEM")
    if msystem:
        # In an MSYS2 shell "/" is the install root, so the prefix is the
        # sibling of "/usr" named by MSYSTEM.
        folders.append(Path("/") / msystem.lower() / "bin")
    folders.append(_HOST_TOOL_PREFIX / "bin")
    return [folder for folder in folders if folder.is_dir()]


def _bin(name):
    """A host tool by name: ``PATH`` first, then an environment-named prefix."""
    found = shutil.which(name)
    if found:
        return found
    for variant in (name, name + ".exe"):
        for folder in _prefix_bin_dirs():
            candidate = folder / variant
            if candidate.is_file():
                return str(candidate)
    return None


def _tool_env(compiler=None, extra=()):
    """A child environment whose ``PATH`` starts with the tools' own ``bin/``.

    An MSYS2/UCRT64 driver started without its prefix's ``bin`` on ``PATH``
    cannot load its runtime DLLs and exits with no output on either stream; the
    same is true of ``dbus-daemon`` and ``gdbus`` when they are found by
    absolute path.  Never let the harness talk to a real desktop bus either.
    """
    env = os.environ.copy()
    env.pop("DBUS_SYSTEM_BUS_ADDRESS", None)
    folders = []
    for item in (compiler, *extra):
        if item:
            folders.append(str(Path(item).parent))
    if folders:
        env["PATH"] = (os.pathsep.join(dict.fromkeys(folders))
                       + os.pathsep + env.get("PATH", ""))
    return env


def _pkg_config_query(pkg_config, *query):
    """One ``pkg-config`` answer, or None when it cannot give one."""
    try:
        result = subprocess.run(
            [pkg_config, *query], stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, timeout=30, check=False)
    except OSError:
        return None
    if result.returncode != 0:
        return None
    return result.stdout.decode("utf-8", "replace").strip()


def _prefix_of_flags(flags):
    """The install prefix a ``-L`` flag points into, or None."""
    match = re.search(r"-L(\S+)", flags or "")
    if not match:
        return None
    libdir = Path(match.group(1))
    return libdir.parent if libdir.name.lower() in ("lib", "lib64") else libdir


def _libdbus_for_prefix(root):
    """``(flags, prefix)`` when *root* holds the dbus-1 headers and a library.

    The header is the anchor: a package manager cannot move it without breaking
    every ``#include <dbus/dbus.h>`` consumer, while the library lives in
    ``lib``, ``lib64`` or a Debian multiarch directory.
    """
    root = Path(root)
    header = root / "include" / "dbus-1.0" / "dbus" / "dbus.h"
    if not header.is_file():
        return None
    libdirs = (root / "lib", root / "lib64",
               *sorted(root.glob("lib/*-linux-gnu*")))
    for libdir in libdirs:
        if not any(libdir.glob("libdbus-1.*")):
            continue
        flags = ["-I" + _as_posix(root / "include" / "dbus-1.0")]
        internal = libdir / "dbus-1.0" / "include"
        if internal.is_dir():
            flags.append("-I" + _as_posix(internal))
        flags.extend(("-L" + _as_posix(libdir), "-ldbus-1"))
        return " ".join(flags), _as_posix(root)
    return None


def _dbus_flags(pkg_config, compilers=()):
    """``(flags, prefix)`` for ``dbus-1``; ``("", None)`` when it is absent.

    ``pkg-config`` is the authority: it names one install's include and link
    flags, and the prefix it reports is where the driver that matches them
    lives.  When it cannot answer, the same prefixes are searched on disk, so
    a host with libdbus-1 and no ``.pc`` file is still usable.
    """
    if pkg_config:
        flags = _pkg_config_query(pkg_config, "--cflags", "--libs", "dbus-1")
        if flags and "-ldbus-1" in flags:
            prefix = (_pkg_config_query(pkg_config, "--variable=prefix",
                                        "dbus-1")
                      or _prefix_of_flags(flags))
            # pkg-config answers from its own ``bin/`` in some builds
            # (``<prefix>/bin/..``); report the directory it names, not a
            # traversal, because that is what a caller prints and compares.
            return flags, os.path.normpath(prefix) if prefix else None
    roots = []
    for compiler in compilers:
        if compiler:
            # <prefix>/bin/gcc -> <prefix>
            roots.append(Path(compiler).resolve().parent.parent)
    for variable in ("MINGW_PREFIX", "MSYSTEM_PREFIX"):
        value = os.environ.get(variable)
        if value:
            roots.append(Path(value))
    roots.extend((Path("/usr"), Path("/usr/local")))
    for root in dict.fromkeys(roots):
        obtained = _libdbus_for_prefix(root)
        if obtained:
            return obtained
    return "", None


def _gcc_in(prefix):
    """The driver installed in the same prefix as the libdbus-1 flags.

    A library lives in one prefix with the compiler that can link it.  The
    sibling wins over ``PATH`` for exactly the reason Qt's driver does in
    ``tests/qt_toolchain_support.py``: ``ld`` resolves ``-lmingw32`` (and every
    other import library) to the first match on its search path, so a driver
    from prefix A paired with ``lib/`` from prefix B links a startup object
    against an archive that does not define the symbols it asks for.  On a
    distribution the "sibling" is simply ``/usr/bin/gcc`` beside ``/usr``.
    """
    if not prefix:
        return None
    root = Path(prefix)
    if not root.is_absolute():
        return None
    root = Path(os.path.normpath(str(root)))
    for name in _GCC_NAMES:
        candidate = root / "bin" / name
        if candidate.is_file():
            return str(candidate)
    return None


def _as_posix(path):
    """A path as forward slashes, so a suggestion can be pasted into a shell."""
    return str(path).replace("\\", "/") if path else ""


def _link_failure_summary(output):
    """The one fact that says why a link failed: the symbol, or the error."""
    symbols = []
    for match in re.finditer(r"undefined reference to [`'\"]([^`'\"]+)[`'\"]",
                             output or ""):
        if match.group(1) not in symbols:
            symbols.append(match.group(1))
    if symbols:
        return "undefined reference to " + ", ".join(symbols)
    lines = [line.strip() for line in (output or "").splitlines()
             if line.strip()]
    # gcc's last line for a missing header is "compilation terminated.", which
    # says nothing; the error line above it is the fact worth quoting.
    for needle in ("fatal error:", "cannot find -l", "error:"):
        for line in lines:
            if needle in line:
                return line if len(line) <= 300 else line[:300] + "..."
    if lines:
        return lines[-1] if len(lines[-1]) <= 300 else lines[-1][:300] + "..."
    return "no output on either stream"


def _probe_link(compiler, flags, *, timeout=180):
    """Does *compiler* link a program that uses the ``dbus-1`` flags?

    Returns ``(links, output)``.  A compiler whose target does not match the
    include/lib pair fails here; that is a fact about the toolchain, and it is
    recorded instead of being discovered later as a mysterious test failure.
    """
    key = (str(compiler), flags)
    cached = _LINK_PROBES.get(key)
    if cached is not None:
        return cached
    with tempfile.TemporaryDirectory(prefix="canopy-dbus-probe-") as folder:
        source = Path(folder) / "probe.c"
        binary = Path(folder) / ("probe.exe" if os.name == "nt" else "probe")
        source.write_text(_PROBE_SOURCE, encoding="utf-8")
        command = [str(compiler), "-std=c11", str(source),
                   *shlex.split(flags or ""), "-o", str(binary)]
        try:
            built = subprocess.run(command, cwd=folder,
                                   env=_tool_env(compiler),
                                   stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT,
                                   timeout=timeout, check=False)
        except OSError as error:
            answer = (False, "cannot run %s: %s" % (compiler, error))
        else:
            answer = (built.returncode == 0 and binary.is_file(),
                      built.stdout.decode("utf-8", "replace")[-2000:])
    _LINK_PROBES[key] = answer
    return answer


_NO_FLAGS = ("no libdbus-1 for the selected compiler: no dbus-1 compile/link "
             "flags were found (pkg-config has no dbus-1, and no dbus-1.0 "
             "header exists under the compiler's prefix, /usr or /usr/local)")


def _selected_compiler(flags, prefix, explicit, *, probe=None):
    """Pick the compiler that builds the fake service, honestly.

    Returns ``(compiler, verdict, reason)``.  ``explicit`` is ``$CC``: naming a
    compiler is a decision and is never silently overridden, so a named
    compiler that cannot link is ``broken`` (fail, naming it) while a host with
    no working compiler is ``unavailable`` (skip, stating why).

    ``probe`` is resolved at call time, so a test can replace
    :func:`_probe_link` and be sure that is the probe in use.
    """
    probe = probe or _probe_link
    if explicit:
        compiler = _first(explicit)
        if compiler is None:
            return explicit, "broken", (
                "CC=%r is not an executable on this host, so the private D-Bus "
                "fake service cannot be built" % explicit)
        if not flags:
            return compiler, "unavailable", (
                "no libdbus-1 for the selected compiler: CC=%s, and " % compiler
                + _NO_FLAGS)
        links, output = probe(compiler, flags)
        if links:
            return compiler, "ready", ""
        return compiler, "broken", (
            "CC=%s cannot link dbus-1: %s.  link line: %s %s.  Set CC to the "
            "compiler that belongs to that libdbus-1 install (%s)"
            % (compiler, _link_failure_summary(output), compiler, flags,
               _as_posix(_gcc_in(prefix))
               or "the one its pkg-config reports"))

    candidates = []
    for candidate in (_gcc_in(prefix), _bin("gcc")):
        if candidate and candidate not in candidates:
            candidates.append(candidate)
    if not candidates:
        return None, "unavailable", (
            "no C compiler on this host to build the private D-Bus fake "
            "service (looked in the libdbus-1 prefix and on PATH)")
    if not flags:
        return candidates[0], "unavailable", _NO_FLAGS
    failures = []
    for compiler in candidates:
        links, output = probe(compiler, flags)
        if links:
            return compiler, "ready", ""
        failures.append("%s cannot link %s (%s)"
                        % (compiler, flags, _link_failure_summary(output)))
    return candidates[0], "unavailable", (
        "no libdbus-1 for the selected compiler: %s.  Install libdbus-1 for "
        "one of them, or set CC to a compiler that has it"
        % "; ".join(failures))


def capabilities():
    """Report which host tools the harness needs and whether they can link."""
    explicit = os.environ.get("CC")
    cached = _CAPABILITIES.get(explicit)
    if cached is not None:
        return dict(cached)
    dbus_daemon = _bin("dbus-daemon")
    gdbus = _bin("gdbus")
    pkg_config = _bin("pkg-config") or _bin("pkgconf")
    flags, prefix = _dbus_flags(pkg_config, (_first(explicit), _bin("gcc")))
    gcc, verdict, reason = _selected_compiler(flags, prefix, explicit)

    missing = [name for name, found in (("dbus-daemon", dbus_daemon),
                                        ("gdbus", gdbus)) if not found]
    if missing:
        # A tool that is not installed at all is a missing toolchain whatever
        # the compiler says; the skip names it instead of the compiler.
        verdict = "unavailable"
        reason = ("private D-Bus harness unavailable: %s not found on this "
                  "host" % " and ".join(missing))

    answer = {
        "dbus_daemon": dbus_daemon,
        "gdbus": gdbus,
        "gcc": gcc,
        "pkg_config": pkg_config,
        "dbus_pc": bool(flags),
        "dbus_flags": flags,
        "prefix": prefix,
        "verdict": verdict,
        "reason": reason,
        "available": verdict == "ready",
    }
    _CAPABILITIES[explicit] = answer
    return dict(answer)


def available():
    return capabilities()["verdict"] == "ready"


def skip_reason():
    """The one sentence to skip with, or None when the harness must not skip.

    ``unavailable`` is the only skipping verdict.  A compiler the caller named
    that cannot link is ``broken``: returning None there is what makes the
    end-to-end tests fail and name it instead of quietly skipping.
    """
    caps = capabilities()
    return caps["reason"] if caps["verdict"] == "unavailable" else None


# ---------------------------------------------------------------------------
# The fake service. libdbus low-level API; ~150 lines, no generated code.
# ---------------------------------------------------------------------------
_SERVICE_C = r"""
#include <dbus/dbus.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define BUS_NAME "org.freedesktop.Notifications"
#define OBJECT_PATH "/org/freedesktop/Notifications"
#define INTERFACE "org.freedesktop.Notifications"

static FILE *g_log = NULL;
static dbus_uint32_t g_next_id = 1;

static void log_open(void)
{
    const char *path = getenv("CANOPY_NOTIFY_LOG");
    if (path && *path)
        g_log = fopen(path, "a");
}

static void scrub(char *text)
{
    if (!text) return;
    for (char *p = text; *p; ++p) {
        if (*p == '\t' || *p == '\n' || *p == '\r')
            *p = ' ';
    }
}

static void log_notify(dbus_uint32_t id, const char *app, const char *summary,
                       const char *body, int urgency, const char *category,
                       dbus_uint32_t expire, dbus_uint32_t replaces)
{
    if (!g_log) return;
    char *a = strdup(app ? app : "");
    char *s = strdup(summary ? summary : "");
    char *b = strdup(body ? body : "");
    char *c = strdup(category ? category : "");
    scrub(a); scrub(s); scrub(b); scrub(c);
    fprintf(g_log, "NOTIFY\t%u\t%s\t%s\t%s\t%d\t%s\t%u\t%u\t%ld\n",
            id, a, s, b, urgency, c, expire, replaces, (long) time(NULL));
    fflush(g_log);
    free(a); free(s); free(b); free(c);
}

static void log_line(const char *kind, dbus_uint32_t id)
{
    if (!g_log) return;
    fprintf(g_log, "%s\t%u\t%ld\n", kind, id, (long) time(NULL));
    fflush(g_log);
}

static void send_reply(DBusConnection *conn, DBusMessage *reply)
{
    if (reply) {
        dbus_connection_send(conn, reply, NULL);
        dbus_message_unref(reply);
    }
}

static DBusHandlerResult handle_notify(DBusConnection *conn, DBusMessage *msg)
{
    DBusMessageIter it, actions, hints, entry, variant;
    const char *app = "", *icon = "", *summary = "", *body = "";
    const char *category = "";
    dbus_uint32_t replaces = 0, expire = 0;
    int urgency = -1;
    int has_urgency = 0;

    if (!dbus_message_iter_init(msg, &it))
        return DBUS_HANDLER_RESULT_HANDLED;
    dbus_message_iter_get_basic(&it, &app);
    dbus_message_iter_next(&it);
    dbus_message_iter_get_basic(&it, &replaces);
    dbus_message_iter_next(&it);
    dbus_message_iter_get_basic(&it, &icon);
    dbus_message_iter_next(&it);
    dbus_message_iter_get_basic(&it, &summary);
    dbus_message_iter_next(&it);
    dbus_message_iter_get_basic(&it, &body);
    dbus_message_iter_next(&it);

    if (dbus_message_iter_get_arg_type(&it) == DBUS_TYPE_ARRAY) {
        dbus_message_iter_recurse(&it, &actions);
    }
    dbus_message_iter_next(&it);

    if (dbus_message_iter_get_arg_type(&it) == DBUS_TYPE_ARRAY) {
        dbus_message_iter_recurse(&it, &hints);
        while (dbus_message_iter_get_arg_type(&hints) == DBUS_TYPE_DICT_ENTRY) {
            const char *key = NULL;
            dbus_message_iter_recurse(&hints, &entry);
            dbus_message_iter_get_basic(&entry, &key);
            dbus_message_iter_next(&entry);
            dbus_message_iter_recurse(&entry, &variant);
            int vt = dbus_message_iter_get_arg_type(&variant);
            if (key && strcmp(key, "urgency") == 0 && vt == DBUS_TYPE_BYTE) {
                unsigned char value = 0;
                dbus_message_iter_get_basic(&variant, &value);
                urgency = (int) value;
                has_urgency = 1;
            } else if (key && strcmp(key, "category") == 0
                       && vt == DBUS_TYPE_STRING) {
                const char *value = "";
                dbus_message_iter_get_basic(&variant, &value);
                category = value ? value : "";
            }
            dbus_message_iter_next(&hints);
        }
    }
    dbus_message_iter_next(&it);
    dbus_message_iter_get_basic(&it, &expire);

    dbus_uint32_t id = replaces != 0 ? replaces : g_next_id++;
    log_notify(id, app, summary, body, has_urgency ? urgency : -1,
               category, expire, replaces);

    DBusMessage *reply = dbus_message_new_method_return(msg);
    if (reply) {
        dbus_message_append_args(reply, DBUS_TYPE_UINT32, &id,
                                 DBUS_TYPE_INVALID);
    }
    send_reply(conn, reply);
    return DBUS_HANDLER_RESULT_HANDLED;
}

static DBusHandlerResult handle_close(DBusConnection *conn, DBusMessage *msg)
{
    dbus_uint32_t id = 0;
    DBusMessageIter it;
    if (dbus_message_iter_init(msg, &it))
        dbus_message_iter_get_basic(&it, &id);
    log_line("CLOSE", id);

    DBusMessage *signal = dbus_message_new_signal(OBJECT_PATH, INTERFACE,
                                                  "NotificationClosed");
    if (signal) {
        dbus_uint32_t reason = 3;
        dbus_message_append_args(signal, DBUS_TYPE_UINT32, &id,
                                 DBUS_TYPE_UINT32, &reason,
                                 DBUS_TYPE_INVALID);
        dbus_connection_send(conn, signal, NULL);
        dbus_message_unref(signal);
    }
    log_line("SIGNAL_CLOSED", id);

    DBusMessage *reply = dbus_message_new_method_return(msg);
    send_reply(conn, reply);
    return DBUS_HANDLER_RESULT_HANDLED;
}

static DBusHandlerResult handle(DBusConnection *conn, DBusMessage *msg,
                                void *data)
{
    (void) data;
    if (dbus_message_is_method_call(msg, INTERFACE, "Notify"))
        return handle_notify(conn, msg);
    if (dbus_message_is_method_call(msg, INTERFACE, "CloseNotification"))
        return handle_close(conn, msg);

    if (dbus_message_is_method_call(msg, INTERFACE, "GetCapabilities")) {
        const char *caps[] = {"body", "body-markup", "actions", "persistence"};
        DBusMessage *reply = dbus_message_new_method_return(msg);
        if (reply) {
            dbus_message_append_args(reply, DBUS_TYPE_ARRAY, DBUS_TYPE_STRING,
                                     &caps, 4, DBUS_TYPE_INVALID);
        }
        send_reply(conn, reply);
        return DBUS_HANDLER_RESULT_HANDLED;
    }
    if (dbus_message_is_method_call(msg, INTERFACE, "GetServerInformation")) {
        const char *name = "canopy-fake-notify";
        const char *vendor = "Canopy QA";
        const char *version = "1.0";
        const char *spec = "1.2";
        DBusMessage *reply = dbus_message_new_method_return(msg);
        if (reply) {
            dbus_message_append_args(reply,
                DBUS_TYPE_STRING, &name, DBUS_TYPE_STRING, &vendor,
                DBUS_TYPE_STRING, &version, DBUS_TYPE_STRING, &spec,
                DBUS_TYPE_INVALID);
        }
        send_reply(conn, reply);
        return DBUS_HANDLER_RESULT_HANDLED;
    }
    if (dbus_message_is_method_call(msg, "org.freedesktop.DBus.Peer", "Ping")) {
        send_reply(conn, dbus_message_new_method_return(msg));
        return DBUS_HANDLER_RESULT_HANDLED;
    }
    return DBUS_HANDLER_RESULT_NOT_YET_HANDLED;
}

int main(void)
{
    DBusError error;
    dbus_error_init(&error);
    log_open();

    DBusConnection *conn = dbus_bus_get(DBUS_BUS_SESSION, &error);
    if (!conn) {
        fprintf(stderr, "connect: %s\n",
                dbus_error_is_set(&error) ? error.message : "unknown");
        return 2;
    }
    dbus_connection_set_exit_on_disconnect(conn, 0);

    int request = dbus_bus_request_name(conn, BUS_NAME,
                                        DBUS_NAME_FLAG_DO_NOT_QUEUE, &error);
    if (dbus_error_is_set(&error) || request != DBUS_REQUEST_NAME_REPLY_PRIMARY_OWNER) {
        fprintf(stderr, "own name: %s\n",
                dbus_error_is_set(&error) ? error.message : "not owner");
        return 3;
    }
    if (!dbus_connection_register_object_path(conn, OBJECT_PATH,
                                              &(DBusObjectPathVTable){
                                                  .message_function = handle},
                                              NULL)) {
        fprintf(stderr, "register path failed\n");
        return 4;
    }

    fprintf(stdout, "READY\n");
    fflush(stdout);

    while (dbus_connection_read_write_dispatch(conn, 200))
        ;
    return 0;
}
"""


@dataclass(frozen=True)
class NotificationCall:
    """One ``Notify`` the fake service actually received."""

    id: int
    app: str
    summary: str
    body: str
    urgency: object
    category: str
    expire_timeout: int
    replaces_id: int
    arrival_epoch: int
    closed: bool
    signal_sent: bool

    def translate_args(self):
        """Return the eight raw ``Notify`` arguments, in D-Bus order."""
        return (self.app, self.replaces_id, "", self.summary, self.body,
                [], self._hints(), self.expire_timeout)

    def _hints(self):
        hints = {}
        if self.urgency is not None:
            hints["urgency"] = self.urgency
        if self.category:
            hints["category"] = self.category
        return hints


def _encode_path(path):
    """Percent-encode a native path for a ``unix:path=`` D-Bus address."""
    text = str(path).replace("\\", "/")
    return quote(text, safe="/._-")


class FakeNotificationServer:
    """A real private bus plus a real (tiny) notification service on it."""

    def __init__(self, workdir=None):
        self._tmp = None
        self._root = Path(workdir) if workdir else None
        self._daemon = None
        self._service = None
        self._binary = None
        self.address = None
        self.log_path = None
        self._caps = capabilities()

    # -- lifecycle -------------------------------------------------------
    def start(self):
        if self._caps["verdict"] != "ready":
            raise HarnessError(self._caps["reason"]
                               or "private D-Bus harness is unavailable")
        try:
            self._start()
        except BaseException:
            # A half-built harness must not outlive the attempt.  Every step
            # after the daemon is spawned (compile, service start, name
            # acquisition) can fail, and nothing else holds a handle to the
            # bus: without this teardown the daemon survives the test run and
            # accumulates one process per attempt.
            self._teardown()
            raise
        return self

    def _teardown(self):
        """``stop()`` without masking the failure that triggered it."""
        try:
            self.stop()
        except HarnessError as reap_error:  # pragma: no cover - host pathology
            print("notification_source: teardown after failed start: %s"
                  % reap_error, file=sys.stderr)

    def _start(self):
        if self._root is None:
            self._tmp = tempfile.TemporaryDirectory(prefix="canopy-notify-bus-")
            self._root = Path(self._tmp.name)
        self._root.mkdir(parents=True, exist_ok=True)
        sock = self._root / "bus.sock"
        conf = self._root / "bus.conf"
        conf.write_text(
            '<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-Bus Bus '
            'Configuration 1.0//EN" '
            '"http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">\n'
            '<busconfig>\n'
            '  <type>session</type>\n'
            '  <listen>unix:path=%s</listen>\n'
            '  <auth>EXTERNAL</auth>\n'
            '  <policy context="default">\n'
            '    <allow send_destination="*" eavesdrop="true"/>\n'
            '    <allow eavesdrop="true"/>\n'
            '    <allow own="*"/>\n'
            '  </policy>\n'
            '</busconfig>\n' % _encode_path(sock),
            encoding="utf-8")
        try:
            sock.unlink()
        except OSError:
            pass

        self._daemon = subprocess.Popen(
            [self._caps["dbus_daemon"], "--config-file", str(conf),
             "--nofork", "--print-address=1", "--print-pid=1"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env=self._env())
        address = self._daemon.stdout.readline().decode("utf-8", "replace").strip()
        pid_line = self._daemon.stdout.readline()  # pid, unused
        if not address.startswith("unix:path="):
            raise HarnessError("private bus did not print a unix address: %r"
                               % address)
        self.address = address

        self._binary = self._compile_service()
        self.log_path = self._root / "notify.log"
        self.log_path.write_text("", encoding="utf-8")
        env = self._env()
        env["CANOPY_NOTIFY_LOG"] = str(self.log_path)
        self._service = subprocess.Popen(
            [str(self._binary)], stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, env=env)
        self._wait_for_owner()

    def _env(self):
        # The service links against libdbus-1 and needs the toolchain's DLL
        # directory on PATH when it is launched; dbus-daemon and gdbus are
        # found by absolute path and need theirs too.  Compilation, the bus and
        # the client all use this rule.  _tool_env also drops any system-bus
        # address inherited from the developer's desktop session.
        env = _tool_env(self._caps.get("gcc"),
                        extra=(self._caps.get("gdbus"),
                               self._caps.get("dbus_daemon")))
        if self.address:
            env["DBUS_SESSION_BUS_ADDRESS"] = self.address
        return env

    def _compile_service(self):
        source = self._root / "notify_service.c"
        binary = self._root / ("notify_service.exe"
                               if os.name == "nt" else "notify_service")
        if binary.is_file():
            return binary
        source.write_text(_SERVICE_C, encoding="utf-8")
        compiler = self._caps["gcc"]
        flags = shlex.split(self._caps["dbus_flags"])
        command = [compiler, "-std=c11", "-O1", str(source), *flags,
                   "-o", str(binary)]
        built = subprocess.run(command, cwd=str(self._root), env=self._env(),
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               timeout=180, check=False)
        if built.returncode != 0:
            output = built.stdout.decode("utf-8", "replace")
            raise HarnessError(
                "fake notification service compile failed: %s\n"
                "  link line: %s\n"
                "  compiler:  %s\n"
                "  the probe linked this toolchain, so the service source or"
                " flags are wrong, not the compiler selection\n"
                "  compiler output (last 3000 characters):\n%s"
                % (self._caps["reason"] or _link_failure_summary(output),
                   shlex.join(str(part) for part in command), compiler,
                   output[-3000:]))
        return binary

    def _wait_for_owner(self, timeout=10.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self._service.poll() is not None:
                err = self._service.stderr.read().decode("utf-8", "replace")
                raise HarnessError("fake service exited early: " + err)
            try:
                owner = self._gdbus(
                    ["call", "--session", "--dest", "org.freedesktop.DBus",
                     "--object-path", "/org/freedesktop/DBus",
                     "--method", "org.freedesktop.DBus.GetNameOwner",
                     BUS_NAME], timeout=5)
            except HarnessError:
                owner = ""
            if re.search(r":\d+\.\d+", owner):
                return
            time.sleep(0.1)
        raise HarnessError("fake service never owned " + BUS_NAME)

    def stop(self):
        # Detach first so a second call (a failed start followed by tearDown,
        # or __exit__ after a raise) cannot try to reap the same handle twice
        # or leave the daemon half-terminated.
        service, self._service = self._service, None
        daemon, self._daemon = self._daemon, None
        # A failed start has already recorded the dead bus address; clearing it
        # keeps a later start() from handing a stale socket to gdbus.
        self.address = None
        self.log_path = None
        for proc in (service, daemon):
            if proc is not None:
                self._reap(proc)
        if self._tmp is not None:
            self._tmp.cleanup()
            self._tmp = None

    @staticmethod
    def _reap(proc):
        """Terminate ``proc`` and wait until the OS reports it gone."""
        try:
            if proc.poll() is None:
                proc.terminate()
            proc.wait(timeout=5)
        except Exception:
            try:
                proc.kill()
                proc.wait(timeout=5)
            except Exception:
                pass
        for stream in (proc.stdout, proc.stderr):
            try:
                if stream is not None:
                    stream.close()
            except Exception:
                pass
        if proc.poll() is None:
            raise HarnessError("harness process %d did not exit" % proc.pid)

    def __enter__(self):
        return self.start()

    def __exit__(self, *exc):
        self._teardown()
        return False

    # -- client ----------------------------------------------------------
    def _gdbus(self, args, timeout=20):
        command = [self._caps["gdbus"], *args]
        try:
            result = subprocess.run(command, env=self._env(),
                                    stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE,
                                    timeout=timeout, check=False)
        except subprocess.TimeoutExpired:
            raise HarnessError("gdbus timed out: " + " ".join(args)) from None
        if result.returncode != 0:
            raise HarnessError(
                "gdbus failed (%d): %s" % (
                    result.returncode,
                    result.stderr.decode("utf-8", "replace")[-1000:]))
        return result.stdout.decode("utf-8", "replace").strip()

    def get_server_information(self):
        return self._gdbus([
            "call", "--session", "--dest", BUS_NAME,
            "--object-path", OBJECT_PATH,
            "--method", INTERFACE + ".GetServerInformation"])

    def get_name_owner(self):
        return self._gdbus([
            "call", "--session", "--dest", "org.freedesktop.DBus",
            "--object-path", "/org/freedesktop/DBus",
            "--method", "org.freedesktop.DBus.GetNameOwner", BUS_NAME])

    def list_names(self):
        return self._gdbus([
            "call", "--session", "--dest", "org.freedesktop.DBus",
            "--object-path", "/org/freedesktop/DBus",
            "--method", "org.freedesktop.DBus.ListNames"])

    def notify(self, app, summary, body, *, urgency=None, category=None,
               expire_timeout=5000, replaces_id=0):
        hints = []
        if urgency is not None:
            hints.append("'urgency': <byte %d>" % int(urgency))
        if category is not None:
            escaped = str(category).replace("\\", "\\\\").replace("'", "\\'")
            hints.append("'category': <'%s'>" % escaped)
        hint_text = "{" + ", ".join(hints) + "}"
        output = self._gdbus([
            "call", "--session", "--dest", BUS_NAME,
            "--object-path", OBJECT_PATH, "--method", INTERFACE + ".Notify",
            str(app), "uint32 %d" % int(replaces_id), "",
            str(summary), str(body), "[]", hint_text,
            "int32 %d" % int(expire_timeout)])
        match = re.search(r"uint32\s+(\d+)", output)
        if not match:
            raise HarnessError("Notify returned no id: " + output)
        return int(match.group(1))

    def close(self, notification_id):
        self._gdbus([
            "call", "--session", "--dest", BUS_NAME,
            "--object-path", OBJECT_PATH,
            "--method", INTERFACE + ".CloseNotification",
            "uint32 %d" % int(notification_id)])

    # -- observation -----------------------------------------------------
    def raw_log(self):
        if not self.log_path or not self.log_path.is_file():
            return []
        return self.log_path.read_text(encoding="utf-8").splitlines()

    def calls(self):
        """Every received ``Notify``, in arrival order, with close markers."""
        closed = set()
        signals = set()
        for line in self.raw_log():
            parts = line.split("\t")
            if parts[0] == "CLOSE" and len(parts) >= 2:
                closed.add(int(parts[1]))
            elif parts[0] == "SIGNAL_CLOSED" and len(parts) >= 2:
                signals.add(int(parts[1]))
        calls = []
        for line in self.raw_log():
            parts = line.split("\t")
            if parts[0] != "NOTIFY" or len(parts) < 10:
                continue
            identifier = int(parts[1])
            calls.append(NotificationCall(
                id=identifier, app=parts[2], summary=parts[3], body=parts[4],
                urgency=(int(parts[5]) if parts[5] not in ("", "-1") else None),
                category=parts[6], expire_timeout=int(parts[7]),
                replaces_id=int(parts[8]), arrival_epoch=int(parts[9]),
                closed=identifier in closed,
                signal_sent=identifier in signals))
        return calls

    def last_call(self):
        calls = self.calls()
        if not calls:
            raise HarnessError("no Notify reached the fake service")
        return calls[-1]
