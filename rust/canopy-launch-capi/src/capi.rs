//! The table, and one decision, as C sees them.
//!
//! A panic must not leave this crate: unwinding out of an `extern "C"` frame
//! aborts the process, and a dock click that aborts the shell is worse than a
//! dock click that refuses. Every exported entry point - [`canopy_launch_decide`]
//! and [`canopy_launch_candidates`] alike - therefore runs under
//! [`catch_unwind`] and converts a panic into the contract's failure result:
//! `-1`, with `"invalid"` for the decision and a NUL first byte for the table,
//! never `available` and never "no ids". The panic's own message waits in
//! [`canopy_launch_last_error`] for the caller that wants to print why.

use std::any::Any;
use std::cell::{Cell, RefCell};
use std::ffi::{c_char, CStr};
use std::os::raw::c_int;
use std::panic::{catch_unwind, AssertUnwindSafe};

use crate::decide::{Availability, Presence};
use crate::refusal::Refusal;

/// The answer to [`canopy_launch_decide`], as C sees it.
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

const AVAILABLE: &[u8] = b"available\0";
const NOT_INSTALLED: &[u8] = b"not-installed\0";
const HIDDEN: &[u8] = b"hidden\0";
const DISABLED: &[u8] = b"disabled\0";
const UNSUPPORTED: &[u8] = b"unsupported\0";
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

/// Decide one dock label.
///
/// * `label` — UTF-8 dock label (`"Browser"`, `"Music"`, ...), NUL-terminated.
/// * `enabled` — non-zero when the process opted in to launching.
/// * `supported` — non-zero when the build can see desktop entries.
/// * `installed` — newline-separated desktop ids the caller's resolver accepts
///   AND this session shows. This stands in for the visible half of the GIO
///   lookup so this function stays pure and the probe needs no desktop
///   database.
/// * `hidden` — newline-separated desktop ids whose entry exists on this
///   machine but that this session does not show (`Hidden=true`, `NoDisplay`,
///   an excluding `OnlyShowIn`). It is the same fact `Presence::Hidden`
///   carries: presence the session excludes, which is not absence. An id in
///   both lists is visible, because that is the answer `decide()` acts on.
/// * `out` — filled with the refusal code and its token.
/// * `id_out`/`id_cap` — receives the first resolvable allowlisted id, NUL
///   terminated, when one fits; untouched when the answer has no id.
///
/// Returns `0` on success and `-1` when no decision was produced: a null
/// pointer, a non-UTF-8 argument, or a panic caught at this boundary (with
/// `out` set to `-1`/`"invalid"` when `out` itself is usable, and
/// [`canopy_launch_last_error`] carrying the reason).
///
/// # Safety
///
/// Every pointer must be valid for the length its contract states: `label`,
/// `installed` and `hidden` NUL-terminated, `out` writable for one
/// `CanopyLaunchRefusal`, and `id_out` writable for `id_cap` bytes when it is
/// non-null.
#[no_mangle]
pub unsafe extern "C" fn canopy_launch_decide(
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
        decide_body(label, enabled, supported, installed, hidden, out, id_out, id_cap)
    })) {
        Ok(code) => code,
        Err(payload) => fail_closed(&*payload, out, id_out, id_cap),
    }
}

/// The decision itself, with no guard around it.
///
/// Safe to call only from [`canopy_launch_decide`], which owns the pointer
/// contract and the unwind boundary.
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

    if label.is_null() || installed.is_null() || hidden.is_null() {
        return -1;
    }
    // SAFETY: all three pointers are non-null and NUL-terminated by contract.
    let parsed = unsafe {
        (
            CStr::from_ptr(label).to_str(),
            CStr::from_ptr(installed).to_str(),
            CStr::from_ptr(hidden).to_str(),
        )
    };
    let (Ok(label), Ok(installed), Ok(hidden)) = parsed else {
        return -1;
    };

    let availability = if supported == 0 {
        Availability::Unsupported
    } else if enabled == 0 {
        Availability::Disabled
    } else {
        Availability::Enabled
    };
    let decision = crate::decide::decide(label, availability, |id| {
        // Visible wins when a caller lists an id in both: `decide()` acts on
        // the first visible id it meets, so that is the answer it must be
        // given, not one this closure silently reorders.
        if installed.lines().any(|line| line.trim() == id) {
            Presence::Visible
        } else if hidden.lines().any(|line| line.trim() == id) {
            Presence::Hidden
        } else {
            Presence::Absent
        }
    });

    let (code, token) = match decision.refusal {
        Refusal::None => (0, AVAILABLE),
        Refusal::NotInstalled => (1, NOT_INSTALLED),
        // An id is in the `hidden` list: the entry exists and the session does
        // not show it. Four is a decision, not a reserved hole - the caller
        // supplies the fact on the same boundary it supplies visibility.
        Refusal::HiddenEntry => (4, HIDDEN),
        Refusal::Disabled => (2, DISABLED),
        Refusal::Unsupported => (3, UNSUPPORTED),
    };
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
            token: AVAILABLE.as_ptr().cast(),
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
            canopy_launch_decide(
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
        let rc = call(b"Browser\0", 1, 1, b"firefox.desktop\0", b"\0", &mut out, &mut id);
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
        let rc = call(b"Browser\0", 1, 1, b"firefox.desktop\0", b"\0", &mut out, &mut id);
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
        let _ = call(b"Browser\0", 1, 1, b"firefox.desktop\0", b"\0", &mut out, &mut id);
        injected::disarm();
        assert!(last_error().is_some());

        let rc = call(b"Browser\0", 1, 1, b"firefox.desktop\0", b"\0", &mut out, &mut id);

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

    #[test]
    fn a_null_hidden_list_is_a_failure_not_an_empty_one() {
        let mut out = refusal();
        let mut id = [0u8; 64];
        let label = b"Photos\0";
        let installed = b"\0";
        // SAFETY: the two non-null pointers are NUL-terminated; `hidden` is
        // null on purpose, which is the contract violation under test.
        let rc = unsafe {
            canopy_launch_decide(
                label.as_ptr().cast(),
                1,
                1,
                installed.as_ptr().cast(),
                std::ptr::null(),
                &mut out,
                id.as_mut_ptr().cast(),
                id.len(),
            )
        };
        assert_eq!(rc, -1, "a null list must not read as an empty list");
        assert_eq!(out.refusal, -1);
        assert_eq!(token_text(out.token), "invalid");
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
}
