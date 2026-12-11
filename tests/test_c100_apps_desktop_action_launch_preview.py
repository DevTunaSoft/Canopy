"""Tests for the pure, no-echo desktop-action launch preview.

Run: python -m unittest tests.test_c100_apps_desktop_action_launch_preview -v
No process launch, shell, filesystem walk or desktop is involved.
"""
import unittest
from dataclasses import FrozenInstanceError
from unittest.mock import patch

from canopy_features.apps import desktop_action_launch_preview as preview_mod
from canopy_features.apps.desktop_action_launch_preview import (
    FIXED_CLAIMS,
    REASON_INVALID_ACTIONS,
    REASON_INVALID_ARGV,
    REASON_INVALID_INPUT,
    REASON_OK,
    REASON_SOURCE_DISAGREEMENT,
    REASON_UNAPPROVED_ACTION,
    REASON_UNSAFE_EXEC,
    STATUS_DENIED,
    STATUS_READY,
    DesktopActionLaunchPreview,
    compose_desktop_action_launch_preview,
)
from canopy_features.apps.desktop_actions import (
    ActionProblem,
    DesktopAction,
    DesktopActionScan,
)
from tools.qa.preview_contracts import (assert_fixed_negative_claims,
                                       assert_terse_denial)

ENTRY = """[Desktop Entry]
Type=Application
Name=Example
Actions=NewWindow;SecretAction;

[Desktop Action NewWindow]
Name=New Window
Exec=/usr/bin/example --new-window
Icon=example

[Desktop Action SecretAction]
Name=SECRETDISPLAY
Exec=/usr/bin/example --secret SECRETEXECVALUE
Icon=secret-icon
"""
ALLOWED_ACTIONS = ("NewWindow", "SecretAction")
EXECUTABLE = "/usr/bin/example"


def compose(text=ENTRY, **overrides):
    options = dict(
        allowed_action_ids=ALLOWED_ACTIONS,
        executable=EXECUTABLE,
        allowed_executables=(EXECUTABLE,),
        arguments=("--new-window",),
    )
    options.update(overrides)
    return compose_desktop_action_launch_preview(text, **options)


_DENIAL_ZERO_FIELDS = ("declared_count", "action_count", "argv_length")

class ApprovedTests(unittest.TestCase):
    def test_constants_are_fixed_negative_claims(self):
        assert_fixed_negative_claims(
            self, preview_mod,
            (("STATUS_READY", "READY"), ("STATUS_DENIED", "DENIED"),
             ("REASON_OK", "ok")),
            ("no_process_launched", "no_value_echo", "no_shell_metacharacters",
             "no_field_codes", "no_unapproved_action", "no_desktop_claim"))

    def test_approved_counts_only(self):
        result = compose()
        self.assertEqual(result, DesktopActionLaunchPreview(
            STATUS_READY, REASON_OK, declared_count=2, action_count=2,
            argv_length=2, claims=FIXED_CLAIMS))
        self.assertTrue(result.ready)

    def test_no_action_or_exec_or_argv_values_are_echoed(self):
        payload = repr(compose().to_dict())
        for secret in ("SECRETDISPLAY", "SECRETEXECVALUE", "secret-icon",
                       "SecretAction", "NewWindow", EXECUTABLE, "--new-window"):
            with self.subTest(secret=secret):
                self.assertNotIn(secret, payload)

    def test_to_dict_shape(self):
        self.assertEqual(set(compose().to_dict()), {
            "status", "reason", "declared_count", "action_count",
            "argv_length", "claims"})

    def test_record_is_frozen(self):
        with self.assertRaises(FrozenInstanceError):
            compose().action_count = 99

    def test_no_process_spawner_import(self):
        with open(preview_mod.__file__, encoding="utf-8") as handle:
            source = handle.read()
        self.assertNotIn("subprocess", source)
        self.assertNotIn("Popen", source)
        self.assertNotIn("os.system", source)

    def test_entry_without_actions_is_approved_with_zero_counts(self):
        result = compose("[Desktop Entry]\nType=Application\nName=Example\n")
        self.assertEqual(result.declared_count, 0)
        self.assertEqual(result.action_count, 0)
        self.assertEqual(result.claims, FIXED_CLAIMS)


class DenialTests(unittest.TestCase):
    def test_invalid_actions_are_denied_without_problem_echo(self):
        text = ENTRY.replace("Actions=NewWindow;SecretAction;",
                             "Actions=NewWindow;Missing;")
        result = compose(text)
        assert_terse_denial(
            self, result,
            STATUS_DENIED, REASON_INVALID_ACTIONS, _DENIAL_ZERO_FIELDS)
        self.assertNotIn("Missing", repr(result.to_dict()))

    def test_unapproved_action_is_denied_without_echo(self):
        result = compose(allowed_action_ids=("NewWindow",))
        assert_terse_denial(
            self, result,
            STATUS_DENIED, REASON_UNAPPROVED_ACTION, _DENIAL_ZERO_FIELDS)
        self.assertNotIn("SecretAction", repr(result.to_dict()))

    def test_field_code_exec_is_denied(self):
        text = ENTRY.replace("--secret SECRETEXECVALUE", "--secret %U")
        assert_terse_denial(
            self, compose(text),
            STATUS_DENIED, REASON_UNSAFE_EXEC, _DENIAL_ZERO_FIELDS)

    def test_shell_metacharacter_exec_is_denied(self):
        text = ENTRY.replace("--secret SECRETEXECVALUE", "--secret;echo")
        assert_terse_denial(
            self, compose(text),
            STATUS_DENIED, REASON_UNSAFE_EXEC, _DENIAL_ZERO_FIELDS)

    def test_unapproved_executable_is_denied(self):
        assert_terse_denial(
            self, compose(allowed_executables=("/usr/bin/other",)),
            STATUS_DENIED, REASON_INVALID_ARGV, _DENIAL_ZERO_FIELDS)

    def test_wrong_text_type_is_denied(self):
        assert_terse_denial(
            self, compose(7),
            STATUS_DENIED, REASON_INVALID_INPUT, _DENIAL_ZERO_FIELDS)

    def test_source_disagreement_is_fault_injected(self):
        with patch.object(preview_mod, "build_launch_argv",
                          return_value=("SECRET-ARGV-TOKEN",)):
            result = compose()
        assert_terse_denial(
            self, result,
            STATUS_DENIED, REASON_SOURCE_DISAGREEMENT, _DENIAL_ZERO_FIELDS)
        self.assertNotIn("SECRET-ARGV-TOKEN", repr(result.to_dict()))


if __name__ == "__main__":
    unittest.main()
