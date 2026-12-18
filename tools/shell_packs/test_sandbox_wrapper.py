"""Deterministic, execution-free tests for the Shell Pack sandbox wrapper.

SYNTHETIC / CI-SCOPED. Nothing here starts a process, owns a namespace, opens
a socket, contacts a guest or executes untrusted pack code. The tests assert
the exact bwrap argv and the fail-closed entry conditions with injected
resolvers/executors. Native sandbox execution is NOT_RUN.

These tests live beside the owned tool tree (the same arrangement as
``tools/lacos_app_isolation/test_app_isolation_contract.py``) so they do not
touch the shared suite budget or another worker's test module. Run them with::

    PYTHONPATH=. python -m unittest tools.shell_packs.test_sandbox_wrapper -v
"""
from __future__ import annotations

import ast
import pathlib
import unittest

from canopy_features.shellpack.sandbox import (
    CAP_DROP_FLAGS,
    HARDENING_FLAGS,
    MECHANISM,
    NATIVE_EXECUTION,
    SCOPE,
    SANDBOX_TOOL,
    UNSHARE_FLAGS,
    SandboxPolicy,
    SandboxResult,
    SandboxSetupError,
    SandboxUnavailable,
    build_command,
    describe_policy,
    resolve_tool,
    run_sandboxed,
    validate_policy,
)

MODULE_PATH = pathlib.Path(__file__).resolve()
SANDBOX_PATH = (MODULE_PATH.parents[2] / "canopy_features" / "shellpack"
                / "sandbox.py")

TOOL = "/usr/bin/bwrap"
PACK_ROOT = "/srv/packs/community.example"
LOADER = "/usr/bin/qmlscene"
CACHE = "/var/cache/canopy/packs/community.example"
EXTRA_RO = "/usr/share/canopy"
COMMAND = (LOADER, "/pack/ui/Main.qml")


def _policy(**overrides):
    values = dict(
        pack_root=PACK_ROOT,
        mount_point="/pack",
        writable_paths=(CACHE,),
        read_only_paths=(EXTRA_RO,),
        environment=(("QT_QPA_PLATFORM", "offscreen"),
                     ("XDG_RUNTIME_DIR", "/run/user/1000")),
        timeout_seconds=45,
    )
    values.update(overrides)
    return SandboxPolicy(**values)


def _expected_argv():
    """Independent literal of the exact argv the policy must produce."""
    return (
        TOOL,
        "--unshare-user", "--unshare-ipc", "--unshare-pid", "--unshare-net",
        "--unshare-uts", "--unshare-cgroup",
        "--cap-drop", "ALL",
        "--clearenv", "--die-with-parent",
        "--ro-bind", "/", "/",
        "--dev", "/dev",
        "--proc", "/proc",
        "--tmpfs", "/tmp",
        "--setenv", "QT_QPA_PLATFORM=offscreen",
        "--setenv", "XDG_RUNTIME_DIR=/run/user/1000",
        "--ro-bind", PACK_ROOT, "/pack",
        "--ro-bind", EXTRA_RO, EXTRA_RO,
        "--bind", CACHE, CACHE,
        "--",
        LOADER, "/pack/ui/Main.qml",
    )


class Recorder:
    """An executor double that records every argv it is handed."""

    def __init__(self):
        self.calls = []

    def __call__(self, argv, timeout):
        self.calls.append((tuple(argv), timeout))
        return SandboxResult(argv=tuple(argv), returncode=0,
                             stdout="", stderr="")


class CommandConstructionTests(unittest.TestCase):
    def test_exact_argv_is_deterministic(self):
        self.assertEqual(build_command(_policy(), COMMAND, TOOL), _expected_argv())
        self.assertEqual(build_command(_policy(), COMMAND, TOOL), _expected_argv())

    def test_real_namespace_isolation_flags_are_present(self):
        argv = build_command(_policy(), COMMAND, TOOL)
        for flag in UNSHARE_FLAGS:
            self.assertIn(flag, argv)
        self.assertEqual(argv.count("--unshare-net"), 1)
        self.assertIn("--unshare-user", argv)
        self.assertIn("--unshare-pid", argv)

    def test_all_capabilities_are_dropped(self):
        argv = build_command(_policy(), COMMAND, TOOL)
        self.assertEqual(tuple(argv[argv.index("--cap-drop"):argv.index("--cap-drop") + 2]),
                         CAP_DROP_FLAGS)

    def test_environment_is_cleared_before_any_setenv(self):
        argv = build_command(_policy(), COMMAND, TOOL)
        self.assertIn("--clearenv", argv)
        self.assertIn("--die-with-parent", argv)
        self.assertEqual(tuple(flag for flag in argv if flag in HARDENING_FLAGS),
                         HARDENING_FLAGS)
        self.assertLess(argv.index("--clearenv"), argv.index("--setenv"))

    def test_least_privilege_filesystem(self):
        argv = build_command(_policy(), COMMAND, TOOL)
        self.assertEqual(argv.count("--"), 1)
        triples = tuple(zip(argv, argv[1:], argv[2:]))
        self.assertNotIn(("--bind", "/", "/"), triples)
        self.assertNotIn(("--bind", PACK_ROOT, "/pack"), triples)
        self.assertIn(("--ro-bind", PACK_ROOT, "/pack"), triples)
        self.assertIn("--tmpfs", argv)
        self.assertEqual(argv[argv.index("--tmpfs") + 1], "/tmp")
        binds = [argv[i + 1] for i, flag in enumerate(argv) if flag == "--bind"]
        self.assertEqual(binds, [CACHE])

    def test_command_is_after_separator_and_never_shell_string(self):
        argv = build_command(_policy(), COMMAND, TOOL)
        self.assertEqual(argv[argv.index("--") + 1:], tuple(COMMAND))
        self.assertNotIn("shell", argv)
        self.assertNotIn("-c", argv)

    def test_tool_path_is_validated(self):
        with self.assertRaises(SandboxSetupError):
            build_command(_policy(), COMMAND, "bwrap")
        with self.assertRaises(SandboxSetupError):
            build_command(_policy(), COMMAND, "/usr/bin/bwrap\n--ro-bind")


class FailClosedTests(unittest.TestCase):
    def test_missing_tool_never_executes(self):
        recorder = Recorder()
        with self.assertRaises(SandboxUnavailable):
            run_sandboxed(_policy(), COMMAND, resolver=lambda _name: None,
                          executor=recorder)
        self.assertEqual(recorder.calls, [])

    def test_malformed_tool_resolution_never_executes(self):
        recorder = Recorder()
        with self.assertRaises(SandboxUnavailable):
            run_sandboxed(_policy(), COMMAND, resolver=lambda _name: "bwrap",
                          executor=recorder)
        self.assertEqual(recorder.calls, [])

    def test_resolver_exception_never_executes(self):
        def broken(_name):
            raise OSError("no lookup")

        recorder = Recorder()
        with self.assertRaises(SandboxUnavailable):
            run_sandboxed(_policy(), COMMAND, resolver=broken, executor=recorder)
        self.assertEqual(recorder.calls, [])

    def test_resolve_tool_accepts_a_clean_absolute_path(self):
        self.assertEqual(resolve_tool(lambda _name: TOOL), TOOL)

    BAD_POLICIES = (
        dict(pack_root="srv/packs/x"),
        dict(pack_root="/srv/packs/../x"),
        dict(mount_point="/"),
        dict(writable_paths=("/etc",)),
        dict(writable_paths=("/srv/packs/community.example",)),
        dict(environment=(("LD_PRELOAD", "/tmp/evil.so"),)),
        dict(environment=(("PATH", "/tmp"),)),
        dict(environment=(("QT_QPA_PLATFORM", "a\nb"),)),
        dict(environment=(("A", "1"), ("A", "2"))),
        dict(timeout_seconds=0),
        dict(timeout_seconds=3601),
        dict(writable_paths=("/a/b",), read_only_paths=("/a/b",)),
    )

    def test_invalid_policy_never_executes(self):
        for override in self.BAD_POLICIES:
            with self.subTest(override=override):
                recorder = Recorder()
                with self.assertRaises(SandboxSetupError):
                    run_sandboxed(_policy(**override), COMMAND,
                                  resolver=lambda _n: TOOL, executor=recorder)
                self.assertEqual(recorder.calls, [])

    BAD_COMMANDS = (
        (),
        ("qmlscene", "/pack/ui/Main.qml"),
        ("/usr/bin/qmlscene", "bad\narg"),
        ("/usr/bin/qmlscene", "nul\x00arg"),
    )

    def test_invalid_command_never_executes(self):
        for command in self.BAD_COMMANDS:
            with self.subTest(command=command):
                recorder = Recorder()
                with self.assertRaises(SandboxSetupError):
                    run_sandboxed(_policy(), command,
                                  resolver=lambda _n: TOOL, executor=recorder)
                self.assertEqual(recorder.calls, [])

    def test_validated_policy_is_accepted(self):
        validate_policy(_policy())

    def test_only_wrapped_argv_reaches_executor(self):
        recorder = Recorder()
        result = run_sandboxed(_policy(), COMMAND, resolver=lambda _n: TOOL,
                               executor=recorder)
        self.assertEqual(len(recorder.calls), 1)
        argv, timeout = recorder.calls[0]
        self.assertEqual(argv, _expected_argv())
        self.assertNotEqual(argv, tuple(COMMAND))
        self.assertEqual(argv[0], TOOL)
        self.assertEqual(timeout, 45)
        self.assertEqual(result.returncode, 0)

    def test_executor_failure_is_not_retried_unsandboxed(self):
        def failing(argv, timeout):
            raise SandboxSetupError("executor refused")

        recorder = Recorder()
        with self.assertRaises(SandboxSetupError):
            run_sandboxed(_policy(), COMMAND, resolver=lambda _n: TOOL,
                          executor=failing)
        self.assertEqual(recorder.calls, [])


class SourceContractTests(unittest.TestCase):
    @staticmethod
    def _tree():
        return ast.parse(SANDBOX_PATH.read_text(encoding="utf-8")), SANDBOX_PATH

    def test_no_bare_subprocess_timeout_and_no_shell(self):
        tree, path = self._tree()
        offenders = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
                if func.value.id == "subprocess" and func.attr in (
                    "run", "call", "check_call", "check_output"
                ):
                    offenders.append((node.lineno, func.attr))
                if func.attr == "Popen":
                    for kw in node.keywords:
                        if kw.arg == "shell":
                            offenders.append((node.lineno, "shell="))
        self.assertEqual(offenders, [],
                         "sandbox module must not use bare subprocess calls or shell=True")

    def test_execution_uses_only_the_wrapped_argv(self):
        source = SANDBOX_PATH.read_text(encoding="utf-8")
        self.assertIn("Popen(\n            list(argv),", source)
        self.assertIn("argv = build_command(policy, command, tool)", source)
        self.assertNotIn("Popen(list(command)", source)
        self.assertNotIn("shell=True", source)
        self.assertNotIn("eval(", source)
        self.assertNotIn("exec(", source)

    def test_this_module_has_no_bare_subprocess_timeout(self):
        tree = ast.parse(MODULE_PATH.read_text(encoding="utf-8"))
        calls = [node.func.attr for node in ast.walk(tree)
                 if isinstance(node, ast.Call)
                 and isinstance(node.func, ast.Attribute)
                 and isinstance(node.func.value, ast.Name)
                 and node.func.value.id == "subprocess"
                 and node.func.attr in ("run", "call", "check_call", "check_output")]
        self.assertEqual(calls, [])

    def test_honest_scope_labels(self):
        described = describe_policy(_policy())
        self.assertEqual(described["scope"], SCOPE)
        self.assertEqual(described["native_execution"], NATIVE_EXECUTION)
        self.assertEqual(described["scope"], "CI-SCOPED")
        self.assertEqual(described["native_execution"], "NOT_RUN")
        self.assertEqual(described["mechanism"], MECHANISM)
        self.assertEqual(described["tool"], SANDBOX_TOOL)


if __name__ == "__main__":
    unittest.main()
