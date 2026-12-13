/* Deterministic fake GIO library for the SystemAppLauncher fixture.
 *
 * The fixture is file-backed on purpose. Real GIO returns NULL from
 * g_desktop_app_info_new() for any entry whose `Hidden` key is true
 * (gio/gdesktopappinfo.c unrefs the object and returns NULL), so a shim that
 * models a hidden entry as an object - or as an absent one - cannot observe the
 * bug a test is supposed to catch. This shim reads the same `.desktop` files the
 * production code reads, reproduces that NULL, and reproduces the
 * NoDisplay / OnlyShowIn / NotShowIn rule instead of returning TRUE
 * unconditionally. The capability registry is scripted per case
 * (fake_gio_configure_type) but answers only for entries whose file exists,
 * exactly as a real registry can only offer installed entries.
 *
 * Every call is appended to a log as "<event> <desktop-id>" so the harness can
 * prove exactly which desktop ID each dock label reached. No desktop database,
 * no process launch, no shell, no user application is involved.
 */
#include <gio/gdesktopappinfo.h>
#include <fake_gio_test_api.h>

#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

struct _GAppInfo {
    char id[256];
    int hidden;
    int no_display;
    char *only_show_in; /* raw value, NULL when the key is absent */
    char *not_show_in;
    char categories[256];
    char executable[256];
};

struct _GKeyFile {
    char *text;
};

static char data_home[1024];
static char failing_csv[4096];
static char log_path[1024];
static char type_name[128];
static char type_entries[4096];

void fake_gio_reset_log(void);

static void clear_type_registry(void) {
    type_name[0] = '\0';
    type_entries[0] = '\0';
}

void fake_gio_configure(const char *data_home_dir, const char *failing,
                        const char *path) {
    snprintf(data_home, sizeof data_home, "%s", data_home_dir ? data_home_dir : "");
    snprintf(failing_csv, sizeof failing_csv, "%s", failing ? failing : "");
    snprintf(log_path, sizeof log_path, "%s", path ? path : "");
    clear_type_registry();
    fake_gio_reset_log();
}

void fake_gio_configure_type(const char *content_type, const char *entries) {
    snprintf(type_name, sizeof type_name, "%s", content_type ? content_type : "");
    snprintf(type_entries, sizeof type_entries, "%s", entries ? entries : "");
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

static void set_error(GError **error) {
    if (error && !*error)
        *error = (GError *)calloc(1, sizeof(GError));
}

static char *read_file(const char *path) {
    FILE *file = fopen(path, "rb");
    if (!file)
        return NULL;
    if (fseek(file, 0, SEEK_END) != 0) {
        fclose(file);
        return NULL;
    }
    const long size = ftell(file);
    if (size < 0 || size > 65536) {
        fclose(file);
        return NULL;
    }
    if (fseek(file, 0, SEEK_SET) != 0) {
        fclose(file);
        return NULL;
    }
    char *text = (char *)malloc((size_t)size + 1);
    if (!text) {
        fclose(file);
        return NULL;
    }
    const size_t read = fread(text, 1, (size_t)size, file);
    fclose(file);
    text[read] = 0;
    return text;
}

static char *copy_span(const char *value, size_t length) {
    char *copy = (char *)malloc(length + 1);
    if (!copy)
        return NULL;
    memcpy(copy, value, length);
    copy[length] = 0;
    return copy;
}

/* The value of `key` in `group` of `text`, trimmed, or NULL when absent.
 * `length` receives the value's byte length. */
static const char *find_value(const char *text, const char *group,
                              const char *key, size_t *length) {
    if (!text)
        return NULL;
    const size_t group_length = strlen(group);
    const size_t key_length = strlen(key);
    int in_group = 0;
    const char *cursor = text;
    while (*cursor) {
        const char *newline = strchr(cursor, '\n');
        const char *line_end = newline ? newline : cursor + strlen(cursor);
        const char *line = cursor;
        while (line < line_end && (*line == ' ' || *line == '\t'))
            ++line;
        if (line < line_end && *line == '[') {
            const char *close = line + 1;
            while (close < line_end && *close != ']')
                ++close;
            if (close < line_end) {
                const size_t name_length = (size_t)(close - (line + 1));
                in_group = name_length == group_length
                    && memcmp(line + 1, group, group_length) == 0;
            }
        } else if (in_group) {
            const char *equals = line;
            while (equals < line_end && *equals != '=')
                ++equals;
            if (equals < line_end) {
                const char *key_end = equals;
                while (key_end > line && (key_end[-1] == ' ' || key_end[-1] == '\t'))
                    --key_end;
                if ((size_t)(key_end - line) == key_length
                    && memcmp(line, key, key_length) == 0) {
                    const char *value = equals + 1;
                    const char *value_end = line_end;
                    while (value < value_end && (*value == ' ' || *value == '\t'))
                        ++value;
                    while (value_end > value
                           && (value_end[-1] == '\r' || value_end[-1] == ' '
                               || value_end[-1] == '\t'))
                        --value_end;
                    *length = (size_t)(value_end - value);
                    return value;
                }
            }
        }
        if (!newline)
            break;
        cursor = newline + 1;
    }
    return NULL;
}

/* GLib's boolean vocabulary: true/1, false/0, case-insensitive. */
static int parse_boolean(const char *value, size_t length, int *ok) {
    char buffer[16];
    *ok = 1;
    if (length >= sizeof buffer) {
        *ok = 0;
        return 0;
    }
    for (size_t index = 0; index < length; ++index)
        buffer[index] = (char)tolower((unsigned char)value[index]);
    buffer[length] = 0;
    if (length == 0 || strcmp(buffer, "false") == 0 || strcmp(buffer, "0") == 0)
        return 0;
    if (strcmp(buffer, "true") == 0 || strcmp(buffer, "1") == 0)
        return 1;
    *ok = 0;
    return 0;
}

/* "a;b;" -> {"a", "b"}. A present but empty key answers an empty list, not
 * NULL: an `OnlyShowIn=` that admits nobody is a different fact from a key
 * that is not there at all. */
static char **split_list(const char *value, size_t length, gsize *count) {
    gsize items = 0;
    size_t index = 0;
    while (index < length) {
        while (index < length && (value[index] == ' ' || value[index] == '\t'))
            ++index;
        const size_t start = index;
        while (index < length && value[index] != ';')
            ++index;
        size_t end = index;
        while (end > start && (value[end - 1] == ' ' || value[end - 1] == '\t'))
            --end;
        if (end > start)
            ++items;
        if (index < length && value[index] == ';')
            ++index;
    }
    char **list = (char **)calloc(items + 1, sizeof(char *));
    if (!list)
        return NULL;
    gsize out = 0;
    index = 0;
    while (index < length) {
        while (index < length && (value[index] == ' ' || value[index] == '\t'))
            ++index;
        const size_t start = index;
        while (index < length && value[index] != ';')
            ++index;
        size_t end = index;
        while (end > start && (value[end - 1] == ' ' || value[end - 1] == '\t'))
            --end;
        if (end > start)
            list[out++] = copy_span(value + start, end - start);
        if (index < length && value[index] == ';')
            ++index;
    }
    list[out] = NULL;
    *count = out;
    return list;
}

static int list_contains(char *const *list, const char *name) {
    if (!list)
        return 0;
    for (char *const *item = list; *item; ++item) {
        if (strcmp(*item, name) == 0)
            return 1;
    }
    return 0;
}

/* GLib's rule: an OnlyShowIn match shows the entry, a NotShowIn match hides
 * it, the names are tried in XDG_CURRENT_DESKTOP order, and an OnlyShowIn that
 * matches nothing hides it. Case-sensitive, like g_strv_contains(). */
static int session_shows(const char *only_show_in, const char *not_show_in) {
    if (!only_show_in && !not_show_in)
        return 1;
    const char *current = getenv("XDG_CURRENT_DESKTOP");
    char *names = copy_span(current ? current : "", strlen(current ? current : ""));
    if (!names)
        return 0;
    int decided = -1;
    char *save = NULL;
    for (char *name = strtok_r(names, ":", &save); name;
         name = strtok_r(NULL, ":", &save)) {
        while (*name == ' ' || *name == '\t')
            ++name;
        char *end = name + strlen(name);
        while (end > name && (end[-1] == ' ' || end[-1] == '\t'))
            *--end = 0;
        if (only_show_in) {
            gsize count = 0;
            char **items = split_list(only_show_in, strlen(only_show_in), &count);
            const int match = list_contains(items, name);
            g_strfreev(items);
            if (match) {
                decided = 1;
                break;
            }
        }
        if (not_show_in) {
            gsize count = 0;
            char **items = split_list(not_show_in, strlen(not_show_in), &count);
            const int match = list_contains(items, name);
            g_strfreev(items);
            if (match) {
                decided = 0;
                break;
            }
        }
    }
    free(names);
    if (decided >= 0)
        return decided;
    return only_show_in ? 0 : 1;
}

/* One entry of the scripted capability registry, 0-based, as
 * id|categories|executable, with entries separated by '#'. The separator is
 * not ';' because a Categories value is itself ';'-separated.
 * want_default selects only entries the script marks with a leading '*' as
 * the session's own default handler. */
static int registry_entry(int index, int want_default, char *id, size_t id_size,
                          char *categories, size_t categories_size,
                          char *executable, size_t executable_size) {
    if (!type_entries[0])
        return 0;
    const char *cursor = type_entries;
    int seen = 0;
    while (*cursor) {
        const char *end = strchr(cursor, '#');
        size_t length = end ? (size_t)(end - cursor) : strlen(cursor);
        char entry[512];
        if (length >= sizeof entry)
            length = sizeof entry - 1;
        memcpy(entry, cursor, length);
        entry[length] = '\0';
        char *first = strchr(entry, '|');
        if (first) {
            char *second = strchr(first + 1, '|');
            *first = '\0';
            const int is_default = entry[0] == '*';
            const char *entry_id = is_default ? entry + 1 : entry;
            const char *categories_value = first + 1;
            const char *executable_value = "";
            if (second) {
                *second = '\0';
                executable_value = second + 1;
            }
            if (!want_default || is_default) {
                if (seen == index) {
                    snprintf(id, id_size, "%s", entry_id);
                    snprintf(categories, categories_size, "%s", categories_value);
                    snprintf(executable, executable_size, "%s", executable_value);
                    return 1;
                }
                ++seen;
            }
        }
        if (!end)
            break;
        cursor = end + 1;
    }
    return 0;
}

static void fill_from_registry(GAppInfo *info) {
    char id[256], categories[256], executable[256];
    for (int index = 0;
         registry_entry(index, 0, id, sizeof id, categories, sizeof categories,
                        executable, sizeof executable);
         ++index) {
        if (strcmp(id, info->id) == 0) {
            snprintf(info->categories, sizeof info->categories, "%s", categories);
            snprintf(info->executable, sizeof info->executable, "%s", executable);
            return;
        }
    }
}

/* ---- GKeyFile: the reader the production launcher uses for presence ---- */

GKeyFile *g_key_file_new(void) {
    return (GKeyFile *)calloc(1, sizeof(GKeyFile));
}

gboolean g_key_file_load_from_file(GKeyFile *file, const char *path,
                                   GKeyFileFlags flags, GError **error) {
    (void)flags;
    if (!file || !path) {
        set_error(error);
        return FALSE;
    }
    char *text = read_file(path);
    if (!text) {
        set_error(error);
        return FALSE;
    }
    free(file->text);
    file->text = text;
    return TRUE;
}

void g_key_file_free(GKeyFile *file) {
    if (!file)
        return;
    free(file->text);
    free(file);
}

gboolean g_key_file_has_key(GKeyFile *file, const char *group, const char *key,
                            GError **error) {
    (void)error;
    if (!file || !group || !key)
        return FALSE;
    size_t length = 0;
    return find_value(file->text, group, key, &length) != NULL;
}

gboolean g_key_file_get_boolean(GKeyFile *file, const char *group,
                                const char *key, GError **error) {
    if (!file || !group || !key) {
        set_error(error);
        return FALSE;
    }
    size_t length = 0;
    const char *value = find_value(file->text, group, key, &length);
    if (!value) {
        set_error(error);
        return FALSE;
    }
    int ok = 0;
    const int result = parse_boolean(value, length, &ok);
    if (!ok) {
        set_error(error);
        return FALSE;
    }
    return result ? TRUE : FALSE;
}

gchar **g_key_file_get_string_list(GKeyFile *file, const char *group,
                                   const char *key, gsize *length,
                                   GError **error) {
    if (!file || !group || !key) {
        set_error(error);
        return NULL;
    }
    size_t size = 0;
    const char *value = find_value(file->text, group, key, &size);
    if (!value) {
        set_error(error);
        return NULL;
    }
    gsize count = 0;
    gchar **list = split_list(value, size, &count);
    if (length)
        *length = count;
    return list;
}

void g_strfreev(gchar **list) {
    if (!list)
        return;
    for (gchar **item = list; *item; ++item)
        free(*item);
    free(list);
}

const gchar *g_get_user_data_dir(void) {
    return data_home[0] ? data_home : NULL;
}

const gchar *const *g_get_system_data_dirs(void) {
    static const gchar *none[] = {NULL};
    return none;
}

/* ---- GIO ---- */

static int entry_file_exists(const char *desktop_id) {
    if (!desktop_id || !*desktop_id || !data_home[0])
        return 0;
    char path[2048];
    snprintf(path, sizeof path, "%s/applications/%s", data_home, desktop_id);
    FILE *file = fopen(path, "rb");
    if (!file)
        return 0;
    fclose(file);
    return 1;
}

GDesktopAppInfo *g_desktop_app_info_new(const char *desktop_id) {
    record("new", desktop_id);
    if (!desktop_id || !*desktop_id || !data_home[0])
        return NULL;
    char path[2048];
    snprintf(path, sizeof path, "%s/applications/%s", data_home, desktop_id);
    char *text = read_file(path);
    if (!text)
        return NULL;
    size_t length = 0;
    int ok = 1;
    const char *value = find_value(text, "Desktop Entry", "Hidden", &length);
    const int hidden = value ? parse_boolean(value, length, &ok) : 0;
    /* gio/gdesktopappinfo.c: g_desktop_app_info_new() unrefs the object and
     * returns NULL when g_desktop_app_info_get_is_hidden() is true. A shim
     * that models a hidden entry as an object cannot catch the conflation. */
    if (hidden) {
        free(text);
        return NULL;
    }
    GAppInfo *info = (GAppInfo *)calloc(1, sizeof *info);
    if (!info) {
        free(text);
        return NULL;
    }
    snprintf(info->id, sizeof info->id, "%s", desktop_id);
    value = find_value(text, "Desktop Entry", "NoDisplay", &length);
    info->no_display = value ? parse_boolean(value, length, &ok) : 0;
    value = find_value(text, "Desktop Entry", "OnlyShowIn", &length);
    info->only_show_in = value ? copy_span(value, length) : NULL;
    value = find_value(text, "Desktop Entry", "NotShowIn", &length);
    info->not_show_in = value ? copy_span(value, length) : NULL;
    value = find_value(text, "Desktop Entry", "Categories", &length);
    if (value) {
        char *copy = copy_span(value, length);
        if (copy) {
            snprintf(info->categories, sizeof info->categories, "%s", copy);
            free(copy);
        }
    }
    value = find_value(text, "Desktop Entry", "Exec", &length);
    if (value) {
        char *copy = copy_span(value, length);
        if (copy) {
            snprintf(info->executable, sizeof info->executable, "%s", copy);
            free(copy);
        }
    }
    free(text);
    return (GDesktopAppInfo *)info;
}

const char *g_desktop_app_info_get_categories(GDesktopAppInfo *info) {
    GAppInfo *app = (GAppInfo *)info;
    if (!app || !app->categories[0])
        return NULL;
    return app->categories;
}

/* Both reads are logged: the launcher resolves the process name from the
 * same entry before it launches it, and the exact call log is the contract.
 * The program is derived from the entry's own id when the scripted registry
 * named none, so the name is stable and no host binary is named. It is read,
 * never executed -- this shim starts no process, so the launcher's name-based
 * observation finds nothing and the launch is reported unverified. */
const char *g_app_info_get_id(GAppInfo *appinfo) {
    record("id", appinfo ? appinfo->id : "");
    return appinfo && appinfo->id[0] ? appinfo->id : NULL;
}

const char *g_app_info_get_executable(GAppInfo *appinfo) {
    const char *id = appinfo ? appinfo->id : "";
    record("executable", id);
    if (appinfo && appinfo->executable[0])
        return appinfo->executable;
    static char executable[256];
    size_t length = strlen(id);
    if (length > 8 && strcmp(id + length - 8, ".desktop") == 0)
        length -= 8;
    const char *base = id;
    for (size_t index = 0; index < length; ++index) {
        if (id[index] == "/")
            base = id + index + 1;
    }
    snprintf(executable, sizeof executable, "/usr/bin/%.*s",
             (int)((id + length) - base), base);
    return executable;
}

static GAppInfo *new_registry_info(const char *id, const char *categories,
                                   const char *executable) {
    GAppInfo *info = (GAppInfo *)calloc(1, sizeof *info);
    if (!info)
        return NULL;
    snprintf(info->id, sizeof info->id, "%s", id);
    snprintf(info->categories, sizeof info->categories, "%s", categories);
    snprintf(info->executable, sizeof info->executable, "%s", executable);
    return info;
}

GAppInfo *g_app_info_get_default_for_type(const char *content_type,
                                          gboolean must_support_uris) {
    (void)must_support_uris;
    record("default_for_type", content_type ? content_type : "");
    if (!content_type || strcmp(content_type, type_name) != 0)
        return NULL;
    char id[256], categories[256], executable[256];
    if (!registry_entry(0, 1, id, sizeof id, categories, sizeof categories,
                        executable, sizeof executable))
        return NULL;
    if (!entry_file_exists(id))
        return NULL;
    return new_registry_info(id, categories, executable);
}

GList *g_app_info_get_all_for_type(const char *content_type) {
    record("all_for_type", content_type ? content_type : "");
    if (!content_type || strcmp(content_type, type_name) != 0)
        return NULL;
    GList *list = NULL;
    char id[256], categories[256], executable[256];
    for (int index = 0;
         registry_entry(index, 0, id, sizeof id, categories, sizeof categories,
                        executable, sizeof executable);
         ++index) {
        if (!entry_file_exists(id))
            continue;
        GAppInfo *info = new_registry_info(id, categories, executable);
        if (!info)
            continue;
        list = g_list_append(list, info);
    }
    return list;
}

gboolean g_app_info_should_show(GAppInfo *appinfo) {
    record("should_show", appinfo ? appinfo->id : "");
    if (!appinfo)
        return FALSE;
    if (appinfo->hidden || appinfo->no_display)
        return FALSE;
    return session_shows(appinfo->only_show_in, appinfo->not_show_in) ? TRUE : FALSE;
}

gboolean g_app_info_launch(GAppInfo *appinfo, void *files,
                           void *launch_context, GError **error) {
    (void)files;
    (void)launch_context;
    const char *id = appinfo ? appinfo->id : "";
    record("launch", id);
    if (csv_contains(failing_csv, id)) {
        set_error(error);
        return FALSE;
    }
    return TRUE;
}

void g_object_unref(void *object) {
    GAppInfo *info = (GAppInfo *)object;
    if (!info)
        return;
    free(info->only_show_in);
    free(info->not_show_in);
    free(info);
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
        set_error(error);
        return FALSE;
    }
    return TRUE;
}
