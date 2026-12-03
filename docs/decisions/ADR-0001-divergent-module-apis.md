# ADR-0001: Disposition of the four divergent module PRs

Status: proposed, 2026-12-03

## Context

Trunk `integration/canopy-plasma6-20261127` at `88bdf78a`. Of the 48 open drafts
whose files differ from trunk, 44 are older drafts fully contained by the trunk
API. Four are genuinely divergent: each side defines an API the other lacks, so
neither contains the other and neither can be rebased onto the other. Evidence:
the `version_conflicts` bundle (`VERDICT.md`, `version_conflicts.csv`,
`diffs/pr{173,184,193,200}.diff`) and blob reads at the commits cited below.

All four are 2026-11-22 drafts that predate the trunk file. On three paths trunk
integrated a *different, recovered* draft of the same campaign first: #247's
portal blob `4789f235` is byte-identical to trunk, and #254/#266 differ from
trunk only by later hardening commits with zero symbols missing. The four at
issue are parallel `-r2` designs, so REPLACE_TRUNK would displace an adopted
design plus the consumers that grew around it.

*Wanted* means required by a trunk test, a documented contract, or an in-tree
consumer; *cost* is the work to add the behaviour without replacing the module.

## Decision

| PR | Path | Decision |
|---:|---|---|
| #173 | `windows/wayland_portal_capabilities.py` | DROP_PR |
| #184 | `installer/xdg_user_paths.py` | FOLD_IN: `MAX_PATH_CHARS` bound only |
| #193 | `reliability/screen_topology_change.py` | DROP_PR |
| #200 | `performance/pss_samples.py` | FOLD_IN: unreadable-read error + read cap |

FOLD_IN closes the PR and lands only the named behaviour in a smaller PR.

### #173 — Wayland portal capabilities: DROP_PR

* PR-only: a 6-id allowlist (`open-uri`, `file-chooser`, `settings`,
  `documents`, `screen-cast`, `remote-desktop`), `describe_from_preflight` and
  `to_dict`. Trunk has 2 ids, `SCHEMA_VERSION`, `PortalCapabilityError`,
  `any_usable` and a `describe()` that rejects unknown ids rather than taking a
  `requested` subset.
* Wanted: no. `tests/test_c100_windows_wayland_portal_capabilities.py` asserts
  `set(PORTAL_INTERFACES) == {remote_desktop, screen_cast}` and exactly two
  entries — a pinned *narrow* contract. The extra portals serve sandboxed
  applications, not the shell's own paths (`apps/native_file_open.py`,
  `settings/`).
* Cost: extend the allowlist, rewrite the test that holds it narrow, and change
  `capability_count` in every projecting snapshot. `describe_from_preflight`
  (two keys `mint_guest_preflight.assess()` already returns) and `to_dict`
  (duplicated by the snapshots) have no caller, and hyphenated ids would fork
  the id spelling.
* Deliberate: yes. Trunk integrated the recovered campaign's version at
  `6399908e`, and its allowlist is documented in the docstring and pinned by
  that test. Nothing a consumer uses is gained, and widening silently changes
  version-1 evidence.

### #184 — XDG user paths: FOLD_IN, `MAX_PATH_CHARS` only

* PR-only: `validate_target(base, relative)` with a 4096-character cap, plus
  `ensure_user_level`, `refuse_root`, `user_base`, `validate_user_target` and
  `UnsafeUserPathError`. Trunk has `validate`, `base_dir`, `target`,
  `UnsafeXdgPath` and delegates root refusal to the installer.
* Wanted: the cap only, by convention — `apps/native_file_open.py` and
  `apps/working_directory_policy.py` both use `MAX_PATH_CHARS = 4096`; no trunk
  test requires it. `target()` containment is structural (relative-only join,
  `..` rejected), `base_dir()` covers `user_base()`, and `validate()` covers
  `validate_target()` with a wider symlink check. The other names have no caller.
* Cost: four lines in `_path_text` (all entry points pass through it) and one
  test. The rest of the API is duplication and is not ported.
* Deliberate: yes — the docstring says the root policy and data-home resolver
  are reused from the installer, and `3d48fd57`/`e5f0d781` harden `UnsafeXdgPath`.
* Shape: add `MAX_PATH_CHARS = 4096`; in `_path_text`, after the NUL check,
  `if len(text) > MAX_PATH_CHARS: raise UnsafeXdgPath("path too long")`; test
  `target("data", "a" * 4097)` and an oversized `XDG_DATA_HOME`.

### #193 — Screen topology change: DROP_PR

* PR-only: `ScreenTopologyRecovery.observe` publishes an eight-field event on
  `session.state.changed` through `canopy_core.host_events`, with a
  `close()`/`closed` lifecycle, `monitor_id` keys and `ACTIONS`/`DISPLAY_STATES`
  vocabularies. Trunk has `ScreenTopologyModel.apply` returning `RecoveryResult`,
  `connector` keys, `ACTION_*`, clamping, suspend/resume and durable-monitor
  re-derivation.
* Wanted: no. No trunk test or document requires topology on the host bus. The
  documented push contract is `DisplayChangeResponse.subscribe` (at most 16
  callbacks, `docs/CLASSIC_DISPLAY_CHANGE_RESPONSE.md`); seven modules import
  the trunk module and five consume `RecoveryResult`. The PR's bus is private —
  built in `__init__` with one self-subscriber and no accessor — so it publishes
  to no one outside the instance, effectively a local sequence counter.
* Cost: an optional bus, a `RecoveryResult`→eight-field translation and a
  `close()` lifecycle, about 40 lines plus tests, duplicating a push mechanism
  that already exists one layer up. Deliberate: yes — trunk integrated #266's
  module, then `74bcda7a` re-derives every decision input from durable monitors,
  hardening with no counterpart in the PR. Reason: no consumer, no contract; a
  replacement breaks seven importers and loses those guards. #266 wins.

### #200 — PSS samples: FOLD_IN, unreadable read + cap

* PR-only: `PssSample` statuses (`OK`/`MISSING`/`MALFORMED`/`CONFLICT`/
  `PROCESS_GONE`/`UNREADABLE`), `parse_smaps_pss` (full `smaps` sum),
  `read_snapshot(rollup=)` and a 2 MiB read bound; trunk has
  `PssError`/`MissingPssError`/`MalformedPssError`/`ProcessDisappearedError`.
* Wanted: the status API is excluded — four trunk test files assert the
  exception contract, and the module has no non-test consumer. The full-`smaps`
  sum is not wanted: `docs/NATIVE_PERF_BASELINE.md` defines PSS as the mean of
  `smaps_rollup:Pss`. The unreadable case is a real gap: `read_pss_kib` catches
  only `FileNotFoundError`/`NotADirectoryError`/`ProcessLookupError`, so an
  `EACCES` `PermissionError` escapes as a raw builtin (verified by probe), and
  reads are unbounded.
* Cost: about fifteen lines plus two tests, all additive to the contract.
  Deliberate: yes — `bb38d23b`, `0f40ac1e` and `a4f48baa` build the typed-
  exception contract over three commits; statuses would orphan those tests.
* Shape: add exported `UnreadablePssError(PssError)`; in `read_pss_kib`, after
  the vanished-process tuple, `except OSError as exc: raise
  UnreadablePssError("Pss evidence unreadable") from exc`. Add
  `MAX_PSS_BYTES = 2 * 1024 * 1024`, read `MAX_PSS_BYTES + 1` bytes in binary,
  decode UTF-8, and raise `MalformedPssError` over the cap. Tests: unreadable →
  `UnreadablePssError`, oversize → `MalformedPssError`.

## Consequences

* Two additive hardening patches are wanted (#184 length bound; #200 unreadable
  read plus cap). Each lands with its test in its own PR, touching no consumer.
* #173 and #193 close as superseded, pointing here; #184 and #200 close as
  superseded by the folded patch. No PR is merged as-is.
* The portal allowlist stays at two ids and `screen_topology_change.py` stays
  off the host bus; a future OpenURI/FileChooser consumer or required topology
  producer on `session.state.changed` is a new consumer-driven change with its
  own ADR, not a resurrection of these PRs.
* Residual risk: PSS stays rollup-only; full-`smaps` accounting needs a separate
  decision against `docs/NATIVE_PERF_BASELINE.md`. Trunk behaviour is unchanged
  until the two patches land; this ADR changes documentation only.

## Alternatives rejected

* **REPLACE_TRUNK for #173** — would drop `PortalCapabilityError` validation and
  the `any_usable` sets that three snapshot modules and their tests depend on.
* **REPLACE_TRUNK for #184** — would duplicate the installer's root policy that
  trunk deliberately reuses and swap the exception type every test in
  `tests/test_c100_installer_xdg_user_paths.py` asserts, for the same checks.
* **REPLACE_TRUNK for #193** — would break seven importers, discard the
  durable-monitor guards from `74bcda7a`, and add a loopback bus with no
  subscriber.
* **REPLACE_TRUNK for #200** — would orphan four test files and the documented
  three-error contract for a status object with no consumer, while the
  measurement contract mandates `smaps_rollup`.
* **Merge the four as-is, or port both APIs side by side** — each PR breaks the
  trunk suite or consumer imports, and a union would carry two containment
  rules, id spellings and error contracts in one module, inviting drift.
