import argparse
import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


SOURCE_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE_ROOT / "scripts"))

from harnesslib.commands import project as project_commands


def load_admission_test_support():
    """Load fixture builders without exposing their TestCase to discovery."""

    path = SOURCE_ROOT / "tests" / "test_admission_cli.py"
    spec = importlib.util.spec_from_file_location(
        "operational_admission_test_support",
        path,
    )
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load admission test support from {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class OperationalRegressionTests(unittest.TestCase):
    def test_combined_year_rollover_rolls_back_on_keyboard_interrupt(self):
        if not (SOURCE_ROOT / "tests" / "test_admission_cli.py").is_file():
            self.skipTest("年度监测扩展未包含在当前 fixture")
        support = load_admission_test_support()
        fixture = support.AdmissionCliTests(
            methodName=(
                "test_combined_year_rollover_restores_all_authority_files_on_failure"
            )
        )
        fixture.setUp()
        self.addCleanup(fixture.tearDown)

        monitoring = json.loads(
            (fixture.project / "data/admission_monitoring.json").read_text(
                encoding="utf-8"
            )
        )
        required_source_ids = {
            monitor["discovery_source_id"]
            for monitor in monitoring["monitors"]
        }
        for check in monitoring["checks"]:
            required_source_ids.update(check["observed_source_ids"])
            if check.get("material_source_id"):
                required_source_ids.add(check["material_source_id"])
        fixture_sources = fixture.read_jsonl("data/sources.jsonl")
        present_source_ids = {source["id"] for source in fixture_sources}
        self.assertTrue(required_source_ids <= present_source_ids)
        candidate_relative, _ = fixture.prepare_next_year_monitor_candidate(
            update_config=False
        )
        authority_paths = {
            relative: (fixture.project / relative).read_bytes()
            for relative in (
                "config/project.json",
                "data/programs.json",
                "data/admission_monitoring.json",
            )
        }
        archive_path = (
            fixture.project
            / "data"
            / "admission_monitoring_archive"
            / "2027.json"
        )
        code = "\n".join(
            (
                "import argparse",
                "from harnesslib.commands import admissions",
                "real_write = admissions.write_json",
                "def injected(path, value):",
                "    if path == admissions.CONFIG_PATH:",
                "        raise KeyboardInterrupt('injected interrupt')",
                "    return real_write(path, value)",
                "admissions.write_json = injected",
                "args = argparse.Namespace(to_year=2028, "
                f"candidate={candidate_relative!r})",
                "try:",
                "    admissions.command_admission_year_rollover(args)",
                "except BaseException as exc:",
                "    if not isinstance(exc, admissions.HarnessError):",
                "        raise",
                "    if '已回滚' not in str(exc):",
                "        raise",
                "    raise SystemExit(29)",
            )
        )
        environment = os.environ.copy()
        environment["PYTHONPATH"] = str(fixture.project / "scripts")

        result = subprocess.run(
            [sys.executable, "-c", code],
            cwd=fixture.project,
            text=True,
            capture_output=True,
            check=False,
            env=environment,
        )

        self.assertEqual(result.returncode, 29, result.stdout + result.stderr)
        self.assertEqual(
            {
                relative: (fixture.project / relative).read_bytes()
                for relative in authority_paths
            },
            authority_paths,
        )
        self.assertFalse(archive_path.exists())

    def test_coverage_reports_after_test_failure(self):
        with tempfile.TemporaryDirectory() as temporary:
            worktree = Path(temporary)
            fake_python = worktree / "fake-python"
            call_log = worktree / "calls.log"
            fake_python.write_text(
                "#!/bin/sh\n"
                "printf '%s\\n' \"$*\" >> \"$CALL_LOG\"\n"
                "case \"$*\" in\n"
                "  '-m coverage run '*) exit 7 ;;\n"
                "esac\n"
                "exit 0\n",
                encoding="utf-8",
            )
            fake_python.chmod(0o755)
            environment = os.environ.copy()
            environment["CALL_LOG"] = str(call_log)

            result = subprocess.run(
                [
                    "make",
                    "-f",
                    str(SOURCE_ROOT / "Makefile"),
                    "coverage",
                    f"PYTHON={fake_python}",
                ],
                cwd=worktree,
                text=True,
                capture_output=True,
                check=False,
                env=environment,
            )

            self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(
                call_log.read_text(encoding="utf-8").splitlines(),
                [
                    "-m coverage erase",
                    "-m coverage run -m unittest discover -s tests",
                    "-m coverage combine",
                    "-m coverage report",
                ],
            )

    def test_coverage_propagates_combine_failure_after_reporting(self):
        with tempfile.TemporaryDirectory() as temporary:
            worktree = Path(temporary)
            fake_python = worktree / "fake-python"
            call_log = worktree / "calls.log"
            fake_python.write_text(
                "#!/bin/sh\n"
                "printf '%s\\n' \"$*\" >> \"$CALL_LOG\"\n"
                "case \"$*\" in\n"
                "  '-m coverage combine') exit 8 ;;\n"
                "esac\n"
                "exit 0\n",
                encoding="utf-8",
            )
            fake_python.chmod(0o755)
            environment = os.environ.copy()
            environment["CALL_LOG"] = str(call_log)

            result = subprocess.run(
                [
                    "make",
                    "-f",
                    str(SOURCE_ROOT / "Makefile"),
                    "coverage",
                    f"PYTHON={fake_python}",
                ],
                cwd=worktree,
                text=True,
                capture_output=True,
                check=False,
                env=environment,
            )

            self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("Error 8", result.stderr)
            self.assertEqual(
                call_log.read_text(encoding="utf-8").splitlines(),
                [
                    "-m coverage erase",
                    "-m coverage run -m unittest discover -s tests",
                    "-m coverage combine",
                    "-m coverage report",
                ],
            )

    def test_clean_generated_removes_parallel_coverage_shards(self):
        with tempfile.TemporaryDirectory() as temporary:
            worktree = Path(temporary)
            for relative in ("scripts", "tests", "docs/generated"):
                (worktree / relative).mkdir(parents=True, exist_ok=True)
            artifacts = (
                worktree / ".coverage",
                worktree / ".coverage.worker-one",
                worktree / ".coverage.worker-two",
                worktree / "docs/generated/status.md",
            )
            for artifact in artifacts:
                artifact.write_text("generated\n", encoding="utf-8")

            result = subprocess.run(
                [
                    "make",
                    "-f",
                    str(SOURCE_ROOT / "Makefile"),
                    "clean-generated",
                ],
                cwd=worktree,
                text=True,
                capture_output=True,
                check=False,
            )

            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertTrue(all(not artifact.exists() for artifact in artifacts))

    def test_status_reads_monitoring_inside_the_authority_snapshot_lock(self):
        lock_depth = 0
        lock_entries = 0
        json_reads = []

        @contextlib.contextmanager
        def tracked_lock(*_args, **_kwargs):
            nonlocal lock_depth, lock_entries
            lock_entries += 1
            lock_depth += 1
            try:
                yield
            finally:
                lock_depth -= 1

        config = {
            "project": "operational-lock-test",
            "exam_cycle": {
                "initial_exam_year": 2026,
                "admission_year": 2027,
            },
            "required_subjects": ["模块甲", "模块乙"],
        }

        def tracked_load_json(path):
            json_reads.append((path, lock_depth))
            if path == project_commands.PROGRAMS_PATH:
                return {"programs": []}
            if path == project_commands.ADMISSION_MONITORING_PATH:
                return {"monitors": [], "checks": []}
            self.fail(f"unexpected JSON read: {path}")

        with (
            mock.patch.object(project_commands, "file_lock", tracked_lock),
            mock.patch.object(
                project_commands,
                "project_config",
                side_effect=lambda: config,
            ),
            mock.patch.object(
                project_commands,
                "load_jsonl",
                side_effect=lambda _path: [],
            ),
            mock.patch.object(
                project_commands,
                "load_json",
                side_effect=tracked_load_json,
            ),
            mock.patch.object(
                project_commands,
                "admission_monitoring_enabled",
                return_value=True,
            ),
            mock.patch.object(
                project_commands,
                "derive_monitor_status",
                return_value={},
            ),
            mock.patch.object(
                project_commands,
                "annual_material_status",
                return_value="waiting_for_publication",
            ),
            mock.patch.object(
                project_commands,
                "weekly_minutes",
                return_value=0,
            ),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            project_commands.command_status(argparse.Namespace())

        self.assertEqual(lock_entries, 1)
        self.assertEqual(lock_depth, 0)
        self.assertEqual(
            json_reads,
            [
                (project_commands.PROGRAMS_PATH, 1),
                (project_commands.ADMISSION_MONITORING_PATH, 1),
            ],
        )


if __name__ == "__main__":
    unittest.main()
