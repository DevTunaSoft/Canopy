# ADR-0002: Shell Pack trust model

Status: proposed, 2026-12-03

## Context

`canopy_features/shellpack/loader.py` decides whether a declared pack may be
installed. It performs no I/O: the caller supplies the manifest bytes, a pack
inventory with digests, and an installed inventory. The manifest carries a
`trust` field whose only values are `first-party` and `third-party`.

Two rules depend on that field or on the host API:

* a `.qml` path with an execute bit is refused unless `trust` is
  `first-party` (`EXECUTABLE_QML_UNTRUSTED`);
* a pack whose `api_minimum` exceeds the caller's `host_api_max` is refused
  (`API_TOO_NEW`).

The question this ADR settles is where trust is decided. The loader is pure
Python with no key material, no network and no package signature format. The
value in the manifest is written by the pack author, so on its own it is a
claim, not evidence. ROADMAP milestone 4 also requires that third-party
executable QML and JavaScript stay refused.

## Decision

1. Only first-party packs may declare executable QML. The loader enforces this
   by refusing any `.qml` entry with an execute bit when `trust` is not
   `first-party`. Non-QML execute bits are not part of this rule and are not
   inspected.
2. A pack that needs a newer host API than the host declares is refused.
   `api_minimum` is a floor, not an exact match: an older minimum is accepted.
3. The loader decides policy over the declared value. The caller authenticates
   the declaration before calling `prepare`, by signature or an equivalent
   provenance check, and passes `first-party` only for a pack it has verified.

The loader never accepts a manifest field that claims a capability,
permission, signature, key or execution path. Such names are refused with
`CAPABILITY_FIELD_CLAIM`, so a pack cannot grant itself authority by adding a
field.

## Alternatives rejected

* **Signature checking inside the loader.** Rejected because it would make a
  pure decision engine depend on key material, a trust store, a signature
  format and a clock for expiry. It would also move a network or filesystem
  read into a module whose value is that it performs none, and it would force
  every caller and test to carry keys. The loader stays a policy function; the
  caller owns provenance.
* **Trusting the manifest `trust` field as proof.** Rejected because the pack
  author writes the field. Any pack could declare `first-party` and ship
  executable QML. The field is a request that the caller must confirm, not a
  credential.
* **Allowing executable QML with a warning.** Rejected because a warning is
  not a control. The loader has no user interface and cannot show one; a
  caller that logs and continues has executed third-party code. The milestone
  requires refusal, and `EXECUTABLE_QML_UNTRUSTED` is a closed-set refusal, not
  a severity level.

## Consequences

* A caller must supply provenance. Until a host implements signature or
  equivalent verification, every pack must be passed as `third-party`, and
  first-party executable QML cannot be installed through that host.
* A compromised or careless caller defeats the policy. If it passes
  `first-party` without verifying, or applies operations from a pack it did
  not authenticate, the loader's decision is correct for the input it was
  given and the installation is still untrusted. The loader cannot detect
  this, and this ADR does not claim otherwise.
* The loader cannot detect a pack that changes on disk after `prepare`. The
  caller must re-check the source digest before each write.
* Refusals are stable identifiers, so a host can map them to user-facing
  messages and tests can assert on them without parsing prose.
* Any future relaxation, such as sandboxed third-party QML or an in-loader
  signature check, requires a new ADR and a change to the refusal set.

Evidence for the enforced behaviour is in
`tests/test_c100_shellpack_loader.py`, including the forged-`PreparedPack`
test, and in `docs/SHELL_PACK_ARCHITECTURE.md`.
