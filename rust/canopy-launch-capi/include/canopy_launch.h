/* The C face of rust/canopy-launch, hand-written to match
 * rust/canopy-launch-capi/src/capi.rs. Build target: the imported staticlib
 * `canopy_rust_launch`, which only exists when CMake's CANOPY_RUST_LAUNCH is ON.
 *
 * Seven functions: decide one label (with or without the hidden entries
 * named), build one validated plan from a single presence sheet, resolve one
 * dock click from a single fact sheet, list the ids the table may start for
 * it, explain the last failure, and count the table reads this thread made.
 * They answer with the table's own answer; none of them launches anything, and
 * a panic inside any of them is caught here and reported as -1 rather than
 * allowed to abort the shell. The read counter is a diagnostic for the opt-in
 * probe and changes no answer.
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

/* The intent codes canopy_launch_activation_plan() reports. */
enum {
    CANOPY_ACTIVATION_FOCUS = 0,
    CANOPY_ACTIVATION_LAUNCH = 1,
    CANOPY_ACTIVATION_REJECT = 2,
    CANOPY_ACTIVATION_IGNORE = 3,
    CANOPY_ACTIVATION_PREVIEW = 4,
    CANOPY_ACTIVATION_PANEL = 5,
    CANOPY_ACTIVATION_INVALID = -1
};

/* The verification basis a focused click reports: how strong its claim is. */
enum {
    CANOPY_ACTIVATION_UNVERIFIED = 0,
    CANOPY_ACTIVATION_REQUEST = 1,
    CANOPY_ACTIVATION_READ_BACK = 2
};

typedef struct canopy_activation_outcome {
    int intent;          /* enum above; -1 when no outcome was produced */
    int refused;         /* 1 refused, 0 the click had an effect, -1 no outcome */
    uint32_t window_id;  /* the window raised or attempted; 0 when none */
    int verification;    /* enum above; 0 for anything but "focused" */
    const char *token;   /* "launched" | "focused" | "preview" | "panel" |
                            "refused:<reason>" | "invalid"; static storage */
} canopy_activation_outcome;

/* Resolve one dock click from a single fact sheet.
 *
 *   tile        UTF-8 dock label, NUL-terminated ("Browser", "Files", ...).
 *   facts       one NUL-terminated string; blank lines are ignored and every
 *               other line is "key=value" from this closed vocabulary:
 *
 *                 presence=absent|hidden|visible
 *                 running=yes|no
 *                 backend=xcb|wayland|headless
 *                 authorised=yes|no
 *                 launcher=on|off
 *                 surface=ready|unavailable
 *                 raise=unattempted|accepted|refused
 *                 read_back=unobserved|matched|mismatched
 *                 launch=unattempted|accepted|refused
 *                 preview=unobserved|opened|closed
 *                 window=<id>[:<owner>[:<pid>[:<class>]]]   (repeatable)
 *
 *               An unstated key keeps its fail-closed default. There is no
 *               optional argument and no NULL tri-state: a fact the caller did
 *               not observe is spelled ("raise=unattempted"), so NULL is an
 *               argument failure and never "the caller cannot tell". `hidden`
 *               is a kind of present, so "not installed but hidden" has no
 *               spelling at all. In a window row, `-` marks an empty field;
 *               owner, pid and class are dock labels, and a published owner
 *               must agree with the evidence beside it.
 *   out         the intent, whether the click was refused, the window it named,
 *               its verification basis and the static token.
 *   line_out    the exact CANOPY_DOCK_ACTIVATED line, NUL-terminated.
 *   sentence_out the sentence a refusal card shows; empty on success.
 *   focus_log_out the companion CANOPY_DOCK_FOCUS_* line, or "" when the click
 *               sent no activation request.
 *
 * Returns 0 on success and -1 when no outcome was produced: a null pointer, a
 * non-UTF-8 argument, a rejected sheet (unknown key, repeated key, a value
 * outside its vocabulary, a window id outside 1..0xFFFFFFFF, a window
 * attributed against its own evidence, a required fact such as launch= or
 * raise= or preview= missing), or a rendered string that does not fit its
 * buffer. On -1 every output is cleared - out is {-1, -1, 0, 0, "invalid"} and
 * the first byte of all three buffers is NUL - so no partial outcome is ever
 * readable. A panic is caught at the Rust boundary, reported the same way, with
 * the reason in canopy_launch_last_error().
 *
 * Nothing here launches, raises, polls or reads the environment: the caller
 * observes the facts and performs the one action the answer names. */
int canopy_launch_activation_plan(const char *tile, const char *facts,
                                  canopy_activation_outcome *out,
                                  char *line_out, size_t line_cap,
                                  char *sentence_out, size_t sentence_cap,
                                  char *focus_log_out, size_t focus_cap);

/* How many times *this thread* has called canopy_launch_activation_plan().
 *
 * Observability only, the companion of canopy_launch_candidates_reads() and for
 * the same reason: the counter lives in Rust, so a C++ side that composed its
 * own answer could not move it. DockActivation.cpp is the product path's only
 * caller; the probe reads it around every call and fails unless it advanced by
 * exactly one, which is the difference between "the two answers agree" and "the
 * shipped dock asked Rust". */
uint64_t canopy_launch_activation_reads(void);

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
