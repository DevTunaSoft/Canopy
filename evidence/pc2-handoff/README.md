# PC 2 evidence handoff — Canopy Classic / CDX

Uploaded when the dedicated PC 2 host was being removed from the project. Everything here is non-sensitive; no private keys, passwords, tokens, ISO images or WSL/rootfs images are included.

- Repository: `DevTunaSoft/Canopy`
- Branch: `integration/canopy-plasma6-20261127`
- Final campaign pin: `812e720f0a1d3b655b3d090b4ba962a9e6589f6c`
- Status issue: https://github.com/DevTunaSoft/Canopy/issues/1379
- Evidence ledger Gist: https://gist.github.com/DevTunaSoft/68f4e93f86bac3ce1b810de12bade093

## Directory map

- `queue/` — mission directive, work queue, all worker plans, QA checklist, perf methodology, dependency/license inventory, defect write-ups and every status report. `status-final-812e.md` is the authoritative final report; earlier `status-*` files are chronological history.
- `logs/` — host-side build, gate, capture, install and infrastructure logs. `build-campaign-812e720f.log`, `remaining-gates-812e.log`, `build-package-812e.log`, `measurements-812e.log` are the final-pin runs.
- `evidence/` — compiled screenshots at 1920×1080, 1200×750 and 760×500 (both the `259b941` superseded set and the final `-812e` set), ISO checksum records, stalled-install evidence and the saved Windows checkout diff.
- `scripts/` — the exact host/guest scripts used for provisioning, pin updates, build campaign, screenshots, QA, measurement, packaging and install/launch/uninstall verification. `cdx_askpass.cmd` and all key/password material are deliberately excluded.
- `campaign/` — exact-pin evidence manifest, binary SHA-256/size, package `MANIFEST.json`, `BUILD_RESULT.json`, package build/verify logs, the installable candidate tarball, and raw resource CSV/JSON/meta. Files stamped `20261215T221754Z`/`20261215T221855Z` are the final-pin samples; `20261215T202344Z`/`20261215T202448Z` are the earlier `259b941` samples and are retained for provenance.

## Verified results at the final pin

- Native build PASS, binary SHA-256 `35a7662e4fdad4167356b88d6e4ab4252cc111c212fbe974271cda8ec6f1954e`.
- Rust tests PASS (122). Qt compiled tests 10/11 PASS.
- Foundation gate RED: #1382 (battery candidate bound), #1383 (47 sharded tests unexecuted), four Python 3.14 zip failures; #1384 documents the Qt fixture issue on Ubuntu 26.04. No gate was weakened.
- Compiled screenshots at all three approved resolutions, validated by `tools/check_screenshot.py`; 760×500 clipping recorded in #1386.
- Installable Plasma/Applet package SHA-256 `4704f5aa9b03f61702c26ab71bd1a87131b16424755dc452fd68ed574e10db6b`; byte-identical rebuild and `--verify` PASS; clean install, launch, uninstall and byte-exact config restore PASS. #1387 documents the non-root `verify.sh` path bug.
- Resource counters that the kernel did not export are recorded as `NOT_MEASURED`, never invented.

Visual approval, public release, tag/publication and `main` promotion were owner-gated and were not performed. No Canopy source file was modified by PC 2; the checkout remained clean at the campaign pin.
