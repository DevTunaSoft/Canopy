/* Deterministic fake GIO library for the SystemAppLauncher fixture.
 * Every call is appended to a log as "<event> <desktop-id>" so the harness can
 * prove exactly which desktop ID each dock label reached. No desktop database,
 * no process launch, no shell, no user application is involved.
 */
#include <gio/gdesktopappinfo.h>
#include <fake_gio_test_api.h>

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

struct _GAppInfo {
    char id[256];
};

static char available_csv[4096];
static char failing_csv[4096];
static char log_path[1024];

void fake_gio_reset_log(void);

void fake_gio_configure(const char *available, const char *failing,
                        const char *path) {
    snprintf(available_csv, sizeof available_csv, "%s", available ? available : "");
    snprintf(failing_csv, sizeof failing_csv, "%s", failing ? failing : "");
    snprintf(log_path, sizeof log_path, "%s", path ? path : "");
    fake_gio_reset_log();
}

void fake_gio_reset_log(void) {
    if (!log_path[0])
        return;
    FILE *file = fopen(log_path, "w");
    if (file)
        fclose(file);
}

static void record(const char *event, const char *id) {
    if (!log_path[0])
        return;
    FILE *file = fopen(log_path, "a");
    if (!file)
        return;
    fprintf(file, "%s %s\n", event, id ? id : "");
    fclose(file);
}

/* Exact comma-separated token match; no substring or prefix matches. */
static int csv_contains(const char *csv, const char *needle) {
    if (!csv || !needle || !*needle)
        return 0;
    size_t wanted = strlen(needle);
    const char *cursor = csv;
    while (*cursor) {
        while (*cursor == ',' || *cursor == ' ' || *cursor == '\t')
            ++cursor;
        const char *start = cursor;
        while (*cursor && *cursor != ',')
            ++cursor;
        size_t length = (size_t)(cursor - start);
        while (length > 0 && (start[length - 1] == ' ' || start[length - 1] == '\t'))
            --length;
        if (length == wanted && memcmp(start, needle, wanted) == 0)
            return 1;
    }
    return 0;
}

GDesktopAppInfo *g_desktop_app_info_new(const char *desktop_id) {
    record("new", desktop_id);
    if (!desktop_id || !csv_contains(available_csv, desktop_id))
        return NULL;
    GAppInfo *info = (GAppInfo *)calloc(1, sizeof *info);
    if (!info)
        return NULL;
    snprintf(info->id, sizeof info->id, "%s", desktop_id);
    return (GDesktopAppInfo *)info;
}

gboolean g_app_info_should_show(GAppInfo *appinfo) {
    record("should_show", appinfo ? appinfo->id : "");
    return TRUE;
}

/* The entry's program, derived from its own id so the name is stable and no
 * host binary is named: "firefox.desktop" -> "/usr/bin/firefox". It is read,
 * never executed -- this shim starts no process, so the launcher's name-based
 * observation finds nothing and the launch is reported unverified. */
const char *g_app_info_get_executable(GAppInfo *appinfo) {
    const char *id = appinfo ? appinfo->id : "";
    record("executable", id);
    static char executable[256];
    size_t length = strlen(id);
    if (length > 8 && strcmp(id + length - 8, ".desktop") == 0)
        length -= 8;
    const char *base = id;
    for (size_t index = 0; index < length; ++index) {
        if (id[index] == '/')
            base = id + index + 1;
    }
    snprintf(executable, sizeof executable, "/usr/bin/%.*s",
             (int)((id + length) - base), base);
    return executable;
}

const char *g_app_info_get_id(GAppInfo *appinfo) {
    const char *id = appinfo ? appinfo->id : "";
    record("id", id);
    return id;
}

gboolean g_app_info_launch(GAppInfo *appinfo, void *files,
                           void *launch_context, GError **error) {
    (void)files;
    (void)launch_context;
    const char *id = appinfo ? appinfo->id : "";
    record("launch", id);
    if (csv_contains(failing_csv, id)) {
        if (error)
            *error = (GError *)calloc(1, sizeof(GError));
        return FALSE;
    }
    return TRUE;
}

void g_object_unref(void *object) {
    free(object);
}

void g_error_free(GError *error) {
    free(error);
}

/* Minimal GList and string surface for the production launchUri() path.
 * Only desktop IDs reach the fake log; URI text is never recorded. */
GList *g_list_append(GList *list, void *data) {
    GList *node = (GList *)calloc(1, sizeof *node);
    if (!node)
        return list;
    node->data = data;
    if (!list)
        return node;
    GList *tail = list;
    while (tail->next)
        tail = tail->next;
    tail->next = node;
    node->prev = tail;
    return list;
}

void g_list_free_full(GList *list, GDestroyNotify free_func) {
    while (list) {
        GList *next = list->next;
        if (free_func)
            free_func(list->data);
        free(list);
        list = next;
    }
}

char *g_strdup(const char *str) {
    if (!str)
        return NULL;
    size_t length = strlen(str);
    char *copy = (char *)malloc(length + 1);
    if (copy)
        memcpy(copy, str, length + 1);
    return copy;
}

void g_free(void *mem) {
    free(mem);
}

/* Not exercised by the current harness cases: linked so the real launchUri()
 * compiles and links. It refuses exactly like g_app_info_launch(). */
gboolean g_app_info_launch_uris(GAppInfo *appinfo, GList *uris,
                                void *launch_context, GError **error) {
    (void)uris;
    (void)launch_context;
    const char *id = appinfo ? appinfo->id : "";
    record("launch_uris", id);
    if (csv_contains(failing_csv, id)) {
        if (error)
            *error = (GError *)calloc(1, sizeof(GError));
        return FALSE;
    }
    return TRUE;
}
