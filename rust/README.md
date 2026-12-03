# Canopy Rust lane

This is the first Rust lane in Canopy, and it is meant to set the shape of the
next ones: a Cargo workspace with one dependency-free crate, a pinned toolchain,
pure functions, explicit error enums, and a CI job that fails closed.

Nothing here builds the desktop product. `canopy-core` is a bottom layer: it
ports contracts that already exist and are test-pinned in Python, so that later
Rust work has somewhere trusted to stand.

## Layout

```
rust/
├── Cargo.toml                # workspace, edition 2021, no workspace dependencies
├── rust-toolchain.toml       # pinned channel: 1.100.1 (+ rustfmt, clippy)
├── Cargo.lock                # committed; CI runs with --locked
├── .gitignore
├── canopy-core/
│   ├── Cargo.toml            # empty [dependencies]: std only
│   ├── src/
│   │   ├── lib.rs            # forbid(unsafe_code), deny(missing_docs)
│   │   ├── uri_gate.rs       # port of canopy_features/apps/safe_uri_open.py
│   │   └── path_jail.rs      # lexical half of path_jail_checks / xdg_user_paths
│   └── tests/
│       ├── uri_gate_matrix.rs          # the Classic Qt matrix, Python answers
│       ├── uri_gate_reference_notes.rs # deliberate differences, pinned
│       ├── path_jail_contract.rs
│       └── no_panic_corpus.rs          # generator-driven hostile input
└── canopy-evidence/
    ├── Cargo.toml            # empty [dependencies]: std only
    ├── src/
    │   ├── lib.rs            # scope, refusal rules, manifest gaps
    │   ├── json.rs           # strict bounded JSON parser (no serde)
    │   ├── manifest.rs       # the closed capture-manifest schema
    │   ├── sha256.rs         # in-tree SHA-256
    │   ├── png.rs            # chunk walk + CRC-32, truncation refused
    │   └── verify.rs         # Verdict, Refusal, path jail, file checks
    └── tests/
        ├── verify_manifest.rs    # one test per rule (35)
        └── no_panic_corpus.rs    # 1,200 mutated manifests + prefixes
```

## What `canopy-core` is

Two pure decision kernels:

* `uri_gate::validate_open_uri` — may this URI be handed to a portal opener?
  Scheme allowlist, no credentials, no control characters, bracket handling
  including case-insensitive IPvFuture, `..` after at most two percent-decode
  rounds, refuse-on-doubt. Returns `Allow { scheme, normalized }` or
  `Refuse(Refusal { reason, scheme })`; a bad *allowlist* is a typed
  `PolicyError`, because that is a caller bug, not a hostile URI.
* `path_jail::join_within` — join a caller-supplied relative path under a root
  without ever escaping it. Refuses absolute input, any `..` component, NUL,
  backslashes, and over-length results; containment is component-wise, so
  `/home/alice2` is never inside `/home/alice`.

Both are `&str`-in, no I/O, no globals, no `unsafe`, no panics. Each public
function documents what it deliberately does *not* do.

## What `canopy-evidence` is

A verifier for the acceptance record, not a second opinion about pixels.

`verify_dir(dir)` reads `dir/manifest.json` and returns
`Verdict::Verified { states, declared_digests }` or `Verdict::Refused(Refusal)`.
`declared_digests` is how many states declared an `image_sha256` that matched
the bytes; the capture script declares none, so a real manifest reports `0` and
the caller can see that identity rests on structure alone. The refusals are
named: `malformed_json`, `invalid_manifest`, `owner_approval_claimed`,
`release_approval_claimed`, `capture_incomplete`, `no_states`,
`state_count_mismatch`, `duplicate_state`, `invalid_state_name`,
`invalid_build_sha`, `invalid_binary_sha256`, `invalid_image_sha256`,
`path_escape`, `missing_image`, `missing_artifact`, `image_too_large`,
`image_not_png`, `image_hash_mismatch`, `io_error`, `not_a_directory`,
`manifest_too_large`.

It verifies only what a machine can:

* strict JSON — invalid UTF-8, duplicate keys, nesting over 32, a 1 MiB string,
  an array over 10,000 elements and trailing data are refusals, not
  coercions; the parser is in-tree and has no dependencies;
* every `screenshot` is a relative path that stays inside the manifest
  directory (lexically and after canonicalization), exists, is a complete PNG
  (signature, chunk bounds, CRC-32, `IHDR`, `IEND`), and — when the state
  declares an `image_sha256` — hashes to it;
* `build.git_sha` is 40 hex digits, `build.binary_sha256` is 64;
* there is at least one state, `state_count` agrees, names are unique and
  filename-safe, and a declared `artifacts.run_log` exists.

It refuses to verify a manifest that claims owner visual approval or release
approval. A hash comparison cannot look at a frame, and it cannot decide that a
release may ship.

### What the manifest cannot express yet

1. **No image digest in the capture script.** `tools/qa/capture_classic_acceptance.sh`
   writes `screenshot` but no `image_sha256`, so the schema treats that field as
   optional rather than refusing every real capture. A manifest that declares it
   is checked against the bytes; a manifest that does not is checked for
   existence and complete PNG structure only. A valid PNG swapped for another
   valid PNG of the same shape is therefore not detectable on today's captures,
   and the verdict says `declared_digests: 0` instead of implying otherwise.
2. **State metadata is unbound.** `trigger`, `window_list`, `captured_utc` and
   `generated_utc` have no digest over them, so an edit there still verifies.
   Only `name`, `screenshot` and a declared `image_sha256` are tied to bytes on
   disk.
3. **No dirty-tree or geometry record.** `build.git_sha` is the checkout's
   `HEAD`; nothing records `git status`, the binary's mtime, the display
   geometry or the scale factor. Two different frames can share a commit.
4. **Identity only, no baseline comparison.** The format can say "this file is
   the one I hashed", not "this frame is the same as the accepted one" or "this
   frame is within tolerance of it". Visual acceptance stays owner-gated.

## Running it

```bash
cd rust
cargo test --locked --all-targets   # core matrix, evidence rules, corpora, doc tests
cargo fmt --all --check
cargo clippy --all-targets --locked -- -D warnings
```

The toolchain is pinned in `rust-toolchain.toml`; `rustup` installs it on first
use. CI (`.github/workflows/rust.yml`) verifies the running compiler equals the
pin, then runs the three commands above with `--locked`.

## Parity evidence

The Python modules are the source of truth, not the C++ implementation:

* `tests/uri_gate_matrix.rs` replays every row of the Classic Qt matrix
  (`tests/test_safe_uri_open_gate_matrix.py`) with the answer the *Python*
  reference gives, including policies that must be rejected. 191 rows, plus the
  9 rows that need lone UTF-16 surrogates and therefore cannot exist as `&str`.
* At authoring time the port was also diffed against the live Python modules:
  76,240 generated URIs across five policies, 20,000 bracket/IPv6 literals and
  20,000 lexical containment pairs, with zero mismatches. That harness used
  Python and is intentionally not committed; the committed matrix and corpus
  keep the contract honest without Python in CI.

## Where Rust and Python are not identical

Named, not papered over:

1. **`invalid_type` and `invalid_encoding` do not exist.** The reference answers
   those for non-`str` input and for lone UTF-16 surrogates. A Rust `&str` is
   always a string and always valid UTF-8, so those inputs fail earlier, at the
   decoding boundary. `RefusalReason` therefore has 13 variants, not 15.
2. **A `Malformed` refusal carries no scheme.** `urlsplit` raises before
   `parts.scheme` is readable, so the reference reports `""`. The C++ gate
   reports the scheme it managed to scan (divergence M4 in the Python matrix).
   The port follows the reference.
3. **Zone ids may contain `[`.** `https://[fe80::1%25a[b]/` is *allowed* here
   because `urlsplit` splits at the first `]` and `ipaddress` accepts the scope.
   The C++ gate over-refuses it (`SafeUriOpenResidualOverRefusalTests` pins that
   refusal). This is the one place the port is wider than the C++ gate, and it is
   exactly as wide as the Python reference — no further.
4. **NFKC delimiter detection is an enumerated table.** `std` has no Unicode
   normalisation, so instead of normalising the authority the port refuses the
   19 code points whose NFKC form contains `/ ? # @ :` (derived from Unicode 16.0
   data). It is exact for those five delimiters; a contrived multi-code-point
   sequence that only produces a delimiter through composition could be allowed
   where Python refuses. There is no known such sequence for these delimiters.
5. **The path jail does not resolve symlinks.** `canonicalize`, `must_exist`,
   `is_symlink` and `Path.home()` need the filesystem, so they are out of scope
   for a pure function. A caller that needs the full Python contract must
   canonicalise first and then call `is_contained` on the result — the shape the
   Python module already uses.
6. **The path length bound is Rust-only.** Python inherits `ENAMETOOLONG` from
   the OS; the port refuses inputs or results over 4096 bytes. It can only
   refuse more.
7. **Backslashes are refused, not interpreted.** Python treats `\` as a
   separator on Windows and as a filename character elsewhere; a portable pure
   function cannot know which, so it refuses the ambiguity instead of guessing.
   Likewise a Windows drive prefix (`C:/x`) is not treated as absolute: it
   becomes an ordinary component and stays inside the root.
8. **Case folding is the portable simple fold.** With `case_sensitive == false`
   each code point folds only when the fold is one-to-one and round-trips
   (`ß`, `İ` and the Kelvin sign stay literal). On Windows the Python module
   delegates to `ntpath.normcase`, i.e. the OS table; the two can disagree on
   compatibility letters. On non-Windows hosts they are the same rule.

One difference that is *not* observable: Python's `str.isspace()` also accepts
U+001C..U+001F, which Rust's `char::is_whitespace()` does not. Both code points
are C0 controls, and both implementations check controls first, so the reason
code (`control_character`) and the decision agree.

## Adding to this lane

* New crates go under `rust/` as workspace members and start with empty
  `[dependencies]`. A dependency is a supply-chain decision, not a convenience.
* Modules are pure unless the crate is explicitly named for I/O; ports get a
  matrix or a corpus that fails when the contract moves.
* `cargo clippy -- -D warnings` is not advisory. Neither is `cargo fmt --check`.
