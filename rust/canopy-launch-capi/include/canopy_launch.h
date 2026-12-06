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
    CANOPY_LAUNCH_INVALID = -1
};

typedef struct canopy_launch_refusal {
    int refusal;          /* enum above */
    const char *token;    /* "available" | "not-installed" | "disabled" |
                             "unsupported" | "invalid"; static storage */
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

/* The ids the table may start for one label, in launch order.
 *
 *   label       UTF-8 dock label, NUL-terminated.
 *   out         receives each id followed by '\n', then one NUL; empty when the
 *               label is not in the table.
 *   out_cap     bytes writable at out.
 *
 * Returns the number of ids written (0 for an unlisted label), or -1 when no
 * answer was produced: a null pointer, a non-UTF-8 label, or a table that does
 * not fit in out_cap. -1 is never "no ids": on -1 the first byte of out is NUL,
 * so a caller that ignores the return value sees no ids rather than half a
 * table. This is the table SystemAppLauncher::candidatesFor() reads when the
 * build defines CANOPY_RUST_LAUNCH. */
int canopy_launch_candidates(const char *label, char *out, size_t out_cap);

#ifdef __cplusplus
}
#endif

#endif /* CANOPY_LAUNCH_H */
