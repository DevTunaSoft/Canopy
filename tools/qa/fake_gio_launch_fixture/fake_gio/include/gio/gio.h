// Minimal fake GIO declarations for the SystemAppLauncher fixture only.
// Implements exactly the symbols SystemAppLauncher.cpp calls; never installed
// into the repo and never linked alongside real GLib/GIO.
#pragma once

typedef int gboolean;
#ifndef TRUE
#define TRUE 1
#endif
#ifndef FALSE
#define FALSE 0
#endif

typedef struct _GAppInfo GAppInfo;

typedef struct _GError {
    int domain;
    int code;
    char *message;
} GError;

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
