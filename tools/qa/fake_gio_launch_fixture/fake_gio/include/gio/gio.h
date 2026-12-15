// Minimal fake GIO declarations for the SystemAppLauncher fixture only.
// Implements exactly the symbols SystemAppLauncher.cpp calls; never installed
// into the repo and never linked alongside real GLib/GIO.
#pragma once

#include <stddef.h>

typedef int gboolean;
#ifndef TRUE
#define TRUE 1
#endif
#ifndef FALSE
#define FALSE 0
#endif

typedef char gchar;
typedef size_t gsize;

typedef struct _GAppInfo GAppInfo;

typedef struct _GError {
    int domain;
    int code;
    char *message;
} GError;

// GKeyFile is declared here because the launcher reads an entry's own
// `[Desktop Entry]` group: GIO drops Hidden=true entries, so the file is the
// only reader that can answer "present and hidden" instead of "absent".
typedef struct _GKeyFile GKeyFile;

typedef enum {
    G_KEY_FILE_NONE = 0,
    G_KEY_FILE_KEEP_COMMENTS = 1 << 0,
    G_KEY_FILE_KEEP_TRANSLATIONS = 1 << 1
} GKeyFileFlags;

#ifdef __cplusplus
extern "C" {
#endif

gboolean g_app_info_should_show(GAppInfo *appinfo);
/* The entry's own program and id. Both are read, never executed: the shim
 * starts no process, so the launcher's name-based observation finds nothing
 * and an accepted launch stays unverified. */
const char *g_app_info_get_executable(GAppInfo *appinfo);
const char *g_app_info_get_id(GAppInfo *appinfo);
gboolean g_app_info_launch(GAppInfo *appinfo, void *files,
                           void *launch_context, GError **error);
void g_object_unref(void *object);
void g_error_free(GError *error);

__attribute__((warn_unused_result)) gboolean g_key_file_load_from_file(
    GKeyFile *file, const char *path, GKeyFileFlags flags, GError **error);
GKeyFile *g_key_file_new(void);
void g_key_file_free(GKeyFile *file);
gboolean g_key_file_has_key(GKeyFile *file, const char *group,
                            const char *key, GError **error);
gboolean g_key_file_get_boolean(GKeyFile *file, const char *group,
                                const char *key, GError **error);
gchar **g_key_file_get_string_list(GKeyFile *file, const char *group,
                                   const char *key, gsize *length,
                                   GError **error);
void g_strfreev(gchar **list);

const gchar *g_get_user_data_dir(void);
const gchar *const *g_get_system_data_dirs(void);

typedef struct _GList GList;
struct _GList {
    void *data;
    GList *next;
    GList *prev;
};
typedef void (*GDestroyNotify)(void *data);

gboolean g_app_info_launch_uris(GAppInfo *appinfo, GList *uris,
                                void *launch_context, GError **error);
GList *g_list_append(GList *list, void *data);
void g_list_free_full(GList *list, GDestroyNotify free_func);
char *g_strdup(const char *str);
void g_free(void *mem);

/* The capability surface: what the desktop registry itself answers for a
 * content type. The fake registry is scripted per case and every query is
 * logged, so a case can prove the lookup happened -- or never happened. */
GAppInfo *g_app_info_get_default_for_type(const char *content_type,
                                          gboolean must_support_uris);
GList *g_app_info_get_all_for_type(const char *content_type);
const char *g_app_info_get_id(GAppInfo *appinfo);
const char *g_app_info_get_executable(GAppInfo *appinfo);

#ifdef __cplusplus
}
#endif
