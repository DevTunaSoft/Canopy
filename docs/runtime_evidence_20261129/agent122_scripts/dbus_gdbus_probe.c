/* Compiled GDBus guest producer + listener.
   Emits real signals on the guest session bus and records each delivery made
   by the bus through a GDBus signal subscription. No synthetic decision log. */
#include <gio/gio.h>
#include <stdio.h>
#include <stdarg.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static GMainLoop *loop = NULL;
static int expected = 0, delivered = 0, sent = 0;
static FILE *logf = NULL;

static void log_line(const char *fmt, ...) {
    va_list ap; va_start(ap, fmt); vfprintf(logf, fmt, ap); va_end(ap);
    fflush(logf);
}
static void stamp(GDateTime **dt) {
    if (*dt) g_date_time_unref(*dt);
    *dt = g_date_time_new_now_utc();
}
static gboolean timeout_cb(gpointer data) {
    (void)data;
    if (g_main_loop_is_running(loop)) g_main_loop_quit(loop);
    return G_SOURCE_REMOVE;
}
static void on_signal(GDBusConnection *conn, const gchar *sender, const gchar *path,
                      const gchar *iface, const gchar *member, GVariant *params,
                      gpointer user_data) {
    (void)conn; (void)user_data;
    const gchar *tag = "", *seq = "", *emitted = "";
    g_variant_get(params, "(&s&s&s)", &tag, &seq, &emitted);
    GDateTime *dt = NULL; stamp(&dt);
    gchar *ts = g_date_time_format(dt, "%Y-%m-%dT%H:%M:%S.%fZ");
    delivered++;
    log_line("DELIVERED ts=%s mono_us=%ld pid=%d seq=%s source=%s sender=%s path=%s emitted_us=%s delivered_total=%d\n",
             ts, (long)g_get_monotonic_time(), (int)getpid(), seq, tag, sender, path, emitted, delivered);
    g_free(ts); g_date_time_unref(dt);
    if (delivered >= expected && g_main_loop_is_running(loop)) g_main_loop_quit(loop);
}
int main(int argc, char **argv) {
    int n = argc > 1 ? atoi(argv[1]) : 24;
    expected = n;
    const char *outdir = getenv("CANOPY_OUT") ? getenv("CANOPY_OUT") : ".";
    char path[512];
    snprintf(path, sizeof path, "%s/dbus_events_%d.log", outdir, (int)getpid());
    logf = fopen(path, "w");
    if (!logf) { perror("fopen"); return 2; }
    GError *err = NULL;
    GDBusConnection *conn = g_bus_get_sync(G_BUS_TYPE_SESSION, NULL, &err);
    if (!conn) { fprintf(stderr, "g_bus_get_sync: %s\n", err ? err->message : "?"); return 3; }
    guint owner = g_bus_own_name_on_connection(conn, "org.canopy.stress.probe122",
                                               G_BUS_NAME_OWNER_FLAGS_REPLACE, NULL, NULL, NULL, NULL);
    guint sub = g_dbus_connection_signal_subscribe(conn, NULL, "org.canopy.stress.Event",
                     "GuestEvent", NULL, NULL, G_DBUS_SIGNAL_FLAGS_NONE, on_signal, NULL, NULL);
    GDateTime *dt = NULL; stamp(&dt);
    gchar *ts = g_date_time_format(dt, "%Y-%m-%dT%H:%M:%S.%fZ");
    log_line("BUS_READY ts=%s pid=%d unique=%s owner_id=%u subscription_id=%u expected=%d\n",
             ts, (int)getpid(), g_dbus_connection_get_unique_name(conn), owner, sub, n);
    g_free(ts); g_date_time_unref(dt);
    loop = g_main_loop_new(NULL, FALSE);
    for (int i = 1; i <= n; i++) {
        gchar seq[32], emitted[64];
        g_snprintf(seq, sizeof seq, "%d", i);
        g_snprintf(emitted, sizeof emitted, "%ld", (long)g_get_monotonic_time());
        GVariantBuilder b;
        g_variant_builder_init(&b, G_VARIANT_TYPE("(sss)"));
        g_variant_builder_add(&b, "s", "probe122");
        g_variant_builder_add(&b, "s", seq);
        g_variant_builder_add(&b, "s", emitted);
        GError *e2 = NULL;
        gboolean ok = g_dbus_connection_emit_signal(conn, NULL, "/org/canopy/stress",
             "org.canopy.stress.Event", "GuestEvent", g_variant_builder_end(&b), &e2);
        if (!ok) { log_line("EMIT_ERROR seq=%d err=%s\n", i, e2 ? e2->message : "?"); if (e2) g_error_free(e2); }
        GDateTime *d2 = NULL; stamp(&d2);
        gchar *t2 = g_date_time_format(d2, "%Y-%m-%dT%H:%M:%S.%fZ");
        log_line("SENT ts=%s pid=%d seq=%d mono_us=%ld ok=%d\n", t2, (int)getpid(), i,
                 (long)g_get_monotonic_time(), ok ? 1 : 0);
        g_free(t2); g_date_time_unref(d2);
        sent++;
        /* let the main context actually dispatch the real bus messages */
        while (g_main_context_pending(NULL)) g_main_context_iteration(NULL, FALSE);
        g_usleep(30000);
    }
    g_timeout_add(7000, timeout_cb, NULL);
    g_main_loop_run(loop);
    GDateTime *d3 = NULL; stamp(&d3);
    gchar *t3 = g_date_time_format(d3, "%Y-%m-%dT%H:%M:%S.%fZ");
    log_line("RESULT ts=%s pid=%d sent=%d delivered=%d status=%s\n", t3, (int)getpid(), sent, delivered,
             delivered == expected ? "PASS_REAL_DBUS_DELIVERY" : "FAIL_PARTIAL_DELIVERY");
    g_free(t3); g_date_time_unref(d3);
    fclose(logf);
    g_dbus_connection_signal_unsubscribe(conn, sub);
    g_bus_unown_name(owner);
    g_main_loop_unref(loop);
    g_object_unref(conn);
    return delivered == expected ? 0 : 1;
}
