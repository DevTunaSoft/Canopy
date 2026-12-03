# ADR-0002: Shell Pack trust model

Status: proposed, 2026-12-03

## Context

`canopy_features/shellpack/loader.py` is the trust boundary for ROADMAP
milestone 4. It parses a declared manifest and returns decisions as data: it
opens no file, imports no QML and runs no command. A manifest declares `id`,
`version`, `api_minimum`, `trust` and a `files` list of `path`, `sha256` and
`mode`. No field names a command, entrypoint, interpreter, hook or argument.

`rust/canopy-shellpack` is a dependency-free port of the Python reference.
`installer.py` is the caller that stages, journals and publishes a pack, and
`host.py` is the read-only startup probe. The Rust port reports this ADR
missing and follows the package README instead. Two clients that infer the
same rule twice drift.

## Decision

1. A pack is a declarative tree of QML and assets, never a program. It lists
   files, digests and modes and cannot declare behaviour. An unknown field
   whose name claims a capability, permission, signature, key or execution path
   is refused with `CAPABILITY_FIELD_CLAIM`.
2. The caller authenticates provenance and supplies the trust decision. The
   `trust` value is written by the pack author, so it is a declaration, not
   evidence. `installer.InstallRequest` requires a `ProvenanceDecision`, refuses
   executable QML unless it is `FIRST_PARTY` (`EXECUTABLE_QML_UNVERIFIED`), and
   refuses a declared `first-party` the caller does not confirm
   (`PROVENANCE_CONTRADICTS_DECLARATION`).
3. The loader refuses anything it cannot prove from the manifest and the
   observed inventory: paths, digests, modes, sizes and root containment.
4. Executable QML, a `.qml` path with any execute bit, is accepted only when the
   declared trust is `first-party` (`EXECUTABLE_QML_UNTRUSTED`). Because the
   caller sets the declaration, executable QML is allowed only after the caller
   has decided first-party.

## Refusals

Each refusal is a `RefusalReason` member with a stable code and one printable
sentence of at most 160 characters. The code is the contract. There are 36,
grouped by what they defend; `apply`, `verify` and `rollback` re-validate the
prepared value, so path, inventory, trust and API codes recur across phases.

| Defends | Codes |
| --- | --- |
| Schema | `MANIFEST_MALFORMED`, `DUPLICATE_FIELD`, `MISSING_FIELD`, `UNKNOWN_FIELD`, `ID_INVALID`, `VERSION_INVALID`, `FILES_INVALID`, `FILE_ENTRY_INVALID`, `MODE_INVALID` |
| Path | `PATH_ESCAPE`, `DUPLICATE_PATH`, `ROOT_INVALID` |
| Bounds | `MANIFEST_TOO_LARGE`, `PACK_FILE_TOO_LARGE`, `PACK_TOO_LARGE` |
| Provenance | `TRUST_INVALID`, `CAPABILITY_FIELD_CLAIM`, `EXECUTABLE_QML_UNTRUSTED` |
| API compatibility | `API_MINIMUM_INVALID`, `API_TOO_NEW`, `HOST_API_INVALID` |
| Install integrity | `DIGEST_MISSING`, `DIGEST_INVALID`, `DIGEST_MISMATCH`, `PACK_SYMLINK`, `PACK_ENTRY_NOT_REGULAR`, `PACK_FILE_MISSING`, `INVENTORY_INVALID`, `INSTALL_VERIFY_MISSING`, `INSTALL_VERIFY_EXTRA`, `INSTALL_VERIFY_DIGEST`, `INSTALL_VERIFY_MODE`, `INSTALL_VERIFY_SYMLINK`, `INSTALL_VERIFY_KIND` |
| Rollback safety | `ROLLBACK_UNOWNED_PATH`, `ROLLBACK_MODIFIED_FILE` |

## Two-client rule

Python and Rust must return the same verdict: the same `ok`, the same refusal
code and, for `apply` and `rollback`, the same ordered operation list. Message
text is not contractual. The differential test is the enforcement: 42 contract
and 92 extended vectors generated from the Python loader are replayed by the
Rust crate and compared field by field, 134 of 134 equal today. The generator
also refuses a fixture whose Python verdict is not the code the test names, and
a hostile corpus mutates a valid manifest 2,048 times to check the 36 codes stay
unique. A change to either client that moves a verdict fails these tests.

Six divergences are known and pinned.

| # | Divergence | Python / Rust | Why it stands |
| --- | --- | --- | --- |
| 1 | Lone surrogate escape | field code / `MANIFEST_MALFORMED` | no Rust `String` holds a surrogate |
| 2 | Nesting past 256 | unknown field / `MANIFEST_MALFORMED` | fixed, stack-safe depth bound |
| 3 | Unicode format root | `ROOT_INVALID` / accepted | no category tables; the root is caller-supplied |
| 4 | Ill-typed input | refusal / unrepresentable | the refusal cannot be reached |
| 5 | Message text | `%r` / `{:?}` | only the code and bound are contractual |
| 6 | Input containers | `str`,`bytes`,`bytearray` / `&str`,`&[u8]` | a language fact |

Divergence 3 alone changes a verdict for a well-typed input; it is accepted, not
a defect, because the root comes from the trusting caller, not the pack.

## Alternatives rejected

* A shell script with `install -m`. It has no digest check, mode policy, path
  containment, journal or QML rule; every refusal moves into untested shell.
* An archive extractor with post-hoc path checks. Checking `..` after
  extraction means the write already happened; the loader checks first.
* Trusting the manifest trust field. The author writes it, so any pack could
  declare `first-party` and ship executable QML; the installer refuses that.
* Allowing executable code with a signature check only. A signature proves who
  signed, not what the code does, and moves key material and expiry into a
  module whose value is that it reads nothing.

## Consequences

* The installer journals before every mutation: `STAGING`, `COMMIT`,
  `COMMITTED`, and `REMOVING`, `REMOVED` for removal. A crash between publish
  and `COMMITTED` is resolved by re-running `verify`: a matching tree is
  recovered, a changed tree is refused `INSTALLED_TREE_MODIFIED`, never forced.
* The host probe is read-only. It reports `absent`, `present-verified`,
  `present-unverified` or `present-but-unreadable` and names the refusal code;
  it writes, chmods, renames and removes nothing, does not authenticate trust
  and does not decide whether executable QML is acceptable.
* No third-party pack may install executable QML until the owner makes a
  signing decision. Third-party packs may install assets and non-executable QML
  today. Until a host implements provenance, first-party executable QML cannot
  install. Any relaxation is a new ADR and a change to the refusal set.
* A caller that passes `first-party` without verifying defeats the model: the
  verdict is right for its input, the install still untrusted. A pack changed
  after `prepare` is not detected; the caller re-checks the digest before writes.
