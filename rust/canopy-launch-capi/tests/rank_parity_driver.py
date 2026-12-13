#!/usr/bin/env python3
"""FFI parity driver: Rust canopy_launch_rank (via a gcc C caller linking the
capi staticlib) vs the QML reference transliteration, over the probe corpus.

The corpus is exactly tools/qa/launcher_rank_probe.py's: FIXED_SETS plus
gen_random_sets() (70 sets incl. non-ASCII), crossed with QUERIES (18) =
1260 cases. The QML reference is that probe's qml_rank() transliteration of
LauncherOverlay.qml's matchScore/filteredApps (exact > prefix > substring,
catalogue order within a tier, no cap, per-title skip of empty/>256-char
titles, query rejected if >128 chars or containing a control char, blank
query browses verbatim).

Known, stated divergences between the Rust fold and Python's .lower() that
the corpus DOES exercise and that are NOT disagreements with the shipped
QML: JS toLowerCase == Rust str::to_lowercase (Unicode default case
conversion incl. Final_Sigma). Python lower() agrees on this corpus except
possibly "ß"/"ﬀ" ligature-class characters (no expansion in either). Any
real disagreement is printed verbatim and fails the run.

Usage:
    python3 rank_parity_driver.py [--staticlib PATH] [--keep] [--exe PATH]

Builds the staticlib with cargo (release profile matches the shipped
archive's overflow-checks), compiles the C caller with gcc, drives every
case through one long-lived caller process, and prints counts verbatim:
membership / order / top1 disagreements. Exit 0 iff all three are zero.
"""
import argparse
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, os.path.join(REPO, "tools", "qa"))
from launcher_rank_probe import FIXED_SETS, QUERIES, gen_random_sets, qml_rank  # noqa: E402


def build(staticlib, keep):
    if sys.platform.startswith("win"):
        cargo = os.path.join(os.path.expanduser("~"), ".cargo", "bin", "cargo.exe")
    else:
        cargo = "cargo"
    if not os.path.exists(cargo):
        cargo = "cargo"
    subprocess.run(
        [cargo, "build", "--release", "--manifest-path",
         os.path.join(REPO, "rust", "canopy-launch-capi", "Cargo.toml")],
        check=True, capture_output=True, text=True, cwd=REPO,
    )
    if staticlib is None:
        staticlib = os.path.join(
            REPO, "rust", "canopy-launch-capi", "target", "release",
            "libcanopy_launch_capi.a")
    exe_dir = HERE if keep else tempfile.mkdtemp(prefix="rank_parity_")
    exe = os.path.join(exe_dir, "rank_parity_caller.exe")
    cmd = ["gcc", "-O2",
           "-I", os.path.join(REPO, "rust", "canopy-launch-capi", "include"),
           os.path.join(HERE, "rank_parity_caller.c"), staticlib,
           "-o", exe, "-lws2_32", "-luserenv", "-lntdll", "-lsynchronization"]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        sys.stderr.write(r.stdout + r.stderr)
        raise SystemExit(1)
    return exe


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--staticlib", default=None)
    ap.add_argument("--exe", default=None, help="reuse a prebuilt caller executable")
    ap.add_argument("--keep", action="store_true",
                    help="keep the built caller next to this driver")
    args = ap.parse_args()

    exe = args.exe or build(args.staticlib, args.keep)
    sets = FIXED_SETS + gen_random_sets()
    cases = [(q, names) for names in sets for q in QUERIES]

    proc = subprocess.Popen([exe], stdin=subprocess.PIPE, stdout=subprocess.PIPE)

    def call(query, names):
        q = query.encode("utf-8")
        fields = [str(len(q)).encode(), q, str(len(names)).encode()]
        fields += [n.encode("utf-8") for n in names]
        proc.stdin.write(b"\t".join(fields) + b"\n")
        proc.stdin.flush()
        line = proc.stdout.readline().decode("utf-8").rstrip("\r\n")
        parts = line.split("\t")
        count = int(parts[0])
        if count < 0:
            return None
        got = parts[1:]
        if len(got) != count:
            raise AssertionError(f"count {count} but {len(got)} fields: {line!r}")
        return got

    membership = order = top1 = 0
    examples = []
    for query, names in cases:
        want = qml_rank(query, names)
        got = call(query, names)
        if got is None:
            membership += 1
            examples.append(("FFI-FAIL", query, names, want, None))
            continue
        if sorted(got) != sorted(want):
            membership += 1
            if len(examples) < 5:
                examples.append(("MEMBER", query, names, want, got))
        elif got != want:
            order += 1
            if got and want and got[0] != want[0]:
                top1 += 1
            if len(examples) < 5:
                examples.append(("ORDER", query, names, want, got))
    proc.stdin.close()
    proc.wait(timeout=60)

    print(f"sets={len(sets)} queries={len(QUERIES)} total_cases={len(cases)}")
    print(f"membership_disagreements={membership}")
    print(f"order_disagreements={order}")
    print(f"top1_disagreements={top1}")
    for kind, query, names, want, got in examples:
        print(f"\n[{kind}] query={query!r} set={names}")
        print(f"  QML={want}")
        print(f"  FFI={got}")
    ok = membership == 0 and order == 0 and top1 == 0
    print("\nPARITY: " + ("PASS (0 disagreements)" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
