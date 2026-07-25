import fcntl
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


SOURCE_ROOT = Path(__file__).resolve().parents[1]


class CliIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        temporary_root = Path(self.temporary.name)
        self.project = temporary_root / "样例记录项目"
        shutil.copytree(
            SOURCE_ROOT,
            self.project,
            ignore=shutil.ignore_patterns(
                ".git",
                ".harness-migrations",
                ".hypothesis",
                ".venv",
                "__pycache__",
                ".coverage",
                ".coverage.*",
                ".harness.lock",
            ),
        )
        config_path = self.project / "config" / "project.json"
        config = json.loads(config_path.read_text(encoding="utf-8"))

        def extend_unique(field, values):
            config[field] = list(
                dict.fromkeys([*config.get(field, []), *values])
            )

        config["target_institution_working_name"] = "示例研究机构"
        config["required_subjects"] = ["模块甲", "模块乙"]
        extend_unique(
            "required_official_publishers",
            ["示例研究机构", "示例登记机构", "示例公共登记处"],
        )
        extend_unique(
            "official_domain_suffixes",
            ["example.org", "example.net", "registry.example.org"],
        )
        extend_unique(
            "research_categories",
            ["记录政策", "实体与负责人", "阶段一", "阶段二", "结果数据"],
        )
        extend_unique(
            "adjacent_material_directories",
            ["../模块甲", "../模块乙"],
        )
        config_path.write_text(
            json.dumps(config, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        for raw_directory in config["adjacent_material_directories"]:
            (self.project / raw_directory).resolve().mkdir(
                parents=True,
                exist_ok=True,
            )
        programs_path = self.project / "data" / "programs.json"
        programs = json.loads(programs_path.read_text(encoding="utf-8"))
        programs["institution_name"] = "示例研究机构"
        for program in programs.get("programs", []):
            program["institution"] = "示例研究机构"
        programs_path.write_text(
            json.dumps(programs, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        sources_path = self.project / "data" / "sources.jsonl"
        sources = [
            {
                "id": f"SRC-{index:04d}",
                "title": f"相邻资料 fixture {index}",
                "publisher": "待核验",
                "kind": "local",
                "url": None,
                "final_url": None,
                "redirect_chain": [],
                "local_path": (
                    f"../模块{'甲' if index == 1 else '乙'}/"
                    f"fixture-{index}.pdf"
                ),
                "snapshot_path": None,
                "published_at": None,
                "publication_note": None,
                "applicable_year": None,
                "checked_at": "2026-07-24",
                "captured_at": "2026-07-24T00:00:00+08:00",
                "verified_at": None,
                "content_type": "application/pdf",
                "content_length": None,
                "sha256": None,
                "claim": "相邻资料存在，语义与适用年份待核验。",
                "status": "captured",
                "status_reason": None,
                "status_changed_at": "2026-07-24T00:00:00+08:00",
                "created_at": "2026-07-24T00:00:00+08:00",
            }
            for index in (1, 2)
        ]
        self.external_material_paths = {}
        for source in sources:
            raw_path = source.get("local_path")
            if not raw_path:
                continue
            fixture_path = (self.project / raw_path).resolve()
            fixture_path.parent.mkdir(parents=True, exist_ok=True)
            content = (
                b"%PDF-1.4\n"
                + f"% hermetic fixture for {source['id']}\n".encode("utf-8")
                + b"%%EOF\n"
            )
            fixture_path.write_bytes(content)
            source["content_type"] = "application/pdf"
            source["content_length"] = len(content)
            source["sha256"] = hashlib.sha256(content).hexdigest()
            self.external_material_paths[source["id"]] = fixture_path
        sources_path.write_text(
            "".join(
                json.dumps(
                    source,
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
                + "\n"
                for source in sources
            ),
            encoding="utf-8",
        )
        snapshot = (
            self.project
            / "snapshots"
            / "sources"
            / "2026-07-24_integration.html"
        )
        snapshot.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(self.project / "docs" / "QUALITY.md", snapshot)
        tasks_path = self.project / "data" / "tasks.jsonl"
        tasks = [
            json.loads(line)
            for line in tasks_path.read_text(encoding="utf-8").splitlines()
            if line
        ]
        for task in tasks:
            if (
                task["id"] != "TASK-0006"
                and task.get("status") == "in_progress"
            ):
                task["status"] = "pending"
                task["started_at"] = None
                task["block_reason"] = None
                task["completed_at"] = None
        harness_task = next(task for task in tasks if task["id"] == "TASK-0006")
        harness_task["status"] = "in_progress"
        harness_task["evidence"] = []
        harness_task["block_reason"] = None
        harness_task["completed_at"] = None
        for criterion in harness_task["acceptance_criteria"]:
            criterion["status"] = "pending"
            criterion["evidence"] = []
            criterion["passed_at"] = None
        tasks_path.write_text(
            "".join(
                json.dumps(
                    task,
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
                + "\n"
                for task in tasks
            ),
            encoding="utf-8",
        )
        subprocess.run(
            [sys.executable, "scripts/harness.py", "report"],
            cwd=self.project,
            text=True,
            capture_output=True,
            check=True,
        )

    def tearDown(self):
        self.temporary.cleanup()

    def run_cli(self, *arguments, env=None):
        process_env = os.environ.copy()
        if env:
            process_env.update(env)
        return subprocess.run(
            [sys.executable, "scripts/harness.py", *arguments],
            cwd=self.project,
            text=True,
            capture_output=True,
            check=False,
            env=process_env,
        )

    def read_jsonl(self, relative_path):
        return [
            json.loads(line)
            for line in (self.project / relative_path)
            .read_text(encoding="utf-8")
            .splitlines()
            if line
        ]

    def initialize_git_repository(self, root, remote=None):
        subprocess.run(["git", "init", "-q"], cwd=root, check=True)
        if remote:
            subprocess.run(
                ["git", "remote", "add", "origin", remote],
                cwd=root,
                check=True,
            )
        subprocess.run(["git", "add", "-A"], cwd=root, check=True)
        subprocess.run(
            [
                "git",
                "-c",
                "user.name=Harness Test",
                "-c",
                "user.email=harness@example.invalid",
                "commit",
                "-qm",
                "projection fixture",
            ],
            cwd=root,
            check=True,
        )

    def prepare_public_projection_pair(
        self,
        *,
        wrong_marker=False,
        leak=False,
    ):
        remote = "https://example.invalid/public-fixture.git"
        config_path = self.project / "config" / "project.json"
        source_config = json.loads(config_path.read_text(encoding="utf-8"))
        private_sentinel = "PRIVATE" + "-SENTINEL"
        source_config["public_projection"] = {
            "mode": "source",
            "target_sibling": "../record-workflow-kit",
            "target_project": "公开合成 Fixture",
            "target_remote": remote,
            "engine_paths": [
                ".coveragerc",
                ".github/workflows/quality.yml",
            ],
            "forbidden_terms": [private_sentinel],
        }
        config_path.write_text(
            json.dumps(source_config, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

        target = self.project.parent / "record-workflow-kit"
        shutil.copytree(
            self.project,
            target,
            ignore=shutil.ignore_patterns(
                ".git",
                ".harness-migrations",
                ".hypothesis",
                ".venv",
                "__pycache__",
                ".coverage",
                ".coverage.*",
                ".harness.lock",
            ),
        )
        target_config_path = target / "config" / "project.json"
        target_config = json.loads(
            target_config_path.read_text(encoding="utf-8")
        )
        target_config["project"] = (
            "错误 Fixture" if wrong_marker else "公开合成 Fixture"
        )
        target_config["public_projection"] = {"mode": "fixture"}
        target_config_path.write_text(
            json.dumps(target_config, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        if leak:
            with (target / "README.md").open("a", encoding="utf-8") as file:
                file.write("\n" + private_sentinel + "\n")

        workflow = self.project / ".github" / "workflows" / "quality.yml"
        with workflow.open("a", encoding="utf-8") as file:
            file.write("\n# projected engine revision\n")
        (target / ".coveragerc").unlink()
        target_workflow = target / ".github" / "workflows" / "quality.yml"
        target_workflow.chmod(0o755)
        extra = target / ".github" / "workflows" / "obsolete.yml"
        extra.write_text("name: obsolete\n", encoding="utf-8")

        self.initialize_git_repository(self.project)
        self.initialize_git_repository(target, remote=remote)

        stub_directory = self.project.parent / "projection-bin"
        stub_directory.mkdir()
        make_stub = stub_directory / "make"
        make_stub.write_text(
            "#!/bin/sh\n"
            'test "$1" = "PYTHON=$EXPECTED_PYTHON"\n'
            'test "$2" = "quality-repo"\n'
            'test -z "${PYTHON+x}"\n'
            'test -z "${MAKEFLAGS+x}"\n'
            'test -z "${GNUMAKEFLAGS+x}"\n'
            'test -z "${MAKEFILES+x}"\n'
            'test -z "${MAKEOVERRIDES+x}"\n',
            encoding="utf-8",
        )
        make_stub.chmod(0o755)
        env = {
            "PATH": f"{stub_directory}{os.pathsep}{os.environ['PATH']}",
            "EXPECTED_PYTHON": sys.executable,
            "PYTHON": "/nonexistent/python-from-environment",
            "MAKEFLAGS": "PYTHON=/nonexistent/python-from-makeflags",
            "GNUMAKEFLAGS": "--warn-undefined-variables",
            "MAKEFILES": "/nonexistent/injected.mk",
            "MAKEOVERRIDES": "PYTHON",
        }
        return target, env

    def test_remote_profile_is_hermetic_without_adjacent_materials(self):
        config = json.loads(
            (self.project / "config" / "project.json").read_text(
                encoding="utf-8"
            )
        )
        for raw_directory in config["adjacent_material_directories"]:
            material_directory = (self.project / raw_directory).resolve()
            if material_directory.exists():
                material_directory.rename(
                    material_directory.with_name(
                        f"{material_directory.name}.offline"
                    )
                )

        remote = self.run_cli("check", "--profile", "remote")
        self.assertEqual(remote.returncode, 0, remote.stdout + remote.stderr)
        self.assertIn(
            "2 条仓库外引用仅校验元数据，未验证文件 bytes",
            remote.stdout,
        )

        local = self.run_cli("check", "--profile", "local")
        self.assertEqual(local.returncode, 1)
        self.assertIn("配置的资料目录不存在", local.stdout)

    def test_remote_profile_keeps_external_metadata_strict(self):
        sources_path = self.project / "data" / "sources.jsonl"
        sources = self.read_jsonl("data/sources.jsonl")
        sources[0]["sha256"] = "not-a-sha256"
        sources_path.write_text(
            "".join(
                json.dumps(
                    source,
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
                + "\n"
                for source in sources
            ),
            encoding="utf-8",
        )

        checked = self.run_cli("check", "--profile", "remote")
        self.assertEqual(checked.returncode, 1)
        self.assertIn("sha256 格式无效", checked.stdout)

    def test_local_profile_detects_external_byte_drift(self):
        self.external_material_paths["SRC-0001"].write_bytes(
            b"%PDF-1.4\n% changed fixture\n%%EOF\n"
        )

        remote = self.run_cli("check", "--profile", "remote")
        self.assertEqual(remote.returncode, 0, remote.stdout + remote.stderr)
        self.assertIn("未验证文件 bytes", remote.stdout)

        local = self.run_cli("check", "--profile", "local")
        self.assertEqual(local.returncode, 1)
        self.assertIn("sha256 与本地内容不一致", local.stdout)
        self.assertIn("content_length 与本地内容不一致", local.stdout)

    def test_remote_profile_still_verifies_repository_content_bytes(self):
        added = self.run_cli(
            "source-add",
            "--title",
            "仓库内快照测试",
            "--publisher",
            "集成测试",
            "--kind",
            "secondary",
            "--url",
            "https://example.com/repository-snapshot",
            "--claim",
            "验证仓库内 bytes 仍属于远端门禁",
        )
        self.assertEqual(added.returncode, 0, added.stderr)
        attached = self.run_cli(
            "source-attach",
            "SRC-0003",
            "--snapshot",
            "snapshots/sources/2026-07-24_integration.html",
            "--observed-url",
            "https://example.com/repository-snapshot",
            "--observed-url",
            "https://example.com/repository-snapshot-final",
        )
        self.assertEqual(attached.returncode, 0, attached.stderr)
        attached_source = self.read_jsonl("data/sources.jsonl")[-1]
        self.assertEqual(
            attached_source["redirect_chain"],
            [
                "https://example.com/repository-snapshot",
                "https://example.com/repository-snapshot-final",
            ],
        )
        snapshot_path = (
            self.project
            / attached_source["snapshot_path"]
        )
        snapshot_path.write_bytes(b"changed repository snapshot\n")

        checked = self.run_cli("check", "--profile", "remote")
        self.assertEqual(checked.returncode, 1)
        self.assertIn("sha256 与本地内容不一致", checked.stdout)
        self.assertIn("content_length 与本地内容不一致", checked.stdout)

    def test_source_criteria_program_lifecycle(self):
        premature = self.run_cli("task-done", "TASK-0006")
        self.assertEqual(premature.returncode, 2)
        self.assertIn("未通过验收条件", premature.stderr)

        added = self.run_cli(
            "source-add",
            "--title",
            "集成测试官方目录",
            "--publisher",
            "待核验",
            "--kind",
            "official",
            "--url",
            "https://records.example.org/integration-test",
            "--claim",
            "初始结论待核验",
        )
        self.assertEqual(added.returncode, 0, added.stderr)
        self.assertIn("SRC-0003", added.stdout)
        self.assertIn("registered", added.stdout)

        direct_verify = self.run_cli(
            "source-verify",
            "SRC-0003",
            "--publisher",
            "示例登记机构",
            "--year",
            "2027",
            "--publication-note",
            "页面未标注发布日期",
            "--claim",
            "2027 年记录目录列出目标实体",
        )
        self.assertEqual(direct_verify.returncode, 2)
        self.assertIn("不是 captured", direct_verify.stderr)

        attached = self.run_cli(
            "source-attach",
            "SRC-0003",
            "--snapshot",
            "snapshots/sources/2026-07-24_integration.html",
            "--observed-url",
            "https://records.example.org/integration-test",
        )
        self.assertEqual(attached.returncode, 0, attached.stderr)

        verified = self.run_cli(
            "source-verify",
            "SRC-0003",
            "--publisher",
            "示例登记机构",
            "--year",
            "2027",
            "--publication-note",
            "页面未标注发布日期",
            "--claim",
            "2027 年记录目录列出目标实体",
        )
        self.assertEqual(verified.returncode, 0, verified.stderr)
        source = self.read_jsonl("data/sources.jsonl")[-1]
        self.assertEqual(source["status"], "verified")
        self.assertEqual(source["claim"], "2027 年记录目录列出目标实体")
        self.assertIsNotNone(source["sha256"])
        shown_source = self.run_cli("source-show", "SRC-0003")
        self.assertEqual(shown_source.returncode, 0, shown_source.stderr)
        self.assertIn("2027 年记录目录列出目标实体", shown_source.stdout)
        self.assertIn("SHA-256", shown_source.stdout)

        program = self.run_cli(
            "program-add",
            "--code",
            "070101",
            "--name",
            "基础模块",
            "--institution",
            "示例研究机构",
            "--direction",
            "方向甲",
            "--subject",
            "101=思想政治理论",
            "--subject",
            "201=英语（一）",
            "--subject",
            "601=模块甲",
            "--subject",
            "801=模块乙",
            "--year",
            "2027",
            "--evidence",
            "identity=SRC-0003@记录目录实体代码与名称",
            "--evidence",
            "research_directions=SRC-0003@记录目录研究方向栏",
            "--evidence",
            "exam_subjects=SRC-0003@记录目录阶段一项目栏",
            "--evidence",
            "verification_status=SRC-0003@记录目录在招条目",
        )
        self.assertEqual(program.returncode, 0, program.stderr)
        original_program = json.loads(
            (self.project / "data" / "programs.json").read_text(
                encoding="utf-8"
            )
        )["programs"][0]
        self.assertEqual(
            set(original_program["field_evidence"]),
            {
                "identity",
                "research_directions",
                "exam_subjects",
                "verification_status",
            },
        )
        self.assertNotIn("source_ids", original_program)
        updated = self.run_cli(
            "program-update",
            "--code",
            "070101",
            "--name",
            "基础模块（目录修订）",
            "--institution",
            "示例研究机构",
            "--direction",
            "几何分析",
            "--subject",
            "101=思想政治理论",
            "--subject",
            "201=英语（一）",
            "--subject",
            "601=模块甲",
            "--subject",
            "801=模块乙",
            "--year",
            "2027",
            "--evidence",
            "identity=SRC-0003@修订目录实体代码与名称",
            "--evidence",
            "research_directions=SRC-0003@修订目录研究方向栏",
            "--evidence",
            "exam_subjects=SRC-0003@修订目录阶段一项目栏",
            "--evidence",
            "verification_status=SRC-0003@修订目录在招条目",
        )
        self.assertEqual(updated.returncode, 0, updated.stderr)
        updated_program = json.loads(
            (self.project / "data" / "programs.json").read_text(
                encoding="utf-8"
            )
        )["programs"][0]
        self.assertEqual(
            updated_program["created_at"],
            original_program["created_at"],
        )
        self.assertEqual(
            updated_program["research_directions"],
            ["几何分析"],
        )
        shown_program = self.run_cli(
            "program-show",
            "070101",
            "--year",
            "2027",
        )
        self.assertEqual(shown_program.returncode, 0, shown_program.stderr)
        self.assertIn("601", shown_program.stdout)
        self.assertIn("模块甲", shown_program.stdout)
        self.assertIn("基础模块（目录修订）", shown_program.stdout)

        retired = self.run_cli(
            "program-retire",
            "070101",
            "--year",
            "2027",
            "--evidence",
            "SRC-0003@官方修订目录移除条目",
            "--reason",
            "官方修订目录移除该实体",
        )
        self.assertEqual(retired.returncode, 0, retired.stderr)
        retired_program = json.loads(
            (self.project / "data" / "programs.json").read_text(
                encoding="utf-8"
            )
        )["programs"][0]
        self.assertEqual(
            retired_program["verification_status"],
            "withdrawn",
        )
        self.assertEqual(
            retired_program["withdrawal_reason"],
            "官方修订目录移除该实体",
        )
        shown_retired = self.run_cli(
            "program-show",
            "070101",
            "--year",
            "2027",
        )
        self.assertIn("撤销原因：官方修订目录移除该实体", shown_retired.stdout)

        restored = self.run_cli(
            "program-update",
            "--code",
            "070101",
            "--name",
            "基础模块（恢复记录）",
            "--institution",
            "示例研究机构",
            "--direction",
            "几何分析",
            "--subject",
            "101=思想政治理论",
            "--subject",
            "201=英语（一）",
            "--subject",
            "601=模块甲",
            "--subject",
            "801=模块乙",
            "--year",
            "2027",
            "--evidence",
            "identity=SRC-0003@恢复目录实体代码与名称",
            "--evidence",
            "research_directions=SRC-0003@恢复目录研究方向栏",
            "--evidence",
            "exam_subjects=SRC-0003@恢复目录阶段一项目栏",
            "--evidence",
            "verification_status=SRC-0003@恢复目录在招条目",
        )
        self.assertEqual(restored.returncode, 0, restored.stderr)
        restored_program = json.loads(
            (self.project / "data" / "programs.json").read_text(
                encoding="utf-8"
            )
        )["programs"][0]
        self.assertEqual(
            restored_program["verification_status"],
            "confirmed_current",
        )
        self.assertIsNone(restored_program["withdrawal_reason"])
        self.assertIsNone(restored_program["withdrawn_at"])
        self.assertEqual(
            restored_program["created_at"],
            original_program["created_at"],
        )

        invalid_program = self.run_cli(
            "program-add",
            "--code",
            " ",
            "--name",
            "空实体",
            "--institution",
            "示例研究机构",
            "--direction",
            "测试",
            "--subject",
            "601=模块甲",
            "--subject",
            "801=模块乙",
            "--year",
            "2027",
            "--evidence",
            "identity=SRC-0003@记录目录实体代码与名称",
            "--evidence",
            "research_directions=SRC-0003@记录目录研究方向栏",
            "--evidence",
            "exam_subjects=SRC-0003@记录目录阶段一项目栏",
            "--evidence",
            "verification_status=SRC-0003@记录目录在招条目",
        )
        self.assertEqual(invalid_program.returncode, 2)
        self.assertIn("不能为空", invalid_program.stderr)

        criterion_evidence = {
            "AC-01": "docs/QUALITY.md",
            "AC-02": "SRC-0003",
            "AC-03": "data/programs.json",
            "AC-04": "docs/OPERATING_MODEL.md",
            "AC-05": "tests/test_harness.py",
        }
        for criterion, evidence in criterion_evidence.items():
            passed = self.run_cli(
                "task-criterion-pass",
                "TASK-0006",
                criterion,
                "--evidence",
                evidence,
            )
            self.assertEqual(passed.returncode, 0, passed.stderr)

        shown_task = self.run_cli("task-show", "TASK-0006")
        self.assertEqual(shown_task.returncode, 0, shown_task.stderr)
        self.assertIn("AC-05", shown_task.stdout)
        self.assertIn("tests/test_harness.py", shown_task.stdout)

        completed = self.run_cli("task-done", "TASK-0006")
        self.assertEqual(completed.returncode, 0, completed.stderr)

        reopened = self.run_cli("task-reopen", "TASK-0006")
        self.assertEqual(reopened.returncode, 0, reopened.stderr)
        task = next(
            task
            for task in self.read_jsonl("data/tasks.jsonl")
            if task["id"] == "TASK-0006"
        )
        self.assertEqual(task["status"], "pending")
        self.assertEqual(task["evidence"], [])
        for criterion in task["acceptance_criteria"]:
            self.assertEqual(criterion["status"], "pending")
            self.assertEqual(criterion["evidence"], [])
            self.assertIsNone(criterion["passed_at"])

        checked = self.run_cli("check")
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)

    def test_future_study_log_is_rejected(self):
        result = self.run_cli(
            "study-log",
            "--subject",
            "模块甲",
            "--minutes",
            "60",
            "--topic",
            "极限",
            "--date",
            "2099-01-01",
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("不能晚于今天", result.stderr)

    def test_concurrent_study_logs_are_not_lost_or_duplicated(self):
        processes = [
            subprocess.Popen(
                [
                    sys.executable,
                    "scripts/harness.py",
                    "study-log",
                    "--subject",
                    "模块甲",
                    "--minutes",
                    "15",
                    "--topic",
                    f"并发记录 {index}",
                ],
                cwd=self.project,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            for index in range(8)
        ]
        results = [process.communicate(timeout=20) for process in processes]
        for process, (stdout, stderr) in zip(processes, results):
            self.assertEqual(
                process.returncode,
                0,
                stdout + stderr,
            )
        logs = self.read_jsonl("data/study_logs.jsonl")
        self.assertEqual(len(logs), 8)
        self.assertEqual(len({log["id"] for log in logs}), 8)
        self.assertEqual(
            {log["topic"] for log in logs},
            {f"并发记录 {index}" for index in range(8)},
        )
        checked = self.run_cli("check")
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)

    def test_check_waits_for_active_write_transaction(self):
        lock_path = self.project / ".harness.lock"
        with lock_path.open("a+", encoding="utf-8") as lock_file:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
            process = subprocess.Popen(
                [sys.executable, "scripts/harness.py", "check"],
                cwd=self.project,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            try:
                with self.assertRaises(subprocess.TimeoutExpired):
                    process.wait(timeout=0.2)
            finally:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
        stdout, stderr = process.communicate(timeout=20)
        self.assertEqual(process.returncode, 0, stdout + stderr)

    def test_init_regenerates_stale_report_before_doctor(self):
        subprocess.run(["git", "init", "-q"], cwd=self.project, check=True)
        subprocess.run(["git", "add", "."], cwd=self.project, check=True)
        subprocess.run(
            [
                "git",
                "-c",
                "user.name=Harness Test",
                "-c",
                "user.email=harness@example.invalid",
                "commit",
                "-qm",
                "test baseline",
            ],
            cwd=self.project,
            check=True,
        )
        report_path = self.project / "docs" / "generated" / "status.md"
        report_path.write_text("stale\n", encoding="utf-8")
        result = subprocess.run(
            ["./init.sh"],
            cwd=self.project,
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("已生成 docs/generated/status.md", result.stdout)
        self.assertTrue(
            report_path.read_text(encoding="utf-8").startswith(
                "<!-- generated by scripts/harness.py; DO NOT EDIT -->"
            )
        )
        status = subprocess.run(
            ["git", "status", "--short"],
            cwd=self.project,
            text=True,
            capture_output=True,
            check=True,
        )
        self.assertEqual(status.stdout, "")

    def test_source_capture_fetches_and_hashes_real_http_content(self):
        content = b"<html><body>official-like fixture</body></html>"
        config_path = self.project / "config" / "project.json"
        config = json.loads(config_path.read_text(encoding="utf-8"))
        config["source_capture_private_host_allowlist"] = ["127.0.0.1"]
        config_path.write_text(
            json.dumps(config, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)

            def log_message(self, *_):
                return

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = f"http://127.0.0.1:{server.server_port}/catalog"
            added = self.run_cli(
                "source-add",
                "--title",
                "本地 HTTP 取证测试",
                "--publisher",
                "集成测试服务器",
                "--kind",
                "secondary",
                "--url",
                url,
                "--claim",
                "验证显式抓取链路",
            )
            self.assertEqual(added.returncode, 0, added.stderr)
            premature_conflict = self.run_cli(
                "source-mark",
                "SRC-0003",
                "--status",
                "conflict",
                "--reason",
                "尚未取证时不应允许",
            )
            self.assertEqual(premature_conflict.returncode, 2)
            self.assertIn("尚无已取证内容", premature_conflict.stderr)
            captured = self.run_cli("source-capture", "SRC-0003")
            self.assertEqual(captured.returncode, 0, captured.stderr)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

        source = self.read_jsonl("data/sources.jsonl")[-1]
        self.assertEqual(source["status"], "captured")
        self.assertEqual(source["content_type"], "text/html")
        self.assertEqual(source["content_length"], len(content))
        self.assertEqual(source["redirect_chain"], [url])
        snapshot = self.project / source["snapshot_path"]
        self.assertEqual(snapshot.read_bytes(), content)
        self.assertEqual(len(source["sha256"]), 64)
        checked = self.run_cli("check")
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)

    def test_blocked_task_resume_preserves_current_attempt_evidence(self):
        passed = self.run_cli(
            "task-criterion-pass",
            "TASK-0006",
            "AC-01",
            "--evidence",
            "docs/QUALITY.md",
        )
        self.assertEqual(passed.returncode, 0, passed.stderr)
        blocked = self.run_cli(
            "task-block",
            "TASK-0006",
            "--reason",
            "等待外部资料",
        )
        self.assertEqual(blocked.returncode, 0, blocked.stderr)

        wrong_action = self.run_cli("task-reopen", "TASK-0006")
        self.assertEqual(wrong_action.returncode, 2)
        self.assertIn("不是 done", wrong_action.stderr)

        resumed = self.run_cli("task-resume", "TASK-0006")
        self.assertEqual(resumed.returncode, 0, resumed.stderr)
        task = next(
            task
            for task in self.read_jsonl("data/tasks.jsonl")
            if task["id"] == "TASK-0006"
        )
        self.assertEqual(task["status"], "in_progress")
        self.assertEqual(
            task["acceptance_criteria"][0]["evidence"],
            ["docs/QUALITY.md"],
        )
        self.assertEqual(task["evidence"], ["docs/QUALITY.md"])

    def test_source_conflict_records_reason_and_can_be_reverified(self):
        conflict = self.run_cli(
            "source-mark",
            "SRC-0001",
            "--status",
            "conflict",
            "--reason",
            "两份官方页面给出不同项目代码",
        )
        self.assertEqual(conflict.returncode, 0, conflict.stderr)
        source = self.read_jsonl("data/sources.jsonl")[0]
        self.assertEqual(source["status"], "conflict")
        self.assertEqual(
            source["status_reason"],
            "两份官方页面给出不同项目代码",
        )

        rejected = self.run_cli(
            "source-mark",
            "SRC-0001",
            "--status",
            "superseded",
            "--reason",
            "已发布更新版本",
        )
        self.assertEqual(rejected.returncode, 2)
        self.assertIn("从未 verified", rejected.stderr)

        resolved = self.run_cli(
            "source-verify",
            "SRC-0001",
            "--publisher",
            "本地文件发布主体不详",
            "--year",
            "2026",
            "--publication-note",
            "本地文件未保留发布日期",
            "--claim",
            "复核后确认该文件包含模块甲流程范围",
        )
        self.assertEqual(resolved.returncode, 0, resolved.stderr)
        source = self.read_jsonl("data/sources.jsonl")[0]
        self.assertEqual(source["status"], "verified")
        self.assertIsNone(source["status_reason"])

        checked = self.run_cli("check")
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)

    def test_only_previously_verified_source_can_be_superseded(self):
        verified = self.run_cli(
            "source-verify",
            "SRC-0001",
            "--publisher",
            "本地文件发布主体不详",
            "--year",
            "2026",
            "--publication-note",
            "本地文件未保留发布日期",
            "--claim",
            "该文件包含模块甲流程范围",
        )
        self.assertEqual(verified.returncode, 0, verified.stderr)
        superseded = self.run_cli(
            "source-mark",
            "SRC-0001",
            "--status",
            "superseded",
            "--reason",
            "已取得更新年度官方范围说明",
        )
        self.assertEqual(superseded.returncode, 0, superseded.stderr)
        source = self.read_jsonl("data/sources.jsonl")[0]
        self.assertEqual(source["status"], "superseded")
        self.assertIsNotNone(source["verified_at"])

        terminal = self.run_cli(
            "source-mark",
            "SRC-0001",
            "--status",
            "conflict",
            "--reason",
            "尝试逆转终态",
        )
        self.assertEqual(terminal.returncode, 2)
        self.assertIn("终态", terminal.stderr)

        checked = self.run_cli("check")
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)

    def test_official_source_registration_requires_original_url(self):
        result = self.run_cli(
            "source-add",
            "--title",
            "错误的官方本地来源",
            "--publisher",
            "待核验",
            "--kind",
            "official",
            "--local-path",
            "../模块甲/样例记录项目 模块甲范围说明.pdf",
            "--claim",
            "不应被接受",
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("必须提供 --url", result.stderr)

    def test_official_source_registration_rejects_plain_local_content(self):
        result = self.run_cli(
            "source-add",
            "--title",
            "错误的官方本地来源",
            "--publisher",
            "待核验",
            "--kind",
            "official",
            "--url",
            "https://records.example.org/source",
            "--local-path",
            "../模块甲/样例记录项目 模块甲范围说明.pdf",
            "--claim",
            "不应被接受",
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("不能用 --local-path 代替快照", result.stderr)

    def test_git_readiness_rejects_repository_without_head(self):
        subprocess.run(
            ["git", "init", "-q"],
            cwd=self.project,
            check=True,
        )
        result = self.run_cli("git-readiness")
        self.assertEqual(result.returncode, 1)
        self.assertIn("没有 Git HEAD", result.stdout)
        self.assertIn("项目文件尚未被 Git 跟踪", result.stdout)

    def test_git_readiness_accepts_tracked_commit_baseline(self):
        subprocess.run(["git", "init", "-q"], cwd=self.project, check=True)
        subprocess.run(["git", "add", "."], cwd=self.project, check=True)
        subprocess.run(
            [
                "git",
                "-c",
                "user.name=Harness Test",
                "-c",
                "user.email=harness@example.invalid",
                "commit",
                "-qm",
                "test baseline",
            ],
            cwd=self.project,
            check=True,
        )
        result = self.run_cli("git-readiness")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Git 可恢复性：通过", result.stdout)
        doctor = self.run_cli("doctor")
        self.assertEqual(doctor.returncode, 0, doctor.stdout + doctor.stderr)
        self.assertIn("数据与代码基线：通过", doctor.stdout)
        self.assertIn("Git 可恢复性：通过", doctor.stdout)

    def test_git_readiness_rejects_files_only_staged_after_head(self):
        subprocess.run(["git", "init", "-q"], cwd=self.project, check=True)
        subprocess.run(
            ["git", "add", ".gitignore"],
            cwd=self.project,
            check=True,
        )
        subprocess.run(
            [
                "git",
                "-c",
                "user.name=Harness Test",
                "-c",
                "user.email=harness@example.invalid",
                "commit",
                "-qm",
                "partial baseline",
            ],
            cwd=self.project,
            check=True,
        )
        subprocess.run(["git", "add", "."], cwd=self.project, check=True)
        result = self.run_cli("git-readiness")
        self.assertEqual(result.returncode, 1)
        self.assertIn("尚未进入 HEAD", result.stdout)

    def test_git_readiness_rejects_new_untracked_project_file(self):
        subprocess.run(["git", "init", "-q"], cwd=self.project, check=True)
        subprocess.run(["git", "add", "."], cwd=self.project, check=True)
        subprocess.run(
            [
                "git",
                "-c",
                "user.name=Harness Test",
                "-c",
                "user.email=harness@example.invalid",
                "commit",
                "-qm",
                "test baseline",
            ],
            cwd=self.project,
            check=True,
        )
        new_module = self.project / "scripts" / "harnesslib" / "future.py"
        new_module.write_text("VALUE = 1\n", encoding="utf-8")
        result = self.run_cli("git-readiness")
        self.assertEqual(result.returncode, 1)
        self.assertIn("future.py", result.stdout)
        self.assertIn("尚未被 Git 跟踪", result.stdout)

    def test_public_projection_detects_and_idempotently_syncs_drift(self):
        target, env = self.prepare_public_projection_pair()

        checked = self.run_cli("public-projection-check", env=env)
        self.assertEqual(checked.returncode, 1, checked.stdout + checked.stderr)
        self.assertIn("+ .coveragerc", checked.stdout)
        self.assertIn(
            "- .github/workflows/obsolete.yml",
            checked.stdout,
        )
        self.assertIn(
            "~ .github/workflows/quality.yml",
            checked.stdout,
        )
        self.assertIn(
            "^ .github/workflows/quality.yml",
            checked.stdout,
        )

        synced = self.run_cli("public-projection-sync", env=env)
        self.assertEqual(synced.returncode, 0, synced.stdout + synced.stderr)
        self.assertFalse(
            (target / ".github" / "workflows" / "obsolete.yml").exists()
        )
        for raw_path in (
            ".coveragerc",
            ".github/workflows/quality.yml",
        ):
            self.assertEqual(
                (target / raw_path).read_bytes(),
                (self.project / raw_path).read_bytes(),
            )
            self.assertEqual(
                (target / raw_path).stat().st_mode & 0o111,
                (self.project / raw_path).stat().st_mode & 0o111,
            )

        repeated = self.run_cli("public-projection-sync", env=env)
        self.assertEqual(
            repeated.returncode,
            0,
            repeated.stdout + repeated.stderr,
        )
        self.assertIn("无需写入", repeated.stdout)

    def test_public_projection_rejects_wrong_project_marker(self):
        _, env = self.prepare_public_projection_pair(wrong_marker=True)
        result = self.run_cli("public-projection-check", env=env)
        self.assertEqual(result.returncode, 2)
        self.assertIn("project marker 不匹配", result.stderr)

    def test_public_projection_rejects_forbidden_term(self):
        _, env = self.prepare_public_projection_pair(leak=True)
        result = self.run_cli("public-projection-check", env=env)
        self.assertEqual(result.returncode, 2)
        self.assertIn("公开投影泄漏扫描失败", result.stderr)
        self.assertIn("README.md", result.stderr)


if __name__ == "__main__":
    unittest.main()
