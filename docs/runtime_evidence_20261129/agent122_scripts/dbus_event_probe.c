/* Real D-Bus guest event producer + listener, compiled in the guest.
   Emits signals on the real session bus and records delivery through a
   libdbus filter. Not a synthetic decision log. */
#include <dbus/dbus.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <sys/time.h>

static int delivered = 0;
static int expected = 0;
static FILE *logf = NULL;

static double mono_ms(void) {
    struct timespec ts; clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec * 1000.0 + ts.tv_nsec / 1e6;
}
static void stamp(char *buf, size_t n) {
    struct timeval tv; gettimeofday(&tv, NULL);
    snprintf(buf, n, "%ld.%06ld", (long)tv.tv_sec, (long)tv.tv_usec);
}
static DBusHandlerResult filter(DBusConnection *c, DBusMessage *m, void *u) {
    (void)c; (void)u;
    if (dbus_message_is_signal(m, "org.canopy.stress.Event", "GuestEvent")) {
        const char *tag = "", *seq = "", *t0 = "";
        DBusMessageIter it;
        if (dbus_message_iter_init(m, &it)) {
            if (dbus_message_iter_get_arg_type(&it) == DBUS_TYPE_STRING) dbus_message_iter_get_basic(&it, &tag);
            if (dbus_message_iter_next(&it) && dbus_message_iter_get_arg_type(&it) == DBUS_TYPE_STRING) dbus_message_iter_get_basic(&it, &seq);
            if (dbus_message_iter_next(&it) && dbus_message_iter_get_arg_type(&it) == DBUS_TYPE_STRING) dbus_message_iter_get_basic(&it, &t0);
        }
        char ts[64]; stamp(ts, sizeof ts);
        delivered++;
        fprintf(logf, "DELIVERED ts=%s mono_ms=%.3f pid=%d seq=%s source=%s emitted_ms=%s delivered_total=%d\n",
                ts, mono_ms(), (int)getpid(), seq, tag, t0, delivered);
        fflush(logf);
        return DBUS_HANDLER_RESULT_HANDLED;
    }
    return DBUS_HANDLER_RESULT_NOT_YET_HANDLED;
}
int main(int argc, char **argv) {
    int n = argc > 1 ? atoi(argv[1]) : 12;
    const char *addr = argc > 2 ? argv[2] : NULL;
    if (addr) setenv("DBUS_SESSION_BUS_ADDRESS", addr, 1);
    char path[256]; snprintf(path, sizeof path, "%s/dbus_events_%d.log",
        getenv("CANOPY_OUT") ? getenv("CANOPY_OUT") : ".", (int)getpid());
    logf = fopen(path, "w");
    if (!logf) { perror("fopen"); return 2; }
    DBusError err; dbus_error_init(&err);
    DBusConnection *conn = dbus_bus_get(DBUS_BUS_SESSION, &err);
    if (!conn || dbus_error_is_set(&err)) { fprintf(stderr, "bus_connect: %s\n", err.message); return 3; }
    int req = dbus_bus_request_name(conn, "org.canopy.stress.probe122", DBUS_NAME_FLAG_REPLACE_EXISTING, &err);
    dbus_bus_add_match(conn, "type='signal',interface='org.canopy.stress.Event',member='GuestEvent'", &err);
    dbus_connection_add_filter(conn, filter, NULL, NULL);
    char ts[64]; stamp(ts, sizeof ts);
    fprintf(logf, "BUS_READY ts=%s pid=%d unique=%s request_name=%d expected=%d\n",
            ts, (int)getpid(), dbus_bus_get_unique_name(conn), req, n);
    fflush(logf);
    expected = n;
    for (int i = 1; i <= n; i++) {
        DBusMessage *m = dbus_message_new_signal("/org/canopy/stress", "org.canopy.stress.Event", "GuestEvent");
        char seq[32], t0[64]; snprintf(seq, sizeof seq, "%d", i); snprintf(t0, sizeof t0, "%.3f", mono_ms());
        const char *tag = "probe122";
        dbus_message_append_args(m, DBUS_TYPE_STRING, &tag, DBUS_TYPE_STRING, &seq, DBUS_TYPE_STRING, &t0, DBUS_TYPE_INVALID);
        DBusError e2; dbus_error_init(&e2);
        dbus_uint32_t serial = 0;
        dbus_connection_send(conn, m, &serial);
        dbus_connection_flush(conn);
        dbus_message_unref(m);
        stamp(ts, sizeof ts);
        fprintf(logf, "SENT ts=%s pid=%d seq=%d serial=%u mono_ms=%.3f\n", ts, (int)getpid(), i, serial, mono_ms());
        fflush(logf);
        /* pump bus so our own filter observes the real delivery */
        dbus_connection_read_write_dispatch(conn, 20);
    }
    struct timespec deadline; clock_gettime(CLOCK_MONOTONIC, &deadline);
    deadline.tv_sec += 5;
    while (delivered < expected) {
        struct timespec now; clock_gettime(CLOCK_MONOTONIC, &now);
        if (now.tv_sec > deadline.tv_sec) break;
        dbus_connection_read_write_dispatch(conn, 100);
    }
    stamp(ts, sizeof ts);
    fprintf(logf, "RESULT ts=%s pid=%d sent=%d delivered=%d status=%s\n", ts, (int)getpid(), n, delivered,
            delivered == n ? "PASS_REAL_DBUS_DELIVERY" : "FAIL_PARTIAL_DELIVERY");
    fflush(logf); fclose(logf);
    dbus_connection_unref(conn); dbus_error_free(&err);
    return delivered == n ? 0 : 1;
}
