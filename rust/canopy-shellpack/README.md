# canopy-shellpack

Dependency-free Rust port of the Canopy Shell Pack loader decision engine.

`canopy_features/shellpack/loader.py` is the Python source of truth (merged as
change #861). This crate answers the same questions with the same verdicts and
the same stable refusal codes:

| Phase | Rust | Input | Output |
| --- | --- | --- | --- |
| parse | `parse_manifest` / `parse_manifest_str` | manifest UTF-8 bytes | `Manifest` or `Refusal` |
| prepare | `prepare` | manifest bytes, `host_api_max`, pack root, install root, pack inventory | `PreparedPack` or `Refusal` |
| apply | `apply` | `PreparedPack` | ordered `Vec<Operation>` |
| verify | `verify` | `PreparedPack`, installed inventory | `Ok(())` or `Refusal` |
| rollback | `rollback` | `PreparedPack`, applied-path journal, installed inventory | inverse `Vec<Operation>` |

Nothing here opens, creates, hashes, chmods or removes a file; no QML is
imported; no shell, subprocess, clock, socket or random source is used. The
caller reads the pack bytes, supplies an inventory of what it observed, and
executes the returned operations itself.

`RefusalReason` carries all 36 codes as stable strings via
`RefusalReason::as_str` (`EXECUTABLE_QML_UNTRUSTED`, `API_TOO_NEW`,
`PATH_ESCAPE`, `INSTALL_VERIFY_EXTRA`, `ROLLBACK_UNOWNED_PATH`, ...). The code,
not the sentence, is the contract: `Refusal::message` is a bounded printable
explanation of at most `MAX_MESSAGE_CHARS` characters.

## Trust policy

* Executable QML (`*.qml` with any of `0o111`) is accepted only when the
  manifest declares `trust: "first-party"`. The declaration is not proof:
  authenticating it is the caller's job before it hands the document to this
  crate. The rule is re-applied by `apply`, `verify` and `rollback`, so a
  caller-constructed `PreparedPack` cannot smuggle executable QML past it.
* `api_minimum` above the caller's `host_api_max` is `API_TOO_NEW`.
* Declared and observed paths must be relative, canonical, printable ASCII and
  contained by the pack root; `..`, absolute paths, drive letters, backslashes,
  empty and `.` components are `PATH_ESCAPE`.
* Manifest mode text is `0[0-7]{3}`; prepared modes must be `<= 0o777`;
  observed modes may carry file-type bits and are masked with `0o7777`.

## Bounds

`MAX_MANIFEST_BYTES` 65536, `MAX_FILES` 256, `MAX_FILE_BYTES` 1 MiB,
`MAX_TOTAL_BYTES` 8 MiB, `MAX_INVENTORY_ENTRIES` 4096, `MAX_MESSAGE_CHARS` 160.

## Differential parity

Two committed fixtures are generated from the Python loader by
`tests/tools/generate_vectors.py`:

* `tests/vectors/shellpack_vectors.json` — one vector for every decision test in
  `tests/test_c100_shellpack_loader.py` (42 cases). The generator also reads the
  test source with `ast` and refuses to write the fixture unless the verdict it
  observed is the `RefusalReason` the test names.
* `tests/vectors/shellpack_extended_vectors.json` — 92 edge cases around the
  schema, path grammar, size/API boundaries and phase ordering, with verdicts
  taken from the same Python loader.

The Rust tests `python_vectors_match_every_verdict` and
`python_extended_vectors_match_every_verdict` replay every case and compare
`ok`, the refusal code and (for apply/rollback) the full ordered operation
list. Current parity: **134 / 134** (42 contract vectors + 92 extended).

Regenerate after any Python-side change:

```sh
python rust/canopy-shellpack/tests/tools/generate_vectors.py
```

The fixture pins the SHA-256 of `loader.py` it was generated from.

The hostile corpus in `tests/no_panic_corpus.rs` mutates a valid manifest 2,048
times from a fixed seed and asserts every verdict keeps its invariants; it also
mutates roots and inventories and checks all 36 codes are unique.

## Deliberate divergences

Everything below is a case where Rust cannot or should not produce the Python
answer. None of them changes the verdict for a well-typed manifest, path, root
or inventory.

1. **Lone-surrogate JSON escapes.** Python's `json.loads` materialises
   `"\ud800"` into the field value and then refuses the field (`ID_INVALID`,
   `UNKNOWN_FIELD`, ...). A Rust `String` cannot hold a lone surrogate, so the
   document is refused as `MANIFEST_MALFORMED` at the reader.
2. **Nesting deeper than 256.** CPython parses arrays nested up to roughly its
   recursion limit and then refuses the unknown field. The Rust reader has a
   fixed, stack-safe depth bound of 256 and refuses deeper documents as
   `MANIFEST_MALFORMED`.
3. **Unicode format/private/unassigned roots.** Python's `str.isprintable()`
   rejects categories Cf, Cs, Co, Cn, Zl, Zp. `std` has no category tables, so
   Rust rejects control characters and Unicode whitespace but accepts other
   code points: a root containing U+200B (zero-width space) or U+00AD (soft
   hyphen) is accepted here and refused as `ROOT_INVALID` by Python. Printable
   non-ASCII (`é`, emoji) is accepted by both; Unicode whitespace (U+00A0) is
   refused by both.
4. **Ill-typed inputs are unrepresentable.** Python validates at runtime and
   refuses `HOST_API_INVALID`, `INVENTORY_INVALID`, `MALFORMED` or
   `TRUST_INVALID` for a bool/float/string `host_api_max`, a negative or
   non-integer entry size/mode, a non-`EntryFact` inventory member, or a forged
   `PreparedPack` with an invalid trust value. In Rust those inputs do not
   type-check: `Trust` is an enum, sizes are `u64`, modes are `u32`, inventories
   are `&[EntryFact]` and manifests are `&[u8]`. The refusals remain reachable
   for the representable subset (out-of-range `api_minimum`, `host_api_max`,
   duplicate paths, bad digests, out-of-range modes).
5. **Message text is not byte-identical.** Python formats field names with
   `%r` (single quotes); Rust uses `{:?}` (double quotes). Codes, ordering and
   the 160-character printable bound are identical.
6. **Input container types.** Python accepts `str`, `bytes` and `bytearray`;
   Rust accepts `&[u8]` and `&str`. `parse_manifest` checks the byte length
   before UTF-8 decoding in both, so an oversized invalid document is
   `MANIFEST_TOO_LARGE` in both.

## Verification

```sh
cd rust
cargo fmt --all -- --check
cargo clippy --locked --all-targets -- -D warnings
cargo test --locked --all-targets
```
