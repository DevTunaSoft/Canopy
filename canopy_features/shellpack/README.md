# Shell Pack loader (policy half)

`canopy_features.shellpack` is the pure decision engine for ROADMAP milestone 4.
It validates a declared Shell Pack manifest and computes four phases:

| Phase | Input | Output |
| --- | --- | --- |
| `prepare` | manifest bytes, host API maximum, pack root, install root, observed pack entries | validated `PreparedPack` or a `RefusalReason` |
| `apply` | `PreparedPack` | ordered `Operation` data (`CREATE_DIRECTORY`, `WRITE_FILE`) |
| `verify` | `PreparedPack`, observed installed entries | ok, or a closed-set refusal |
| `rollback` | `PreparedPack`, applied-path journal, observed installed entries | inverse `Operation` data (`REMOVE_FILE`, `REMOVE_DIRECTORY`) |

Nothing here opens a file, runs a command, reads a clock, uses a network or
draws random numbers. Every refusal is a `RefusalReason` member plus one
printable sentence of at most 160 characters.

## Manifest schema (exact)

```json
{
  "id": "org.example.shell.pack",
  "version": "1.0.0",
  "api_minimum": 1,
  "trust": "third-party",
  "files": [
    {"path": "ui/Main.qml", "sha256": "<64 lowercase hex>", "mode": "0644"}
  ]
}
```

* Unknown top-level or file-entry fields are refused. A field whose name
  claims a capability (`capabilities`, `permissions`, `exec`, `hooks`, ...)
  gets `CAPABILITY_FIELD_CLAIM`.
* Paths are relative, canonical ASCII and contained by the pack root.
* `mode` is an octal string with a leading zero. Any execute bit on a `.qml`
  file is refused unless `trust` is `first-party`.
* `api_minimum` above the caller's `host_api_max` is `API_TOO_NEW`.
* Duplicate JSON keys are refused by the parser hook, not silently collapsed.

## What the caller must still do

**Authenticate the `trust` declaration.** The module enforces policy over the
value the manifest declares; it cannot prove that a third-party pack is really
first-party. A caller must verify a signature or equivalent provenance before
passing `trust: "first-party"` to `prepare`.

The caller also owns all I/O and atomicity:

* read pack bytes and compute each SHA-256 for `pack_entries`;
* re-check the source digest immediately before `WRITE_FILE` (TOCTOU);
* stage into a temporary directory, fsync and rename atomically;
* apply `CREATE_DIRECTORY` parent-first and `WRITE_FILE` with the declared
  mode;
* apply `REMOVE_DIRECTORY` only when the directory is empty;
* record the pack-relative paths actually written, and pass that journal to
  `rollback`.

## Fail-closed guarantees

* A symlink anywhere in the pack is `PACK_SYMLINK`.
* A missing or mismatched digest is refused during `prepare`.
* `verify` refuses a missing file, an extra unowned file, a changed digest, a
  changed mode, a symlink or a non-regular entry.
* `rollback` refuses to delete a path the manifest does not own
  (`ROLLBACK_UNOWNED_PATH`) and refuses to delete content whose digest changed
  after apply (`ROLLBACK_MODIFIED_FILE`). Unrelated installed files are never
  part of the plan.
