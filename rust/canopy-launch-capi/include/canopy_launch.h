/* The C face of rust/canopy-launch, hand-written to match
 * rust/canopy-launch-capi/src/capi.rs. Build target: the imported staticlib
 * `canopy_rust_launch`, which only exists when CMake's CANOPY_RUST_LAUNCH is ON.
 *
 * One function. It answers "may this dock label launch, and why not" with the
 * table's own answer; it does not launch anything and no click path calls it.
 */
#ifndef CANOPY_LAUNCH_H
#define CANOPY_LAUNCH_H

#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Stable refusal codes, matching SystemAppLauncher::Refusal and the tokens
 * SystemAppLauncher::refusalToken() prints. `-1` is bad input, never a
 * decision. */
enum {
    CANOPY_LAUNCH_AVAILABLE = 0,
    CANOPY_LAUNCH_NOT_INSTALLED = 1,
    CANOPY_LAUNCH_DISABLED = 2,
    CANOPY_LAUNCH_UNSUPPORTED = 3,
    /* Reserved for a caller that can report "an entry exists and the session
     * does not show it". This probe's single `installed` list answers the
     * visible question, so it never produces this code today. */
    CANOPY_LAUNCH_HIDDEN = 4,
    CANOPY_LAUNCH_INVALID = -1
};

typedef struct canopy_launch_refusal {
    int refusal;          /* enum above */
    const char *token;    /* "available" | "not-installed" | "disabled" |
                             "unsupported" | "hidden" | "invalid";
                             static storage */
} canopy_launch_refusal;

/* Decide one label.
 *
 *   label       UTF-8 dock label, NUL-terminated ("Browser", "Music", ...).
 *   enabled     non-zero when the process opted in to launching.
 *   supported   non-zero when the build can see desktop entries.
 *   installed   newline-separated desktop ids the caller's resolver accepts;
 *               stands in for GIO in this probe so the call stays pure.
 *   out         receives the refusal code and its token.
 *   id_out      receives the first resolvable allowlisted id, NUL-terminated.
 *   id_cap      bytes writable at id_out; the id is dropped if it does not fit.
 *
 * Returns 0 on success, -1 on a null/non-UTF-8 argument. */
int canopy_launch_decide(const char *label, int enabled, int supported,
                         const char *installed, canopy_launch_refusal *out,
                         char *id_out, size_t id_cap);

#ifdef __cplusplus
}
#endif

#endif /* CANOPY_LAUNCH_H */
