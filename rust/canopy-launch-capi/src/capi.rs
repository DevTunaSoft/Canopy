//! One function: ask the table about one label and get its answer back.
//!
//! A panic must not leave this crate: unwinding out of an `extern "C"` frame
//! aborts the process, and a dock click that aborts the shell is worse than a
//! dock click that refuses. Every exported entry point therefore runs under
//! [`catch_unwind`] and converts a panic into the contract's failure result -
//! `-1` / `"invalid"`, never `available` - while the panic's own message waits
//! in [`canopy_launch_last_error`] for the caller that wants to print why.

use std::any::Any;
use std::cell::RefCell;
use std::ffi::{c_char, CStr};
use std::os::raw::c_int;
use std::panic::{catch_unwind, AssertUnwindSafe};

use crate::decide::Availability;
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
    /// `-1` no decision (bad arguments, or a caught internal panic).
    pub refusal: c_int,
    /// Static, NUL-terminated name for `refusal`; `"invalid"` for `-1`.
    pub token: *const c_char,
}

const AVAILABLE: &[u8] = b"available\0";
const NOT_INSTALLED: &[u8] = b"not-installed\0";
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
/// * `installed` — newline-separated desktop ids the caller's resolver accepts.
///   This stands in for the GIO lookup so this function stays pure and the
///   probe needs no desktop database: the caller answers "would GIO resolve
///   this id", exactly as `decide()`'s closure does.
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
/// Every pointer must be valid for the length its contract states: `label` and
/// `installed` NUL-terminated, `out` writable for one `CanopyLaunchRefusal`,
/// and `id_out` writable for `id_cap` bytes when it is non-null.
#[no_mangle]
pub unsafe extern "C" fn canopy_launch_decide(
    label: *const c_char,
    enabled: c_int,
    supported: c_int,
    installed: *const c_char,
    out: *mut CanopyLaunchRefusal,
    id_out: *mut c_char,
    id_cap: usize,
) -> c_int {
    clear_last_error();
    // `AssertUnwindSafe`: the only state a caught panic could leave behind is
    // the two out-parameters, and `fail_closed` overwrites both before the
    // caller can read them.
    match catch_unwind(AssertUnwindSafe(|| {
        decide_body(label, enabled, supported, installed, out, id_out, id_cap)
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

    let availability = if supported == 0 {
        Availability::Unsupported
    } else if enabled == 0 {
        Availability::Disabled
    } else {
        Availability::Enabled
    };
    let decision = crate::decide::decide(label, availability, |id| {
        installed.lines().any(|line| line.trim() == id)
    });

    let (code, token) = match decision.refusal {
        Refusal::None => (0, AVAILABLE),
        Refusal::NotInstalled => (1, NOT_INSTALLED),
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

/// Test-only panic injection, so a test can make the *exported* function panic
/// without a second copy of its body.
///
/// Compiled out of every real build: `cfg(test)` is false for the staticlib.
#[cfg(test)]
mod injected {
    use std::cell::Cell;

    const NONE: u8 = 0;
    /// Panic before the body reads any argument.
    pub const BEFORE_DECISION: u8 = 1;
    /// Panic after the body wrote `available` and an id, before it returned.
    pub const AFTER_SUCCESS: u8 = 2;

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
    use super::*;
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
            &mut out,
            std::ptr::null_mut(),
            0,
        )
    }

    fn call(
        label: &[u8],
        enabled: c_int,
        supported: c_int,
        installed: &[u8],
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

    #[test]
    fn a_panic_before_any_decision_is_fail_closed() {
        injected::arm(injected::BEFORE_DECISION);
        let mut out = refusal();
        let mut id = [0u8; 8];
        let rc = call(b"Browser\0", 1, 1, b"firefox.desktop\0", &mut out, &mut id);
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
        let rc = call(b"Browser\0", 1, 1, b"firefox.desktop\0", &mut out, &mut id);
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
        let _ = call(b"Browser\0", 1, 1, b"firefox.desktop\0", &mut out, &mut id);
        injected::disarm();
        assert!(last_error().is_some());

        let rc = call(b"Browser\0", 1, 1, b"firefox.desktop\0", &mut out, &mut id);

        assert_eq!(rc, 0);
        assert_eq!(out.refusal, 0);
        assert_eq!(
            last_error(),
            None,
            "a stale reason must not outlive the call"
        );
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
