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
"""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import re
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
]

BUS_NAME = "org.freedesktop.Notifications"
OBJECT_PATH = "/org/freedesktop/Notifications"
INTERFACE = BUS_NAME

_UCrt = "C:/msys64/ucrt64/bin"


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


def _bin(name):
    return _first(name, _UCrt + "/" + name + ".exe" if "." not in name else None)


def capabilities():
    """Report which host tools the harness needs and whether they exist."""
    dbus_daemon = _bin("dbus-daemon")
    gdbus = _bin("gdbus")
    gcc = _first(os.environ.get("CC"), _bin("gcc"), "C:/msys64/ucrt64/bin/gcc.exe")
    pkg_config = _bin("pkg-config")
    dbus_cflags = dbus_libs = ""
    dbus_pc = False
    if pkg_config:
        try:
            result = subprocess.run(
                [pkg_config, "--cflags", "--libs", "dbus-1"],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                timeout=30, check=False)
            if result.returncode == 0:
                text = result.stdout.decode("utf-8", "replace").strip()
                dbus_cflags = text
                dbus_pc = "dbus-1" in text
        except OSError:
            pass
    if gcc and not dbus_cflags:
        # Fall back to the standard MSYS2 UCRT64 layout when pkg-config is
        # absent but the headers/libs are installed.
        header = Path("C:/msys64/ucrt64/include/dbus-1.0/dbus/dbus.h")
        lib = Path("C:/msys64/ucrt64/lib/libdbus-1.dll.a")
        if header.is_file() and lib.is_file():
            dbus_cflags = (
                "-IC:/msys64/ucrt64/include/dbus-1.0 "
                "-IC:/msys64/ucrt64/lib/dbus-1.0/include "
                "-LC:/msys64/ucrt64/lib -ldbus-1")
            dbus_pc = True
    return {
        "dbus_daemon": dbus_daemon,
        "gdbus": gdbus,
        "gcc": gcc,
        "pkg_config": pkg_config,
        "dbus_pc": dbus_pc,
        "dbus_flags": dbus_cflags,
        "available": bool(dbus_daemon and gdbus and gcc and dbus_pc),
    }


def available():
    return capabilities()["available"]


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
        if not self._caps["available"]:
            raise HarnessError("private D-Bus harness is unavailable: %r"
                               % (self._caps,))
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
        env = os.environ.copy()
        # Never let the harness talk to a real desktop bus.
        env.pop("DBUS_SYSTEM_BUS_ADDRESS", None)
        # The service is linked against libdbus-1 and needs the toolchain's
        # DLL directory on PATH when it is launched (MSYS2 is not on PATH in
        # every host shell). Compilation and execution use the same rule.
        gcc = self._caps.get("gcc")
        if gcc:
            env["PATH"] = (str(Path(gcc).parent) + os.pathsep
                           + env.get("PATH", ""))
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
        flags = self._caps["dbus_flags"].split()
        command = [self._caps["gcc"], "-std=c11", "-O1", str(source), *flags,
                   "-o", str(binary)]
        env = self._env()
        env["PATH"] = (str(Path(self._caps["gcc"]).parent) + os.pathsep
                       + env.get("PATH", ""))
        built = subprocess.run(command, cwd=str(self._root), env=env,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               timeout=180, check=False)
        if built.returncode != 0:
            raise HarnessError("fake notification service compile failed:\n"
                               + built.stdout.decode("utf-8", "replace")[-3000:])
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
