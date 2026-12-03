"""Offline unit tests for the native app-launch outcome classifier.

No process is started and no GIO call is made; the classifier is a pure
function of one recorded outcome.
"""
from dataclasses import FrozenInstanceError
import unittest

from canopy_features.apps import launch_error_contract as launch


def classify(**outcome):
    return launch.classify(launch.LaunchOutcome(**outcome))


class SuccessTests(unittest.TestCase):
    def test_explicit_request_with_no_error_is_success(self):
        result = classify(status=launch.STATUS_REQUESTED)
        self.assertEqual(result.category, launch.CATEGORY_SUCCESS)
        self.assertTrue(result.succeeded)
        self.assertTrue(result.confirmed)
        self.assertFalse(result.actionable)
        self.assertFalse(result.retryable)
        self.assertEqual(result.message_key, "launch.succeeded")

    def test_request_with_an_error_is_never_success(self):
        for outcome in (
            {"status": launch.STATUS_REQUESTED, "error_code": "IO_ERROR"},
            {"status": launch.STATUS_REQUESTED, "error_domain": "g-io-error-quark"},
        ):
            result = classify(**outcome)
            self.assertEqual(result.category, launch.CATEGORY_UNKNOWN)
            self.assertFalse(result.succeeded)
            self.assertFalse(result.confirmed)

    def test_elapsed_past_the_timeout_is_a_timeout_even_if_requested(self):
        result = classify(status=launch.STATUS_REQUESTED,
                          elapsed_ms=5000, timeout_ms=4000)
        self.assertEqual(result.category, launch.CATEGORY_TIMEOUT)
        self.assertTrue(result.retryable)
        self.assertTrue(result.actionable)
        self.assertFalse(result.succeeded)

    def test_generic_failure_and_unknown_status_are_not_success(self):
        for status in (launch.STATUS_FAILED, launch.STATUS_UNKNOWN):
            result = classify(status=status)
            self.assertEqual(result.category, launch.CATEGORY_UNKNOWN)
            self.assertFalse(result.succeeded)
            self.assertFalse(result.actionable)


class CategoryTests(unittest.TestCase):
    def test_permission_errors_map_to_denied(self):
        for outcome in (
            {"status": launch.STATUS_DENIED},
            {"status": launch.STATUS_FAILED,
             "error_code": launch.ERROR_PERMISSION_DENIED},
            {"status": launch.STATUS_FAILED,
             "error_code": launch.ERROR_NOT_AUTHORIZED},
        ):
            result = classify(**outcome)
            self.assertEqual(result.category, launch.CATEGORY_DENIED)
            self.assertEqual(result.message_key, "launch.permission_denied")
            self.assertTrue(result.actionable)

    def test_unavailable_maps_to_missing_app(self):
        result = classify(status=launch.STATUS_UNAVAILABLE)
        self.assertEqual(result.category, launch.CATEGORY_MISSING_APP)
        self.assertEqual(result.message_key, "launch.app_missing")

    def test_not_found_code_maps_to_missing_app(self):
        result = classify(status=launch.STATUS_FAILED,
                          error_code=launch.ERROR_NOT_FOUND)
        self.assertEqual(result.category, launch.CATEGORY_MISSING_APP)

    def test_disabled_rejected_and_unsupported_are_distinct(self):
        self.assertEqual(classify(status=launch.STATUS_DISABLED).category,
                         launch.CATEGORY_DISABLED)
        self.assertEqual(classify(status=launch.STATUS_REJECTED).category,
                         launch.CATEGORY_INVALID_REQUEST)
        self.assertEqual(
            classify(status=launch.STATUS_FAILED,
                     error_code=launch.ERROR_NOT_SUPPORTED).category,
            launch.CATEGORY_UNSUPPORTED)

    def test_timeout_wins_over_a_permission_error(self):
        result = classify(status=launch.STATUS_DENIED,
                          error_code=launch.ERROR_TIMED_OUT)
        self.assertEqual(result.category, launch.CATEGORY_TIMEOUT)

    def test_every_category_has_a_message_key(self):
        for category in launch.CATEGORIES:
            self.assertEqual(set(launch.MESSAGE_KEYS), launch.CATEGORIES)
            self.assertTrue(launch.MESSAGE_KEYS[category].startswith("launch."))


class MarkerTests(unittest.TestCase):
    def test_known_markers_map_to_statuses(self):
        self.assertEqual(
            launch.status_from_log_marker("CANOPY_APP_LAUNCH_REQUESTED"),
            launch.STATUS_REQUESTED)
        self.assertEqual(
            launch.status_from_log_marker("CANOPY_APP_LAUNCH_FAILED"),
            launch.STATUS_FAILED)

    def test_unknown_marker_is_unknown_not_success(self):
        self.assertEqual(launch.status_from_log_marker("SOMETHING_ELSE"),
                         launch.STATUS_UNKNOWN)


class ValidationTests(unittest.TestCase):
    def test_unknown_status_is_refused(self):
        with self.assertRaises(launch.LaunchContractError):
            launch.LaunchOutcome("launched")

    def test_oversized_token_is_refused(self):
        with self.assertRaises(launch.LaunchContractError):
            launch.LaunchOutcome("failed", error_code="x" * 65)

    def test_out_of_range_duration_is_refused(self):
        for value in (-1, launch.MAX_DURATION_MS + 1, "10"):
            with self.assertRaises(launch.LaunchContractError):
                launch.LaunchOutcome("failed", elapsed_ms=value)

    def test_classify_refuses_a_foreign_object(self):
        with self.assertRaises(launch.LaunchContractError):
            launch.classify({"status": "requested"})

    def test_classification_is_immutable(self):
        result = classify(status=launch.STATUS_REQUESTED)
        with self.assertRaises(FrozenInstanceError):
            result.category = launch.CATEGORY_UNKNOWN


if __name__ == "__main__":
    unittest.main()
