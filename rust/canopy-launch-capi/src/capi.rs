//! The table, and one decision, as C sees them.
//!
//! A panic must not leave this crate: unwinding out of an `extern "C"` frame
//! aborts the process, and a dock click that aborts the shell is worse than a
//! dock click that refuses. Every exported entry point - the list entry
//! [`canopy_launch_decide_with_hidden`] and [`canopy_launch_candidates`] -
//! therefore runs under [`catch_unwind`] and
//! converts a panic into the contract's failure result: `-1`, with `"invalid"`
//! for the decision and a NUL first byte for the table, never `available` and
//! never "no ids". The panic's own message waits in
//! [`canopy_launch_last_error`] for the caller that wants to print why.

use std::any::Any;
use std::cell::{Cell, RefCell};
use std::ffi::{c_char, CStr};
use std::os::raw::c_int;
use std::panic::{catch_unwind, AssertUnwindSafe};

use crate::activation::{Cause, Resolution};
use crate::decide::{Availability, Presence};
use crate::refusal::Refusal;

/// The answer to [`canopy_launch_decide_with_hidden`], as C sees it.
///
/// `refusal` is the code and `token` its stable sentence-free name, so a C
/// caller can branch on either without parsing a rendered sentence. `token`
/// points at static storage and is never freed by the caller.
#[repr(C)]
#[derive(Debug)]
pub struct CanopyLaunchRefusal {
    /// `0` available, `1` not-installed, `2` disabled, `3` unsupported,
    /// `4` hidden (an entry exists and the session does not show it),
    /// `-1` no decision (bad arguments, or a caught internal panic).
    pub refusal: c_int,
    /// Static, NUL-terminated name for `refusal`; `"invalid"` for `-1`.
    pub token: *const c_char,
}

/// The refusal code and its token, in one place.
///
/// The token bytes come from [`canopy_launch::token_c`], the crate's single
/// spelling of the name, so the string a C caller branches on, the string the
/// shell logs and the string the compiled-out C++ fold is compared against
/// cannot drift apart. Only `INVALID` is this file's own: it names a state the
/// crate deliberately has no refusal for.
fn code_and_token(refusal: Refusal) -> (c_int, &'static [u8]) {
    let code = match refusal {
        Refusal::None => 0,
        Refusal::NotInstalled => 1,
        Refusal::Disabled => 2,
        Refusal::Unsupported => 3,
        Refusal::HiddenEntry => 4,
    };
    (code, crate::refusal::token_c(refusal))
}

const INVALID: &[u8] = b"invalid\0";

/// The message recorded for a payload that was not a `&str` or `String`.
const NON_STRING_PANIC: &str = "panic payload was not a string";

/// Longest panic message kept for [`canopy_launch_last_error`], in bytes.
///
/// Bounded so a runaway `format!` in a panicking body cannot turn a caught
/// panic into an allocation the C caller has no way to size.
const LAST_ERROR_CAP: usize = 512;

thread_local! {
    /// The message for the most recent failing call on this thread, as
    /// NUL-terminated bytes. Empty when the last call produced a decision.
    static LAST_ERROR: RefCell<Vec<u8>> = const { RefCell::new(Vec::new()) };

    /// How many times this thread has entered [`canopy_launch_candidates`].
    ///
    /// Observability, not state: the counter lives in Rust, so no amount of
    /// C++ answering from its own literal can advance it. The opt-in table
    /// probe reads it around each `SystemAppLauncher::candidatesFor()` call and
    /// fails unless the number moved by exactly one, which is what makes "the
    /// ON build asked Rust" a measurement rather than a comment.
    ///
    /// Per-thread, like [`LAST_ERROR`] and for the same reason: a shared
    /// counter would be a data race the tests could not reason about, and the
    /// probe's calls all happen on its main thread.
    static CANDIDATE_READS: Cell<u64> = const { Cell::new(0) };

    /// How many times this thread has entered [`canopy_launch_rank`].
    ///
    /// Observability, not state: the same diagnostic as [`CANDIDATE_READS`],
    /// for the ranking entry. A probe reads it around each
    /// `canopy_launch_rank()` call and fails unless the number moved by
    /// exactly one, so "the caller asked Rust to rank" is measured rather
    /// than inferred from a ranking that happens to match.
    static RANK_READS: Cell<u64> = const { Cell::new(0) };

    /// How many times this thread has entered
    /// [`canopy_launch_activation_plan`].
    ///
    /// The same diagnostic as [`CANDIDATE_READS`], for the other entry that
    /// carries a decision. `DockActivation.cpp` is the only caller of that
    /// entry on the product path; the probe reads this counter around each
    /// call and fails unless it moved by exactly one, so "the shipped dock
    /// asks Rust for the outcome" is measured rather than inferred from a
    /// C++ answer that happens to match.
    static ACTIVATION_READS: Cell<u64> = const { Cell::new(0) };
}

/// How many times *this thread* has asked for a dock activation outcome.
///
/// A diagnostic for the probe, not part of the launch path: nothing reads it
/// and it never changes an answer. It is exported so the C++ side can prove
/// the boundary was crossed instead of inferring it from strings that happen
/// to agree; see `prototype/classic/tests/DockActivationProbe.cpp`.
#[no_mangle]
pub extern "C" fn canopy_launch_activation_reads() -> u64 {
    ACTIVATION_READS.with(Cell::get)
}

/// How many times *this thread* has asked the table for a row.
///
/// A diagnostic for the opt-in probe, not part of the launch path: nothing in
/// `canopy-launch` reads it and it never changes an answer. It is exported so
/// the C++ side can prove the boundary was crossed instead of inferring it from
/// a table that happens to match; see `prototype/classic/tests/RustLaunchTableProbe.cpp`.
#[no_mangle]
pub extern "C" fn canopy_launch_candidates_reads() -> u64 {
    CANDIDATE_READS.with(Cell::get)
}

/// How many times *this thread* has asked for a ranking.
///
/// A diagnostic for the probe, not part of the launch path: nothing reads it
/// and it never changes an answer. It is exported so the caller can prove
/// the boundary was crossed instead of inferring it from a ranking that
/// happens to match; see [`canopy_launch_rank`].
#[no_mangle]
pub extern "C" fn canopy_launch_rank_reads() -> u64 {
    RANK_READS.with(Cell::get)
}

/// The failure result: no decision was produced.
const fn invalid_refusal() -> CanopyLaunchRefusal {
    CanopyLaunchRefusal {
        refusal: -1,
        token: INVALID.as_ptr().cast(),
    }
}

/// Forget the previous failure, so `last_error` describes *this* call.
fn clear_last_error() {
    let _ = LAST_ERROR.try_with(|slot| {
        if let Ok(mut slot) = slot.try_borrow_mut() {
            slot.clear();
        }
    });
}

/// Keep `payload`'s text for the caller, bounded and NUL-terminated.
///
/// Runs while unwinding, so it allocates but never panics: no indexing, no
/// `unwrap`, and every borrow is `try_borrow`, so an unusable slot degrades to
/// "no message" rather than to a second panic (which would abort).
fn record_panic(payload: &(dyn Any + Send)) {
    let text = payload
        .downcast_ref::<&str>()
        .copied()
        .or_else(|| payload.downcast_ref::<String>().map(String::as_str))
        .unwrap_or(NON_STRING_PANIC);
    let _ = LAST_ERROR.try_with(|slot| {
        if let Ok(mut slot) = slot.try_borrow_mut() {
            slot.clear();
            for ch in text.chars() {
                // A NUL would end the C string early; a space keeps the rest.
                let ch = if ch == '\0' { ' ' } else { ch };
                if slot.len() + ch.len_utf8() >= LAST_ERROR_CAP {
                    break;
                }
                let mut buf = [0u8; 4];
                slot.extend_from_slice(ch.encode_utf8(&mut buf).as_bytes());
            }
            slot.push(0);
        }
    });
}

/// Record the panic and return the contract's fail-closed result.
///
/// Both out-parameters are overwritten, not merely left alone: a body that
/// panicked after writing `available` (or after copying an id) must not be
/// readable by the caller as a launchable answer.
///
/// The table entry point has no refusal struct, so it passes a null `out` and
/// its buffer as `id_out`/`id_cap`: the shared write then clears the buffer's
/// first byte, which is exactly the table contract's failure shape.
fn fail_closed(
    payload: &(dyn Any + Send),
    out: *mut CanopyLaunchRefusal,
    id_out: *mut c_char,
    id_cap: usize,
) -> c_int {
    record_panic(payload);
    if !out.is_null() {
        // SAFETY: non-null `out` is writable for one `CanopyLaunchRefusal` by
        // the caller contract.
        unsafe { *out = invalid_refusal() };
    }
    if !id_out.is_null() && id_cap > 0 {
        // SAFETY: the caller contract says `id_out` is writable for `id_cap`
        // bytes, and `id_cap` is non-zero here.
        unsafe { *id_out = 0 };
    }
    -1
}

/// Why the last call on this thread produced no decision.
///
/// Returns `NULL` when the last call succeeded; otherwise a NUL-terminated
/// message (the panic's own text, for example `"injected panic: table row 3 is
/// out of range"`). The pointer belongs to this thread and stays valid only
/// until the next `canopy_launch_*` call on it, so copy the bytes if you keep
/// them.
///
/// A non-`NULL` answer means the call failed for a reason inside this crate,
/// not because its arguments were wrong.
#[no_mangle]
pub extern "C" fn canopy_launch_last_error() -> *const c_char {
    LAST_ERROR
        .try_with(|slot| match slot.try_borrow() {
            Ok(bytes) if !bytes.is_empty() => bytes.as_ptr().cast(),
            _ => std::ptr::null(),
        })
        .unwrap_or(std::ptr::null())
}

/// Decide one dock label, with the entries this session does not show named
/// separately.
///
/// The one list entry: decide one dock label, telling "the session does not
/// show it" apart from "it is not on this machine".
///
/// `installed` holds newline-separated desktop ids the caller's resolver found
/// and the session shows; `hidden` holds the ids it found but the session does
/// not show. That is the fact [`crate::decide::Presence::Hidden`] exists for,
/// and this is the only entry point through which a C caller can reach
/// [`Refusal::HiddenEntry`] and `CANOPY_LAUNCH_HIDDEN` (`4`) - a present
/// program the session excludes is not a missing one.
///
/// `hidden` may be `NULL`, meaning "nothing is hidden". **`NULL` is the whole
/// of the plain label-only call**: there is no separate entry without the
/// hidden channel, because one entry that answers both shapes cannot be
/// forgotten by a caller that already knows which one it means. An id named in
/// both lists is treated as present, because the resolver accepted it;
/// visibility wins over hidden.
///
/// * `label` — UTF-8 dock label, NUL-terminated.
/// * `enabled` — non-zero when the process opted in to launching.
/// * `supported` — non-zero when the build can see desktop entries.
/// * `installed` — ids the resolver accepts *and* the session shows.
/// * `hidden` — ids the resolver accepts but the session does not show, or
///   `NULL`.
///
/// A caller states the hidden fact from the desktop file itself:
/// an id whose `.desktop` file exists but whose `[Desktop Entry]`
/// group does not show it (`Hidden=true`, `NoDisplay`, an excluding
/// `OnlyShowIn`/`NotShowIn`). `g_desktop_app_info_new()` returns
/// `NULL` for a `Hidden=true` entry exactly like a missing file, so
/// the file's existence is the only evidence. `NULL` for `hidden` is
/// EMPTY per this entry's contract: it states nothing is hidden,
/// and a present-but-non-UTF-8 list is still a failure (`-1`),
/// never an empty list.
/// * `out` — filled with the refusal code and its token.
/// * `id_out`/`id_cap` — receives the first resolvable allowlisted id, NUL
///   terminated, when one fits; untouched when the answer has no id.
///
/// Returns `0` on success and `-1` when no decision was produced: a null
/// pointer, a non-UTF-8 argument (a non-UTF-8 `hidden` list is a failure, not
/// an empty one), or a panic caught at this boundary, with the reason in
/// [`canopy_launch_last_error`].
///
/// # Safety
///
/// `label` and `installed` must be NUL-terminated; `out` must be writable for
/// one [`CanopyLaunchRefusal`]; `id_out` writable for `id_cap` bytes when
/// non-null; `hidden`, when non-null, NUL-terminated and readable for its
/// length.
#[no_mangle]
pub unsafe extern "C" fn canopy_launch_decide_with_hidden(
    label: *const c_char,
    enabled: c_int,
    supported: c_int,
    installed: *const c_char,
    hidden: *const c_char,
    out: *mut CanopyLaunchRefusal,
    id_out: *mut c_char,
    id_cap: usize,
) -> c_int {
    decide_guarded(
        label, enabled, supported, installed, hidden, out, id_out, id_cap,
    )
}

/// Build one validated launch plan from a single sheet.
///
/// This is the entry point that cannot express the two-list hybrid: `presence`
/// is one NUL-terminated string whose non-empty lines are `+<desktop-id>` when
/// the session shows the entry, `-<desktop-id>` when it resolves but is hidden,
/// or `@<+|-><mime>;<categories>;<out|row>;<desktop-id>` for an entry the desktop
/// registry offers for the kind of program the label names. There is no second,
/// optional list to pass `NULL` to, and naming one id twice on either channel is
/// [`crate::plan::PlanError::DuplicateId`], so "present but hidden" can never be
/// silently folded into "not installed".
///
/// The capability line is what lets this entry answer the whole question
/// `SystemAppLauncher::refusalFor()` asks, including the entries that are in no
/// table row - the fallback that makes the Calendar tile work on an image that
/// ships another desktop's calendar. Its `<mime>` must be the type the label
/// declares ([`crate::allowlist::CAPABILITIES`]), `<categories>` is what the
/// entry itself declares (comma-separated, `-` for none), and `<row>` is `out`
/// for an id outside the label's row; a clause that names a row id is refused
/// rather than double counted.
///
/// On success `0` is returned and all three outputs describe the same plan:
/// `out` carries the refusal code and static token, `id_out` the launchable id
/// or an empty string, and `sentence_out` the one sentence that refusal earns.
/// The id and sentence buffers are always written NUL-terminated; a call whose
/// answer or rendered sentence does not fit returns `-1` instead of a partial
/// plan. A rejected sheet (`-1`) leaves `out` at `-1`/`"invalid"` and the first
/// byte of both buffers NUL.
///
/// `presence` may be empty (the resolver found no entry) but must not be
/// `NULL`: this entry has no "the caller cannot tell" mode. A caller that
/// cannot distinguish hidden entries states them with a `-` line rather than
/// omitting them, or keeps using [`canopy_launch_decide_with_hidden`].
///
/// # Safety
///
/// `label` and `presence` must be NUL-terminated and readable for their length;
/// `out` must be writable for one [`CanopyLaunchRefusal`]; `id_out` and
/// `sentence_out` must each be writable for their stated byte capacity, which
/// must be non-zero.
#[no_mangle]
pub unsafe extern "C" fn canopy_launch_plan(
    label: *const c_char,
    enabled: c_int,
    supported: c_int,
    presence: *const c_char,
    out: *mut CanopyLaunchRefusal,
    id_out: *mut c_char,
    id_cap: usize,
    sentence_out: *mut c_char,
    sentence_cap: usize,
) -> c_int {
    clear_last_error();
    match catch_unwind(AssertUnwindSafe(|| {
        plan_body(
            label,
            enabled,
            supported,
            presence,
            out,
            id_out,
            id_cap,
            sentence_out,
            sentence_cap,
        )
    })) {
        Ok(code) => code,
        Err(payload) => {
            fail_closed_plan(&*payload, out, id_out, id_cap, sentence_out, sentence_cap)
        }
    }
}

/// The plan body, with no guard around it.
///
/// Safe to call only from [`canopy_launch_plan`], which owns the pointer
/// contract and the unwind boundary.
unsafe fn plan_body(
    label: *const c_char,
    enabled: c_int,
    supported: c_int,
    presence: *const c_char,
    out: *mut CanopyLaunchRefusal,
    id_out: *mut c_char,
    id_cap: usize,
    sentence_out: *mut c_char,
    sentence_cap: usize,
) -> c_int {
    #[cfg(test)]
    injected::maybe(injected::BEFORE_DECISION);

    if out.is_null()
        || id_out.is_null()
        || id_cap == 0
        || sentence_out.is_null()
        || sentence_cap == 0
    {
        return -1;
    }
    // SAFETY: `out` is writable for one struct; each buffer is non-null with a
    // non-zero capacity, so its first byte is a valid write.
    unsafe {
        *out = invalid_refusal();
        *id_out = 0;
        *sentence_out = 0;
    }

    if label.is_null() || presence.is_null() {
        return -1;
    }
    // SAFETY: both pointers are non-null and NUL-terminated by contract.
    let (label, presence) = unsafe {
        (
            CStr::from_ptr(label).to_str(),
            CStr::from_ptr(presence).to_str(),
        )
    };
    let (Ok(label), Ok(presence)) = (label, presence) else {
        return -1;
    };

    let availability = if supported == 0 {
        Availability::Unsupported
    } else if enabled == 0 {
        Availability::Disabled
    } else {
        Availability::Enabled
    };
    let plan = match crate::plan::launch_plan(label, availability, presence) {
        Ok(plan) => plan,
        // A rejected sheet is not a decision: no sentence may be rendered from
        // it, so the fail-closed outputs written above stand.
        Err(_) => return -1,
    };

    let (code, token) = code_and_token(plan.refusal());
    let sentence = plan.sentence();
    let id = plan.desktop_id();
    // A plan promises the id it may launch and the sentence its refusal earns.
    // If either does not fit, refuse the whole call: a caller that read a valid
    // code but no sentence would be free to invent one.
    if id.is_some_and(|id| id_cap <= id.len()) || sentence_cap <= sentence.len() {
        return -1;
    }

    // SAFETY: `out` is writable for one struct, `id_cap` exceeds the id length
    // (or there is no id) and `sentence_cap` exceeds the sentence length, so
    // each NUL lands inside its buffer.
    unsafe {
        *out = CanopyLaunchRefusal {
            refusal: code,
            token: token.as_ptr().cast(),
        };
        if let Some(id) = id {
            let bytes = id.as_bytes();
            std::ptr::copy_nonoverlapping(bytes.as_ptr(), id_out.cast::<u8>(), bytes.len());
            *id_out.add(bytes.len()) = 0;
        }
        let bytes = sentence.as_bytes();
        std::ptr::copy_nonoverlapping(bytes.as_ptr(), sentence_out.cast::<u8>(), bytes.len());
        *sentence_out.add(bytes.len()) = 0;
    }

    #[cfg(test)]
    injected::maybe(injected::AFTER_SUCCESS);

    0
}

/// The fail-closed result for [`canopy_launch_plan`]: all three outputs are
/// overwritten, including the sentence buffer the decision entries do not have.
fn fail_closed_plan(
    payload: &(dyn Any + Send),
    out: *mut CanopyLaunchRefusal,
    id_out: *mut c_char,
    id_cap: usize,
    sentence_out: *mut c_char,
    sentence_cap: usize,
) -> c_int {
    record_panic(payload);
    if !out.is_null() {
        // SAFETY: the caller contract says `out` is writable for one struct.
        unsafe { *out = invalid_refusal() };
    }
    if !id_out.is_null() && id_cap > 0 {
        // SAFETY: the caller contract says `id_out` is writable for `id_cap`
        // bytes, and `id_cap` is non-zero here.
        unsafe { *id_out = 0 };
    }
    if !sentence_out.is_null() && sentence_cap > 0 {
        // SAFETY: the caller contract says `sentence_out` is writable for
        // `sentence_cap` bytes, and `sentence_cap` is non-zero here.
        unsafe { *sentence_out = 0 };
    }
    -1
}

/// The answer to [`canopy_launch_activation_plan`], as C sees it.
///
/// `token` points at static storage and is never freed by the caller; the
/// strings a caller might display are returned in buffers because they name the
/// tile.
#[repr(C)]
#[derive(Debug)]
pub struct CanopyActivationOutcome {
    /// `0` FOCUS, `1` LAUNCH, `2` REJECT, `3` IGNORE, `4` PREVIEW, `5` PANEL,
    /// `-1` no outcome (bad arguments, a refused fact sheet, or a caught panic).
    pub intent: c_int,
    /// `1` when the click produced no effect, `0` when it did, `-1` no outcome.
    pub refused: c_int,
    /// The window the click raised or attempted, `0` when none was addressed.
    pub window_id: u32,
    /// `0` none, `1` request, `2` read-back.
    pub verification: c_int,
    /// Static, NUL-terminated token (`"focused"`, `"refused:no_window"`, ...);
    /// `"invalid"` when `intent` is `-1`.
    pub token: *const c_char,
}

/// The fail-closed answer to [`canopy_launch_activation_plan`].
const fn invalid_activation() -> CanopyActivationOutcome {
    CanopyActivationOutcome {
        intent: -1,
        refused: -1,
        window_id: 0,
        verification: 0,
        token: INVALID.as_ptr().cast(),
    }
}

/// The static, NUL-terminated token for `resolution`.
///
/// Exhaustive over the decision, with no catch-all: a new resolution must
/// choose its bytes here rather than silently answer `"invalid"`.
fn outcome_token(resolution: Resolution) -> &'static [u8] {
    match resolution {
        Resolution::Launched => b"launched\0",
        Resolution::Requested => b"requested\0",
        Resolution::Focused { .. } => b"focused\0",
        Resolution::Previewed { .. } => b"preview\0",
        Resolution::Panel => b"panel\0",
        Resolution::Refused { cause, .. } => cause_token(cause),
    }
}

/// The static token for one refusal cause.
fn cause_token(cause: Cause) -> &'static [u8] {
    match cause {
        Cause::NotInstalled | Cause::LaunchRefused => b"refused:unavailable\0",
        Cause::Hidden => b"refused:hidden\0",
        Cause::LaunchUnverified => b"refused:launch_unverified\0",
        Cause::LauncherDisabledWhileRunning => b"refused:intent_ignore\0",
        Cause::LauncherDisabledWhileStopped => b"refused:intent_reject\0",
        Cause::NoGrant => b"refused:no_grant\0",
        Cause::UnsupportedBackend => b"refused:unsupported\0",
        Cause::NoWindow => b"refused:no_window\0",
        Cause::RaiseRefused | Cause::NotActive => b"refused:raise_failed\0",
        Cause::NoPreview => b"refused:no_preview\0",
        Cause::NoPanelTarget => b"refused:no_target\0",
        Cause::NoTrashFolder => b"refused:no_trash_location\0",
    }
}

/// Resolve one dock click from a single fact sheet.
///
/// * `tile` — UTF-8 dock label (`"Browser"`, `"Files"`, `"Trash"`, ...),
///   NUL-terminated.
/// * `facts` — one NUL-terminated string. Each non-empty line is `key=value`;
///   see `include/canopy_launch.h` for the closed vocabulary. There is no
///   second, optional list and no absent tri-state: a fact the caller did not
///   observe is stated (`raise=unattempted`, `preview=unobserved`), so `NULL`
///   is an argument failure here and never "the caller cannot tell".
/// * `out` — the intent, whether the click was refused, the window it named,
///   its verification basis and the static token.
/// * `line_out` — the exact `CANOPY_DOCK_ACTIVATED` line, NUL-terminated.
/// * `sentence_out` — the sentence a refusal card shows (empty on success).
/// * `focus_log_out` — the companion `CANOPY_DOCK_FOCUS_*` line, or the empty
///   string when the click sent no activation request.
///
/// Returns `0` on success and `-1` when no outcome was produced: a null
/// pointer, a non-UTF-8 argument, a rejected fact sheet (an unknown key, a
/// repeated key, a window id out of range, a window attributed against its own
/// evidence, a required fact missing), or a rendered string that does not fit
/// its buffer. On `-1` every output is cleared - `out` is `{-1, -1, 0, 0,
/// "invalid"}` and the first byte of all three buffers is NUL - so no partial
/// outcome is ever readable. A panic is caught at this boundary and reported
/// the same way, with the reason in [`canopy_launch_last_error`].
///
/// # Safety
///
/// `tile` and `facts` must be NUL-terminated and readable for their length;
/// `out` must be writable for one [`CanopyActivationOutcome`]; `line_out`,
/// `sentence_out` and `focus_log_out` must each be writable for their stated
/// byte capacity, which must be non-zero.
#[no_mangle]
pub unsafe extern "C" fn canopy_launch_activation_plan(
    tile: *const c_char,
    facts: *const c_char,
    out: *mut CanopyActivationOutcome,
    line_out: *mut c_char,
    line_cap: usize,
    sentence_out: *mut c_char,
    sentence_cap: usize,
    focus_log_out: *mut c_char,
    focus_cap: usize,
) -> c_int {
    clear_last_error();
    match catch_unwind(AssertUnwindSafe(|| {
        activation_body(
            tile,
            facts,
            out,
            line_out,
            line_cap,
            sentence_out,
            sentence_cap,
            focus_log_out,
            focus_cap,
        )
    })) {
        Ok(code) => code,
        Err(payload) => fail_closed_activation(
            &*payload,
            out,
            line_out,
            line_cap,
            sentence_out,
            sentence_cap,
            focus_log_out,
            focus_cap,
        ),
    }
}

/// The activation body, with no guard around it.
///
/// Safe to call only from [`canopy_launch_activation_plan`], which owns the
/// pointer contract and the unwind boundary.
unsafe fn activation_body(
    tile: *const c_char,
    facts: *const c_char,
    out: *mut CanopyActivationOutcome,
    line_out: *mut c_char,
    line_cap: usize,
    sentence_out: *mut c_char,
    sentence_cap: usize,
    focus_log_out: *mut c_char,
    focus_cap: usize,
) -> c_int {
    ACTIVATION_READS.with(|reads| reads.set(reads.get() + 1));
    #[cfg(test)]
    injected::maybe(injected::BEFORE_DECISION);

    if out.is_null()
        || line_out.is_null()
        || line_cap == 0
        || sentence_out.is_null()
        || sentence_cap == 0
        || focus_log_out.is_null()
        || focus_cap == 0
    {
        return -1;
    }
    // Fail closed from the first byte, before any argument is inspected: every
    // `-1` below leaves the caller reading no outcome and no strings.
    // SAFETY: `out` is writable for one struct; each buffer is non-null with a
    // non-zero capacity, so its first byte is a valid write.
    unsafe {
        *out = invalid_activation();
        *line_out = 0;
        *sentence_out = 0;
        *focus_log_out = 0;
    }

    if tile.is_null() || facts.is_null() {
        return -1;
    }
    // SAFETY: both pointers are non-null and NUL-terminated by contract.
    let parsed = unsafe {
        (
            CStr::from_ptr(tile).to_str(),
            CStr::from_ptr(facts).to_str(),
        )
    };
    let (Ok(tile), Ok(facts)) = parsed else {
        return -1;
    };

    let plan = match crate::activation::activation_plan(tile, facts) {
        Ok(plan) => plan,
        // A rejected sheet is not an outcome: no sentence may be rendered from
        // it, so the fail-closed outputs written above stand.
        Err(_) => return -1,
    };
    let line = plan.line();
    let sentence = plan.sentence();
    let focus_log = plan.focus_log();
    // The line, the sentence and the companion line are the answer's rendered
    // half. If any of them does not fit, refuse the whole call: a caller that
    // read a valid code but no line would be free to invent one.
    if line_cap <= line.len() || sentence_cap <= sentence.len() || focus_cap <= focus_log.len() {
        return -1;
    }
    let token = outcome_token(plan.resolution());

    // SAFETY: `out` is writable for one struct, each buffer has room for its
    // string plus the NUL (checked above), so every write lands inside it.
    unsafe {
        *out = CanopyActivationOutcome {
            intent: plan.intent().code(),
            refused: if plan.refused() { 1 } else { 0 },
            window_id: plan.window_id(),
            verification: plan.verification().map_or(0, |basis| basis.code()),
            token: token.as_ptr().cast(),
        };
        write_bytes(line.as_bytes(), line_out);
        write_bytes(sentence.as_bytes(), sentence_out);
        write_bytes(focus_log.as_bytes(), focus_log_out);
    }

    #[cfg(test)]
    injected::maybe(injected::AFTER_SUCCESS);

    0
}

/// Copy `bytes` to `out` and NUL-terminate it.
///
/// # Safety
///
/// `out` must be writable for `bytes.len() + 1` bytes.
unsafe fn write_bytes(bytes: &[u8], out: *mut c_char) {
    // SAFETY: the caller's contract gives `out` room for the bytes and a NUL.
    unsafe {
        std::ptr::copy_nonoverlapping(bytes.as_ptr(), out.cast::<u8>(), bytes.len());
        *out.add(bytes.len()) = 0;
    }
}

/// The fail-closed result for [`canopy_launch_activation_plan`]: all four
/// outputs are overwritten, including the three buffers.
fn fail_closed_activation(
    payload: &(dyn Any + Send),
    out: *mut CanopyActivationOutcome,
    line_out: *mut c_char,
    line_cap: usize,
    sentence_out: *mut c_char,
    sentence_cap: usize,
    focus_log_out: *mut c_char,
    focus_cap: usize,
) -> c_int {
    record_panic(payload);
    if !out.is_null() {
        // SAFETY: the caller contract says `out` is writable for one struct.
        unsafe { *out = invalid_activation() };
    }
    for (buffer, cap) in [
        (line_out, line_cap),
        (sentence_out, sentence_cap),
        (focus_log_out, focus_cap),
    ] {
        if !buffer.is_null() && cap > 0 {
            // SAFETY: the caller contract says `buffer` is writable for `cap`
            // bytes, and `cap` is non-zero here.
            unsafe { *buffer = 0 };
        }
    }
    -1
}

/// Run a decision body behind the unwind boundary both decision entries share.
///
/// Safe to call only from an `extern "C"` entry point, which owns the pointer
/// contract: the pointers are handed straight to [`decide_body`].
unsafe fn decide_guarded(
    label: *const c_char,
    enabled: c_int,
    supported: c_int,
    installed: *const c_char,
    hidden: *const c_char,
    out: *mut CanopyLaunchRefusal,
    id_out: *mut c_char,
    id_cap: usize,
) -> c_int {
    clear_last_error();
    // `AssertUnwindSafe`: the only state a caught panic could leave behind is
    // the two out-parameters, and `fail_closed` overwrites both before the
    // caller can read them.
    match catch_unwind(AssertUnwindSafe(|| {
        decide_body(
            label, enabled, supported, installed, hidden, out, id_out, id_cap,
        )
    })) {
        Ok(code) => code,
        Err(payload) => fail_closed(&*payload, out, id_out, id_cap),
    }
}

/// The decision itself, with no guard around it.
///
/// Safe to call only from [`decide_guarded`], which owns the pointer contract
/// and the unwind boundary.
fn decide_body(
    label: *const c_char,
    enabled: c_int,
    supported: c_int,
    installed: *const c_char,
    hidden: *const c_char,
    out: *mut CanopyLaunchRefusal,
    id_out: *mut c_char,
    id_cap: usize,
) -> c_int {
    #[cfg(test)]
    injected::maybe(injected::BEFORE_DECISION);

    if out.is_null() {
        return -1;
    }
    // SAFETY: `out` is non-null and the caller contract says it is writable for
    // one `CanopyLaunchRefusal`.
    unsafe { *out = invalid_refusal() };

    if label.is_null() || installed.is_null() {
        return -1;
    }
    // SAFETY: both pointers are non-null and NUL-terminated by contract.
    let parsed = unsafe {
        (
            CStr::from_ptr(label).to_str(),
            CStr::from_ptr(installed).to_str(),
        )
    };
    let (Ok(label), Ok(installed)) = parsed else {
        return -1;
    };
    // `hidden` is the one optional argument: NULL means "nothing is hidden",
    // not "I could not look". A present-but-invalid list is still a failure,
    // not an empty one, so a bad encoding cannot silently turn hidden entries
    // into absent ones.
    let hidden = if hidden.is_null() {
        None
    } else {
        // SAFETY: non-null here and NUL-terminated by the caller contract.
        match unsafe { CStr::from_ptr(hidden) }.to_str() {
            Ok(text) => Some(text),
            Err(_) => return -1,
        }
    };

    let availability = if supported == 0 {
        Availability::Unsupported
    } else if enabled == 0 {
        Availability::Disabled
    } else {
        Availability::Enabled
    };
    let decision = crate::decide::decide(label, availability, |id| {
        if installed.lines().any(|line| line.trim() == id) {
            Presence::Visible
        } else if hidden.is_some_and(|list| list.lines().any(|line| line.trim() == id)) {
            Presence::Hidden
        } else {
            Presence::Absent
        }
    });

    let (code, token) = code_and_token(decision.refusal);
    // SAFETY: `out` is non-null and writable for one `CanopyLaunchRefusal`.
    unsafe {
        *out = CanopyLaunchRefusal {
            refusal: code,
            token: token.as_ptr().cast(),
        };
    }

    if let (Some(id), false) = (decision.desktop_id, id_out.is_null()) {
        let bytes = id.as_bytes();
        if id_cap > bytes.len() {
            // SAFETY: `id_out` is non-null and writable for `id_cap` bytes, and
            // `id_cap` exceeds `bytes.len()`, so the NUL fits too.
            unsafe {
                std::ptr::copy_nonoverlapping(bytes.as_ptr(), id_out.cast::<u8>(), bytes.len());
                *id_out.add(bytes.len()) = 0;
            }
        }
    }

    #[cfg(test)]
    injected::maybe(injected::AFTER_SUCCESS);

    0
}

/// The ids `SystemAppLauncher::candidatesFor()` may start for one label, in
/// launch order.
///
/// * `label` — UTF-8 dock label (`"Browser"`, `"Music"`, ...), NUL-terminated.
/// * `out` — receives each id followed by `\n`, then one NUL. Empty when the
///   label is not in the table.
/// * `out_cap` — bytes writable at `out`.
///
/// Returns the number of ids written, `0` for a label the table does not name,
/// and `-1` when no answer was produced: a null pointer, a non-UTF-8 label, a
/// table that does not fit in `out_cap`, or a panic caught at this boundary
/// (with [`canopy_launch_last_error`] carrying the reason). `-1` is never "no
/// ids": a caller must fail closed rather than read a truncated table as an
/// empty one. On `-1` the first byte of `out` is NUL, so a caller that ignores
/// the return value still sees no ids instead of half a table.
///
/// # Safety
///
/// `label` must be NUL-terminated and `out` writable for `out_cap` bytes.
#[no_mangle]
pub unsafe extern "C" fn canopy_launch_candidates(
    label: *const c_char,
    out: *mut c_char,
    out_cap: usize,
) -> c_int {
    clear_last_error();
    // The same guard the decision has: a panic in the table walk must refuse
    // the click, not abort the shell. `AssertUnwindSafe` is honest here for the
    // same reason: the only state a caught panic could leave is `out`, and the
    // failure write clears its first byte.
    match catch_unwind(AssertUnwindSafe(|| candidates_body(label, out, out_cap))) {
        Ok(count) => count,
        Err(payload) => fail_closed(&*payload, std::ptr::null_mut(), out, out_cap),
    }
}

/// The table walk itself, with no guard around it.
///
/// Safe to call only from [`canopy_launch_candidates`], which owns the pointer
/// contract and the unwind boundary.
fn candidates_body(label: *const c_char, out: *mut c_char, out_cap: usize) -> c_int {
    // Counted before anything is validated: the probe's claim is "the launcher
    // called Rust once per label", and a call that refuses on a bad argument
    // still crossed the boundary.
    CANDIDATE_READS.with(|reads| reads.set(reads.get() + 1));

    #[cfg(test)]
    injected::maybe(injected::BEFORE_CANDIDATES);

    if out.is_null() || out_cap == 0 {
        return -1;
    }
    // SAFETY: `out` is non-null and writable for `out_cap` bytes, and `out_cap`
    // is non-zero, so its first byte is a valid write.
    let bytes = out.cast::<u8>();
    // Fail closed from the first byte, before any argument is even inspected:
    // every `-1` this function can return leaves the caller reading no ids
    // rather than stale or half-written bytes.
    // SAFETY: as above.
    unsafe { *bytes = 0 };

    if label.is_null() {
        return -1;
    }
    // SAFETY: `label` is non-null and NUL-terminated by contract.
    let Ok(label) = unsafe { CStr::from_ptr(label) }.to_str() else {
        return -1;
    };

    let Some(ids) = crate::allowlist::candidates(label) else {
        return 0;
    };
    let mut used = 0usize;
    for id in ids {
        let id = id.as_bytes();
        // The trailing `\n` and the final NUL both have to fit as well.
        if used + id.len() + 2 > out_cap {
            // SAFETY: `bytes` is the first byte of a buffer at least `out_cap`
            // (>= 1) bytes long.
            unsafe { *bytes = 0 };
            return -1;
        }
        // SAFETY: `used + id.len() + 2 <= out_cap`, so the id bytes, the
        // newline and the final NUL all land inside the caller's buffer.
        unsafe {
            std::ptr::copy_nonoverlapping(id.as_ptr(), bytes.add(used), id.len());
            used += id.len();
            *bytes.add(used) = b'\n';
        }
        used += 1;
    }
    // SAFETY: the loop only advances `used` while leaving room for the final
    // NUL, so `used < out_cap`.
    unsafe { *bytes.add(used) = 0 };
    ids.len() as c_int
}

/// The titles one query ranks, in the order Enter would launch them.
///
/// * `query` — UTF-8 search text, NUL-terminated.
/// * `titles` — the catalogue titles to rank, one per line (`\n`-separated;
///   a trailing `\n` after the last title is optional, an empty string
///   names no titles, and a blank line is an empty title).
/// * `out` — receives each ranked title followed by `\n`, then one NUL.
///   Empty when nothing matches.
/// * `out_cap` — bytes writable at `out`.
///
/// Returns the number of titles written, and `-1` when no answer was
/// produced: a null pointer, a non-UTF-8 `query` or `titles`, a ranked
/// table that does not fit in `out_cap`, or a panic caught at this boundary
/// (with [`canopy_launch_last_error`] carrying the reason). `-1` is never
/// "no matches": a caller must fail closed rather than read a truncated
/// ranking as an empty one. On `-1` the first byte of `out` is NUL, so a
/// caller that ignores the return value still sees no titles instead of
/// half a ranking. A rejected query (over
/// [`crate::rank::MAX_QUERY_CHARS`] chars, or containing a control
/// character) and a query matching nothing are a successful `0` with an
/// empty `out`, not `-1`.
///
/// # Safety
///
/// `query` and `titles` must be NUL-terminated and `out` writable for
/// `out_cap` bytes.
#[no_mangle]
pub unsafe extern "C" fn canopy_launch_rank(
    query: *const c_char,
    titles: *const c_char,
    out: *mut c_char,
    out_cap: usize,
) -> c_int {
    clear_last_error();
    // The same guard the table has: a panic in the ranking walk must refuse
    // the click, not abort the shell. `AssertUnwindSafe` is honest here for
    // the same reason: the only state a caught panic could leave is `out`,
    // and the failure write clears its first byte.
    match catch_unwind(AssertUnwindSafe(|| rank_body(query, titles, out, out_cap))) {
        Ok(count) => count,
        Err(payload) => fail_closed(&*payload, std::ptr::null_mut(), out, out_cap),
    }
}

/// The ranking walk itself, with no guard around it.
///
/// Safe to call only from [`canopy_launch_rank`], which owns the pointer
/// contract and the unwind boundary.
fn rank_body(
    query: *const c_char,
    titles: *const c_char,
    out: *mut c_char,
    out_cap: usize,
) -> c_int {
    // Counted before anything is validated: the probe's claim is "the caller
    // called Rust once per query", and a call that refuses on a bad argument
    // still crossed the boundary.
    RANK_READS.with(|reads| reads.set(reads.get() + 1));

    #[cfg(test)]
    injected::maybe(injected::BEFORE_RANK);

    if out.is_null() || out_cap == 0 {
        return -1;
    }
    // SAFETY: `out` is non-null and writable for `out_cap` bytes, and `out_cap`
    // is non-zero, so its first byte is a valid write.
    let bytes = out.cast::<u8>();
    // Fail closed from the first byte, before any argument is even inspected:
    // every `-1` this function can return leaves the caller reading no titles
    // rather than stale or half-written bytes.
    // SAFETY: as above.
    unsafe { *bytes = 0 };

    if query.is_null() || titles.is_null() {
        return -1;
    }
    // SAFETY: `query` and `titles` are non-null and NUL-terminated by contract.
    let Ok(query) = unsafe { CStr::from_ptr(query) }.to_str() else {
        return -1;
    };
    // SAFETY: as above.
    let Ok(titles) = unsafe { CStr::from_ptr(titles) }.to_str() else {
        return -1;
    };

    let titles: Vec<&str> = if titles.is_empty() {
        Vec::new()
    } else {
        titles.lines().collect()
    };
    let ranked = crate::rank::rank(query, &titles);
    let mut used = 0usize;
    for title in &ranked {
        let title = title.as_bytes();
        // The trailing `\n` and the final NUL both have to fit as well.
        if used + title.len() + 2 > out_cap {
            // SAFETY: `bytes` is the first byte of a buffer at least `out_cap`
            // (>= 1) bytes long.
            unsafe { *bytes = 0 };
            return -1;
        }
        // SAFETY: `used + title.len() + 2 <= out_cap`, so the title bytes, the
        // newline and the final NUL all land inside the caller's buffer.
        unsafe {
            std::ptr::copy_nonoverlapping(title.as_ptr(), bytes.add(used), title.len());
            used += title.len();
            *bytes.add(used) = b'\n';
        }
        used += 1;
    }
    // SAFETY: the loop only advances `used` while leaving room for the final
    // NUL, so `used < out_cap`.
    unsafe { *bytes.add(used) = 0 };
    ranked.len() as c_int
}

/// Test-only panic injection, so a test can make the *exported* function panic
/// without a second copy of its body.
///
/// Compiled out of every real build: `cfg(test)` is false for the staticlib.
#[cfg(test)]
mod injected {
    use std::cell::Cell;

    const NONE: u8 = 0;
    /// Panic before the decision body reads any argument.
    pub const BEFORE_DECISION: u8 = 1;
    /// Panic after the decision body wrote `available` and an id, before it
    /// returned.
    pub const AFTER_SUCCESS: u8 = 2;
    /// Panic before the table body reads any argument.
    pub const BEFORE_CANDIDATES: u8 = 3;
    /// Panic before the ranking body reads any argument.
    pub const BEFORE_RANK: u8 = 4;

    /// The text the injected panic carries; the tests assert it survives.
    pub const MESSAGE: &str = "injected panic: table row 3 is out of range";

    thread_local! {
        /// Per-thread, because each `#[test]` runs on its own thread.
        static WHEN: Cell<u8> = const { Cell::new(NONE) };
    }

    pub fn arm(when: u8) {
        WHEN.with(|w| w.set(when));
    }

    pub fn disarm() {
        WHEN.with(|w| w.set(NONE));
    }

    pub fn maybe(when: u8) {
        if WHEN.with(Cell::get) == when {
            panic!("{MESSAGE}");
        }
    }
}

#[cfg(test)]
mod tests {
    //! The C face is driven the way C drives it: NUL-terminated bytes in, a
    //! buffer and a count out. The table half has no `installed` list and no
    //! decision; the decision half has both.

    use super::*;
    use std::ffi::CString;
    use std::process::Command;

    /// Set in the child so the control test takes the unguarded path.
    const CHILD_ENV: &str = "CANOPY_CAPI_UNGUARDED_CHILD";
    const CONTROL_TEST: &str = "control_a_panic_without_the_guard_aborts_the_child";

    /// The same body with no `catch_unwind`: the old boundary. Only ever called
    /// from the child process, because a panic here aborts.
    extern "C" fn unguarded_control() -> c_int {
        let mut out = CanopyLaunchRefusal {
            refusal: 0,
            token: crate::refusal::token_c(Refusal::None).as_ptr().cast(),
        };
        super::decide_body(
            c"Browser".as_ptr(),
            1,
            1,
            c"firefox.desktop".as_ptr(),
            c"".as_ptr(),
            &mut out,
            std::ptr::null_mut(),
            0,
        )
    }

    fn candidates(label: &str, cap: usize) -> (c_int, Vec<String>) {
        let label = CString::new(label).expect("label has no NUL");
        let mut buffer = vec![0i8; cap];
        let count =
            unsafe { canopy_launch_candidates(label.as_ptr(), buffer.as_mut_ptr(), buffer.len()) };
        let text = unsafe { CStr::from_ptr(buffer.as_ptr()) }
            .to_string_lossy()
            .into_owned();
        let ids = text
            .lines()
            .filter(|line| !line.is_empty())
            .map(str::to_owned)
            .collect();
        (count, ids)
    }

    fn call(
        label: &[u8],
        enabled: c_int,
        supported: c_int,
        installed: &[u8],
        hidden: &[u8],
        out: &mut CanopyLaunchRefusal,
        id: &mut [u8],
    ) -> c_int {
        // SAFETY: every pointer is a live local for the duration of the call
        // and each byte slice is NUL-terminated by the caller.
        unsafe {
            canopy_launch_decide_with_hidden(
                label.as_ptr().cast(),
                enabled,
                supported,
                installed.as_ptr().cast(),
                hidden.as_ptr().cast(),
                out,
                id.as_mut_ptr().cast(),
                id.len(),
            )
        }
    }

    fn refusal() -> CanopyLaunchRefusal {
        CanopyLaunchRefusal {
            refusal: 0,
            token: std::ptr::null(),
        }
    }

    /// The decision through the entry point that can name hidden entries:
    /// `(return code, refusal code, token, id)`.
    ///
    /// `visible` is the list `g_app_info_should_show` accepted, `hidden` the
    /// list it resolved but refused. Keeping them separate is the whole
    /// question: one list cannot say "present but not shown".
    fn call_presence(
        label: &str,
        visible: &[&str],
        hidden: &[&str],
    ) -> (c_int, c_int, String, String) {
        let label = CString::new(label).expect("label");
        let visible = CString::new(visible.join("\n")).expect("visible list");
        let hidden = CString::new(hidden.join("\n")).expect("hidden list");
        let mut out = refusal();
        let mut id = [0i8; 128];
        let rc = unsafe {
            canopy_launch_decide_with_hidden(
                label.as_ptr(),
                1,
                1,
                visible.as_ptr(),
                hidden.as_ptr(),
                &mut out,
                id.as_mut_ptr(),
                id.len(),
            )
        };
        let id = unsafe { CStr::from_ptr(id.as_ptr()) }
            .to_string_lossy()
            .into_owned();
        (rc, out.refusal, token_text(out.token), id)
    }

    fn token_text(token: *const c_char) -> String {
        // SAFETY: contract values are static NUL-terminated strings.
        unsafe { CStr::from_ptr(token) }
            .to_string_lossy()
            .into_owned()
    }

    fn last_error() -> Option<String> {
        let ptr = canopy_launch_last_error();
        if ptr.is_null() {
            return None;
        }
        // SAFETY: non-null means the thread-local message is NUL-terminated and
        // valid until the next call on this thread.
        Some(
            unsafe { CStr::from_ptr(ptr) }
                .to_string_lossy()
                .into_owned(),
        )
    }

    // ---- the table ----

    #[test]
    fn the_first_row_is_the_cpp_rows_first_ids() {
        let (count, ids) = candidates("Browser", 1024);
        assert_eq!(count, 7);
        assert_eq!(ids[0], "firefox.desktop");
        assert_eq!(ids[6], "org.gnome.Epiphany.desktop");
    }

    #[test]
    fn today_s_additions_are_in_the_rows_they_belong_to() {
        assert!(candidates("Mail", 1024)
            .1
            .contains(&"thunderbird_thunderbird.desktop".to_string()));
        assert!(candidates("Photos", 1024)
            .1
            .contains(&"org.kde.gwenview.desktop".to_string()));
        assert!(candidates("Music", 1024)
            .1
            .contains(&"org.kde.elisa.desktop".to_string()));
        assert!(candidates("Terminal", 1024)
            .1
            .contains(&"konsole.desktop".to_string()));
    }

    #[test]
    fn an_unknown_label_has_no_ids_and_is_not_an_error() {
        let (count, ids) = candidates("Trash", 1024);
        assert_eq!(count, 0);
        assert!(ids.is_empty());
    }

    /// The probe's proof of wiring is this counter, so the counter has to be
    /// exact: one per call, including the calls that answer nothing.
    #[test]
    fn the_read_counter_advances_once_per_table_call() {
        let before = canopy_launch_candidates_reads();
        let (count, _) = candidates("Browser", 1024);
        assert_eq!(count, 7);
        assert_eq!(
            canopy_launch_candidates_reads(),
            before + 1,
            "one row read must be one read"
        );
    }

    #[test]
    fn an_unlisted_label_is_still_a_read() {
        let before = canopy_launch_candidates_reads();
        let (count, _) = candidates("Trash", 1024);
        assert_eq!(count, 0);
        assert_eq!(
            canopy_launch_candidates_reads(),
            before + 1,
            "a label the table does not name still crosses the boundary"
        );
    }

    #[test]
    fn a_refused_call_is_still_a_read() {
        let before = canopy_launch_candidates_reads();
        let (count, _) = candidates("Browser", 8);
        assert_eq!(count, -1);
        assert_eq!(
            canopy_launch_candidates_reads(),
            before + 1,
            "a read that fails to fit must not disappear from the count"
        );
    }

    #[test]
    fn a_table_that_does_not_fit_is_a_failure_not_an_empty_answer() {
        let (count, ids) = candidates("Browser", 8);
        assert_eq!(count, -1);
        assert!(
            ids.is_empty(),
            "a truncated table must not look like a short one"
        );
    }

    #[test]
    fn a_null_buffer_or_label_is_a_failure() {
        let label = CString::new("Browser").expect("label");
        let mut buffer = [0i8; 64];
        let null_label = unsafe {
            canopy_launch_candidates(std::ptr::null(), buffer.as_mut_ptr(), buffer.len())
        };
        let null_out =
            unsafe { canopy_launch_candidates(label.as_ptr(), std::ptr::null_mut(), 64) };
        let no_room = unsafe { canopy_launch_candidates(label.as_ptr(), buffer.as_mut_ptr(), 0) };
        assert_eq!(null_label, -1);
        assert_eq!(null_out, -1);
        assert_eq!(no_room, -1);
    }

    #[test]
    fn a_non_utf8_label_is_a_failure_and_leaves_no_ids() {
        // 0xFF is never valid UTF-8; the label is still NUL-terminated.
        let label = [0xffu8, b'\0'];
        let mut buffer = [b'x' as i8; 64];
        let count = unsafe {
            canopy_launch_candidates(label.as_ptr().cast(), buffer.as_mut_ptr(), buffer.len())
        };
        assert_eq!(count, -1);
        assert_eq!(buffer[0], 0, "a -1 must not leave stale bytes readable");
    }

    #[test]
    fn a_panic_inside_the_table_walk_is_fail_closed() {
        injected::arm(injected::BEFORE_CANDIDATES);
        let label = CString::new("Browser").expect("label");
        // Pre-filled, so a resolution that left the buffer alone would show.
        let mut buffer = [b'x' as i8; 64];
        let count =
            unsafe { canopy_launch_candidates(label.as_ptr(), buffer.as_mut_ptr(), buffer.len()) };
        injected::disarm();

        assert_eq!(count, -1, "a caught panic must not report a table");
        assert_eq!(buffer[0], 0, "the caller must not read half a table");
        assert_eq!(
            last_error().as_deref(),
            Some(injected::MESSAGE),
            "the caller needs a reason, not just a failure"
        );
    }

    // ---- the decision ----

    #[test]
    fn a_panic_before_any_decision_is_fail_closed() {
        injected::arm(injected::BEFORE_DECISION);
        let mut out = refusal();
        let mut id = [0u8; 8];
        let rc = call(
            b"Browser\0",
            1,
            1,
            b"firefox.desktop\0",
            b"\0",
            &mut out,
            &mut id,
        );
        injected::disarm();

        assert_eq!(rc, -1, "a caught panic must not report success");
        assert_eq!(out.refusal, -1);
        assert_eq!(token_text(out.token), "invalid");
        assert!(
            last_error().is_some(),
            "the caller needs a reason, not just a failure"
        );
    }

    #[test]
    fn a_panic_after_a_success_was_written_does_not_leave_one() {
        injected::arm(injected::AFTER_SUCCESS);
        let mut out = refusal();
        let mut id = [0u8; 64];
        let rc = call(
            b"Browser\0",
            1,
            1,
            b"firefox.desktop\0",
            b"\0",
            &mut out,
            &mut id,
        );
        injected::disarm();

        assert_eq!(rc, -1, "the return code must not stay 0");
        assert_eq!(out.refusal, -1, "`available` must be overwritten");
        assert_eq!(token_text(out.token), "invalid");
        assert_eq!(id[0], 0, "no copied id may survive a caught panic");
    }

    #[test]
    fn the_panic_message_crosses_the_boundary_verbatim() {
        injected::arm(injected::BEFORE_DECISION);
        let mut out = refusal();
        let mut id = [0u8; 8];
        let _ = call(
            b"Music\0",
            1,
            1,
            b"org.kde.elisa.desktop\0",
            b"\0",
            &mut out,
            &mut id,
        );
        injected::disarm();

        assert_eq!(last_error().as_deref(), Some(injected::MESSAGE));
    }

    #[test]
    fn a_successful_call_clears_the_previous_error() {
        injected::arm(injected::BEFORE_DECISION);
        let mut out = refusal();
        let mut id = [0u8; 64];
        let _ = call(
            b"Browser\0",
            1,
            1,
            b"firefox.desktop\0",
            b"\0",
            &mut out,
            &mut id,
        );
        injected::disarm();
        assert!(last_error().is_some());

        let rc = call(
            b"Browser\0",
            1,
            1,
            b"firefox.desktop\0",
            b"\0",
            &mut out,
            &mut id,
        );

        assert_eq!(rc, 0);
        assert_eq!(out.refusal, 0);
        assert_eq!(
            last_error(),
            None,
            "a stale reason must not outlive the call"
        );
    }

    #[test]
    fn a_hidden_entry_answers_code_four_and_never_absence() {
        // The claim #1217 was named after, on the C face: a desktop file that
        // exists with Hidden=true is presence the session excludes. It is not
        // absence, so neither the code nor the token may be `not-installed`.
        let mut out = refusal();
        let mut id = [0u8; 64];
        let rc = call(
            b"Photos\0",
            1,
            1,
            b"\0",
            b"pix.desktop\0",
            &mut out,
            &mut id,
        );

        assert_eq!(rc, 0, "a hidden entry is a decision, not a failure");
        assert_eq!(
            out.refusal, 4,
            "CANOPY_LAUNCH_HIDDEN must be reachable, not reserved"
        );
        assert_eq!(token_text(out.token), "hidden");
        assert_eq!(id[0], 0, "a hidden entry starts nothing, so it has no id");
        assert_eq!(last_error(), None);
    }

    #[test]
    fn every_presence_kind_round_trips_through_the_c_face() {
        for (label, ids) in crate::allowlist::CANDIDATE_IDS {
            assert_eq!(
                call_presence(label, &[], &[]),
                (0, 1, "not-installed".to_string(), String::new()),
                "{label} with no entry resolving at all"
            );
            assert_eq!(
                call_presence(label, &[], ids),
                (0, 4, "hidden".to_string(), String::new()),
                "{label} with every entry resolved but not shown"
            );
            assert_eq!(
                call_presence(label, ids, &[]),
                (0, 0, "available".to_string(), ids[0].to_string()),
                "{label} with its table-order first choice shown"
            );
        }
    }

    /// One entry at a time, both non-absent kinds: the answer names the kind
    /// the entry was given, for every declared id in every row.
    #[test]
    fn every_declared_entry_round_trips_as_a_single_kind() {
        for (label, ids) in crate::allowlist::CANDIDATE_IDS {
            for &id in ids {
                assert_eq!(
                    call_presence(label, &[id], &[]),
                    (0, 0, "available".to_string(), id.to_string()),
                    "{label}: {id} is shown and must launch"
                );
                assert_eq!(
                    call_presence(label, &[], &[id]),
                    (0, 4, "hidden".to_string(), String::new()),
                    "{label}: {id} resolved but is not shown; that is present, not absent"
                );
            }
        }
    }

    /// Absence is never reported as presence, and hidden is never reported as
    /// available: the two failure-shaped answers still have to differ.
    #[test]
    fn an_absent_entry_never_answers_present() {
        for (label, ids) in crate::allowlist::CANDIDATE_IDS {
            let (rc, code, token, answer) = call_presence(label, &[], &[]);
            assert_eq!((rc, code), (0, 1), "{label}");
            assert_eq!(token, "not-installed");
            assert_eq!(answer, "");

            let (_, code, token, answer) = call_presence(label, &[], ids);
            assert_ne!(code, 0, "{label}: a hidden entry is not launchable");
            assert_ne!(token, "available", "{label}");
            assert_eq!(answer, "", "{label} must not name an id it cannot launch");
        }
    }

    /// A hidden earlier candidate does not stop the fold: a later visible one
    /// still launches, and it is the id the C face reports.
    #[test]
    fn a_hidden_first_choice_does_not_mask_a_later_visible_one() {
        for (label, ids) in crate::allowlist::CANDIDATE_IDS {
            for later in 1..ids.len() {
                let (rc, code, token, answer) = call_presence(label, &[ids[later]], &[ids[0]]);
                assert_eq!(
                    (rc, code, token.as_str(), answer.as_str()),
                    (0, 0, "available", ids[later]),
                    "{label}: {} is shown after hidden {}",
                    ids[later],
                    ids[0]
                );
            }
        }
    }

    /// Precedence when both lists name the same id: the resolver accepted it,
    /// so it is present. The hidden list must not veto a visible entry.
    #[test]
    fn an_id_in_both_lists_is_present() {
        for (label, ids) in crate::allowlist::CANDIDATE_IDS {
            let id = ids[0];
            assert_eq!(
                call_presence(label, &[id], &[id]),
                (0, 0, "available".to_string(), id.to_string()),
                "{label}: a visible hit outranks a hidden marker"
            );
        }
    }

    /// NULL and an empty hidden list are the same statement: "nothing is
    /// hidden". Neither may be read as "this caller could not look".
    #[test]
    fn a_null_hidden_list_is_an_empty_one() {
        for (label, ids) in crate::allowlist::CANDIDATE_IDS {
            let label_c = CString::new(label).expect("label");
            let installed = CString::new(ids.join("\n")).expect("installed list");
            let empty = CString::new("").expect("empty list");
            let mut null_answer = refusal();
            let mut empty_answer = refusal();
            let mut null_id = [0i8; 128];
            let mut empty_id = [0i8; 128];
            let null_rc = unsafe {
                canopy_launch_decide_with_hidden(
                    label_c.as_ptr(),
                    1,
                    1,
                    installed.as_ptr(),
                    std::ptr::null(),
                    &mut null_answer,
                    null_id.as_mut_ptr(),
                    null_id.len(),
                )
            };
            let empty_rc = unsafe {
                canopy_launch_decide_with_hidden(
                    label_c.as_ptr(),
                    1,
                    1,
                    installed.as_ptr(),
                    empty.as_ptr(),
                    &mut empty_answer,
                    empty_id.as_mut_ptr(),
                    empty_id.len(),
                )
            };
            assert_eq!(null_rc, empty_rc, "{label}");
            assert_eq!(null_answer.refusal, empty_answer.refusal, "{label}");
            assert_eq!(
                token_text(null_answer.token),
                token_text(empty_answer.token),
                "{label}"
            );
            assert_eq!(
                unsafe { CStr::from_ptr(null_id.as_ptr()) },
                unsafe { CStr::from_ptr(empty_id.as_ptr()) },
                "{label}"
            );
        }
    }

    /// A hidden list that is present but not UTF-8 is a failure, not an empty
    /// list: reading it as empty would silently turn a hidden entry into an
    /// absent one and answer "not installed" about a program that is here.
    #[test]
    fn a_non_utf8_hidden_list_is_a_failure_not_an_empty_one() {
        let label = c"Browser";
        let installed = c"";
        let hidden = [0xffu8, b'\0'];
        let mut out = refusal();
        let mut id = [0i8; 8];
        let rc = unsafe {
            canopy_launch_decide_with_hidden(
                label.as_ptr(),
                1,
                1,
                installed.as_ptr(),
                hidden.as_ptr().cast(),
                &mut out,
                id.as_mut_ptr(),
                id.len(),
            )
        };
        assert_eq!(rc, -1, "a bad hidden list must not produce a decision");
        assert_eq!(out.refusal, -1);
        assert_eq!(token_text(out.token), "invalid");
        assert_eq!(id[0], 0, "no id may be reported from a failed call");
    }

    #[test]
    fn the_hidden_list_does_not_make_an_absent_entry_present() {
        // Negative control: the same label with an empty hidden list is the
        // machine with no such file, and that one fact still answers absence.
        let mut out = refusal();
        let mut id = [0u8; 64];
        let rc = call(b"Photos\0", 1, 1, b"\0", b"\0", &mut out, &mut id);

        assert_eq!(rc, 0);
        assert_eq!(out.refusal, 1);
        assert_eq!(token_text(out.token), "not-installed");
    }

    #[test]
    fn a_visible_id_outranks_the_same_id_in_the_hidden_list() {
        // A caller that lists one id twice must still get the answer `decide()`
        // acts on, otherwise a visible entry could be reported as hidden.
        let mut out = refusal();
        let mut id = [0u8; 64];
        let rc = call(
            b"Photos\0",
            1,
            1,
            b"pix.desktop\0",
            b"pix.desktop\0",
            &mut out,
            &mut id,
        );

        assert_eq!(rc, 0);
        assert_eq!(out.refusal, 0);
        assert_eq!(token_text(out.token), "available");
        assert_eq!(&id[..11], b"pix.desktop");
        assert_eq!(id[11], 0, "the id crosses NUL-terminated");
    }

    #[test]
    fn a_hidden_entry_is_still_refused_when_the_launcher_is_disabled() {
        // Order is part of the contract: "disabled" does not depend on what is
        // installed, so it outranks a hidden entry exactly as it outranks a
        // visible one.
        let mut out = refusal();
        let mut id = [0u8; 64];
        let rc = call(
            b"Photos\0",
            0,
            1,
            b"\0",
            b"pix.desktop\0",
            &mut out,
            &mut id,
        );

        assert_eq!(rc, 0);
        assert_eq!(out.refusal, 2);
        assert_eq!(token_text(out.token), "disabled");
    }

    /// The plan entry is the decision entry plus the two values a caller must
    /// not recompute. This helper drives it the way C does.
    fn plan_call(
        label: &[u8],
        enabled: c_int,
        supported: c_int,
        presence: Option<&[u8]>,
        id_cap: usize,
        sentence_cap: usize,
    ) -> (c_int, CanopyLaunchRefusal, Vec<u8>, Vec<u8>) {
        let mut out = refusal();
        let mut id = vec![0u8; 128];
        let mut sentence = vec![0u8; 128];
        let rc = unsafe {
            canopy_launch_plan(
                label.as_ptr().cast(),
                enabled,
                supported,
                presence.map_or(std::ptr::null(), |text| text.as_ptr().cast()),
                &mut out,
                id.as_mut_ptr().cast(),
                id_cap,
                sentence.as_mut_ptr().cast(),
                sentence_cap,
            )
        };
        (rc, out, id, sentence)
    }

    fn text_of(buffer: &[u8]) -> String {
        std::ffi::CStr::from_bytes_until_nul(buffer)
            .expect("the boundary NUL-terminates every buffer")
            .to_string_lossy()
            .into_owned()
    }

    /// Every declared id is one plan in one direction: `+id` launches it,
    /// `-id` reports it as present and hidden, and the id it names is the one
    /// the decision fold would name.
    #[test]
    fn every_declared_id_plans_in_both_directions() {
        for (label, ids) in crate::allowlist::CANDIDATE_IDS {
            let label = CString::new(label).expect("label");
            let label_text = label.to_str().expect("label is UTF-8");
            for id in ids {
                let visible = CString::new(format!("+{id}\n")).expect("sheet");
                let (rc, out, id_buf, sentence) =
                    plan_call(label.as_bytes(), 1, 1, Some(visible.as_bytes()), 128, 128);
                assert_eq!(rc, 0, "{label_text:?} +{id}");
                assert_eq!(out.refusal, 0, "{label_text:?} +{id}");
                assert_eq!(
                    text_of(&sentence),
                    format!("{label_text} could not be launched")
                );
                assert_eq!(text_of(&id_buf), *id, "{label_text:?} +{id}");

                let hidden = CString::new(format!("-{id}\n")).expect("sheet");
                let (rc, out, id_buf, sentence) =
                    plan_call(label.as_bytes(), 1, 1, Some(hidden.as_bytes()), 128, 128);
                assert_eq!(rc, 0, "{label_text:?} -{id}");
                assert_eq!(out.refusal, 4, "{label_text:?} -{id}");
                assert_eq!(
                    text_of(&sentence),
                    format!("{label_text} is present but hidden from this session")
                );
                assert_eq!(text_of(&id_buf), "", "{label_text:?} -{id} may name no id");
            }
        }
    }

    /// The single-sheet contract: one id cannot be said to be both visible and
    /// hidden. The old two-list entry resolves that as "visibility wins"; a
    /// plan refuses it, because a hybrid caller is exactly the defect this
    /// entry point exists to make unrepresentable.
    #[test]
    fn a_duplicate_presence_sheet_is_a_failure_not_a_plan() {
        let label = c"Browser";
        let sheet = c"+firefox.desktop\n-firefox.desktop\n";
        let (rc, out, id, sentence) =
            plan_call(label.to_bytes(), 1, 1, Some(sheet.to_bytes()), 128, 128);
        assert_eq!(rc, -1);
        assert_eq!(out.refusal, -1);
        assert_eq!(text_of(&id), "");
        assert_eq!(text_of(&sentence), "");
    }

    /// No presence argument has no plan. A NULL here must not be read as an
    /// empty sheet: that is the exact substitution the old hybrid made.
    #[test]
    fn a_null_presence_sheet_has_no_plan() {
        let label = c"Browser";
        let (rc, out, id, sentence) = plan_call(label.to_bytes(), 1, 1, None, 128, 128);
        assert_eq!(rc, -1);
        assert_eq!(out.refusal, -1);
        assert_eq!(text_of(&id), "");
        assert_eq!(text_of(&sentence), "");
    }

    /// A successful plan promises the id and the sentence. A buffer that cannot
    /// hold either refuses the whole call rather than returning half a plan.
    #[test]
    fn a_plan_that_does_not_fit_is_fail_closed() {
        let label = c"Browser";
        let sheet = c"+firefox.desktop\n";
        let (rc, out, id, sentence) =
            plan_call(label.to_bytes(), 1, 1, Some(sheet.to_bytes()), 4, 128);
        assert_eq!((rc, out.refusal), (-1, -1));
        assert_eq!(text_of(&id), "");
        assert_eq!(text_of(&sentence), "");

        let (rc, out, id, sentence) =
            plan_call(label.to_bytes(), 1, 1, Some(sheet.to_bytes()), 128, 4);
        assert_eq!((rc, out.refusal), (-1, -1));
        assert_eq!(text_of(&id), "");
        assert_eq!(text_of(&sentence), "");
    }

    /// An unavailable or disabled build still plans, but it never claims a
    /// visible entry: the refusal order is the decision entry's order.
    #[test]
    fn availability_outranks_the_presence_sheet() {
        let label = c"Browser";
        let sheet = c"+firefox.desktop\n";
        for (enabled, supported, want) in [(1, 0, 3), (0, 1, 2)] {
            let (rc, out, id, sentence) = plan_call(
                label.to_bytes(),
                enabled,
                supported,
                Some(sheet.to_bytes()),
                128,
                128,
            );
            assert_eq!(rc, 0);
            assert_eq!(out.refusal, want);
            assert_eq!(text_of(&id), "");
            assert!(!text_of(&sentence).is_empty());
        }
    }

    /// A panic after the plan wrote its answer leaves no valid answer behind,
    /// including in the sentence buffer the older entries do not have.
    #[test]
    fn a_panic_after_a_plan_success_does_not_leave_one() {
        let label = c"Browser";
        let sheet = c"+firefox.desktop\n";
        injected::arm(injected::AFTER_SUCCESS);
        let (rc, out, id, sentence) =
            plan_call(label.to_bytes(), 1, 1, Some(sheet.to_bytes()), 128, 128);
        injected::disarm();
        assert_eq!(rc, -1, "a caught panic must not return a decision");
        assert_eq!(out.refusal, -1);
        assert_eq!(text_of(&id), "");
        assert_eq!(text_of(&sentence), "");
    }

    /// The old behaviour, proved where it can be proved: a panic that leaves an
    /// `extern "C"` frame aborts the process, so the proof runs in a child and
    /// the test runner never dies.
    #[test]
    fn control_a_panic_without_the_guard_aborts_the_child() {
        if std::env::var_os(CHILD_ENV).is_some() {
            println!("CHILD_BEFORE_UNGUARDED_PANIC");
            injected::arm(injected::BEFORE_DECISION);
            let _ = unguarded_control();
            println!("CHILD_AFTER_UNGUARDED_PANIC");
            return; // only reached if the abort did not happen
        }

        let exe = std::env::current_exe().expect("the test binary has a path");
        let output = Command::new(exe)
            .args([CONTROL_TEST, "--nocapture"])
            .env(CHILD_ENV, "1")
            .output()
            .expect("the child test binary runs");

        let stdout = String::from_utf8_lossy(&output.stdout);
        let stderr = String::from_utf8_lossy(&output.stderr);

        assert!(
            stdout.contains("CHILD_BEFORE_UNGUARDED_PANIC"),
            "the child never reached the panic; stdout={stdout:?} stderr={stderr:?}"
        );
        assert!(
            !stdout.contains("CHILD_AFTER_UNGUARDED_PANIC"),
            "the unguarded panic returned instead of aborting; stdout={stdout:?}"
        );
        assert!(
            !output.status.success(),
            "an unguarded panic exited successfully; stdout={stdout:?}"
        );
        assert!(
            stderr.contains("panick") || stderr.contains("cannot unwind"),
            "the child died without reporting the panic; stderr={stderr:?}"
        );
    }

    /// The activation entry is driven the way C drives it: a NUL-terminated
    /// tile and fact sheet in, an outcome struct and three buffers out.
    fn activation_call(
        tile: &str,
        facts: &str,
        line_cap: usize,
        sentence_cap: usize,
        focus_cap: usize,
    ) -> (c_int, CanopyActivationOutcome, Vec<u8>, Vec<u8>, Vec<u8>) {
        // Both arguments are NUL-terminated by `CString`, exactly as a C caller
        // would hold them; a bare byte literal is not.
        let tile = CString::new(tile).expect("tile has no NUL");
        let facts = CString::new(facts).expect("fact sheet has no NUL");
        let mut out = invalid_activation();
        let mut line = vec![0u8; 128];
        let mut sentence = vec![0u8; 128];
        let mut focus = vec![0u8; 128];
        let rc = unsafe {
            canopy_launch_activation_plan(
                tile.as_ptr(),
                facts.as_ptr(),
                &mut out,
                line.as_mut_ptr().cast(),
                line_cap,
                sentence.as_mut_ptr().cast(),
                sentence_cap,
                focus.as_mut_ptr().cast(),
                focus_cap,
            )
        };
        (rc, out, line, sentence, focus)
    }

    /// The probe's proof of wiring is this counter, so the counter has to be
    /// exact for the activation entry too: one per call, including the calls
    /// that answer nothing.
    #[test]
    fn the_activation_read_counter_advances_once_per_decision() {
        let before = canopy_launch_activation_reads();
        let (rc, _, _, _, _) = activation_call("Browser", "presence=absent\n", 128, 128, 128);
        assert_eq!(rc, 0);
        assert_eq!(
            canopy_launch_activation_reads(),
            before + 1,
            "one click decided must be one read"
        );

        let (rc, out, line, _, _) = activation_call("Browser", "installed=yes\n", 128, 128, 128);
        assert_eq!(rc, -1);
        assert_eq!(out.intent, -1);
        assert_eq!(text_of(&line), "");
        assert_eq!(
            canopy_launch_activation_reads(),
            before + 2,
            "a rejected sheet still crossed the boundary"
        );
    }

    /// Every declared tile answers the entry, and the strings it renders are
    /// the ones the fold already earns.
    #[test]
    fn every_declared_tile_answers_the_activation_entry() {
        let (rc, out, line, sentence, focus) =
            activation_call("Browser", "presence=absent\n", 128, 128, 128);
        assert_eq!(rc, 0);
        assert_eq!(out.intent, 2, "REJECT");
        assert_eq!(out.refused, 1);
        assert_eq!(out.window_id, 0);
        assert_eq!(out.verification, 0);
        assert_eq!(token_text(out.token), "refused:unavailable");
        assert_eq!(
            text_of(&line),
            "CANOPY_DOCK_ACTIVATED \"Browser\" refused:unavailable"
        );
        assert_eq!(
            text_of(&sentence),
            "Browser is not installed on this system"
        );
        assert_eq!(text_of(&focus), "", "a REJECT never attempted a raise");

        let (rc, out, line, sentence, focus) =
            activation_call("Files", "preview=opened", 128, 128, 128);
        assert_eq!(rc, 0);
        assert_eq!(out.intent, 4, "PREVIEW");
        assert_eq!(out.refused, 0);
        assert_eq!(token_text(out.token), "preview");
        assert_eq!(
            text_of(&line),
            "CANOPY_DOCK_ACTIVATED \"Files\" preview opened"
        );
        assert_eq!(text_of(&sentence), "", "a success has no refusal sentence");
        assert_eq!(text_of(&focus), "");

        let (rc, out, line, _, _) = activation_call("Settings", "", 128, 128, 128);
        assert_eq!(rc, 0);
        assert_eq!(out.intent, 5, "PANEL");
        assert_eq!(token_text(out.token), "panel");
        assert_eq!(text_of(&line), "CANOPY_DOCK_ACTIVATED \"Settings\" panel");

        let (rc, out, _, sentence, _) = activation_call("Trash", "preview=closed", 128, 128, 128);
        assert_eq!(rc, 0);
        assert_eq!(token_text(out.token), "preview");
        assert_eq!(text_of(&sentence), "");
    }

    /// The focused answer is the whole point of the move: intent, the window it
    /// raised, the basis of the claim, and the companion line, from one call.
    #[test]
    fn the_activation_entry_reports_the_window_and_its_basis() {
        let facts = "presence=visible\nrunning=yes\nauthorised=yes\nwindow=7:Browser\nraise=accepted\nread_back=matched\n";
        let (rc, out, line, sentence, focus) = activation_call("Browser", facts, 128, 128, 128);
        assert_eq!(rc, 0);
        assert_eq!(out.intent, 0, "FOCUS");
        assert_eq!(out.refused, 0);
        assert_eq!(out.window_id, 7);
        assert_eq!(out.verification, 2, "read_back");
        assert_eq!(token_text(out.token), "focused");
        assert_eq!(
            text_of(&line),
            "CANOPY_DOCK_ACTIVATED \"Browser\" focused requested=7 observed=7 active=active"
        );
        assert_eq!(text_of(&sentence), "");
        assert_eq!(
            text_of(&focus),
            "CANOPY_DOCK_FOCUS_RAISE_REQUESTED \"Browser\" 7"
        );
    }

    /// A disagreeing read-back is an observation, never a gate: the accepted
    /// raise stays `focused`, no card opens, and the line names what was
    /// observed beside the request.
    #[test]
    fn a_disagreeing_read_back_is_reported_beside_the_focused_claim() {
        let facts = "presence=visible\nrunning=yes\nauthorised=yes\nwindow=7:Browser\nraise=accepted\nread_back=mismatched\n";
        let (rc, out, line, sentence, focus) = activation_call("Browser", facts, 128, 128, 128);
        assert_eq!(rc, 0);
        assert_eq!(out.intent, 0, "FOCUS");
        assert_eq!(out.refused, 0, "an observation opens no card");
        assert_eq!(out.window_id, 7, "the attempted window is still named");
        assert_eq!(out.verification, 2, "read_back");
        assert_eq!(token_text(out.token), "focused");
        assert_eq!(
            text_of(&line),
            "CANOPY_DOCK_ACTIVATED \"Browser\" focused requested=7 observed=0 active=other_active"
        );
        assert_eq!(text_of(&sentence), "");
        assert_eq!(
            text_of(&focus),
            "CANOPY_DOCK_FOCUS_RAISE_REQUESTED \"Browser\" 7"
        );
    }

    /// A refusal that attempted a raise keeps the id it addressed, so the card
    /// and the companion line name the same window.
    #[test]
    fn a_failed_raise_keeps_the_window_it_attempted() {
        let facts =
            "presence=visible\nrunning=yes\nauthorised=yes\nwindow=7:Browser\nraise=refused\n";
        let (rc, out, _, sentence, focus) = activation_call("Browser", facts, 128, 128, 128);
        assert_eq!(rc, 0);
        assert_eq!(out.refused, 1);
        assert_eq!(out.window_id, 7);
        assert_eq!(token_text(out.token), "refused:raise_failed");
        assert_eq!(
            text_of(&sentence),
            "Browser is running; focus is unavailable"
        );
        assert_eq!(
            text_of(&focus),
            "CANOPY_DOCK_FOCUS_RAISE_FAILED \"Browser\" request-refused"
        );
    }

    /// No fact sheet has no outcome. `NULL` here must not be read as an empty
    /// sheet: every default already has a spelled value.
    #[test]
    fn a_null_fact_sheet_has_no_outcome() {
        let browser = c"Browser";
        let mut out = invalid_activation();
        let mut line = [1u8; 64];
        let mut sentence = [1u8; 64];
        let mut focus = [1u8; 64];
        let rc = unsafe {
            canopy_launch_activation_plan(
                browser.as_ptr(),
                std::ptr::null(),
                &mut out,
                line.as_mut_ptr().cast(),
                64,
                sentence.as_mut_ptr().cast(),
                64,
                focus.as_mut_ptr().cast(),
                64,
            )
        };
        assert_eq!(rc, -1);
        assert_eq!(out.intent, -1);
        assert_eq!(out.refused, -1);
        assert_eq!(out.window_id, 0);
        assert_eq!(token_text(out.token), "invalid");
        assert_eq!(line[0], 0, "no line may survive a failed call");
        assert_eq!(sentence[0], 0);
        assert_eq!(focus[0], 0);
    }

    /// A rejected sheet is not an outcome: an unknown key, and a required fact
    /// that was never stated, both leave every output cleared.
    #[test]
    fn a_rejected_fact_sheet_leaves_no_outcome() {
        for facts in [
            "installed=yes\n",
            "presence=visible\nrunning=yes\nrunning=no\n",
            "window=0\n",
            "window=7:Konsole\n",
            // A launchable tile with no launch fact cannot claim a launch.
            "presence=visible\n",
        ] {
            let (rc, out, line, sentence, focus) = activation_call("Browser", facts, 128, 128, 128);
            assert_eq!(rc, -1, "{facts:?} produced an outcome");
            assert_eq!(out.intent, -1);
            assert_eq!(out.refused, -1);
            assert_eq!(token_text(out.token), "invalid");
            assert_eq!(text_of(&line), "");
            assert_eq!(text_of(&sentence), "");
            assert_eq!(text_of(&focus), "");
        }
    }

    /// A rendered string that does not fit refuses the whole call rather than
    /// returning a token with no line to explain it.
    #[test]
    fn an_activation_that_does_not_fit_is_fail_closed() {
        // A FOCUS refusal with no window: the line, the sentence and the
        // companion line are all non-empty, so each buffer is exercised.
        let facts = "presence=visible\nrunning=yes\nauthorised=yes\nraise=accepted\n";
        for (line_cap, sentence_cap, focus_cap) in [(4, 128, 128), (128, 4, 128), (128, 128, 4)] {
            let (rc, out, line, sentence, focus) =
                activation_call("Browser", facts, line_cap, sentence_cap, focus_cap);
            assert_eq!(rc, -1, "caps {line_cap}/{sentence_cap}/{focus_cap}");
            assert_eq!(out.intent, -1);
            assert_eq!(token_text(out.token), "invalid");
            assert_eq!(text_of(&line), "");
            assert_eq!(text_of(&sentence), "");
            assert_eq!(text_of(&focus), "");
        }
    }

    /// A null buffer, or a zero capacity, is an argument failure - never a
    /// partial outcome.
    #[test]
    fn a_null_activation_buffer_is_a_failure() {
        let browser = c"Browser";
        let facts = "preview=opened\n";
        let mut out = invalid_activation();
        let mut sentence = [0u8; 64];
        let mut focus = [0u8; 64];
        let rc = unsafe {
            canopy_launch_activation_plan(
                browser.as_ptr(),
                facts.as_ptr().cast(),
                &mut out,
                std::ptr::null_mut(),
                64,
                sentence.as_mut_ptr().cast(),
                64,
                focus.as_mut_ptr().cast(),
                64,
            )
        };
        assert_eq!(rc, -1);
        assert_eq!(out.intent, -1);
        assert_eq!(sentence[0], 0);
        assert_eq!(focus[0], 0);
    }

    /// A panic after the outcome was written leaves none of it readable,
    /// including the three buffers.
    #[test]
    fn a_panic_after_an_activation_success_does_not_leave_one() {
        let facts =
            "presence=visible\nrunning=yes\nauthorised=yes\nwindow=7:Browser\nraise=accepted\n";
        injected::arm(injected::AFTER_SUCCESS);
        let (rc, out, line, sentence, focus) = activation_call("Browser", facts, 128, 128, 128);
        injected::disarm();
        assert_eq!(rc, -1, "a caught panic must not return an outcome");
        assert_eq!(out.intent, -1);
        assert_eq!(out.window_id, 0);
        assert_eq!(token_text(out.token), "invalid");
        assert_eq!(text_of(&line), "");
        assert_eq!(text_of(&sentence), "");
        assert_eq!(text_of(&focus), "");
    }
}
