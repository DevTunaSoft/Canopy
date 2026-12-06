//! The table, and one decision, as C sees them.

use std::ffi::{c_char, CStr};
use std::os::raw::c_int;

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
    /// `-1` invalid arguments.
    pub refusal: c_int,
    /// Static, NUL-terminated name for `refusal`; `"invalid"` for `-1`.
    pub token: *const c_char,
}

const AVAILABLE: &[u8] = b"available\0";
const NOT_INSTALLED: &[u8] = b"not-installed\0";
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
        installed.lines().any(|line| line.trim() == id)
    });

    let (code, token) = match decision.refusal {
        Refusal::None => (0, AVAILABLE),
        Refusal::NotInstalled => (1, NOT_INSTALLED),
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

/// The ids `SystemAppLauncher::candidatesFor()` may start for one label, in
/// launch order.
///
/// * `label` — UTF-8 dock label (`"Browser"`, `"Music"`, ...), NUL-terminated.
/// * `out` — receives each id followed by `\n`, then one NUL. Empty when the
///   label is not in the table.
/// * `out_cap` — bytes writable at `out`.
///
/// Returns the number of ids written, `0` for a label the table does not name,
/// and `-1` when no answer was produced: a null pointer, a non-UTF-8 label, or
/// a table that does not fit in `out_cap`. `-1` is never "no ids": a caller
/// must fail closed rather than read a truncated table as an empty one. On `-1`
/// the first byte of `out` is NUL, so a caller that ignores the return value
/// still sees no ids instead of half a table.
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
    if label.is_null() || out.is_null() || out_cap == 0 {
        return -1;
    }
    let Ok(label) = CStr::from_ptr(label).to_str() else {
        return -1;
    };

    let bytes = out.cast::<u8>();
    *bytes = 0;

    let Some(ids) = crate::allowlist::candidates(label) else {
        return 0;
    };
    let mut used = 0usize;
    for id in ids {
        let id = id.as_bytes();
        // The trailing `\n` and the final NUL both have to fit as well.
        if used + id.len() + 2 > out_cap {
            *bytes = 0;
            return -1;
        }
        std::ptr::copy_nonoverlapping(id.as_ptr(), bytes.add(used), id.len());
        used += id.len();
        *bytes.add(used) = b'\n';
        used += 1;
    }
    *bytes.add(used) = 0;
    ids.len() as c_int
}

#[cfg(test)]
mod tests {
    //! The C face is driven the way C drives it: NUL-terminated bytes in,
    //! a buffer and a count out. No `installed` list and no decision here - this
    //! is only the table.

    use super::*;
    use std::ffi::CString;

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
}
