# Canopy Rust lane

This is the first Rust lane in Canopy, and it is meant to set the shape of the
next ones: a Cargo workspace of dependency-free crates, a pinned toolchain, pure
functions, explicit error enums, and a CI job that fails closed.

Nothing here builds the desktop product. Each crate is a bottom layer: it ports
contracts that already exist and are test-pinned in Python, so that later Rust
work has somewhere trusted to stand.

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
├── canopy-contracts/
│   ├── Cargo.toml            # empty [dependencies]: std only
│   ├── src/
│   │   ├── lib.rs            # forbid(unsafe_code), deny(missing_docs)
│   │   ├── focus_order.rs    # port of accessibility/focus_order_contract.py
│   │   ├── pinned_items.rs   # port of dock/dock_pinned_items.py
│   │   └── running_indicators.rs # port of dock/dock_running_indicators.py
│   └── tests/
│       ├── focus_order_matrix.rs        # Python tests + 3,000-row matrix
│       ├── pinned_items_matrix.rs       # Python tests + 3,000-row matrix
│       ├── running_indicators_matrix.rs # Python tests + 3,000-row matrix
│       ├── no_panic_corpus.rs           # 2,500 generated inputs per module
│       ├── purity.rs                    # the purity claim, checked in source
│       ├── support/mod.rs               # fixture parser
│       └── vectors/*.tsv                # Python-produced expectations
├── canopy-evidence/
│   ├── Cargo.toml            # empty [dependencies]: std only
│   ├── src/
│   │   ├── lib.rs            # scope, refusal rules, manifest gaps
│   │   ├── json.rs           # strict bounded JSON parser (no serde)
│   │   ├── manifest.rs       # the closed capture-manifest schema
│   │   ├── sha256.rs         # in-tree SHA-256
│   │   ├── png.rs            # chunk walk + CRC-32, truncation refused
│   │   └── verify.rs         # Verdict, Refusal, path jail, file checks
│   └── tests/
│       ├── verify_manifest.rs    # one test per rule (35)
│       └── no_panic_corpus.rs    # 1,200 mutated manifests + prefixes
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
└── canopy-status/            # host status binary: bounded reads, total wire
    ├── Cargo.toml            # empty [dependencies]: std only
    ├── src/                  # main.rs is the CLI; lib.rs is probe()
    │   ├── model.rs          # five states, closed reason tokens, four domains
    │   ├── read.rs           # limit + 1, never st_size
    │   └── selftest.rs       # the fixture tree --self-test builds
    ├── tests/                # status_contract.rs, cli_contract.rs
    └── README.md             # wire example, reason list, deliberate differences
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
## What `canopy-contracts` is

Three pure state machines that the Classic dock and shell already depend on:

* `focus_order` — the focus rings, the modal focus traps, escape-to-close and
  the "no matching applications" launcher. A `FocusSession` is a frozen value;
  every transition returns a new one. Unknown views, a zero focus step, a 17th
  stack push, a duplicate name and an oversized command list are typed
  `FocusContractError`s, not silent fallbacks.
* `pinned_items` — the pinned-application order. Duplicate adds, missing removes,
  invalid ids and over-capacity adds are idempotent no-ops; `move_to` clamps; a
  batch is bounded at 1,024 operations. `PinnedItems` refuses duplicate ids at
  construction, exactly as the reference's `__post_init__` does — and no more,
  because the reference does not validate ids there either.
* `running_indicators` — the dock's running indicators, derived only from
  trusted events. Stale, duplicate and over-capacity events are ignored rather
  than raised, every accepted-or-ignored event still advances the sequence, and
  a snapshot can never claim two live processes for one PID.

All three are value-in, no I/O, no globals, no `unsafe`, no panics: every value
is validated before it exists and every fallible transition returns a typed
error. `tests/purity.rs` scans the sources for `panic!`, `.unwrap()`,
`.expect(`, `std::fs`, `std::time` and friends, and checks the manifest has an
empty `[dependencies]`.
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
cargo test --locked --all-targets   # core matrix, contracts, evidence rules,
                                    # shellpack vectors, corpora, doc tests
cargo fmt --all --check
cargo clippy --all-targets --locked -- -D warnings
```

The toolchain is pinned in `rust-toolchain.toml`; `rustup` installs it on first
use. CI (`.github/workflows/rust.yml`) verifies the running compiler equals the
pin, then runs the three commands above with `--locked`.

## Parity evidence

The Python modules are the source of truth, not the C++ implementation:

* `canopy-core/tests/uri_gate_matrix.rs` replays every row of the Classic Qt
  matrix (`tests/test_safe_uri_open_gate_matrix.py`) with the answer the *Python*
  reference gives, including policies that must be rejected. 191 rows, plus the
  9 rows that need lone UTF-16 surrogates and therefore cannot exist as `&str`.
* At authoring time `canopy-core` was also diffed against the live Python
  modules: 76,240 generated URIs across five policies, 20,000 bracket/IPv6
  literals and 20,000 lexical containment pairs, with zero mismatches. That
  harness used Python and is intentionally not committed; the committed matrix
  and corpus keep the contract honest without Python in CI.
* `canopy-contracts` accounts for all 63 Python unit-test methods in `tests/`,
  as 61 Rust test functions: two Python purity tests map onto `tests/purity.rs`
  and a handful of type-level refusals have no runtime counterpart (see below),
  while the Rust side adds tests for the declared bounds. It also carries
  differential matrices whose expected column was produced by running the Python
  modules themselves over generated input: 3,000 focus scenarios (2,623
  accepted traces, 377 refusals), 3,000 pin batches and 3,000 event batches —
  9,000 rows, zero mismatches. The fixtures are committed
  (`canopy-contracts/tests/vectors/*.tsv`), so CI proves parity without Python.
* Its no-panic corpora add 2,500 generated inputs per module (7,500 total) and
  assert invariants on every answer, not just that it returned.
* `rust/canopy-shellpack/src/differential.rs` replays 42 vectors from
  `tests/test_c100_shellpack_loader.py` (the generator also cross-checks each
  verdict against the refusal named in the test source) plus 92 generated edge
  vectors; 134/134 verdicts and operation lists match the Python loader.
* At authoring time the port was also diffed against the live Python modules:
  76,240 generated URIs across five policies, 20,000 bracket/IPv6 literals and
  20,000 lexical containment pairs, with zero mismatches. That harness used
  Python and is intentionally not committed; the committed matrix and corpus
  keep the contract honest without Python in CI.

## Where Rust and Python are not identical — `canopy-core`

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

## Where Rust and Python are not identical — `canopy-contracts`

Named, not papered over. Seven of the eight are inputs the Rust type system
cannot represent; the eighth is the only behavioural widening.

1. **Typed refusals replace "wrong type" refusals.** Python raises
   `FocusContractError` for a non-`str` name, a non-`bool` flag, a `list` where
   the contract wants a `tuple`, a `(view, index)` cursor pair of the wrong
   shape, a negative cursor index, a `PinnedItems` that is really a `list`, a
   non-`int` target index, or an event that is not an `AppStarted`/`AppExited`.
   None of those values can be built in Rust, so those branches have no runtime
   counterpart. The same callers are refused one layer earlier by the type
   system, not silently accepted.
2. **An unknown trace command is unrepresentable.** Python's
   `unknown command %r` refusal exists because commands arrive as loose strings
   and two-element tuples. `deterministic_trace` takes a `Command` enum, so a
   malformed command cannot be passed. The 256-command bound is still enforced.
3. **An unassigned code point is printable here.** Python's `str.isprintable()`
   refuses general category `Cn`, along with `Cc`, `Cf`, `Cs`, `Co`, `Zl`, `Zp`
   and `Zs` (except the space). `std` has no general-category table, so the port
   enumerates `Cf`, `Co`, `Zs`, `Zl` and `Zp`, uses `char::is_control` for `Cc`,
   and cannot recognise `Cn`: an unassigned code point such as U+0378 is
   accepted where Python refuses it. Every *assigned* non-printable category is
   refused. This is the one place the port accepts more than the reference.
4. **Events are validated when they are built, not when they are applied.**
   Python constructs `AppStarted(-1, "", 0)` and refuses it inside
   `apply_event`. `AppStarted::new`/`AppExited::new` refuse the same inputs, so
   the refusal moves one step earlier and `apply_event` can no longer see an
   invalid event. The accepted set is identical.
5. **A negative sequence and an out-of-range PID are refused at construction
   for the same reason**; a sequence below zero and a PID outside
   `1..=2147483647` never reach the state machine. Python's `bool` sequence
   (`True` is an `int`) has no counterpart because the field is an `i64`.
6. **A malformed `IndicatorState` cannot exist.** Python keeps
   `(101, "nemo", 9)`, a `str` PID and a duplicate-PID snapshot constructible and
   re-checks `owners` in every public reader, because `object.__setattr__` can
   bypass the constructor. Here `owners` is `Vec<(i64, String)>` behind private
   fields, so the duplicate-PID guard is structural and the readers have nothing
   to re-check. A snapshot with an empty or over-length `app_id` is still
   constructible in both, because the reference's constructor does not validate
   owner ids either.
7. **Sequences are `i64`.** Python integers are unbounded; a sequence past
   `i64::MAX` has no representation here and fails at the decoding boundary. The
   reference never produces one from a real client.
8. **`index_of` keeps the `-1` sentinel.** It returns `i64` rather than
   `Option<usize>` because `-1` is the reference's documented answer and tests
   pin it; a typed `Option` would change the contract's shape for no gain.

Two differences that are *not* observable: Python's `str.strip()` treats
U+001C..U+001F as whitespace, so `is_valid_app_id` uses the same predicate
(`char::is_whitespace()` plus those four code points) and the two agree on every
identifier; and Python sorts owners by `(pid, app_id)` tuples, which is exactly
what the port's `sort_by` does, because `String` ordering is code-point order in
both.

## Not ported

`canopy_features/notifications/**` was inspected for a bounded dedupe or
grouping rule. The only dedupe in that package lives in `delivery_lifecycle.py`,
inside a stateful `NotificationDeliveryLifecycle` that composes a
`HostSnapshotProducer` and a `deque` and exposes counters and availability
states — not a pure decision function. It is out of scope for a `std`-only pure
port and is not included here. The three focus/dock modules are the whole of
this crate.
`canopy-shellpack` has its own named divergence list in
`rust/canopy-shellpack/README.md` (lone surrogates, depth bound, Unicode
format-category roots, unrepresentable ill-typed inputs, message quoting and
input container types).

## What `canopy-status` is

The first product-shaped binary in the lane: it reads host state and prints one
document, and it is the read path
`canopy_features/quick_controls/host_status_provider.py` would delegate to, not
a replacement for it. `schema` is `canopy.quick-controls.host-status.v2`; the
wire example, the closed reason vocabulary and the deliberate differences from
the provider live in `canopy-status/README.md`.

Three rules hold across the whole crate:

* A read is bounded by the bytes it actually read. `src/read.rs` asks for
  `limit + 1` bytes and fails only when more than `limit` arrive; `st_size` is
  never consulted, because sysfs reports 4 KiB for a five-byte attribute.
* Every field is total. An unknown value is `null`, never `""`, and every
  domain carries a `state` plus a token from the closed `reason` vocabulary.
* `truncated` is never collapsed into `absent`: when a bound is hit and no
  reading was possible, the domain is `truncated` with `file-too-large`, not
  `absent`. "Could not see all of it" is not "it is not there".

## Adding to this lane

* New crates go under `rust/` as workspace members and start with empty
  `[dependencies]`. A dependency is a supply-chain decision, not a convenience.
* Modules are pure unless the crate is explicitly named for I/O; ports get a
  matrix or a corpus that fails when the contract moves.
* `cargo clippy -- -D warnings` is not advisory. Neither is `cargo fmt --check`.
