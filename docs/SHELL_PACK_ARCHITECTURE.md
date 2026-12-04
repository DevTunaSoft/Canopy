# Shell Packs: the loader contract

Status: `canopy_features/shellpack/loader.py` is the implemented policy half of
ROADMAP milestone 4. It is not wired to the Qt host yet. This page states what
it decides and what it leaves to the caller; the trust argument is in
[ADR-0002](decisions/ADR-0002-shellpack-trust.md).

## Where the policy lives

`canopy_features.shellpack.loader` exports `parse_manifest`, `prepare`,
`apply`, `verify`, `rollback`, `RefusalReason`, `Operation`, `Manifest`,
`ManifestFile`, `PreparedPack`, `EntryFact`, `EntryKind` and six bounds. It
opens no file, hashes nothing, changes no mode, imports no QML and uses no
subprocess, clock, socket or random source. A refusal is one `RefusalReason`
member plus one printable sentence of at most 160 characters.

## Manifest schema

One JSON object encoded as UTF-8, at most 65536 bytes. Exactly five fields,
and every one is required.

| Field | JSON type | Rule |
| --- | --- | --- |
| `id` | string | Lowercase reverse-DNS, at least three labels. Max 128 characters. Each label starts with a lowercase letter, ends alphanumeric, and uses only `a-z`, `0-9` and `-`. |
| `version` | string | Numeric `MAJOR.MINOR.PATCH`, each part without a leading zero and at most six digits. |
| `api_minimum` | integer | 1 to 10000 inclusive. Booleans and floats are refused. |
| `trust` | string | Exactly `first-party` or `third-party`. |
| `files` | array | Non-empty, at most 256 entries of the object shape below. |

Each file entry has exactly three fields:

| Field | JSON type | Rule |
| --- | --- | --- |
| `path` | string | Relative, at most 240 characters, printable ASCII `0x21` to `0x7e`. No backslash, no colon, no leading or trailing `/`. Components match `[A-Za-z0-9_][A-Za-z0-9._-]{0,63}`; empty, `.` and `..` components are refused. |
| `sha256` | string | Exactly 64 lowercase hexadecimal characters. |
| `mode` | string | Octal text matching `0[0-7]{3}`, for example `0644`. Parsed to permission bits. |

Rules that apply to the document as a whole:

* A missing top-level field is `MISSING_FIELD`; a missing `sha256` in a file
  entry is `DIGEST_MISSING`; a missing `mode` is `MODE_INVALID`.
* Unknown fields are refused. The field name is folded to tokens first
  (`shellApi`, `shell_api` and `shell-api` all yield `shell`, `api`). If any
  token is a capability word such as `capabilities`, `permissions`, `exec`,
  `hooks`, `shell`, `signature`, `key`, `env`, `socket`, `binary` or `launch`,
  the result is `CAPABILITY_FIELD_CLAIM`. Any other unknown name is
  `UNKNOWN_FIELD`. This applies at top level and inside file entries.
* Duplicate JSON keys are `DUPLICATE_FIELD`; the parser hook refuses them
  instead of keeping the last value. `NaN` and `Infinity` are malformed.
  Duplicate `path` values are `DUPLICATE_PATH`.
* A `.qml` path with any execute bit in `mode` is `EXECUTABLE_QML_UNTRUSTED`
  unless `trust` is `first-party`. The check is on the declared mode, not on
  file content. Execute bits on non-QML paths are not inspected.

## Pack contents

`prepare` never reads the pack. The caller passes `pack_entries`, an inventory
of `EntryFact(path, kind, size, sha256, mode)` read from disk. Any entry,
declared or not, fails the pack if it is a symlink (`PACK_SYMLINK`) or neither
a regular file nor a directory (`PACK_ENTRY_NOT_REGULAR`). A declared path must
be present as a regular file of at most 1048576 bytes with a matching digest,
and the declared total is at most 8388608 bytes. Unlisted regular files are
allowed and are not installed. `pack_root` and `install_root` must be absolute
and normal-form, and the install root must not equal or sit inside the pack
root.

## Phases

| Phase | Input | Decision |
| --- | --- | --- |
| `parse_manifest` | manifest text or bytes | Structural validity only. No host, root or digest comparison. |
| `prepare` | manifest, `host_api_max`, roots, pack inventory | A `PreparedPack`, or a refusal. Applies the API gate, trust policy, path rules, digests, sizes and root separation. |
| `apply` | `PreparedPack` | Ordered `Operation` data only: `CREATE_DIRECTORY` parent-first, then `WRITE_FILE` in lexical path order. Each write carries source path, destination path, digest and mode. |
| `verify` | `PreparedPack`, installed inventory | Ok only if every owned path is a regular file with the declared digest and `mode & 0o7777`. Directories are ignored; any other unowned entry is refused. |
| `rollback` | `PreparedPack`, applied-path journal, installed inventory | Inverse `Operation` data: `REMOVE_FILE` in reverse lexical order, then `REMOVE_DIRECTORY` deepest first. Only journal paths the manifest owns are considered. |

`PreparedPack`, `Manifest` and `ManifestFile` are public frozen dataclasses, so
a caller can construct one. `apply`, `verify` and `rollback` therefore
re-validate the prepared value, and a hand-built pack cannot bypass the API
gate, executable-QML rule, path rules or root separation.

`rollback` skips an absent journal path and refuses the whole plan with
`ROLLBACK_MODIFIED_FILE` if a present path is not a regular file or its digest
changed. It never plans removal outside the manifest. Directory removal is the
caller's job and only when empty.

## Refusals by phase

All 36 members, grouped by where they are raised. Groups overlap because
`apply`, `verify` and `rollback` re-validate the prepared value; `PATH_ESCAPE`
and `INVENTORY_INVALID` recur.

* Parsing and schema (`parse_manifest`, also reached through `prepare`):
  `MANIFEST_TOO_LARGE`, `MANIFEST_MALFORMED`, `DUPLICATE_FIELD`,
  `MISSING_FIELD`, `UNKNOWN_FIELD`, `CAPABILITY_FIELD_CLAIM`, `ID_INVALID`,
  `VERSION_INVALID`, `API_MINIMUM_INVALID`, `TRUST_INVALID`, `FILES_INVALID`,
  `FILE_ENTRY_INVALID`, `DUPLICATE_PATH`, `PATH_ESCAPE`, `DIGEST_MISSING`,
  `DIGEST_INVALID`, `MODE_INVALID`.
* `prepare` (after parsing): `HOST_API_INVALID`, `ROOT_INVALID`, `API_TOO_NEW`,
  `EXECUTABLE_QML_UNTRUSTED`, `PACK_SYMLINK`, `PACK_ENTRY_NOT_REGULAR`,
  `PACK_FILE_MISSING`, `PACK_FILE_TOO_LARGE`, `PACK_TOO_LARGE`,
  `DIGEST_MISMATCH`, `INVENTORY_INVALID`.
* Shared prepared-value set, reached from `apply`, `verify` and `rollback`:
  `INVENTORY_INVALID`, `API_MINIMUM_INVALID`, `TRUST_INVALID`,
  `HOST_API_INVALID`, `API_TOO_NEW`, `ROOT_INVALID`, `FILES_INVALID`,
  `FILE_ENTRY_INVALID`, `PATH_ESCAPE`, `DUPLICATE_PATH`, `DIGEST_INVALID`,
  `MODE_INVALID`, `EXECUTABLE_QML_UNTRUSTED`. `apply` has no other refusal.
* `verify` adds `INSTALL_VERIFY_MISSING`, `INSTALL_VERIFY_EXTRA`,
  `INSTALL_VERIFY_DIGEST`, `INSTALL_VERIFY_MODE`, `INSTALL_VERIFY_SYMLINK`,
  `INSTALL_VERIFY_KIND`.
* `rollback` adds `ROLLBACK_UNOWNED_PATH`, `ROLLBACK_MODIFIED_FILE`.

## Decisions and I/O

The loader returns decisions. The caller owns every side effect: read the
manifest and pack bytes and compute each SHA-256; re-check the source digest
immediately before each write, since `prepare` is only a snapshot; stage,
fsync and rename atomically; create directories parent-first, write with the
declared mode, and remove directories only when empty; journal the paths
actually written and pass that journal to `rollback`. None of this is
enforced here or implied by a successful phase.

## What the loader cannot decide

`trust` is a declaration. The loader applies policy to the value the manifest
states, so `first-party` unlocks executable QML, but it cannot prove the claim.
A caller must authenticate it by signature or equivalent provenance; a caller
that does not makes the rule meaningless. See
[ADR-0002](decisions/ADR-0002-shellpack-trust.md).

## Not the v1 draft contract

The older draft manifest handled by `tools/check_shell_pack.py` is a different
schema. That checker expects `manifest_version`, `name`, `description`,
`shell_api`, `kind`, `ui_engine`, `entrypoint`, `capabilities`,
`switch_strategy` and `permissions`. The loader refuses it: `capabilities`,
`permissions` and `shell_api` are `CAPABILITY_FIELD_CLAIM`, the rest
`UNKNOWN_FIELD`. No pack is valid under both schemas, and the checker remains
an offline shape check for the draft tree only.
