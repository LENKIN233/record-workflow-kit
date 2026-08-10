import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch


SOURCE_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE_ROOT / "scripts"))

from harnesslib import migration_v5
from harnesslib.core import HarnessError, file_lock
from harnesslib.migration_v5 import (
    APPLY_ORDER,
    minimum_v5_validation_errors,
    prepare_v4_to_v5,
    run_v4_to_v5,
)


class FixtureModeMigrationV5Tests(unittest.TestCase):
    def make_project(self, study_logs: bytes = b"") -> Path:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name) / "fixture-project"
        (root / "config").mkdir(parents=True)
        (root / "data").mkdir()
        self.write_json(
            root / "config/project.json",
            {
                "schema_version": 4,
                "harness_version": "0.5.0",
                "project": "generic migration fixture",
                "target_institution_working_name": "fixture organization",
                "exam_cycle": {
                    "initial_exam_year": 2030,
                    "admission_year": 2031,
                },
                "required_subjects": ["fixture subject"],
                "research_categories": ["research"],
                "source_stale_after_days": 90,
                "source_capture_max_bytes": 4096,
                "source_capture_timeout_seconds": 10,
                "source_capture_private_host_allowlist": [],
                "required_official_publishers": ["fixture publisher"],
                "official_domain_suffixes": ["example.org"],
                "adjacent_material_directories": ["../fixture-materials"],
                "created_at": "2030-01-02",
                "timezone": "UTC",
                "public_projection": {"mode": "fixture"},
            },
        )
        self.write_json(
            root / "data/programs.json",
            {
                "schema_version": 4,
                "programs": [],
                "notes": ["generic fixture"],
            },
        )
        self.write_jsonl(
            root / "data/tasks.jsonl",
            [
                {
                    "id": "TASK-9001",
                    "title": "fixture task",
                    "acceptance_criteria": [
                        {
                            "id": "AC-01",
                            "description": "fixture criterion",
                            "status": "passed",
                            "evidence": ["docs/evidence.md"],
                            "passed_at": "2030-01-02T03:04:05+00:00",
                        },
                        {
                            "id": "AC-02",
                            "description": "pending fixture criterion",
                            "status": "pending",
                            "evidence": [],
                            "passed_at": None,
                        },
                    ],
                }
            ],
        )
        self.write_jsonl(
            root / "data/syllabus_atoms.jsonl",
            [self.syllabus_atom()],
        )
        (root / "data/study_logs.jsonl").write_bytes(study_logs)
        return root

    @staticmethod
    def syllabus_atom() -> dict[str, object]:
        return {
            "id": "FX-M1-01",
            "subject_code": "999",
            "subject_name": "fixture subject",
            "module_id": "FX-M1",
            "module_name": "fixture module",
            "source_id": "SRC-9001",
            "official_pages": [1, 2],
            "official_locator": "fixture locator",
            "title": "fixture atom",
            "primary_unit": "U1",
            "reinforcement_units": ["U2"],
        }

    @staticmethod
    def jsonl_bytes(records: list[dict[str, object]]) -> bytes:
        return (
            "".join(
                json.dumps(record, separators=(",", ":")) + "\n"
                for record in records
            )
        ).encode("utf-8")

    @staticmethod
    def write_json(path: Path, value: object) -> None:
        path.write_text(
            json.dumps(value, indent=2) + "\n",
            encoding="utf-8",
        )

    @classmethod
    def write_jsonl(
        cls,
        path: Path,
        records: list[dict[str, object]],
    ) -> None:
        path.write_bytes(cls.jsonl_bytes(records))

    @staticmethod
    def read_json(path: Path) -> object:
        return json.loads(path.read_text(encoding="utf-8"))

    @staticmethod
    def read_jsonl(path: Path) -> list[dict[str, object]]:
        return [
            json.loads(line)
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    def atom_seed(self) -> bytes:
        return self.jsonl_bytes([self.syllabus_atom()])

    def manifest_path(self, root: Path) -> Path:
        return root / ".harness-migrations/v4-to-v5/manifest.json"

    def downgrade_manifest(
        self,
        root: Path,
        version: int,
        *,
        status: str = "complete",
    ) -> None:
        path = self.manifest_path(root)
        manifest = self.read_json(path)
        self.assertIsInstance(manifest, dict)
        manifest["manifest_version"] = version
        manifest["status"] = status
        if version == 2:
            del manifest["files"]["data/syllabus_atoms.jsonl"]
        self.write_json(path, manifest)

    def test_fixture_migration_builds_complete_contract(self):
        legacy_log = b'{"id":"LOG-9001","minutes":25}\n'
        root = self.make_project(legacy_log)

        outcome = run_v4_to_v5(root)

        self.assertEqual(outcome, "prepared_and_applied")
        self.assertEqual(
            (root / "data/study_logs.jsonl").read_bytes(),
            legacy_log,
        )
        self.assertEqual(
            (root / "data/learning_records.jsonl").read_bytes(),
            b"",
        )
        config = self.read_json(root / "config/project.json")
        self.assertEqual(config["schema_version"], 5)
        self.assertEqual(config["harness_version"], "0.6.0")
        self.assertEqual(config["public_projection"], {"mode": "fixture"})
        programs = self.read_json(root / "data/programs.json")
        self.assertEqual(programs["schema_version"], 5)
        self.assertEqual(
            programs["admission_lifecycle"],
            {
                "artifact_schema_version": 1,
                "batch_count": 0,
                "last_batch_id": None,
                "head_digest": "0" * 64,
                "batches": [],
            },
        )
        tasks = self.read_jsonl(root / "data/tasks.jsonl")
        self.assertEqual(
            [
                criterion["record_evidence"]
                for criterion in tasks[0]["acceptance_criteria"]
            ],
            [[], []],
        )
        self.assertEqual(
            self.read_jsonl(root / "data/syllabus_atoms.jsonl"),
            [self.syllabus_atom()],
        )
        manifest = self.read_json(self.manifest_path(root))
        self.assertEqual(manifest["manifest_version"], 4)
        self.assertEqual(manifest["status"], "complete")
        self.assertEqual(set(manifest["files"]), set(APPLY_ORDER))
        learning = manifest["files"]["data/learning_records.jsonl"]
        self.assertEqual(learning["original_kind"], "absent")
        self.assertIsNone(learning["original_file"])
        self.assertEqual(minimum_v5_validation_errors(root), [])

    def test_fixture_mode_imports_and_runs_without_optional_validator(self):
        root = self.make_project()
        code = """
import builtins
import sys
from pathlib import Path

real_import = builtins.__import__

def isolated_import(name, globals=None, locals=None, fromlist=(), level=0):
    if name.endswith("validators.admissions"):
        raise ModuleNotFoundError(name)
    return real_import(name, globals, locals, fromlist, level)

builtins.__import__ = isolated_import
from harnesslib.migration_v5 import run_v4_to_v5
print(run_v4_to_v5(Path(sys.argv[1])))
"""
        environment = os.environ.copy()
        environment["PYTHONPATH"] = os.pathsep.join(
            [
                str(SOURCE_ROOT / "scripts"),
                environment.get("PYTHONPATH", ""),
            ]
        )

        result = subprocess.run(
            [sys.executable, "-c", code, str(root)],
            text=True,
            capture_output=True,
            check=False,
            env=environment,
        )

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("prepared_and_applied", result.stdout)

    def test_valid_v5_without_manifest_is_detected(self):
        root = self.make_project()
        self.assertEqual(run_v4_to_v5(root), "prepared_and_applied")
        shutil.rmtree(root / ".harness-migrations")
        finalizer = Mock()

        outcome = run_v4_to_v5(root, finalize=finalizer)

        self.assertEqual(outcome, "already_v5")
        finalizer.assert_called_once_with()
        self.assertFalse((root / ".harness-migrations").exists())

    def test_complete_rerun_preserves_valid_v5_writes(self):
        root = self.make_project()
        self.assertEqual(run_v4_to_v5(root), "prepared_and_applied")
        (root / "data/learning_records.jsonl").write_bytes(
            b'{"id":"LR-9001"}\n'
        )
        tasks = self.read_jsonl(root / "data/tasks.jsonl")
        tasks[0]["acceptance_criteria"][0]["record_evidence"] = [
            "LR-9001"
        ]
        self.write_jsonl(root / "data/tasks.jsonl", tasks)

        outcome = run_v4_to_v5(root)

        self.assertEqual(outcome, "already_complete")
        self.assertEqual(
            self.read_jsonl(root / "data/learning_records.jsonl"),
            [{"id": "LR-9001"}],
        )

    def test_partially_applied_prefix_resumes_from_manifest(self):
        root = self.make_project()
        manifest, prepared_now = prepare_v4_to_v5(root)
        self.assertTrue(prepared_now)
        state_directory = root / ".harness-migrations/v4-to-v5"
        for relative_path in APPLY_ORDER[:2]:
            target_name = manifest["files"][relative_path]["target_file"]
            (root / relative_path).parent.mkdir(parents=True, exist_ok=True)
            (root / relative_path).write_bytes(
                (state_directory / target_name).read_bytes()
            )

        outcome = run_v4_to_v5(root)

        self.assertEqual(outcome, "resumed")
        self.assertEqual(
            self.read_json(self.manifest_path(root))["status"],
            "complete",
        )
        self.assertEqual(minimum_v5_validation_errors(root), [])

    def test_manual_third_state_stops_before_additional_writes(self):
        root = self.make_project()
        original_config = (root / "config/project.json").read_bytes()
        original_programs = (root / "data/programs.json").read_bytes()
        prepare_v4_to_v5(root)
        (root / "data/tasks.jsonl").write_bytes(b'{"manual":true}\n')

        with self.assertRaises(HarnessError):
            run_v4_to_v5(root)

        self.assertFalse((root / "data/learning_records.jsonl").exists())
        self.assertEqual(
            (root / "config/project.json").read_bytes(),
            original_config,
        )
        self.assertEqual(
            (root / "data/programs.json").read_bytes(),
            original_programs,
        )

    def test_validation_failure_rolls_back_and_can_resume(self):
        root = self.make_project(b'{"legacy":true}\n')
        original = {
            relative_path: (root / relative_path).read_bytes()
            for relative_path in APPLY_ORDER
            if (root / relative_path).exists()
        }

        with self.assertRaises(HarnessError):
            run_v4_to_v5(
                root,
                validate_target=lambda: ["injected validation failure"],
            )

        self.assertFalse((root / "data/learning_records.jsonl").exists())
        for relative_path, content in original.items():
            self.assertEqual((root / relative_path).read_bytes(), content)
        self.assertEqual(
            self.read_json(self.manifest_path(root))["status"],
            "rolled_back",
        )

        self.assertEqual(run_v4_to_v5(root), "resumed")
        self.assertEqual(
            self.read_json(self.manifest_path(root))["status"],
            "complete",
        )

    def test_finalizer_failure_restores_data_and_generated_report(self):
        root = self.make_project()
        report_path = root / "docs/generated/status.md"
        report_path.parent.mkdir(parents=True)
        report_path.write_text("legacy report\n", encoding="utf-8")
        original = {
            relative_path: (root / relative_path).read_bytes()
            for relative_path in APPLY_ORDER
            if (root / relative_path).exists()
        }

        def failing_finalizer() -> None:
            report_path.write_text("new report\n", encoding="utf-8")
            raise RuntimeError("report generation failed")

        with self.assertRaises(HarnessError):
            run_v4_to_v5(root, finalize=failing_finalizer)

        self.assertEqual(
            report_path.read_text(encoding="utf-8"),
            "legacy report\n",
        )
        self.assertFalse((root / "data/learning_records.jsonl").exists())
        for relative_path, content in original.items():
            self.assertEqual((root / relative_path).read_bytes(), content)
        self.assertEqual(
            self.read_json(self.manifest_path(root))["status"],
            "rolled_back",
        )

    def test_complete_marker_failure_rolls_back(self):
        root = self.make_project()
        original = {
            relative_path: (root / relative_path).read_bytes()
            for relative_path in APPLY_ORDER
            if (root / relative_path).exists()
        }
        real_write_manifest = migration_v5._write_manifest

        def fail_complete_marker(path, manifest):
            if manifest.get("status") == "complete":
                raise OSError("complete marker unavailable")
            return real_write_manifest(path, manifest)

        with patch.object(
            migration_v5,
            "_write_manifest",
            side_effect=fail_complete_marker,
        ):
            with self.assertRaises(HarnessError):
                run_v4_to_v5(root)

        self.assertFalse((root / "data/learning_records.jsonl").exists())
        for relative_path, content in original.items():
            self.assertEqual((root / relative_path).read_bytes(), content)
        self.assertEqual(
            self.read_json(self.manifest_path(root))["status"],
            "rolled_back",
        )

    def test_fixture_preflight_rejects_invalid_inputs_without_state(self):
        cases = (
            "existing-learning-ledger",
            "invalid-projection",
            "invalid-atoms",
            "invalid-tasks",
            "invalid-programs",
        )
        for case in cases:
            with self.subTest(case=case):
                root = self.make_project()
                if case == "existing-learning-ledger":
                    (root / "data/learning_records.jsonl").write_bytes(b"")
                elif case == "invalid-projection":
                    config_path = root / "config/project.json"
                    config = self.read_json(config_path)
                    config["public_projection"] = {
                        "mode": "fixture",
                        "extra": True,
                    }
                    self.write_json(config_path, config)
                elif case == "invalid-atoms":
                    atom = self.syllabus_atom()
                    atom["official_pages"] = []
                    self.write_jsonl(
                        root / "data/syllabus_atoms.jsonl",
                        [atom],
                    )
                elif case == "invalid-tasks":
                    tasks = self.read_jsonl(root / "data/tasks.jsonl")
                    tasks[0]["acceptance_criteria"][0]["evidence"] = "bad"
                    self.write_jsonl(root / "data/tasks.jsonl", tasks)
                else:
                    programs_path = root / "data/programs.json"
                    programs = self.read_json(programs_path)
                    programs["schema_version"] = 3
                    self.write_json(programs_path, programs)

                with self.assertRaises(HarnessError):
                    run_v4_to_v5(root)

                self.assertFalse((root / ".harness-migrations").exists())

    def test_tampered_state_payload_or_path_is_rejected(self):
        for case in ("payload", "path"):
            with self.subTest(case=case):
                root = self.make_project()
                manifest, _ = prepare_v4_to_v5(root)
                entry = manifest["files"]["data/tasks.jsonl"]
                state_directory = root / ".harness-migrations/v4-to-v5"
                if case == "payload":
                    (state_directory / entry["target_file"]).write_bytes(
                        b'{"tampered":true}\n'
                    )
                else:
                    manifest_path = self.manifest_path(root)
                    stored = self.read_json(manifest_path)
                    stored["files"]["data/tasks.jsonl"]["target_file"] = (
                        "../outside.target"
                    )
                    self.write_json(manifest_path, stored)

                with self.assertRaises(HarnessError):
                    run_v4_to_v5(root)

                self.assertFalse(
                    (root / "data/learning_records.jsonl").exists()
                )

    def test_complete_legacy_manifests_remain_readable(self):
        for version in (2, 3):
            with self.subTest(version=version):
                root = self.make_project()
                self.assertEqual(
                    run_v4_to_v5(root),
                    "prepared_and_applied",
                )
                self.downgrade_manifest(root, version)

                self.assertEqual(run_v4_to_v5(root), "already_complete")

    def test_complete_legacy_v2_contract_upgrades_transactionally(self):
        root = self.make_project()
        self.assertEqual(run_v4_to_v5(root), "prepared_and_applied")
        self.downgrade_manifest(root, 2)
        (root / "data/syllabus_atoms.jsonl").unlink()
        (root / "data/learning_records.jsonl").unlink()
        programs_path = root / "data/programs.json"
        programs = self.read_json(programs_path)
        del programs["admission_lifecycle"]
        self.write_json(programs_path, programs)
        tasks_path = root / "data/tasks.jsonl"
        tasks = self.read_jsonl(tasks_path)
        for criterion in tasks[0]["acceptance_criteria"]:
            criterion.pop("record_evidence")
        self.write_jsonl(tasks_path, tasks)
        config_path = root / "config/project.json"
        config = self.read_json(config_path)
        del config["research_categories"]
        del config["public_projection"]
        self.write_json(config_path, config)

        outcome = run_v4_to_v5(
            root,
            syllabus_atoms_content=self.atom_seed(),
            research_categories=["research"],
            public_projection={"mode": "fixture"},
        )

        self.assertEqual(outcome, "resumed")
        manifest = self.read_json(self.manifest_path(root))
        self.assertEqual(manifest["manifest_version"], 4)
        self.assertEqual(manifest["status"], "complete")
        self.assertTrue(
            (
                root
                / ".harness-migrations/v4-to-v5/"
                "legacy-v2-complete.manifest.json"
            ).is_file()
        )
        self.assertEqual(minimum_v5_validation_errors(root), [])
        self.assertEqual(run_v4_to_v5(root), "already_complete")

    def test_incomplete_legacy_manifest_never_resumes(self):
        for version in (2, 3):
            with self.subTest(version=version):
                root = self.make_project()
                self.assertEqual(
                    run_v4_to_v5(root),
                    "prepared_and_applied",
                )
                self.downgrade_manifest(root, version, status="applied")
                before = {
                    relative_path: (root / relative_path).read_bytes()
                    for relative_path in (
                        "data/learning_records.jsonl",
                        "data/tasks.jsonl",
                        "data/programs.json",
                        "config/project.json",
                    )
                }

                with self.assertRaises(HarnessError):
                    run_v4_to_v5(root)

                self.assertEqual(
                    {
                        relative_path: (root / relative_path).read_bytes()
                        for relative_path in before
                    },
                    before,
                )

    def test_minimum_validator_reports_corrupt_fixture_contract(self):
        root = self.make_project()
        self.assertEqual(run_v4_to_v5(root), "prepared_and_applied")
        config_path = root / "config/project.json"
        config = self.read_json(config_path)
        config["harness_version"] = "0.0.0"
        config["research_categories"] = ["duplicate", "duplicate"]
        config["public_projection"] = {"mode": "fixture", "extra": True}
        self.write_json(config_path, config)
        programs_path = root / "data/programs.json"
        programs = self.read_json(programs_path)
        programs["admission_lifecycle"]["batch_count"] = 1
        programs["admission_lifecycle"]["head_digest"] = None
        self.write_json(programs_path, programs)
        tasks = self.read_jsonl(root / "data/tasks.jsonl")
        tasks[0]["acceptance_criteria"][0]["record_evidence"] = [""]
        self.write_jsonl(root / "data/tasks.jsonl", tasks)
        (root / "data/learning_records.jsonl").write_bytes(b"not-json\n")
        atom = self.syllabus_atom()
        atom["reinforcement_units"] = ["U1"]
        self.write_jsonl(root / "data/syllabus_atoms.jsonl", [atom])

        errors = minimum_v5_validation_errors(root)

        self.assertGreaterEqual(len(errors), 7)
        self.assertTrue(any("harness_version" in error for error in errors))
        self.assertTrue(any("batch_count" in error for error in errors))
        self.assertTrue(any("record_evidence" in error for error in errors))

    def test_migration_cli_help_exposes_explicit_inputs(self):
        result = subprocess.run(
            [sys.executable, "scripts/migrate_v4_to_v5.py", "--help"],
            cwd=SOURCE_ROOT,
            text=True,
            capture_output=True,
            check=False,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--syllabus-atoms", result.stdout)
        self.assertIn("--admission-monitoring", result.stdout)
        self.assertIn("--research-category", result.stdout)
        self.assertIn("--public-projection-config", result.stdout)

    def test_external_lock_serializes_fixture_migration(self):
        root = self.make_project()
        code = (
            "import sys\n"
            "from pathlib import Path\n"
            "from harnesslib.migration_v5 import run_v4_to_v5\n"
            "print(run_v4_to_v5(Path(sys.argv[1])))\n"
        )
        environment = os.environ.copy()
        environment["PYTHONPATH"] = os.pathsep.join(
            [
                str(SOURCE_ROOT / "scripts"),
                environment.get("PYTHONPATH", ""),
            ]
        )
        with file_lock(root / ".harness.lock"):
            process = subprocess.Popen(
                [sys.executable, "-c", code, str(root)],
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=environment,
            )
            try:
                with self.assertRaises(subprocess.TimeoutExpired):
                    process.wait(timeout=0.2)
            except Exception:
                process.kill()
                process.communicate(timeout=20)
                raise
        stdout, stderr = process.communicate(timeout=20)
        self.assertEqual(process.returncode, 0, stdout + stderr)
        self.assertIn("prepared_and_applied", stdout)


if __name__ == "__main__":
    unittest.main()
