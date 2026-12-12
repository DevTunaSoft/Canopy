// Fixture-only controls; not part of the fake GIO surface seen by production.
#pragma once

#ifdef __cplusplus
extern "C" {
#endif

/* available_csv / launch_fail_csv are comma-separated desktop IDs. */
void fake_gio_configure(const char *data_home_dir,
                        const char *launch_fail_csv,
                        const char *log_path);
/* The scripted capability registry: '#'-separated entries of
 * id|categories|executable, with a leading '*' on the id that the session's
 * default handler for the type reports. '#' separates entries because a
 * Categories value is itself ';'-separated. fake_gio_configure() clears it. */
void fake_gio_configure_type(const char *content_type, const char *entries);
void fake_gio_reset_log(void);

#ifdef __cplusplus
}
#endif
