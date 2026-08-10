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
                "snapshots",
                "tmp",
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
        # Generic CLI fixtures exercise the reusable public engine and do not
        # carry the private institution-specific annual monitoring artifact.
        config["public_projection"] = {"mode": "fixture"}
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
        programs["programs"] = []
        programs["last_verified_at"] = None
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
        (self.project / "data" / "study_logs.jsonl").write_text(
            "",
            encoding="utf-8",
        )
        (self.project / "data" / "learning_records.jsonl").write_text(
            "",
            encoding="utf-8",
        )
        syllabus_atoms = [
            {
                "id": atom_id,
                "subject_code": subject_code,
                "subject_name": subject_name,
                "module_id": "M1",
                "module_name": "基础模块",
                "source_id": source_id,
                "official_pages": [1],
                "official_locator": f"fixture/{atom_id}",
                "title": f"合成原子 {atom_id}",
                "primary_unit": "U1",
                "reinforcement_units": ["U16"],
            }
            for atom_id, subject_code, subject_name, source_id in (
                ("ATOM-A-01", "601", "模块甲", "SRC-0001"),
                ("ATOM-A-02", "601", "模块甲", "SRC-0001"),
                ("ATOM-B-01", "602", "模块乙", "SRC-0002"),
            )
        ]
        (self.project / "data" / "syllabus_atoms.jsonl").write_text(
            "".join(
                json.dumps(
                    atom,
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
                + "\n"
                for atom in syllabus_atoms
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
        harness_task = {
            "id": "TASK-0006",
            "title": "集成测试 harness 生命周期",
            "category": "Harness",
            "due": "2026-07-25",
            "priority": "high",
            "status": "in_progress",
            "acceptance_criteria": [
                {
                    "id": f"AC-{index:02d}",
                    "description": f"集成测试验收条件 {index}",
                    "status": "pending",
                    "evidence": [],
                    "record_evidence": [],
                    "passed_at": None,
                }
                for index in range(1, 6)
            ],
            "evidence": [],
            "blocked_by": [],
            "block_reason": None,
            "created_at": "2026-07-24T00:00:00+08:00",
            "started_at": "2026-07-24T00:01:00+08:00",
            "completed_at": None,
        }
        tasks_path.write_text(
            json.dumps(
                harness_task,
                ensure_ascii=False,
                separators=(",", ":"),
            )
            + "\n",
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

    def run_projection_command(self, command, *, env):
        if (
            self.project
            / "scripts/harnesslib/commands/admissions.py"
        ).is_file():
            return self.run_cli(command, env=env)
        functions = {
            "public-projection-check": "command_public_projection_check",
            "public-projection-sync": "command_public_projection_sync",
        }
        function = functions[command]
        code = (
            "import argparse\n"
            "import sys\n"
            "from harnesslib.core import HarnessError\n"
            f"from harnesslib.commands.project import {function}\n"
            "try:\n"
            f"    {function}(argparse.Namespace())\n"
            "except HarnessError as exc:\n"
            "    print(f'错误：{exc}', file=sys.stderr)\n"
            "    raise SystemExit(2)\n"
        )
        process_env = os.environ.copy()
        process_env.update(env)
        process_env["PYTHONPATH"] = str(self.project / "scripts")
        return subprocess.run(
            [sys.executable, "-c", code],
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

    def create_learning_run(self, *, required=("Q-01", "Q-02"), choice=()):
        arguments = [
            "study-run-add",
            "--subject-code",
            "601",
            "--material-id",
            "SRC-0001",
            "--run-kind",
            "diagnostic",
            "--started-at",
            "2026-07-20T08:00:00+08:00",
            "--ended-at",
            "2026-07-20T09:00:00+08:00",
            "--planned-seconds",
            "3600",
            "--resource-mode",
            "closed_book",
            "--prior-exposure",
            "none",
        ]
        for question_id in required:
            arguments.extend(["--required-question", question_id])
        if choice:
            for question_id in choice:
                arguments.extend(["--choice-question", question_id])
            arguments.extend(["--chosen-question", choice[0]])
        created = self.run_cli(*arguments)
        self.assertEqual(created.returncode, 0, created.stdout + created.stderr)
        return "RUN-0001"

    def add_learning_attempt(
        self,
        run_id,
        question_id,
        *,
        started_at,
        ended_at,
        net_seconds,
        level,
        primary_error,
        atom_id,
    ):
        arguments = [
            "study-attempt-add",
            run_id,
            "--question-id",
            question_id,
            "--attempt-kind",
            "initial",
            "--started-at",
            started_at,
            "--ended-at",
            ended_at,
            "--net-seconds",
            str(net_seconds),
            "--resource-mode",
            "closed_book",
            "--answer-exposure",
            "none",
            "--level",
            level,
            "--breakpoint",
            f"{question_id} 的首个断点",
            "--next-action",
            f"重做 {question_id}",
            "--atom-evidence",
            f"{atom_id}@本题独立书写实际覆盖",
        ]
        if primary_error is not None:
            arguments.extend(["--primary-error", primary_error])
        result = self.run_cli(*arguments)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result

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
            "990101",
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
            "990101",
            "--name",
            "基础模块（目录修订）",
            "--institution",
            "示例研究机构",
            "--direction",
            "合成方向甲",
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
            ["合成方向甲"],
        )
        shown_program = self.run_cli(
            "program-show",
            "990101",
            "--year",
            "2027",
        )
        self.assertEqual(shown_program.returncode, 0, shown_program.stderr)
        self.assertIn("601", shown_program.stdout)
        self.assertIn("模块甲", shown_program.stdout)
        self.assertIn("基础模块（目录修订）", shown_program.stdout)

        retired = self.run_cli(
            "program-retire",
            "990101",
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
            "990101",
            "--year",
            "2027",
        )
        self.assertIn("撤销原因：官方修订目录移除该实体", shown_retired.stdout)

        restored = self.run_cli(
            "program-update",
            "--code",
            "990101",
            "--name",
            "基础模块（恢复记录）",
            "--institution",
            "示例研究机构",
            "--direction",
            "合成方向甲",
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
            self.assertEqual(criterion["record_evidence"], [])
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
            "专题甲",
            "--date",
            "2099-01-01",
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("不能晚于今天", result.stderr)

    def test_delayed_learning_freeze_requires_audited_backfill_reason(self):
        run_id = self.create_learning_run(required=("Q-01",), choice=())
        self.add_learning_attempt(
            run_id,
            "Q-01",
            started_at="2026-07-20T08:00:00+08:00",
            ended_at="2026-07-20T08:10:00+08:00",
            net_seconds=600,
            level="L2",
            primary_error="M",
            atom_id="ATOM-A-01",
        )

        rejected = self.run_cli("study-run-freeze", run_id)
        self.assertEqual(rejected.returncode, 2)
        self.assertIn("--backfill-reason", rejected.stderr)
        records = self.read_jsonl("data/learning_records.jsonl")
        run = next(record for record in records if record["id"] == run_id)
        self.assertEqual(run["status"], "open")
        self.assertFalse(
            any(record.get("record_type") == "cycle" for record in records)
        )

    def test_learning_write_survives_derived_report_io_failure(self):
        status_path = self.project / "docs" / "generated" / "status.md"
        status_path.unlink()
        status_path.mkdir()
        created = self.run_cli(
            "study-run-add",
            "--subject-code",
            "601",
            "--material-id",
            "SRC-0001",
            "--run-kind",
            "diagnostic",
            "--started-at",
            "2026-07-20T08:00:00+08:00",
            "--ended-at",
            "2026-07-20T09:00:00+08:00",
            "--planned-seconds",
            "3600",
            "--resource-mode",
            "closed_book",
            "--prior-exposure",
            "none",
            "--required-question",
            "Q-01",
        )
        self.assertEqual(created.returncode, 0, created.stdout + created.stderr)
        self.assertIn("学习记录已提交", created.stderr)
        records = self.read_jsonl("data/learning_records.jsonl")
        self.assertEqual([record["id"] for record in records], ["RUN-0001"])

    def test_structured_learning_choice_freeze_and_late_retest(self):
        run_id = self.create_learning_run(
            required=("Q-01", "Q-02"),
            choice=("Q-03", "Q-04"),
        )
        excluded = self.run_cli(
            "study-attempt-add",
            run_id,
            "--question-id",
            "Q-04",
            "--attempt-kind",
            "initial",
            "--started-at",
            "2026-07-20T08:45:00+08:00",
            "--ended-at",
            "2026-07-20T08:50:00+08:00",
            "--net-seconds",
            "300",
            "--resource-mode",
            "closed_book",
            "--answer-exposure",
            "none",
            "--level",
            "L0",
            "--primary-error",
            "K",
            "--breakpoint",
            "未选择",
            "--next-action",
            "另建独立练习",
            "--atom-evidence",
            "ATOM-A-01@不应写入",
        )
        self.assertEqual(excluded.returncode, 2)
        self.assertIn("不在 RUN-0001 的作答分母", excluded.stderr)

        self.add_learning_attempt(
            run_id,
            "Q-01",
            started_at="2026-07-20T08:00:00+08:00",
            ended_at="2026-07-20T08:20:00+08:00",
            net_seconds=1200,
            level="L2",
            primary_error="M",
            atom_id="ATOM-A-01",
        )
        self.add_learning_attempt(
            run_id,
            "Q-02",
            started_at="2026-07-20T08:20:00+08:00",
            ended_at="2026-07-20T08:25:00+08:00",
            net_seconds=300,
            level="L0",
            primary_error="K",
            atom_id="ATOM-A-02",
        )
        self.add_learning_attempt(
            run_id,
            "Q-03",
            started_at="2026-07-20T08:25:00+08:00",
            ended_at="2026-07-20T08:45:00+08:00",
            net_seconds=1200,
            level="L3",
            primary_error="C",
            atom_id="ATOM-A-01",
        )
        frozen = self.run_cli(
            "study-run-freeze",
            run_id,
            "--backfill-reason",
            "回放历史 D0 的集成测试",
        )
        self.assertEqual(frozen.returncode, 0, frozen.stdout + frozen.stderr)
        records = self.read_jsonl("data/learning_records.jsonl")
        cycles = {
            record["question_id"]: record
            for record in records
            if record["record_type"] == "cycle"
        }
        self.assertEqual(set(cycles), {"Q-01", "Q-02", "Q-03"})
        self.assertTrue(cycles["Q-01"]["d1_included"])
        self.assertTrue(cycles["Q-02"]["d1_included"])
        self.assertFalse(cycles["Q-03"]["d1_included"])
        self.assertEqual(cycles["Q-02"]["d7_due"], "2026-07-27")

        malformed_missing = self.run_cli(
            "retest-record",
            cycles["Q-02"]["id"],
            "--stage",
            "D+1",
            "--outcome",
            "missing",
            "--level",
            "L3",
        )
        self.assertEqual(malformed_missing.returncode, 2)
        self.assertIn("missing 不得提供", malformed_missing.stderr)
        self.assertFalse(
            any(
                record.get("record_type") == "retest"
                for record in self.read_jsonl("data/learning_records.jsonl")
            )
        )

        incomplete_completed = self.run_cli(
            "retest-record",
            cycles["Q-02"]["id"],
            "--stage",
            "D+1",
            "--outcome",
            "completed",
        )
        self.assertEqual(incomplete_completed.returncode, 2)
        self.assertIn("--next-action", incomplete_completed.stderr)

        late = self.run_cli(
            "retest-record",
            cycles["Q-02"]["id"],
            "--stage",
            "D+1",
            "--outcome",
            "completed",
            "--started-at",
            "2026-07-22T10:00:00+08:00",
            "--ended-at",
            "2026-07-22T10:10:00+08:00",
            "--paused-seconds",
            "0",
            "--net-seconds",
            "600",
            "--resource-mode",
            "closed_book",
            "--answer-exposure",
            "none",
            "--level",
            "L3",
            "--primary-error",
            "A",
            "--breakpoint",
            "末步计算仍需修复",
            "--next-action",
            "隔日再做一次末步计算",
            "--atom-evidence",
            "ATOM-A-02@迟做复测的独立计算",
        )
        self.assertEqual(late.returncode, 0, late.stdout + late.stderr)
        matching = [
            record
            for record in self.read_jsonl("data/learning_records.jsonl")
            if record.get("record_type") == "retest"
            and record.get("cycle_id") == cycles["Q-02"]["id"]
            and record.get("stage") == "D+1"
        ]
        self.assertEqual(
            {record["outcome"] for record in matching},
            {"missing", "completed"},
        )
        completed_retest = next(
            record for record in matching if record["outcome"] == "completed"
        )
        reviewed = self.run_cli(
            "learning-review-add",
            completed_retest["id"],
            "--status",
            "contradicted",
            "--method",
            "independent_rework",
            "--reviewed-at",
            "2026-07-22T11:00:00+08:00",
            "--note",
            "独立重做推翻了原复测的一个关键步骤",
        )
        self.assertEqual(reviewed.returncode, 0, reviewed.stdout + reviewed.stderr)
        status = self.run_cli("study-status", "--as-of", "2026-07-26")
        self.assertEqual(status.returncode, 0, status.stdout + status.stderr)
        self.assertIn("| 601 |", status.stdout)
        self.assertIn("D+1", status.stdout)
        checked = self.run_cli("check")
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
        self.assertIn("10 条结构化学习记录", checked.stdout)

    def test_task_record_evidence_has_a_separate_namespace(self):
        run_id = self.create_learning_run(required=("Q-01",), choice=())
        self.add_learning_attempt(
            run_id,
            "Q-01",
            started_at="2026-07-20T08:00:00+08:00",
            ended_at="2026-07-20T08:10:00+08:00",
            net_seconds=600,
            level="L2",
            primary_error="M",
            atom_id="ATOM-A-01",
        )
        self.assertEqual(
            self.run_cli(
                "study-run-freeze",
                run_id,
                "--backfill-reason",
                "回放历史 D0 的集成测试",
            ).returncode,
            0,
        )
        passed = self.run_cli(
            "task-criterion-pass",
            "TASK-0006",
            "AC-01",
            "--record-evidence",
            "ATT-0001",
        )
        self.assertEqual(passed.returncode, 0, passed.stdout + passed.stderr)
        task = self.read_jsonl("data/tasks.jsonl")[0]
        self.assertEqual(
            task["acceptance_criteria"][0]["record_evidence"],
            ["ATT-0001"],
        )
        self.assertEqual(task["evidence"], [])

        wrong_namespace = self.run_cli(
            "task-criterion-pass",
            "TASK-0006",
            "AC-02",
            "--evidence",
            "ATT-0001",
        )
        self.assertEqual(wrong_namespace.returncode, 2)
        self.assertIn("文件证据不存在", wrong_namespace.stderr)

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

    def test_concurrent_structured_attempts_are_not_lost_or_duplicated(self):
        run_id = self.create_learning_run(required=("Q-01", "Q-02"))
        specifications = (
            (
                "Q-01",
                "2026-07-20T08:00:00+08:00",
                "2026-07-20T08:10:00+08:00",
                "ATOM-A-01",
            ),
            (
                "Q-02",
                "2026-07-20T08:10:00+08:00",
                "2026-07-20T08:20:00+08:00",
                "ATOM-A-02",
            ),
        )
        processes = [
            subprocess.Popen(
                [
                    sys.executable,
                    "scripts/harness.py",
                    "study-attempt-add",
                    run_id,
                    "--question-id",
                    question_id,
                    "--attempt-kind",
                    "initial",
                    "--started-at",
                    started_at,
                    "--ended-at",
                    ended_at,
                    "--net-seconds",
                    "600",
                    "--resource-mode",
                    "closed_book",
                    "--answer-exposure",
                    "none",
                    "--level",
                    "L2",
                    "--primary-error",
                    "M",
                    "--breakpoint",
                    "并发 fixture 断点",
                    "--next-action",
                    "在一个学习块内重做",
                    "--atom-evidence",
                    f"{atom_id}@并发写入的实际覆盖",
                ],
                cwd=self.project,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            for question_id, started_at, ended_at, atom_id in specifications
        ]
        results = [process.communicate(timeout=20) for process in processes]
        for process, (stdout, stderr) in zip(processes, results):
            self.assertEqual(process.returncode, 0, stdout + stderr)
        attempts = [
            record
            for record in self.read_jsonl("data/learning_records.jsonl")
            if record.get("record_type") == "attempt"
        ]
        self.assertEqual(len(attempts), 2)
        self.assertEqual({record["id"] for record in attempts}, {"ATT-0001", "ATT-0002"})
        self.assertEqual(
            {record["question_id"] for record in attempts},
            {"Q-01", "Q-02"},
        )
        frozen = self.run_cli(
            "study-run-freeze",
            run_id,
            "--backfill-reason",
            "回放历史 D0 的集成测试",
        )
        self.assertEqual(frozen.returncode, 0, frozen.stdout + frozen.stderr)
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

    def test_make_and_init_select_project_python_deterministically(self):
        self.initialize_git_repository(self.project)
        wrapper_log = self.project.parent / "python-wrapper.log"
        wrapper_body = (
            "#!/bin/sh\n"
            'printf "%s\\n" "$0" >> "$PYTHON_WRAPPER_LOG"\n'
            'exec "$EXPECTED_PYTHON" "$@"\n'
        )
        venv_wrapper = self.project / ".venv" / "bin" / "python"
        venv_wrapper.parent.mkdir(parents=True)
        venv_wrapper.write_text(wrapper_body, encoding="utf-8")
        venv_wrapper.chmod(0o755)
        explicit_wrapper = self.project.parent / "explicit-python"
        explicit_wrapper.write_text(wrapper_body, encoding="utf-8")
        explicit_wrapper.chmod(0o755)

        clean_env = os.environ.copy()
        for variable in (
            "PYTHON",
            "MAKEFLAGS",
            "GNUMAKEFLAGS",
            "MAKEFILES",
            "MAKEOVERRIDES",
        ):
            clean_env.pop(variable, None)
        clean_env["EXPECTED_PYTHON"] = sys.executable
        clean_env["PYTHON_WRAPPER_LOG"] = str(wrapper_log)

        invocations = [
            (["make", "-s", "status"], clean_env),
            (
                [
                    "make",
                    "-s",
                    f"PYTHON={explicit_wrapper}",
                    "status",
                ],
                clean_env,
            ),
            (["./init.sh"], clean_env),
            (
                ["./init.sh"],
                {**clean_env, "PYTHON": str(explicit_wrapper)},
            ),
        ]
        for command, env in invocations:
            result = subprocess.run(
                command,
                cwd=self.project,
                text=True,
                capture_output=True,
                check=False,
                env=env,
            )
            self.assertEqual(
                result.returncode,
                0,
                result.stdout + result.stderr,
            )

        selected = wrapper_log.read_text(encoding="utf-8").splitlines()
        selected_paths = [
            (
                (self.project / value).resolve()
                if not Path(value).is_absolute()
                else Path(value).resolve()
            )
            for value in selected
        ]
        self.assertEqual(
            selected_paths,
            [
                venv_wrapper.resolve(),
                explicit_wrapper.resolve(),
                venv_wrapper.resolve(),
                venv_wrapper.resolve(),
                explicit_wrapper.resolve(),
                explicit_wrapper.resolve(),
            ],
        )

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
                "local",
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

    def test_official_and_local_sources_reject_url_credentials(self):
        before = self.read_jsonl("data/sources.jsonl")
        cases = (
            (
                "official",
                (
                    "https://records.example.org/source"
                    "?year=2027&access_token=LEAK_OFFICIAL_123"
                ),
                "access_token",
                "LEAK_OFFICIAL_123",
            ),
            (
                "local",
                (
                    "https://example.org/source"
                    "#refreshToken=LEAK_LOCAL_123"
                ),
                "refreshToken",
                "LEAK_LOCAL_123",
            ),
        )
        for kind, url, key, secret in cases:
            with self.subTest(kind=kind):
                result = self.run_cli(
                    "source-add",
                    "--title",
                    "含凭据的 URL",
                    "--publisher",
                    "待核验",
                    "--kind",
                    kind,
                    "--url",
                    url,
                    "--claim",
                    "不应被接受",
                )
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn(key, result.stderr)
                self.assertNotIn(secret, result.stderr)
                self.assertEqual(
                    self.read_jsonl("data/sources.jsonl"),
                    before,
                )

    def test_secondary_source_registration_rejects_local_path_immediately(self):
        before = self.read_jsonl("data/sources.jsonl")
        cases = (
            (
                "docs/QUALITY.md",
                (),
            ),
            (
                "",
                ("--url", "https://example.com/public/post/42"),
            ),
        )
        for local_path, extra in cases:
            with self.subTest(local_path=repr(local_path)):
                result = self.run_cli(
                    "source-add",
                    "--title",
                    "错误的二手本地来源",
                    "--publisher",
                    "测试账号",
                    "--kind",
                    "secondary",
                    *extra,
                    "--local-path",
                    local_path,
                    "--claim",
                    "不应被接受",
                )
                self.assertEqual(result.returncode, 2)
                self.assertIn(
                    "secondary 来源不能使用 --local-path",
                    result.stderr,
                )
                self.assertEqual(self.read_jsonl("data/sources.jsonl"), before)

    def test_secondary_source_registration_enforces_stable_public_urls(self):
        invalid_urls = (
            "https://example.com/post?share_token=secret",
            "https://example.com/post#comments",
            "https://example.com/post?refresh_token=secret",
            "https://example.com/post?client_secret=secret",
            "https://example.com/post?api_key=secret",
            "https://example.com/post?foo=1;token=secret",
            "http://example.com/post",
            "https://localhost/post",
            "https://10.0.0.1/post",
        )
        before = self.read_jsonl("data/sources.jsonl")
        for url in invalid_urls:
            with self.subTest(url=url):
                result = self.run_cli(
                    "source-add",
                    "--title",
                    "不稳定二手 URL",
                    "--publisher",
                    "测试账号",
                    "--kind",
                    "secondary",
                    "--url",
                    url,
                    "--claim",
                    "不应被接受",
                )
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertEqual(self.read_jsonl("data/sources.jsonl"), before)

    def test_private_secondary_url_cannot_advance_lifecycle(self):
        private_url = "https://127.0.0.1/private-post"
        rejected_add = self.run_cli(
            "source-add",
            "--title",
            "私网二手来源",
            "--publisher",
            "测试账号",
            "--kind",
            "secondary",
            "--url",
            private_url,
            "--claim",
            "不应被接受",
        )
        self.assertEqual(rejected_add.returncode, 2)
        self.assertIn("非全局可路由 IP", rejected_add.stderr)

        public_url = "https://example.com/public/post/42"
        added = self.run_cli(
            "source-add",
            "--title",
            "公开二手来源",
            "--publisher",
            "测试账号",
            "--kind",
            "secondary",
            "--url",
            public_url,
            "--claim",
            "待核验",
        )
        self.assertEqual(added.returncode, 0, added.stderr)

        rejected_attach = self.run_cli(
            "source-attach",
            "SRC-0003",
            "--snapshot",
            "snapshots/sources/2026-07-24_integration.html",
            "--observed-url",
            public_url,
            "--observed-url",
            private_url,
        )
        self.assertEqual(rejected_attach.returncode, 2)
        self.assertIn("非全局可路由 IP", rejected_attach.stderr)

        attached = self.run_cli(
            "source-attach",
            "SRC-0003",
            "--snapshot",
            "snapshots/sources/2026-07-24_integration.html",
            "--observed-url",
            public_url,
        )
        self.assertEqual(attached.returncode, 0, attached.stderr)
        sources_path = self.project / "data" / "sources.jsonl"
        sources = self.read_jsonl("data/sources.jsonl")
        source = sources[-1]
        source["url"] = private_url
        source["final_url"] = private_url
        source["redirect_chain"] = [private_url]
        sources_path.write_text(
            "".join(
                json.dumps(item, ensure_ascii=False, separators=(",", ":"))
                + "\n"
                for item in sources
            ),
            encoding="utf-8",
        )
        rejected_verify = self.run_cli(
            "source-verify",
            "SRC-0003",
            "--publisher",
            "测试账号",
            "--year",
            "2027",
            "--publication-note",
            "页面未明示日期",
            "--claim",
            "不应核验私网 URL",
        )
        self.assertEqual(rejected_verify.returncode, 2)
        self.assertIn("非全局可路由 IP", rejected_verify.stderr)
        self.assertEqual(
            self.read_jsonl("data/sources.jsonl")[-1]["status"],
            "captured",
        )

    def test_secondary_source_verify_rejects_local_content_without_snapshot(self):
        sources_path = self.project / "data" / "sources.jsonl"
        sources = self.read_jsonl("data/sources.jsonl")
        source = sources[0]
        source["kind"] = "secondary"
        source["url"] = "https://example.com/public/post/42"
        source["final_url"] = source["url"]
        source["redirect_chain"] = [source["url"]]
        sources_path.write_text(
            "".join(
                json.dumps(item, ensure_ascii=False, separators=(",", ":"))
                + "\n"
                for item in sources
            ),
            encoding="utf-8",
        )

        result = self.run_cli(
            "source-verify",
            source["id"],
            "--publisher",
            "测试账号",
            "--year",
            "2027",
            "--publication-note",
            "页面未明示日期",
            "--claim",
            "不应通过本地文件核验",
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("secondary 来源必须先附加或抓取快照", result.stderr)

    def test_secondary_attach_rejects_unsafe_final_and_intermediate_urls(self):
        original_url = "https://example.com/public/post/42"
        added = self.run_cli(
            "source-add",
            "--title",
            "稳定公开内容",
            "--publisher",
            "测试账号",
            "--kind",
            "secondary",
            "--url",
            original_url,
            "--claim",
            "等待核验",
        )
        self.assertEqual(added.returncode, 0, added.stderr)

        invalid_final = self.run_cli(
            "source-attach",
            "SRC-0003",
            "--snapshot",
            "snapshots/sources/2026-07-24_integration.html",
            "--observed-url",
            original_url,
            "--observed-url",
            "https://example.com/public/post/43?token=secret",
        )
        self.assertEqual(invalid_final.returncode, 2)
        self.assertIn("token", invalid_final.stderr)

        invalid_intermediate = self.run_cli(
            "source-attach",
            "SRC-0003",
            "--snapshot",
            "snapshots/sources/2026-07-24_integration.html",
            "--observed-url",
            original_url,
            "--observed-url",
            "https://example.com/redirect?utm_source=search",
            "--observed-url",
            "https://example.com/public/post/43",
        )
        self.assertEqual(invalid_intermediate.returncode, 2)
        self.assertIn("utm_source", invalid_intermediate.stderr)

        source = self.read_jsonl("data/sources.jsonl")[-1]
        self.assertEqual(source["status"], "registered")
        self.assertIsNone(source["final_url"])
        self.assertEqual(source["redirect_chain"], [])
        self.assertIsNone(source["snapshot_path"])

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

        reported = self.run_cli("report")
        self.assertEqual(reported.returncode, 0, reported.stdout + reported.stderr)
        content_check = self.run_cli("check", "--profile", "local")
        self.assertEqual(
            content_check.returncode,
            0,
            content_check.stdout + content_check.stderr,
        )

        worktree_gate = subprocess.run(
            ["make", "-n", "quality-worktree"],
            cwd=self.project,
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(
            worktree_gate.returncode,
            0,
            worktree_gate.stdout + worktree_gate.stderr,
        )
        self.assertNotIn("git-readiness", worktree_gate.stdout)

        result = self.run_cli("git-readiness")
        self.assertEqual(result.returncode, 1)
        self.assertIn("future.py", result.stdout)
        self.assertIn("尚未被 Git 跟踪", result.stdout)

    def test_public_projection_detects_and_idempotently_syncs_drift(self):
        target, env = self.prepare_public_projection_pair()

        checked = self.run_projection_command(
            "public-projection-check",
            env=env,
        )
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

        synced = self.run_projection_command(
            "public-projection-sync",
            env=env,
        )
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

        repeated = self.run_projection_command(
            "public-projection-sync",
            env=env,
        )
        self.assertEqual(
            repeated.returncode,
            0,
            repeated.stdout + repeated.stderr,
        )
        self.assertIn("无需写入", repeated.stdout)

    def test_public_projection_rejects_wrong_project_marker(self):
        _, env = self.prepare_public_projection_pair(wrong_marker=True)
        result = self.run_projection_command(
            "public-projection-check",
            env=env,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("project marker 不匹配", result.stderr)

    def test_public_projection_rejects_forbidden_term(self):
        _, env = self.prepare_public_projection_pair(leak=True)
        result = self.run_projection_command(
            "public-projection-check",
            env=env,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("公开投影泄漏扫描失败", result.stderr)
        self.assertIn("README.md", result.stderr)


if __name__ == "__main__":
    unittest.main()
