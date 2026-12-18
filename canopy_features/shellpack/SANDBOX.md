# Shell Pack runtime sandbox (CDX-SEC-SANDBOX-1218)

`canopy_features/shellpack/sandbox.py` is the fail-closed wrapper that isolates
execution of untrusted Shell Pack code on the reference Linux guest. It uses
the distribution's bubblewrap (`bwrap`) binary — no second sandbox, no VM.

## What it enforces

* Linux user, IPC, PID, network, UTS and cgroup namespaces (`--unshare-*`).
* Every capability dropped (`--cap-drop ALL`) and the environment cleared
  (`--clearenv`) before a bounded, explicit `--setenv` allowlist.
* A read-only host view (`--ro-bind / /`) with an ephemeral `/tmp`, minimal
  `/dev` and `/proc`, and the pack mounted read-only at `/pack`.
* Only explicitly declared paths are granted writable (`--bind`); protected
  roots (`/etc`, `/usr`, `/`, ...) and the pack root itself are refused.
* A process-group kill on timeout, so a sandbox that spawns children cannot
  outlive its bound.

## Fail-closed contract

`run_sandboxed()` resolves `bwrap`, validates the policy and argv, then builds
one argv that always starts with the sandbox tool. If the tool is missing, a
resolver raises, or any value is invalid, it raises before a process starts.
There is **no** unsandboxed fallback and no code path that hands the raw
caller command to `Popen`.

## Evidence scope

Command construction and fail-closed behaviour are deterministic and tested
without executing a sandbox: 20 test methods in
`tools/shell_packs/test_sandbox_wrapper.py` use injected resolver/executor
doubles. Run them with:

```
PYTHONPATH=. python -m unittest tools.shell_packs.test_sandbox_wrapper -v
```

SCOPE = `CI-SCOPED`; native sandbox execution = `NOT_RUN`. This wrapper is one
gate: it does not replace provenance/signature verification or capability
enforcement, and it grants no permission to execute community QML by itself.
