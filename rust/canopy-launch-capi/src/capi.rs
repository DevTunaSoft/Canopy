//! One function: ask the table about one label and get its answer back.

use std::ffi::{c_char, CStr};
use std::os::raw::c_int;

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
    /// `-1` invalid arguments.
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
/// Returns `0` on success and `-1` on a null pointer or a non-UTF-8 argument
/// (with `out` set to `-1`/`"invalid"` when `out` itself is usable).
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
    if out.is_null() {
        return -1;
    }
    let invalid = CanopyLaunchRefusal {
        refusal: -1,
        token: INVALID.as_ptr().cast(),
    };
    *out = invalid;

    if label.is_null() || installed.is_null() {
        return -1;
    }
    let (Ok(label), Ok(installed)) = (
        CStr::from_ptr(label).to_str(),
        CStr::from_ptr(installed).to_str(),
    ) else {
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
        if installed.lines().any(|line| line.trim() == id) {
            Presence::Visible
        } else {
            Presence::Absent
        }
    });

    let (code, token) = match decision.refusal {
        Refusal::None => (0, AVAILABLE),
        Refusal::NotInstalled => (1, NOT_INSTALLED),
        // Reachable only when a caller supplies the hidden channel. This
        // probe's single `installed` list answers "would the session show this
        // id", so it cannot ask the hidden question; the arm exists so the
        // enum and the C codes stay in one-to-one correspondence instead of
        // folding a new fact into "not-installed".
        Refusal::HiddenEntry => (4, HIDDEN),
        Refusal::Disabled => (2, DISABLED),
        Refusal::Unsupported => (3, UNSUPPORTED),
    };
    *out = CanopyLaunchRefusal {
        refusal: code,
        token: token.as_ptr().cast(),
    };

    if let (Some(id), false) = (decision.desktop_id, id_out.is_null()) {
        let bytes = id.as_bytes();
        if id_cap > bytes.len() {
            std::ptr::copy_nonoverlapping(bytes.as_ptr(), id_out.cast::<u8>(), bytes.len());
            *id_out.add(bytes.len()) = 0;
        }
    }
    0
}
