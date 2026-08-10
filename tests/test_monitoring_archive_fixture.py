import hashlib
import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_PATH = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS_PATH))

from harnesslib import validation


class MonitoringArchiveFixtureTests(unittest.TestCase):
    def test_non_archive_shapes_are_ignored(self):
        cases = (
            None,
            [],
            {},
            {"archive_start_year": True, "archive_history": []},
            {"archive_start_year": 2024, "archive_history": "invalid"},
        )

        for value in cases:
            with self.subTest(value=value):
                self.assertEqual(
                    validation.admission_monitoring_archive_errors(
                        value,
                        {},
                        current_date=date(2026, 8, 10),
                    ),
                    [],
                )

    def test_invalid_entries_are_skipped_and_missing_archive_is_reported(self):
        monitoring = {
            "archive_start_year": 2024,
            "archive_history": [
                None,
                {"year": True, "sha256": "0" * 64},
                {"year": 2024, "sha256": 42},
                {"year": 2024, "sha256": "0" * 64},
            ],
        }

        with tempfile.TemporaryDirectory() as directory:
            missing = Path(directory) / "missing.json"
            with patch.object(
                validation,
                "resolve_data_path",
                return_value=missing,
            ):
                errors = validation.admission_monitoring_archive_errors(
                    monitoring,
                    {},
                    current_date=date(2026, 8, 10),
                )

        self.assertEqual(len(errors), 1)
        self.assertIn("缺少", errors[0])

    def test_archive_read_failure_is_reported(self):
        archive_path = MagicMock()
        archive_path.is_file.return_value = True
        archive_path.read_bytes.side_effect = OSError("fixture read failure")
        monitoring = {
            "archive_start_year": 2024,
            "archive_history": [{"year": 2024, "sha256": "0" * 64}],
        }

        with patch.object(
            validation,
            "resolve_data_path",
            return_value=archive_path,
        ):
            errors = validation.admission_monitoring_archive_errors(
                monitoring,
                {},
                current_date=date(2026, 8, 10),
            )

        self.assertTrue(any("无法读取" in error for error in errors), errors)

    def test_bad_archive_bytes_fail_closed(self):
        payloads = (b"\xff", b"{")

        for payload in payloads:
            with self.subTest(payload=payload):
                with tempfile.TemporaryDirectory() as directory:
                    archive_path = Path(directory) / "archive.json"
                    archive_path.write_bytes(payload)
                    monitoring = {
                        "archive_start_year": 2024,
                        "archive_history": [
                            {"year": 2024, "sha256": "0" * 64}
                        ],
                    }
                    with patch.object(
                        validation,
                        "resolve_data_path",
                        return_value=archive_path,
                    ):
                        errors = validation.admission_monitoring_archive_errors(
                            monitoring,
                            {},
                            current_date=date(2026, 8, 10),
                        )

                self.assertTrue(
                    any("SHA-256" in error for error in errors),
                    errors,
                )
                self.assertTrue(
                    any("UTF-8 JSON" in error for error in errors),
                    errors,
                )

    def test_archive_top_level_must_be_an_object(self):
        payload = b"[]"
        monitoring = {
            "archive_start_year": 2024,
            "archive_history": [
                {
                    "year": 2024,
                    "sha256": hashlib.sha256(payload).hexdigest(),
                }
            ],
        }

        with tempfile.TemporaryDirectory() as directory:
            archive_path = Path(directory) / "archive.json"
            archive_path.write_bytes(payload)
            with patch.object(
                validation,
                "resolve_data_path",
                return_value=archive_path,
            ):
                errors = validation.admission_monitoring_archive_errors(
                    monitoring,
                    {},
                    current_date=date(2026, 8, 10),
                )

        self.assertTrue(any("顶层必须是对象" in error for error in errors))

    def test_archive_metadata_and_nested_validation_are_bound(self):
        archived = {
            "target_admission_year": 2023,
            "archive_start_year": 2023,
            "archive_history": [{"unexpected": True}],
        }
        payload = json.dumps(archived).encode("utf-8")
        monitoring = {
            "archive_start_year": 2024,
            "archive_history": [
                {
                    "year": 2024,
                    "sha256": hashlib.sha256(payload).hexdigest(),
                }
            ],
        }

        with tempfile.TemporaryDirectory() as directory:
            archive_path = Path(directory) / "archive.json"
            archive_path.write_bytes(payload)
            with (
                patch.object(
                    validation,
                    "resolve_data_path",
                    return_value=archive_path,
                ),
                patch.object(
                    validation,
                    "admission_monitoring_validation_errors",
                    return_value=["nested schema error"],
                ) as schema_check,
                patch.object(
                    validation,
                    "monitor_check_fingerprint_errors",
                    return_value=["nested fingerprint error"],
                ) as fingerprint_check,
            ):
                errors = validation.admission_monitoring_archive_errors(
                    monitoring,
                    {},
                    current_date=date(2026, 8, 10),
                )

        self.assertTrue(any("target_admission_year" in error for error in errors))
        self.assertTrue(any("archive_start_year" in error for error in errors))
        self.assertTrue(any("完整前缀" in error for error in errors))
        self.assertTrue(any("nested schema error" in error for error in errors))
        self.assertTrue(any("nested fingerprint error" in error for error in errors))
        schema_check.assert_called_once()
        fingerprint_check.assert_called_once()

    def test_valid_archive_passes_without_errors(self):
        archived = {
            "target_admission_year": 2024,
            "archive_start_year": 2024,
            "archive_history": [],
        }
        payload = json.dumps(archived).encode("utf-8")
        monitoring = {
            "archive_start_year": 2024,
            "archive_history": [
                {
                    "year": 2024,
                    "sha256": hashlib.sha256(payload).hexdigest(),
                }
            ],
        }

        with tempfile.TemporaryDirectory() as directory:
            archive_path = Path(directory) / "archive.json"
            archive_path.write_bytes(payload)
            with (
                patch.object(
                    validation,
                    "resolve_data_path",
                    return_value=archive_path,
                ),
                patch.object(
                    validation,
                    "admission_monitoring_validation_errors",
                    return_value=[],
                ),
                patch.object(
                    validation,
                    "monitor_check_fingerprint_errors",
                    return_value=[],
                ),
            ):
                errors = validation.admission_monitoring_archive_errors(
                    monitoring,
                    {},
                    current_date=date(2026, 8, 10),
                )

        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
