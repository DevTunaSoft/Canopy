"""Offline unit tests for launch-environment and report redaction.

Nothing is read from the real environment: each case passes an explicit
mapping or report and asserts the bounded, scrubbed output.
"""
import unittest

from canopy_features.security import launch_env_redaction as redaction


class TextTests(unittest.TestCase):
    def test_secret_assignments_and_bearer_credentials_are_scrubbed(self):
        text = redaction.redact_text(
            "Authorization: Bearer abc123 and password=hunter2")
        self.assertEqual(
            text, "Authorization: Bearer [REDACTED] and password=[REDACTED]")
        self.assertNotIn("abc123", text)
        self.assertNotIn("hunter2", text)

    def test_url_userinfo_and_api_key_spellings_are_scrubbed(self):
        text = redaction.redact_text("https://user:pw123@example.com/x")
        self.assertEqual(text, "https://user:[REDACTED]@example.com/x")
        self.assertIn(
            "OPENAI_API_KEY=[REDACTED]",
            redaction.redact_text("OPENAI_API_KEY=sk-live-9"),
        )

    def test_scalar_values_are_rendered_and_long_text_is_truncated(self):
        self.assertEqual(redaction.redact_text(None), "")
        self.assertEqual(redaction.redact_text(True), "true")
        self.assertEqual(redaction.redact_text(12), "12")
        long_text = "a" * (redaction.MAX_TEXT_BYTES + 10)
        result = redaction.redact_text(long_text)
        self.assertTrue(result.endswith(redaction.TRUNCATED))
        self.assertLessEqual(
            len(result.encode("utf-8")), redaction.MAX_TEXT_BYTES + len(redaction.TRUNCATED))


class EnvironmentTests(unittest.TestCase):
    def test_sensitive_names_are_replaced_whole(self):
        environment = {"HOME": "/home/x", "OPENAI_API_KEY": "sk-live-9",
                       "XDG_SESSION_TYPE": "wayland"}
        safe = redaction.redact_environment(environment)
        self.assertEqual(safe["HOME"], "/home/x")
        self.assertEqual(safe["XDG_SESSION_TYPE"], "wayland")
        self.assertEqual(safe["OPENAI_API_KEY"], redaction.REDACTED)
        self.assertNotIn("sk-live-9", str(safe))

    def test_a_secret_in_a_benign_field_is_still_scrubbed(self):
        safe = redaction.redact_environment({"CANOPY_CMD": "run --token=abc"})
        self.assertEqual(safe["CANOPY_CMD"], "run --token=[REDACTED]")

    def test_the_input_mapping_is_not_mutated(self):
        environment = {"OPENAI_API_KEY": "sk-live-9"}
        redaction.redact_environment(environment)
        self.assertEqual(environment, {"OPENAI_API_KEY": "sk-live-9"})


class ReportTests(unittest.TestCase):
    def test_nested_reports_are_scrubbed_key_by_key(self):
        report = redaction.redact_report({
            "command": "run --token=abc",
            "environment": {"TOKEN": "abc"},
            "history": ["password=hunter2"],
        })
        self.assertFalse(report.truncated)
        self.assertEqual(report.data["command"], "run --token=[REDACTED]")
        self.assertEqual(report.data["environment"]["TOKEN"], redaction.REDACTED)
        self.assertEqual(report.data["history"], ["password=[REDACTED]"])

    def test_deep_nesting_and_long_sequences_are_truncated_visibly(self):
        deep = current = {}
        for _ in range(redaction.MAX_DEPTH + 2):
            current["next"] = {}
            current = current["next"]
        self.assertTrue(redaction.redact_report(deep).truncated)
        long_list = ["x"] * (redaction.MAX_ITEMS + 1)
        report = redaction.redact_report({"items": long_list})
        self.assertTrue(report.truncated)
        self.assertEqual(report.data["items"][-1], redaction.TRUNCATED)

    def test_scalar_report_is_returned_scrubbed(self):
        report = redaction.redact_report("token=abc")
        self.assertEqual(report.data, "token=[REDACTED]")
        with self.assertRaises(redaction.RedactionError):
            report.as_dict()


class RefusalTests(unittest.TestCase):
    def test_non_mapping_environments_and_bad_keys_are_refused(self):
        with self.assertRaises(redaction.RedactionError):
            redaction.redact_environment(["HOME=/home/x"])
        with self.assertRaises(redaction.RedactionError):
            redaction.redact_environment({1: "value"})
        with self.assertRaises(redaction.RedactionError):
            redaction.redact_environment({"A\x00B": "value"})

    def test_oversized_environment_is_refused_not_truncated(self):
        too_many = {"K%d" % index: "v" for index in range(redaction.MAX_ENV_ITEMS + 1)}
        with self.assertRaises(redaction.RedactionError):
            redaction.redact_environment(too_many)

    def test_unrepresentable_text_and_field_names_are_refused(self):
        with self.assertRaises(redaction.RedactionError):
            redaction.redact_text(object())
        with self.assertRaises(redaction.RedactionError):
            redaction.is_sensitive_name(1)
        with self.assertRaises(redaction.RedactionError):
            redaction.is_sensitive_name("a\x00b")

    def test_a_redacted_report_requires_supported_data(self):
        with self.assertRaises(redaction.RedactionError):
            redaction.RedactedReport(3)
        with self.assertRaises(redaction.RedactionError):
            redaction.RedactedReport({}, truncated="yes")


if __name__ == "__main__":
    unittest.main()
