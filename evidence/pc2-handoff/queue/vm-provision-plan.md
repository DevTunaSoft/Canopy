# VM provisioning plan — `cdx-plasma6` (Kubuntu 26.04.1 / KDE Plasma 6)

Status: **PLAN ONLY — nothing in this document has been executed.** All commands below are to be run later by the operator on the Windows 11 host. Do not run them as part of plan preparation.

Scope: dedicated build/QA VM for Canopy (CDX Classic), integration SHA `6cd4f264cd82fce4232f619fb40d2d73a3d504da`. Out of scope and untouched: TunerOS files, processes, workdirs and locks. No GUI interaction is available; every step must be CLI/headless.

---

## 0. Verified host state (observed 2026-12-14 ~21:00 PST)

| Item | Observed value | Status |
|---|---|---|
| VirtualBox | `7.2.22r175245` installed; `C:\Program Files\Oracle\VirtualBox\VBoxManage.exe` present | VERIFIED |
| Unattended templates | `C:\Program Files\Oracle\VirtualBox\UnattendedTemplates\` contains `ubuntu_preseed.cfg`, `ubuntu_autoinstall_user_data`, `ubuntu_postinstall.sh` | VERIFIED (note the directory is `UnattendedTemplates`, not `Unattended\Templates`) |
| Guest Additions ISO | `C:\Program Files\Oracle\VirtualBox\VBoxGuestAdditions.iso` (53,207,040 bytes) | VERIFIED |
| Installation ISO | `C:\Users\X2\CDX-ops\iso\kubuntu-26.04.1-desktop-amd64.iso` | PRESENT BUT INCOMPLETE — file grew 756,776,960 → 781,467,648 bytes in 8 s; a `curl` process holds it open |
| ISO SHA-256 | `8d6e818e8e40efefd1526e9e8236fd188fdc319c54b5a241d1e8bf3b8dcf7327` at observation time | DOES NOT MATCH OFFICIAL — expected `831e4d4bb85098339ba43d3502cd6619b27e76daf37246a084cd68a6413090b8` [4] |
| `unattended detect` | Fails: `VERR_SHARING_VIOLATION`, `IsInstallSupported="off"` | EXPECTED while downloader holds the file; must be repeated after download completes |
| Free host RAM | `FreePhysicalMemory=3964116` KB (~3.78 GiB) | **FAILS** the ≥5.5M KB gate below |
| Free host disk | ~105 GiB on `C:` | Adequate for an 80 GiB dynamic disk + snapshots, but monitor |
| Guest OS type | `Ubuntu_64` exists in `VBoxManage list ostypes` | VERIFIED |

Important correction to the brief: VirtualBox 7.2 `unattended install` has **no `--preseed` option**. Debian/Ubuntu preseeding is supplied through `--script-template` (and optionally `--post-install-template`) with `@@VBOX_INSERT_*@@` placeholders; the shipped `ubuntu_preseed.cfg` is exactly such a template [1][3].

---

## 1. Hard gates — stop if any fails

Run in PowerShell on the host. Abort the whole campaign on a failed gate; record the output under `C:\Users\X2\CDX-ops\evidence\`.

**G0 — serialize.** Take the host-local build/VM lock from the mission before any VM work; max 3 workers. Do not touch TunerOS locks.

**G1 — ISO download complete and authentic.**
```powershell
# Wait until the size stops changing AND the downloader no longer holds the file.
Get-Process curl -ErrorAction SilentlyContinue | Select-Object Id,ProcessName
certutil -hashfile C:\Users\X2\CDX-ops\iso\kubuntu-26.04.1-desktop-amd64.iso SHA256
```
Expected hash: `831e4d4bb85098339ba43d3502cd6619b27e76daf37246a084cd68a6413090b8` [4]. If it differs, **STOP** — re-download; do not boot an unverified ISO.

**G2 — VirtualBox recognizes the ISO as installable.**
```powershell
& 'C:\Program Files\Oracle\VirtualBox\VBoxManage.exe' unattended detect --iso='C:/Users/X2/CDX-ops/iso/kubuntu-26.04.1-desktop-amd64.iso' --machine-readable
```
Require `IsInstallSupported="on"` and a usable `OSTypeId`. If `off`, **STOP**: Kubuntu's Calamares installer generally cannot do fully unattended installs [5], so the VirtualBox preseed path will not work without a custom ISO. See §9 fallback.

**G3 — RAM.** Require `FreePhysicalMemory >= 5500000` KB (~5.2 GiB) immediately before `startvm`. Current ~3.96M KB fails. If it fails, queue the VM start rather than swapping the host to a standstill. The mission's 6–8 GiB target is the **final** setting; the initial install runs at 4096 MB and is raised later (§7).

**G4 — dry run.** `unattended install ... --dry-run` must exit 0 and the generated script must be inspected (§4). `--dry-run` makes no VM or file changes [1].

**G5 — no private key or password in published artifacts.** `C:\Users\X2\CDX-src` must contain no SSH private key, guest password file, or serial log.

---

## 2. One-time host material (create before VM commands)

```powershell
New-Item -ItemType Directory -Force -Path C:\Users\X2\CDX-ops\keys,
  C:\Users\X2\CDX-ops\vms\cdx-plasma6,
  C:\Users\X2\CDX-ops\preseed | Out-Null

# Dedicated client key. Private key NEVER leaves this host and is never committed/published.
ssh-keygen -t ed25519 -a 100 -f C:\Users\X2\CDX-ops\keys\cdx_plasma6_ed25519 -N '' -C 'cdx-plasma6-build@host'
icacls C:\Users\X2\CDX-ops\keys\cdx_plasma6_ed25519 /inheritance:r /grant:r "X2:(F)"

# Guest account password, generated (no human-chosen secret), stored only as a file
# so it does not appear on the command line. Same value is used for root.
$pw = -join ((48..57)+(65..90)+(97..122) | Get-Random -Count 24 | ForEach-Object {[char]$_})
Set-Content -NoNewline -Path C:\Users\X2\CDX-ops\keys\cdx-guest-password.txt -Value $pw
icacls C:\Users\X2\CDX-ops\keys\cdx-guest-password.txt /inheritance:r /grant:r "X2:(F)"
```

Keep `cdx_plasma6_ed25519.pub` (public only) for injection in §3. Never place the private key, the `.pub` file's private counterpart, or the password file in `CDX-src`, logs, tickets or snapshots.

---

## 3. Custom preseed template

Copy the shipped template rather than writing one from scratch:
```powershell
Copy-Item 'C:\Program Files\Oracle\VirtualBox\UnattendedTemplates\ubuntu_preseed.cfg' `
  C:\Users\X2\CDX-ops\preseed\cdx-ubuntu-preseed.cfg
```
Preserve every `@@VBOX_INSERT_*@@` token — VirtualBox substitutes them; the stock template uses them for locale, hostname, username, SHA-512-crypted passwords, time zone and country [3]. Append a `late_command` that (a) authorizes the host's public key for `cdxbuild`, and (b) emits the guest's SSH host-key fingerprint to the serial log. Replace `ssh-ed25519 AAAA…` with the actual content of `cdx_plasma6_ed25519.pub`:

```text
d-i preseed/late_command string \
 in-target sh -c 'mkdir -p /home/cdxbuild/.ssh && \
   printf "%s\n" "ssh-ed25519 AAAA... cdx-plasma6-build@host" > /home/cdxbuild/.ssh/authorized_keys && \
   chmod 700 /home/cdxbuild/.ssh && chmod 600 /home/cdxbuild/.ssh/authorized_keys && \
   chown -R cdxbuild:cdxbuild /home/cdxbuild/.ssh'; \
 ssh-keygen -lf /target/etc/ssh/ssh_host_ed25519_key.pub > /dev/ttyS0 2>&1 || true
```

UNVERIFIED: that Calamares/26.04 actually executes `preseed/late_command`, and that `/dev/ttyS0` is writable from the installer environment. If the fingerprint never appears in the serial log, use the guestcontrol method in §6 instead. The fingerprint is logged, not the private host key; nothing secret is written to the serial log.

---

## 4. Exact VBoxManage commands, in order

PowerShell on the host. `$VB` is the absolute path to `VBoxManage.exe`; all commands are headless.

```powershell
$VB  = 'C:\Program Files\Oracle\VirtualBox\VBoxManage.exe'
$VM  = 'cdx-plasma6'
$ISO = 'C:/Users/X2/CDX-ops/iso/kubuntu-26.04.1-desktop-amd64.iso'
$GA  = 'C:/Program Files/Oracle/VirtualBox/VBoxGuestAdditions.iso'
```

1. **Host-only adapter** — capture the returned `vboxnetN`; do not assume `vboxnet0`.
```powershell
& $VB hostonlyif create
# substitute the real name in the next two commands, e.g. vboxnet2
& $VB hostonlyif ipconfig vboxnetN --ip 192.168.56.1 --netmask 255.255.255.0
```
`hostonlyif create`/`ipconfig` syntax is documented in [1].

2. **Create and register the VM** (`createvm` + storage flow follows the 7.2 manual example [2]).
```powershell
& $VB createvm --name $VM --ostype Ubuntu_64 --register --basefolder 'C:\Users\X2\CDX-ops\vms'
```

3. **80 GiB dynamically allocated disk** (`Standard` = dynamic; 81920 MiB = 80 GiB).
```powershell
& $VB createhd --filename 'C:\Users\X2\CDX-ops\vms\cdx-plasma6\cdx-plasma6.vdi' --size 81920 --format VDI --variant Standard
```

4. **Storage controllers and media.**
```powershell
& $VB storagectl $VM --name 'SATA Controller' --add sata --controller IntelAhci --bootable on
& $VB storageattach $VM --storagectl 'SATA Controller' --port 0 --device 0 --type hdd --medium 'C:\Users\X2\CDX-ops\vms\cdx-plasma6\cdx-plasma6.vdi'
& $VB storagectl $VM --name 'IDE Controller' --add ide
& $VB storageattach $VM --storagectl 'IDE Controller' --port 0 --device 0 --type dvddrive --medium $ISO
```

5. **Hardware, networking, serial log.** Note serial options in 7.2 are `--uart1` / `--uartmode1`, not `--serial1`.
```powershell
& $VB modifyvm $VM `
  --memory 4096 --cpus 4 --vram 128 --graphicscontroller vmsvga `
  --ioapic on --rtcuseutc on `
  --boot1 dvd --boot2 disk --boot3 none --boot4 none `
  --nic1 nat --nic2 hostonly --hostonlyadapter2 vboxnetN `
  --natpf1 'guestssh,tcp,127.0.0.1,2222,,22' `
  --uart1 0x3F8 4 --uartmode1 file 'C:\Users\X2\CDX-ops\logs\cdx-plasma6-com1.log'
```
- `--graphicscontroller vmsvga` is a valid 7.2 value [1].
- An empty guest IP in a NAT port-forward rule is documented and means the guest's NAT address [1]; this avoids depending on the host-only DHCP-assigned guest IP. Host-only adapter is retained as the second interface.
- UNVERIFIED: the exact `--uartmode1 file <path>` argument splitting on Windows. Confirm with:
```powershell
& $VB showvminfo $VM --machinereadable | Select-String -Pattern 'UART|uart'
```
If the mode/path is wrong, omit the serial options and use the guestcontrol path in §6 for host-key verification.

6. **Unattended install — dry run first** (no changes made [1]).
```powershell
& $VB unattended install $VM `
  --iso=$ISO `
  --user=cdxbuild --full-user-name='CDX Build' `
  --user-password-file='C:\Users\X2\CDX-ops\keys\cdx-guest-password.txt' `
  --admin-password-file='C:\Users\X2\CDX-ops\keys\cdx-guest-password.txt' `
  --hostname=cdx-plasma6.cdx.local --locale=en_US --country=US `
  --time-zone=America/Los_Angeles `
  --install-additions --additions-iso=$GA `
  --script-template='C:\Users\X2\CDX-ops\preseed\cdx-ubuntu-preseed.cfg' `
  --start-vm=none --dry-run
```
`--user-password-file`, `--admin-password-file`, `--install-additions`, `--additions-iso`, `--script-template`, `--start-vm` and `--dry-run` are all 7.2 options [1]. If the same file is used for both passwords, the guest root password equals the user password [1][2] — acceptable for an isolated build VM, but record it in the evidence note.

7. **Inspect the generated script** under the VM's `Unattended-vm-<uuid>-` directory (the default auxiliary base path [1]), specifically that `@@VBOX_INSERT_*@@` tokens were replaced and the `late_command` is present. If substitution failed, stop and fix the template.

8. **Start for real** (still no GUI):
```powershell
# G3 must pass here.
& $VB unattended install $VM --iso=$ISO `
  --user=cdxbuild --full-user-name='CDX Build' `
  --user-password-file='C:\Users\X2\CDX-ops\keys\cdx-guest-password.txt' `
  --admin-password-file='C:\Users\X2\CDX-ops\keys\cdx-guest-password.txt' `
  --hostname=cdx-plasma6.cdx.local --locale=en_US --country=US `
  --time-zone=America/Los_Angeles `
  --install-additions --additions-iso=$GA `
  --script-template='C:\Users\X2\CDX-ops\preseed\cdx-ubuntu-preseed.cfg' `
  --start-vm=none
& $VB startvm $VM --type headless
```

9. **Watchdog, not polling forever.** Watch `C:\Users\X2\CDX-ops\logs\cdx-plasma6-com1.log` and `VBoxManage showvminfo $VM --machinereadable` for up to 45 min. Success criterion: SSH answers on `127.0.0.1:2222` (§6). If the installer reaches a Calamares prompt and stops, power off and go to §9 — do not click through anything.

---

## 5. SSH from host to guest

**Key material:** only `cdx_plasma6_ed25519.pub` was injected (§3). The private key stays at `C:\Users\X2\CDX-ops\keys\cdx_plasma6_ed25519` with ACL restricted to X2. It is never attached to evidence, commits, bug reports or snapshots.

**Identity verification — do not use blind TOFU.** Pin the guest host key via an out-of-band read before trusting it:

1. Read the fingerprint emitted to the serial log (§3), or retrieve it with Guest Additions present:
```powershell
& $VB guestcontrol $VM run --exe=/usr/bin/ssh-keygen `
  --username=cdxbuild --passwordfile='C:\Users\X2\CDX-ops\keys\cdx-guest-password.txt' `
  --wait-stdout -- -lf /etc/ssh/ssh_host_ed25519_key.pub
```
UNVERIFIED: exact `--` argument splitting and whether a non-root session may read `/etc/ssh/ssh_host_ed25519_key.pub` (it is world-readable on Ubuntu). Check `& $VB guestcontrol --help` first. Use a dedicated `known_hosts` file so the global one is untouched.

2. Independently scan the live endpoint and compare fingerprints:
```powershell
ssh-keyscan -p 2222 -T 30 127.0.0.1 > C:\Users\X2\CDX-ops\evidence\cdx-plasma6-keyscan.txt
ssh-keygen -lf C:\Users\X2\CDX-ops\evidence\cdx-plasma6-keyscan.txt
```
Only if the SHA-256 fingerprints match the out-of-band value, write the scanned `ssh-ed25519` line for `[127.0.0.1]:2222` into `C:\Users\X2\CDX-ops\keys\known_hosts_cdx`. If they differ, stop — do not accept the connection.

3. Connect:
```powershell
ssh -i C:\Users\X2\CDX-ops\keys\cdx_plasma6_ed25519 -o IdentitiesOnly=yes `
  -o UserKnownHostsFile=C:\Users\X2\CDX-ops\keys\known_hosts_cdx `
  -p 2222 cdxbuild@127.0.0.1 'cat /etc/os-release'
```
Secondary path: SSH to the guest's host-only DHCP address on `192.168.56.0/24` port 22; requires discovering the guest IP and pinning a second `known_hosts` entry. Not needed for the build flow because NAT port forwarding is deterministic.

---

## 6. Guest Additions

Primary: `--install-additions` in step 6/8; the stock `ubuntu_postinstall.sh` installs the additions from the supplied ISO and adds `build-essential`/matching `linux-headers`. Verify in guest:
```bash
lsmod | grep vboxguest
sudo VBoxControl --version
```
UNVERIFIED for 26.04: the known `vboxpostinstall.sh` non-zero-exit class of failure can leave additions unbuilt. Fallback over SSH:
```powershell
& $VB storageattach $VM --storagectl 'IDE Controller' --port 1 --device 0 --type dvddrive --medium $GA
```
```bash
sudo apt-get update
sudo apt-get install -y build-essential linux-headers-$(uname -r) perl make
sudo mount /dev/cdrom /mnt && sudo sh /mnt/VBoxLinuxAdditions.run --nox11 && sudo umount /mnt
```
Then detach the additions ISO and reboot once. Only then take the snapshot.

---

## 7. Build dependencies (inside the guest, over verified SSH)

Package names are the repo's own CI dependency manifest for the Canopy classic build; do **not** hard-code apt version pins (the manifest explains why pinning to a mutable mirror candidate breaks later):

```bash
sudo apt-get update
sudo apt-get install -y --no-install-recommends \
  build-essential cmake ninja-build git pkg-config \
  qt6-base-dev qt6-declarative-dev qt6-declarative-dev-tools \
  qml6-module-qtquick qml6-module-qtquick-controls \
  qml6-module-qtquick-layouts qml6-module-qtquick-window \
  qml6-module-qtquick-templates \
  qml6-module-qtqml qml6-module-qtqml-workerscript \
  libqt6svg6 libglib2.0-dev desktop-file-utils xvfb \
  rustc cargo
```
`libglib2.0-dev` supplies `gio-unix-2.0.pc`, which the CMake `pkg_check_modules(GIO_UNIX ... gio-unix-2.0)` probe requires. CMake also requires `Qt6` COMPONENTS `Quick QuickControls2`; `qt6-declarative-dev(-tools)` provides them. UNVERIFIED: exact candidate versions/names in 26.04 — confirm with `apt-cache policy <pkg>` and `pkg-config --modversion ...` before recording any version in evidence.

**Raise RAM to the mission target only when host memory allows** (VM powered off):
```powershell
& $VB controlvm $VM poweroff
# require FreePhysicalMemory >= 12000000 KB first
& $VB modifyvm $VM --memory 6144     # later 8192 if >= 16000000 KB free
& $VB startvm $VM --type headless
```

**Snapshot after verification:**
```powershell
& $VB snapshot $VM take 'post-install-clean' --description 'Kubuntu 26.04.1 clean install, SSH pinned, GA + build deps'
```

---

## 8. Verification checklist (evidence under `C:\Users\X2\CDX-ops\evidence\`)

- [ ] ISO SHA-256 matches official [4]; `unattended detect` reported `IsInstallSupported=on` (G1/G2).
- [ ] `VBoxManage showvminfo $VM --machinereadable` shows `VMState="running"`, 4 CPUs, VMSVGA, 80 GiB disk, both NICs, NAT PF.
- [ ] Guest SSH fingerprint from serial/guestcontrol **equals** `ssh-keyscan` fingerprint; pinned in `known_hosts_cdx`.
- [ ] In guest: `cat /etc/os-release` → Kubuntu 26.04.1; `plasmashell --version` → Plasma 6.
- [ ] In guest: `lsmod | grep vboxguest` succeeds.
- [ ] In guest: `cmake --version`, `ninja --version`, `g++ --version`, `git --version`, `rustc --version`, `cargo --version`, `pkg-config --modversion Qt6Quick Qt6QuickControls2 gio-unix-2.0`.
- [ ] Pinned-SHA smoke build (separate acceptance campaign, not provisioning): copy `C:\Users\X2\CDX-src` into the guest, `git checkout 6cd4f264cd82fce4232f619fb40d2d73a3d504da`, `cmake -S . -B build -G Ninja && cmake --build build -j4`. Record exit code and exact toolchain versions; no synthetic/skipped-test evidence.
- [ ] Snapshot `post-install-clean` exists (`VBoxManage snapshot $VM list --details`).

## 9. Rollback

In-place (keep the VM):
```powershell
& $VB snapshot $VM restore 'post-install-clean'
```
This resets VM settings and disk state to the snapshot; all later changes are lost [1].

Full teardown:
```powershell
# Preserve evidence first, with hashes.
& $VB controlvm $VM poweroff
& $VB unregistervm $VM --delete-all     # note: --delete-all, not --deleteall [1]
& $VB hostonlyif remove vboxnetN
Remove-Item C:\Users\X2\CDX-ops\keys\known_hosts_cdx
# Delete the key pair only after confirming no other campaign uses it.
```
`--delete-all` removes the VM definition, disks, snapshots and media attached only to this VM [1].

**Fallback if G2 fails (Kubuntu/Calamares cannot be driven unattended [5]):** do not improvise clicks. Choose one, explicitly record the deviation from "official Kubuntu ISO":
1. **Recommended reliable path:** `unattended install` an official **Ubuntu Server 26.04** ISO using VirtualBox's shipped `ubuntu_autoinstall_user_data` template (verified present on this host), then `apt install kubuntu-desktop` over SSH to reach KDE Plasma 6. This is a different ISO; label the resulting evidence accordingly.
2. **Keep-the-Kubuntu-ISO path (UNVERIFIED):** remaster the Kubuntu ISO with a Calamares config that supplies all answers and inject SSH keys in initrd, then boot that custom ISO. Substantially more work and no guarantee Calamares supports a fully non-interactive run.
3. **Stop and request a GUI-backed install** if neither is acceptable under the mission's evidence rules.

---

## 10. Explicitly UNVERIFIED items

- End-to-end success of `unattended install` against the **Kubuntu** desktop ISO: Calamares generally cannot do fully unattended installs [5]; the VirtualBox preseed/autoinstall templates target Ubuntu [3]. G2 is the decision point.
- `--uartmode1 file <path>` argument parsing on Windows; verify with `showvminfo` or drop the serial log.
- `preseed/late_command` execution and `/dev/ttyS0` availability inside Kubuntu's installer; if absent, use guestcontrol for host-key retrieval.
- `guestcontrol run -- ...` argument splitting on 7.2 and the password-file mechanism; check `--help` before use.
- 26.04 apt package names/versions (names taken from the repo's 24.04 CI manifest; confirm in guest).
- Guest Additions build success on the 26.04 kernel via `--install-additions` (known class of `vboxpostinstall.sh` nonzero exits).
- VMSVGA + Plasma 6 rendering quality on a headless host; started with 3D acceleration **off** for stability. Enabling it is a separate verified experiment.
- Guest IP on the host-only adapter (DHCP assumed); NAT port forwarding is the primary SSH path, so this is not load-bearing.

## Sources

[1] https://download.virtualbox.org/virtualbox/7.2.22/UserManual.pdf — VirtualBox 7.2.22 User Manual
[2] https://docs.oracle.com/en/virtualization/virtualbox/7.2/user/create-vm.html — Creating a VM (VirtualBox 7.2 docs)
[3] https://raw.githubusercontent.com/VirtualBox/virtualbox/main/src/VBox/Main/UnattendedTemplates/ubuntu_preseed.cfg — VirtualBox ubuntu_preseed.cfg template
[4] https://cdimage.ubuntu.com/kubuntu/releases/26.04.1/release/SHA256SUMS — Kubuntu 26.04.1 official SHA256SUMS
[5] https://bugs.launchpad.net/ubuntu-desktop-provision/+bug/2048473 — Launchpad bug 2048473: Calamares unattended install
