# Canopy Rust lane

This is the first Rust lane in Canopy, and it is meant to set the shape of the
next ones: a Cargo workspace with dependency-free crates, a pinned toolchain,
pure functions, explicit error enums, and a CI job that fails closed.

Nothing here builds the desktop product. The crates are bottom layers: they
port contracts that already exist and are test-pinned in Python, so that later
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
└── canopy-shellpack/
    ├── Cargo.toml            # empty [dependencies]: std only
    ├── src/
    │   ├── lib.rs            # vocabulary, bounds, Refusal
    │   ├── json.rs           # strict duplicate-refusing JSON reader
    │   ├── manifest.rs       # schema-exact manifest parsing
    │   ├── phase.rs           # prepare / apply / verify / rollback
    │   └── differential.rs   # Python vector replay (test only)
    └── tests/
        ├── vectors/                   # 42 contract + 92 edge vectors
        ├── tools/generate_vectors.py  # regenerates vectors from Python
        ├── no_panic_corpus.rs         # 2,048 manifest mutants
        └── known_divergences.rs       # named, pinned differences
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

## What `canopy-shellpack` is

The pure policy half of the Shell Pack installer, ported from
`canopy_features/shellpack/loader.py`:

* schema-exact manifest parsing with the same field set, the same order of
  checks and all 36 `RefusalReason` codes as stable strings;
* `prepare` / `apply` / `verify` / `rollback` as pure functions returning
  operation data — no file is opened, hashed, chmodded or removed;
* the trust policy: executable QML only for a declared first-party pack,
  `api_minimum` above the host maximum refused, path escapes refused, mode bits
  validated;
* revalidation at every phase, so a caller-forged `PreparedPack` cannot bypass
  the policy.

Its differential fixtures replay 42 vectors from
`tests/test_c100_shellpack_loader.py` plus 92 generated edge cases, with
134/134 parity on `ok`, refusal code and operation list. The crate README lists
the six deliberate divergences.

## Running it

```bash
cd rust
cargo test              # matrix, contract, corpus and doc tests
cargo fmt --all --check
cargo clippy --all-targets -- -D warnings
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
* `rust/canopy-shellpack/src/differential.rs` replays 42 vectors from
  `tests/test_c100_shellpack_loader.py` (the generator also cross-checks each
  verdict against the refusal named in the test source) plus 92 generated edge
  vectors; 134/134 verdicts and operation lists match the Python loader.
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

`canopy-shellpack` has its own named divergence list in
`rust/canopy-shellpack/README.md` (lone surrogates, depth bound, Unicode
format-category roots, unrepresentable ill-typed inputs, message quoting and
input container types).

## Adding to this lane

* New crates go under `rust/` as workspace members and start with empty
  `[dependencies]`. A dependency is a supply-chain decision, not a convenience.
* Modules are pure unless the crate is explicitly named for I/O; ports get a
  matrix or a corpus that fails when the contract moves.
* `cargo clippy -- -D warnings` is not advisory. Neither is `cargo fmt --check`.
