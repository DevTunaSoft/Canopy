# Acceptance run order — exact command shapes (PLANNED; nothing executed)

Pin: `6cd4f264cd82fce4232f619fb40d2d73a3d504da`. Repo `C:/Users/X2/CDX-src`.

`bash tools/qa/acceptance_run.sh --dry-run` was executed on the host with our VM/key/port arguments. It printed five steps in fixed order and executed nothing:

1. `tools/doctor.py` — host trap checks.
2. `tools/qa/vm_preflight.py --vm-name cdx-plasma6 --ssh-port 2222 --key C:/Users/X2/CDX-ops/keys/cdx_plasma6_ed25519` — Pass A with VM off, Pass B with VM on; `x11` session required.
3. `tools/qa/guest_launch.sh --ssh-key <key> --ssh-port 2222 --binary /home/cdxbuild/CDX-src/build/classic/canopy-classic-spike` — needs BOTH `CANOPY_CLASSIC_WINDOW_READY` marker and a mapped X11 window.
4. `tools/qa/capture_classic_acceptance.sh --out-dir <fresh dir> --ssh-host 127.0.0.1 --ssh-port 2222 --ssh-key <key> --vm-name cdx-plasma6 --workdir /home/cdxbuild/CDX-src --enable-system-apps` — eight states; fresh out dir; `--self-check` first.
5. `tools/qa/acceptance_bundle.py --manifest-dir <fresh dir> --json <fresh dir>/acceptance-bundle.json --build-sha <pin>` — `clean` / `incomplete` / `failed`; `cannot_prove` list is mandatory in any report.

## Known argument trap
The dry-run prints `--vboxmanage C:/Program Files/Oracle/VirtualBox/VBoxManage.exe` **unquoted**. When running for real, pass a space-free wrapper path that execs the real VBoxManage, or quote the argument explicitly; verify the printed line before executing. Do not let a quoting error become a failed gate.

## Not covered by these five gates (record as gaps, never as passes)
Shutdown; real desktop theme switching; persistence across restart; reduced motion at desktop level; notification daemon/badges (product has no daemon bridge); driven minimize/maximize/restore; OS-level keyboard/a11y dispatch; resolution/scaling driver (only frame validation exists); session recovery; reclamation assertion; rollback at this pin; owner visual acceptance. Source: `queue/qa-checklist.md`.

## Order after the gates
Resource sampling and install/launch/uninstall verification follow a successful build and a clean five-gate run. Screenshots at 1920x1080, 1200x750 and 760x500 are validated with `tools/check_screenshot.py <png> <w> <h> --json` and only then presented as engineering evidence; owner visual approval stays owner-gated.
