/* The C face of rust/canopy-launch, hand-written to match
 * rust/canopy-launch-capi/src/capi.rs. Build target: the imported staticlib
 * `canopy_rust_launch`, which only exists when CMake's CANOPY_RUST_LAUNCH is ON.
 *
/* Six functions: decide one label (with or without the hidden entries named),
 * build one validated plan from a single presence sheet, list the ids the table
 * may start for it, explain the last failure, and count the table reads this
 * thread made. They answer with the table's own answer; none of them launches
 * anything, and a panic inside any of them is caught here and reported as -1
 * rather than allowed to abort the shell. The read counter is a diagnostic for
 * the opt-in probe and changes no answer.
 */
#ifndef CANOPY_LAUNCH_H
#define CANOPY_LAUNCH_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Stable refusal codes, matching SystemAppLauncher::Refusal and the tokens
 * SystemAppLauncher::refusalToken() prints. `-1` means "no decision was
 * produced" - a bad argument, or a panic caught at the Rust boundary - and is
 * never a decision. */
enum {
    CANOPY_LAUNCH_AVAILABLE = 0,
    CANOPY_LAUNCH_NOT_INSTALLED = 1,
    CANOPY_LAUNCH_DISABLED = 2,
    CANOPY_LAUNCH_UNSUPPORTED = 3,
    /* An entry resolved and this session does not show it. Produced by
     * canopy_launch_decide_with_hidden(); canopy_launch_decide() cannot ask the
     * question, so it never answers with this code. Present, not missing. */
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
 * Returns 0 on success, -1 when no decision was produced: a null or non-UTF-8
 * argument, or a panic caught at the Rust boundary - the reason is then in
 * canopy_launch_last_error(). */
int canopy_launch_decide(const char *label, int enabled, int supported,
                         const char *installed, canopy_launch_refusal *out,
                         char *id_out, size_t id_cap);

/* Decide one label, telling "the session does not show it" apart from "it is
 * not on this machine".
 *
 *   installed   ids the caller's resolver accepts AND the session shows.
 *   hidden      ids the resolver accepts but the session does not show,
 *               newline-separated, or NULL for "nothing is hidden". NULL makes
 *               this answer exactly as canopy_launch_decide() does. An id in
 *               both lists is present: visibility wins.
 *
 * Returns 0 on success, -1 when no decision was produced (a non-UTF-8 hidden
 * list included - it is not read as empty), exactly as canopy_launch_decide().
 * When the answer is CANOPY_LAUNCH_HIDDEN the program is present and this
 * session excludes it; a caller must not describe that as not installed. */
int canopy_launch_decide_with_hidden(const char *label, int enabled,
                                     int supported, const char *installed,
                                     const char *hidden,
                                     canopy_launch_refusal *out, char *id_out,
                                     size_t id_cap);

/* Build one validated launch plan from a single presence sheet.
 *
 *   presence    one NUL-terminated string. Each non-empty line is either
 *               "+<desktop-id>" (the resolver found it and the session shows
 *               it) or "-<desktop-id>" (the resolver found it and the session
 *               hides it). A blank line states nothing. There is deliberately
 *               no second, optional list: naming one id twice is an error, so
 *               "visible and hidden at once" cannot be expressed. NULL is an
 *               argument failure, never an empty sheet.
 *   out         receives the refusal code and its static token.
 *   id_out      receives the launchable id and a NUL, or just a NUL when the
 *               plan may not launch. id_cap must be non-zero.
 *   sentence_out receives the one sentence the refusal earns, NUL-terminated.
 *               sentence_cap must be non-zero.
 *
 * Returns 0 on success, -1 when no plan was produced: a null pointer, a
 * non-UTF-8 argument, a sheet that names an id outside the label's row, a
 * duplicate id, a line without a '+'/'-' marker, or an answer/sentence that
 * does not fit its buffer. On -1 out is {-1, "invalid"} and the first byte of
 * both buffers is NUL; no partial plan is ever returned. A panic is caught at
 * the Rust boundary and reported the same way. */
int canopy_launch_plan(const char *label, int enabled, int supported,
                       const char *presence, canopy_launch_refusal *out,
                       char *id_out, size_t id_cap,
                       char *sentence_out, size_t sentence_cap);

/* The ids the table may start for one label, in launch order.
 *
 *   label       UTF-8 dock label, NUL-terminated.
 *   out         receives each id followed by '\n', then one NUL; empty when the
 *               label is not in the table.
 *   out_cap     bytes writable at out.
 *
 * Returns the number of ids written (0 for an unlisted label), or -1 when no
 * answer was produced: a null pointer, a non-UTF-8 label, a table that does not
 * fit in out_cap, or a panic caught at the Rust boundary - the reason is then
 * in canopy_launch_last_error(). -1 is never "no ids": on -1 the first byte of
 * out is NUL, so a caller that ignores the return value sees no ids rather than
 * half a table. This is the table SystemAppLauncher::candidatesFor() reads when
 * the build defines CANOPY_RUST_LAUNCH. */
int canopy_launch_candidates(const char *label, char *out, size_t out_cap);

/* How many times *this thread* has called canopy_launch_candidates().
 *
 * Observability only: it changes no answer and nothing in the launch path reads
 * it. Its purpose is the opt-in proof - the counter lives in Rust, so if the
 * C++ launcher answers from its own literal the number cannot move. The table
 * probe reads it around every SystemAppLauncher::candidatesFor() call and fails
 * unless it advanced by exactly one, which is the difference between "the two
 * tables agree" and "the ON build actually asked Rust". */
uint64_t canopy_launch_candidates_reads(void);

/* Why the last call on this thread produced no decision, or NULL when it
 * produced one.
 *
 * A non-NULL answer is the panic's own text ("table row 3 is out of range"),
 * and it means the failure was inside the Rust side rather than in the
 * arguments - print it, don't guess. The bytes belong to the calling thread and
 * stay valid only until that thread's next canopy_launch_* call, so copy them
 * if you keep them. */
const char *canopy_launch_last_error(void);

#ifdef __cplusplus
}
#endif

#endif /* CANOPY_LAUNCH_H */
