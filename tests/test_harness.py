import ast
import argparse
import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import contextmanager, redirect_stderr
from datetime import date, timedelta
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_PATH = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS_PATH))

from harnesslib import capture, core, domain, validation
from harnesslib.capture import file_content_metadata, snapshot_extension
from harnesslib.commands import sources as source_commands
from harnesslib.commands.programs import validated_retirement_evidence


def configured_material_paths():
    config = core.project_config()
    directories = config["adjacent_material_directories"]
    return [
        str(Path(directory) / f"fixture-{index}.pdf")
        for index, directory in enumerate(directories[:2], start=1)
    ]


@contextmanager
def temporary_material_project():
    config = core.project_config()
    with tempfile.TemporaryDirectory() as directory:
        temporary_root = Path(directory)
        project_root = temporary_root / "样例记录项目"
        config_path = project_root / "config" / "project.json"
        config_path.parent.mkdir(parents=True)
        config_path.write_text(
            json.dumps(config, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        fixtures = {
            raw_path: (
                b"%PDF-1.4\n% adjacent material fixture "
                + str(index).encode("ascii")
                + b"\n%%EOF\n"
            )
            for index, raw_path in enumerate(
                configured_material_paths(),
                start=1,
            )
        }
        fixture_paths = {}
        for raw_path, content in fixtures.items():
            fixture_path = (project_root / raw_path).resolve()
            fixture_path.parent.mkdir(parents=True, exist_ok=True)
            fixture_path.write_bytes(content)
            fixture_paths[raw_path] = fixture_path
        with (
            mock.patch.object(core, "ROOT", project_root),
            mock.patch.object(core, "CONFIG_PATH", config_path),
        ):
            yield fixture_paths


def criterion_record(**overrides):
    record = {
        "id": "AC-01",
        "description": "结果可验证",
        "status": "pending",
        "evidence": [],
        "record_evidence": [],
        "passed_at": None,
    }
    record.update(overrides)
    return record


def task_record(**overrides):
    record = {
        "id": "TASK-0001",
        "title": "测试任务",
        "category": "Harness",
        "due": "2026-08-01",
        "priority": "high",
        "status": "pending",
        "acceptance_criteria": [criterion_record()],
        "evidence": [],
        "blocked_by": [],
        "block_reason": None,
        "created_at": "2026-07-24T10:00:00+08:00",
        "started_at": None,
        "completed_at": None,
    }
    record.update(overrides)
    return record


def source_record(**overrides):
    config = core.project_config()
    official_host = f"records.{config['official_domain_suffixes'][0]}"
    official_url = f"https://{official_host}/source"
    record = {
        "id": "SRC-0001",
        "title": "测试来源",
        "publisher": config["required_official_publishers"][0],
        "kind": "official",
        "url": official_url,
        "final_url": official_url,
        "redirect_chain": [
            official_url,
        ],
        "local_path": None,
        "snapshot_path": "snapshots/sources/2026-07-24_test.html",
        "published_at": "2026-07-01",
        "publication_note": None,
        "applicable_year": 2027,
        "checked_at": "2026-07-24",
        "captured_at": "2026-07-24T10:01:00+08:00",
        "verified_at": "2026-07-24T10:02:00+08:00",
        "content_type": "text/html",
        "content_length": 10,
        "sha256": "a" * 64,
        "claim": "支持测试结论",
        "status": "verified",
        "status_reason": None,
        "status_changed_at": "2026-07-24T10:02:00+08:00",
        "created_at": "2026-07-24T10:00:00+08:00",
    }
    record.update(overrides)
    if "redirect_chain" not in overrides:
        original_url = record.get("url")
        final_url = record.get("final_url")
        record["redirect_chain"] = (
            []
            if not original_url or not final_url
            else (
                [original_url]
                if original_url == final_url
                else [original_url, final_url]
            )
        )
    return record


def program_record(**overrides):
    config = core.project_config()
    record = {
        "code": "990101",
        "name": "基础模块",
        "institution": config["target_institution_working_name"],
        "research_directions": ["方向甲"],
        "exam_subjects": [
            {"code": str(600 + index), "name": subject}
            for index, subject in enumerate(
                config["required_subjects"],
                start=1,
            )
        ],
        "applicable_year": 2027,
        "verification_status": "confirmed_current",
        "field_evidence": {
            field: [
                {
                    "source_id": "SRC-0001",
                    "locator": f"记录目录中的 {field} 条目",
                }
            ]
            for field in core.PROGRAM_EVIDENCE_FIELDS
        },
        "verified_at": "2026-07-24T10:02:00+08:00",
        "created_at": "2026-07-24T10:02:00+08:00",
        "withdrawal_reason": None,
        "withdrawn_at": None,
    }
    record.update(overrides)
    return record


def programs_data(*programs):
    latest = max(
        (program["verified_at"] for program in programs if program.get("verified_at")),
        default=None,
    )
    return {
        "schema_version": core.SCHEMA_VERSION,
        "admission_year": 2027,
        "institution_code": None,
        "institution_name": core.project_config()[
            "target_institution_working_name"
        ],
        "last_verified_at": latest,
        "admission_lifecycle": {
            "artifact_schema_version": 1,
            "batch_count": 0,
            "last_batch_id": None,
            "head_digest": "0" * 64,
            "batches": [],
        },
        "programs": list(programs),
        "notes": [],
    }


class HarnessTests(unittest.TestCase):
    def test_authority_report_refresh_failure_is_commit_safe(self):
        stderr = io.StringIO()
        with mock.patch.object(
            domain,
            "write_status_report",
            side_effect=OSError("合成报告失败"),
        ), redirect_stderr(stderr):
            domain.refresh_status_after_commit("权威数据变更")

        self.assertIn("已提交", stderr.getvalue())
        self.assertIn("运行 report", stderr.getvalue())

    def test_internal_dependency_direction(self):
        package = SCRIPTS_PATH / "harnesslib"
        allowed = {
            "core.py": {"secondary_platforms"},
            "capture.py": {"core"},
            "learning.py": set(),
            "domain.py": {"core", "learning", "validators.admissions"},
            "migration_v5.py": {"core", "validators.admissions"},
            "migrations.py": {"core"},
            "validation.py": {
                "admissions",
                "core",
                "domain",
                "validators.admissions",
                "validators.common",
                "validators.config",
                "validators.learning",
                "validators.programs",
                "validators.repository",
                "validators.sources",
                "validators.study",
                "validators.syllabus",
                "validators.tasks",
            },
            "cli.py": {
                "commands.admissions",
                "commands.programs",
                "commands.project",
                "commands.sources",
                "commands.study",
                "commands.tasks",
                "core",
            },
        }
        for filename, allowed_modules in allowed.items():
            tree = ast.parse((package / filename).read_text(encoding="utf-8"))
            imported = {
                node.module
                for node in ast.walk(tree)
                if isinstance(node, ast.ImportFrom)
                and node.level == 1
                and node.module is not None
            }
            self.assertEqual(
                imported - allowed_modules,
                set(),
                f"{filename} 出现反向或未知内部依赖",
            )
        command_allowed = {
            "admissions",
            "capture",
            "core",
            "domain",
            "validation",
        }
        for path in (package / "commands").glob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            imported = {
                node.module
                for node in ast.walk(tree)
                if isinstance(node, ast.ImportFrom)
                and node.level == 2
                and node.module is not None
            }
            self.assertEqual(
                imported - command_allowed,
                set(),
                f"commands/{path.name} 出现反向或未知内部依赖",
            )
        validator_allowed = {"core", "domain"}
        for path in (package / "validators").glob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            imported = {
                node.module
                for node in ast.walk(tree)
                if isinstance(node, ast.ImportFrom)
                and node.level == 2
                and node.module is not None
            }
            self.assertEqual(
                imported - validator_allowed,
                set(),
                f"validators/{path.name} 出现反向或未知内部依赖",
            )

    def test_next_id_skips_unrelated_ids(self):
        records = [
            {"id": "TASK-0002"},
            {"id": "SRC-9999"},
            {"id": "TASK-x"},
            {"id": f"TASK-{'9' * 5000}"},
        ]
        self.assertEqual(core.next_id(records, "TASK"), "TASK-0003")

    def test_slugify_preserves_chinese(self):
        self.assertEqual(domain.slugify("2027 记录目录 核对"), "2027-记录目录-核对")

    def test_parse_date_rejects_non_iso_date(self):
        with self.assertRaises(core.HarnessError):
            core.parse_date("2026/07/24", "date")

    def test_url_validation_rejects_embedded_credentials(self):
        with self.assertRaisesRegex(core.HarnessError, "用户名或密码"):
            core.validate_url(
                "https://user:secret@records.example.org/source"
            )

    def test_url_validation_rejects_query_and_fragment_credentials(self):
        credential_urls = {
            (
                "https://records.example.org/source"
                "?year=2027&access_token=LEAK_QUERY_123"
            ): ("query", "access_token", "LEAK_QUERY_123"),
            (
                "https://records.example.org/source"
                "#route=detail&refreshToken=LEAK_FRAGMENT_123"
            ): ("fragment", "refreshToken", "LEAK_FRAGMENT_123"),
        }
        for url, (component, key, secret) in credential_urls.items():
            with self.subTest(url=url):
                with self.assertRaises(core.HarnessError) as raised:
                    core.validate_url(url)
                message = str(raised.exception)
                self.assertIn(component, message)
                self.assertIn(key, message)
                self.assertNotIn(secret, message)

    def test_malformed_url_does_not_echo_credential_value(self):
        secret = "LEAK_BAD_PORT_123"
        with self.assertRaises(core.HarnessError) as raised:
            core.validate_url(
                "https://records.example.org:bad/source"
                f"?access_token={secret}"
            )
        message = str(raised.exception)
        self.assertIn("access_token", message)
        self.assertNotIn(secret, message)

    def test_url_validation_preserves_benign_query_and_fragment(self):
        core.validate_url(
            "https://records.example.org/source"
            "?year=2027&source=archive&secretariat=public"
            "#section=admission&topic=tokenomics"
        )

    def test_url_validation_rejects_malformed_hosts_and_ports(self):
        invalid_urls = [
            "https://records.example.org:bad/source",
            "https://example .org/source",
            "https://[bad/source",
            "https://records.example.org:0/source",
        ]
        for url in invalid_urls:
            with self.subTest(url=url):
                with self.assertRaises(core.HarnessError):
                    core.validate_url(url)

    def test_secondary_url_validation_accepts_stable_content_urls(self):
        valid_urls = (
            "https://example.com/public/post?id=42&ref=archive",
            (
                "https://example.com/public/post?secretariat=public"
                "&support_ticket_count=3&tokenomics=article"
            ),
            "https://8.8.8.8/public/post",
        )
        for url in valid_urls:
            with self.subTest(url=url):
                core.validate_secondary_url(url)

    def test_secondary_url_validation_works_without_optional_extension(self):
        with mock.patch.dict(
            sys.modules,
            {"harnesslib.secondary_platforms": None},
        ):
            core.validate_secondary_url(
                "https://example.com/public/post?id=42&ref=archive"
            )
            with self.assertRaisesRegex(core.HarnessError, "share_token"):
                core.validate_secondary_url(
                    "https://example.com/public/post?share_token=secret"
                )

    def test_secondary_url_validation_rejects_unstable_or_sensitive_urls(self):
        invalid_urls = {
            "https://example.com/post?Access_Token=secret": "Access_Token",
            "https://example.com/post?utm_source=search": "utm_source",
            "https://example.com/post?shareId=123": "shareId",
            "https://example.com/post#comments": "fragment",
            "http://example.com/post": "HTTPS",
            "https://localhost/post": "公开完整域名",
            "https://intranet/post": "公开完整域名",
            "https://service.internal/post": "特殊用途域名",
            "https://service.test/post": "特殊用途域名",
            "https://127.0.0.1/post": "非全局可路由 IP",
            "https://10.0.0.1/post": "非全局可路由 IP",
            "https://[::1]/post": "非全局可路由 IP",
            "https://224.0.0.1/post": "非全局可路由 IP",
            "https://127.1/post": "非规范 IPv4",
            "https://127.0.1/post": "非规范 IPv4",
            "https://0x7f.1/post": "非规范 IPv4",
            "https://0177.1/post": "非规范 IPv4",
            "https://127.000.000.001/post": "非规范 IPv4",
            "https://service.example/post": "特殊用途域名",
            "https://service.alt/post": "特殊用途域名",
        }
        for url, message in invalid_urls.items():
            with self.subTest(url=url):
                with self.assertRaisesRegex(core.HarnessError, message):
                    core.validate_secondary_url(url)

    def test_secondary_url_validation_redacts_credential_values(self):
        credential_urls = {
            "https://example.com/post?refresh_token=LEAK_REFRESH_123": (
                "refresh_token",
                "LEAK_REFRESH_123",
            ),
            "https://example.com/post?client_secret=LEAK_CLIENT_123": (
                "client_secret",
                "LEAK_CLIENT_123",
            ),
            "https://example.com/post?api_key=LEAK_API_123": (
                "api_key",
                "LEAK_API_123",
            ),
            "https://example.com/post?apikey=LEAK_APIKEY_123": (
                "apikey",
                "LEAK_APIKEY_123",
            ),
            "https://example.com/post?refresh-token=LEAK_DASH_123": (
                "refresh-token",
                "LEAK_DASH_123",
            ),
            "https://example.com/post?clientSecret=LEAK_CAMEL_123": (
                "clientSecret",
                "LEAK_CAMEL_123",
            ),
            "https://example.com/post?my_session_token=LEAK_NESTED_123": (
                "my_session_token",
                "LEAK_NESTED_123",
            ),
            "https://example.com/post?myAuthorization=LEAK_AUTH_123": (
                "myAuthorization",
                "LEAK_AUTH_123",
            ),
            "https://example.com/post?myApiKey=LEAK_NGRAM_123": (
                "myApiKey",
                "LEAK_NGRAM_123",
            ),
            "https://example.com/post?authCode=LEAK_CODE_123": (
                "authCode",
                "LEAK_CODE_123",
            ),
            "https://example.com/post?pwd=LEAK_PWD_123": (
                "pwd",
                "LEAK_PWD_123",
            ),
            "https://example.com/post?passphrase=LEAK_PHRASE_123": (
                "passphrase",
                "LEAK_PHRASE_123",
            ),
            "https://example.com/post?foo=1;token=LEAK_SEMICOLON_123": (
                "分号",
                "LEAK_SEMICOLON_123",
            ),
            "https://example.com/post?foo=1%3Btoken=LEAK_ENCODED_123": (
                "分号",
                "LEAK_ENCODED_123",
            ),
        }
        for url, (expected, secret) in credential_urls.items():
            with self.subTest(url=url):
                with self.assertRaises(core.HarnessError) as raised:
                    core.validate_secondary_url(url)
                message = str(raised.exception)
                self.assertIn(expected, message)
                self.assertNotIn(secret, message)

    def test_secondary_capture_rejects_noncanonical_chain_before_write(self):
        original_url = "https://example.com/public/post/42"
        unsafe_final_url = (
            "https://example.com/public/post/43?utm_source=LEAK_VALUE"
        )
        source = {
            "id": "SRC-9001",
            "kind": "secondary",
            "status": "registered",
            "url": original_url,
        }
        fetched = {
            "content": b"not written",
            "content_type": "text/html",
            "content_length": 11,
            "final_url": unsafe_final_url,
            "redirect_chain": [original_url, unsafe_final_url],
        }
        with (
            mock.patch.object(
                source_commands,
                "load_jsonl",
                return_value=[source],
            ),
            mock.patch.object(
                source_commands,
                "project_config",
                return_value={
                    "source_capture_max_bytes": 1024,
                    "source_capture_timeout_seconds": 1,
                    "source_capture_private_host_allowlist": [],
                },
            ),
            mock.patch.object(
                source_commands,
                "fetch_url",
                return_value=fetched,
            ),
            mock.patch.object(source_commands, "atomic_write_bytes") as write,
        ):
            with self.assertRaises(core.HarnessError) as raised:
                source_commands.command_source_capture(
                    argparse.Namespace(id="SRC-9001")
                )
        self.assertIn("utm_source", str(raised.exception))
        self.assertNotIn("LEAK_VALUE", str(raised.exception))
        write.assert_not_called()
        self.assertEqual(source["status"], "registered")
        self.assertNotIn("snapshot_path", source)

    def test_project_config_rejects_incoherent_exam_cycle(self):
        config = core.project_config()
        malformed = {
            **config,
            "exam_cycle": {
                "initial_exam_year": 2026,
                "admission_year": 2029,
            },
        }
        errors = validation.project_config_validation_errors(malformed)
        self.assertTrue(any("下一年" in error for error in errors))

    def test_project_config_requires_exact_private_capture_hosts(self):
        config = core.project_config()
        invalid_allowlists = [
            ["*"],
            ["http://localhost"],
            ["localhost:8080"],
            ["LOCALHOST", "localhost."],
        ]
        for allowlist in invalid_allowlists:
            with self.subTest(allowlist=allowlist):
                malformed = {
                    **config,
                    "source_capture_private_host_allowlist": allowlist,
                }
                errors = validation.project_config_validation_errors(malformed)
                self.assertTrue(
                    any(
                        "source_capture_private_host_allowlist" in error
                        for error in errors
                    )
                )

    def test_project_config_requires_exact_official_domain_suffixes(self):
        config = core.project_config()
        invalid_suffixes = [
            ["*"],
            ["https://example.org"],
            ["cn"],
            ["EXAMPLE.ORG", "example.org."],
        ]
        for suffixes in invalid_suffixes:
            with self.subTest(suffixes=suffixes):
                malformed = {
                    **config,
                    "official_domain_suffixes": suffixes,
                }
                errors = validation.project_config_validation_errors(malformed)
                self.assertTrue(
                    any("official_domain_suffixes" in error for error in errors)
                )

    def test_project_config_rejects_invalid_version_and_future_creation(self):
        config = {
            **core.project_config(),
            "harness_version": "version-three",
            "created_at": "2099-01-01",
        }
        errors = validation.project_config_validation_errors(config)
        self.assertTrue(any("x.y.z" in error for error in errors))
        self.assertTrue(any("created_at 不能晚于今天" in error for error in errors))

    def test_project_config_version_must_match_running_harness(self):
        config = {
            **core.project_config(),
            "harness_version": "9.9.9",
        }
        errors = validation.project_config_validation_errors(config)
        self.assertTrue(
            any(
                f"必须与当前代码版本 {core.HARNESS_VERSION} 一致" in error
                for error in errors
            )
        )

    def test_atomic_writes_replace_complete_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "state.txt"
            core.atomic_write_text(path, "old\n")
            core.atomic_write_bytes(path, b"new\n")
            self.assertEqual(path.read_bytes(), b"new\n")
            self.assertEqual(list(path.parent.glob(".*.tmp")), [])

    def test_markdown_link_validation_detects_broken_relative_link(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "README.md").write_text(
                "[存在](ok.md) [缺失](missing.md)\n",
                encoding="utf-8",
            )
            (root / "ok.md").write_text("ok\n", encoding="utf-8")
            errors = validation.markdown_link_errors(root)
        self.assertEqual(len(errors), 1)
        self.assertIn("missing.md", errors[0])

    def test_text_quality_rejects_extra_blank_line_at_eof(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "bad.md").write_text(
                "content\n\n",
                encoding="utf-8",
            )
            errors = validation.text_quality_errors(root)
        self.assertTrue(any("末尾存在多余空行" in error for error in errors))

    def test_text_quality_covers_workflows_and_coveragerc(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            workflow = root / ".github" / "workflows" / "quality.yml"
            workflow.parent.mkdir(parents=True)
            workflow.write_text("name: Quality \n", encoding="utf-8")
            (root / ".coveragerc").write_text(
                "[run]\nbranch = true",
                encoding="utf-8",
            )
            errors = validation.text_quality_errors(root)
        self.assertTrue(any("quality.yml:1" in error for error in errors))
        self.assertTrue(
            any(".coveragerc" in error and "缺少换行" in error for error in errors)
        )

    def test_quality_targets_separate_content_and_git_recovery(self):
        def dry_run(target):
            return subprocess.run(
                ["make", "-n", target],
                cwd=ROOT,
                text=True,
                capture_output=True,
                check=False,
            )

        worktree = dry_run("quality-worktree")
        self.assertEqual(
            worktree.returncode,
            0,
            worktree.stdout + worktree.stderr,
        )
        for command in (
            "scripts/harness.py report",
            "scripts/harness.py check --profile local",
            "-m coverage run",
            "-m compileall",
            "sh -n init.sh",
            "git diff --check",
        ):
            self.assertIn(command, worktree.stdout)
        self.assertNotIn("git-readiness", worktree.stdout)
        ordered_commands = (
            "scripts/harness.py report",
            "scripts/harness.py check --profile local",
            "-m coverage run",
            "-m compileall",
            "git diff --check",
        )
        positions = [
            worktree.stdout.index(command) for command in ordered_commands
        ]
        self.assertEqual(positions, sorted(positions))

        local = dry_run("quality-local")
        self.assertEqual(local.returncode, 0, local.stdout + local.stderr)
        self.assertIn("check --profile local", local.stdout)
        self.assertIn("git-readiness", local.stdout)
        self.assertGreater(
            local.stdout.index("git-readiness"),
            local.stdout.index("git diff --check"),
        )

        repository = dry_run("quality-repo")
        self.assertEqual(
            repository.returncode,
            0,
            repository.stdout + repository.stderr,
        )
        self.assertIn("check --profile remote", repository.stdout)
        self.assertNotIn("check --profile local", repository.stdout)
        self.assertIn("git-readiness", repository.stdout)
        self.assertGreater(
            repository.stdout.index("git-readiness"),
            repository.stdout.index("git diff --check"),
        )

    def test_quality_boundary_is_documented_at_all_entrypoints(self):
        projection_mode = core.project_config()["public_projection"]["mode"]
        if projection_mode != "source":
            self.assertEqual(projection_mode, "fixture")
            return
        for relative_path in (
            "README.md",
            "AGENTS.md",
            "CURRENT.md",
            "docs/OPERATING_MODEL.md",
            "docs/QUALITY.md",
        ):
            with self.subTest(path=relative_path):
                content = (ROOT / relative_path).read_text(encoding="utf-8")
                self.assertIn("quality-worktree", content)
                self.assertIn("quality-local", content)

    def test_task_closure_protocol_runs_content_gate_before_done(self):
        if core.project_config()["public_projection"]["mode"] != "source":
            return
        documents = {
            "README.md": ("## 一次调研的最小闭环", "其他常用操作"),
            "AGENTS.md": ("## 完成与交接", "## 关键命令"),
            "docs/OPERATING_MODEL.md": ("## 会话交接协议", None),
        }
        for relative_path, (start, end) in documents.items():
            with self.subTest(path=relative_path):
                content = (ROOT / relative_path).read_text(encoding="utf-8")
                protocol = content.split(start, 1)[1]
                if end:
                    protocol = protocol.split(end, 1)[0]
                self.assertLess(
                    protocol.index("quality-worktree"),
                    protocol.index("task-done"),
                )

    def test_absolute_data_path_is_rejected(self):
        with self.assertRaises(core.HarnessError):
            core.resolve_data_path("/tmp/outside.txt")

    def test_adjacent_material_path_is_allowed(self):
        with temporary_material_project() as fixtures:
            raw_path = next(iter(fixtures))
            path = core.resolve_data_path(raw_path)
            self.assertEqual(path, fixtures[raw_path])
            self.assertTrue(path.is_file())

    def test_snapshot_extension_prefers_content_type(self):
        self.assertEqual(
            snapshot_extension("application/pdf", "https://example.com/page"),
            ".pdf",
        )

    def test_fetch_url_records_final_url_and_content_metadata(self):
        class Response:
            headers = {
                "Content-Length": "4",
                "Content-Type": "application/pdf; charset=binary",
            }

            def __init__(self):
                self.buffer = io.BytesIO(b"test")

            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def read(self, size):
                return self.buffer.read(size)

            def geturl(self):
                return "https://records.example.org/final.pdf"

        opener = mock.Mock()
        opener.open.return_value = Response()
        with mock.patch(
            "harnesslib.capture.build_opener",
            return_value=opener,
        ):
            result = capture.fetch_url(
                "https://records.example.org/source",
                max_bytes=10,
                private_host_allowlist={"records.example.org"},
            )
        self.assertEqual(result["content"], b"test")
        self.assertEqual(result["content_type"], "application/pdf")
        self.assertEqual(result["content_length"], 4)
        self.assertEqual(
            result["final_url"],
            "https://records.example.org/final.pdf",
        )

    def test_fetch_url_rejects_declared_oversized_content(self):
        class Response:
            headers = {
                "Content-Length": "11",
                "Content-Type": "text/plain",
            }

            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def read(self, _):
                return b""

        opener = mock.Mock()
        opener.open.return_value = Response()
        with mock.patch(
            "harnesslib.capture.build_opener",
            return_value=opener,
        ):
            with self.assertRaisesRegex(core.HarnessError, "超过上限"):
                capture.fetch_url(
                    "https://records.example.org/source",
                    max_bytes=10,
                    private_host_allowlist={"records.example.org"},
                )

    def test_network_capture_rejects_private_address_without_allowlist(self):
        with self.assertRaisesRegex(core.HarnessError, "非公网地址"):
            capture.ensure_safe_network_target("http://127.0.0.1/source")

    def test_unverified_source_cannot_be_task_evidence(self):
        sources = {"SRC-0001": source_record(status="captured")}
        error = domain.evidence_error(
            "SRC-0001", sources, require_verified_source=True
        )
        self.assertIn("尚未进入可信状态", error)

    def test_superseded_source_remains_valid_historical_evidence(self):
        sources = {
            "SRC-0001": source_record(
                status="superseded",
                status_reason="已发布新年度材料",
            )
        }
        self.assertIsNone(
            domain.evidence_error(
                "SRC-0001", sources, require_verified_source=True
            )
        )

    def test_research_task_requires_official_source(self):
        category = sorted(core.research_categories())[0]
        task = task_record(category=category)
        sources = {"SRC-0001": source_record(kind="secondary")}
        errors = domain.evidence_policy_errors(
            task,
            ["SRC-0001", f"research/{category}/.gitkeep"],
            sources,
        )
        self.assertTrue(any("verified 官方来源" in error for error in errors))

    def test_research_task_requires_matching_output_directory(self):
        categories = sorted(core.research_categories())
        category, other_category = categories[:2]
        task = task_record(category=category)
        sources = {"SRC-0001": source_record()}
        errors = domain.evidence_policy_errors(
            task,
            ["SRC-0001", f"research/{other_category}/.gitkeep"],
            sources,
        )
        self.assertTrue(
            any(f"research/{category}/" in error for error in errors)
        )

    def test_valid_done_task_has_per_criterion_evidence(self):
        criterion = criterion_record(
            status="passed",
            evidence=["docs/QUALITY.md"],
            passed_at="2026-07-24T10:06:00+08:00",
        )
        task = task_record(
            status="done",
            acceptance_criteria=[criterion],
            evidence=["docs/QUALITY.md"],
            started_at="2026-07-24T10:05:00+08:00",
            completed_at="2026-07-24T10:10:00+08:00",
        )
        self.assertEqual(validation.task_validation_errors([task], {}), [])

    def test_done_task_rejects_pending_criterion(self):
        task = task_record(
            status="done",
            started_at="2026-07-24T10:05:00+08:00",
            completed_at="2026-07-24T10:10:00+08:00",
        )
        errors = validation.task_validation_errors([task], {})
        self.assertTrue(any("未通过的验收条件" in error for error in errors))

    def test_top_level_task_evidence_must_be_derived(self):
        task = task_record(evidence=["docs/QUALITY.md"])
        errors = validation.task_validation_errors([task], {})
        self.assertTrue(any("顶层 evidence" in error for error in errors))

    def test_criterion_progress_is_derived_from_individual_states(self):
        task = task_record(
            acceptance_criteria=[
                criterion_record(status="passed"),
                criterion_record(id="AC-02"),
            ]
        )
        self.assertEqual(domain.criterion_progress(task), "1/2")

    def test_task_time_ordering_is_enforced(self):
        task = task_record(
            status="in_progress",
            started_at="2026-07-24T09:00:00+08:00",
        )
        errors = validation.task_validation_errors([task], {})
        self.assertTrue(any("started_at 早于 created_at" in error for error in errors))

    def test_in_progress_task_cannot_have_unresolved_dependency(self):
        first = task_record(
            id="TASK-0001",
            status="in_progress",
            started_at="2026-07-24T10:05:00+08:00",
            blocked_by=["TASK-0002"],
        )
        second = task_record(id="TASK-0002", priority="medium")
        errors = validation.task_validation_errors([first, second], {})
        self.assertTrue(any("仍有未完成依赖" in error for error in errors))

    def test_task_dependency_cycle_is_detected(self):
        first = task_record(id="TASK-0001", blocked_by=["TASK-0002"])
        second = task_record(id="TASK-0002", blocked_by=["TASK-0001"])
        errors = validation.task_validation_errors([first, second], {})
        self.assertTrue(any("依赖形成环" in error for error in errors))

    def test_domain_validators_detect_duplicate_ids_and_snapshots(self):
        task_errors = validation.task_validation_errors(
            [task_record(), task_record()],
            {},
        )
        source_errors = validation.source_validation_errors(
            [source_record(), source_record()]
        )
        log = {
            "id": "LOG-0001",
            "date": core.today().isoformat(),
            "subject": core.project_config()["required_subjects"][0],
            "minutes": 30,
            "topic": "专题甲",
            "created_at": core.now().isoformat(timespec="seconds"),
        }
        log_errors = validation.study_log_validation_errors([log, log])
        self.assertTrue(any("任务 ID 重复" in error for error in task_errors))
        self.assertTrue(any("来源 ID 重复" in error for error in source_errors))
        self.assertTrue(
            any("来源快照被重复引用" in error for error in source_errors)
        )
        self.assertTrue(any("学习记录 ID 重复" in error for error in log_errors))

    def test_registered_source_cannot_carry_captured_metadata(self):
        source = source_record(
            status="registered",
            snapshot_path=None,
            captured_at=None,
            verified_at=None,
            content_type=None,
            content_length=None,
        )
        errors = validation.source_validation_errors([source])
        self.assertTrue(any("不应有 sha256" in error for error in errors))

    def test_verified_source_requires_applicable_year(self):
        source = source_record(applicable_year=None)
        errors = validation.source_validation_errors([source])
        self.assertTrue(any("缺少 applicable_year" in error for error in errors))

    def test_source_allows_one_staged_year_but_rejects_later_cycles(self):
        staged = source_record(applicable_year=2028)
        self.assertFalse(
            any(
                "applicable_year 不能晚于" in error
                for error in validation.source_validation_errors([staged])
            )
        )
        source = source_record(applicable_year=2029)
        errors = validation.source_validation_errors([source])
        self.assertTrue(
            any("不能晚于下一目标年份 2028" in error for error in errors)
        )

    def test_verified_official_source_requires_snapshot(self):
        source = source_record(snapshot_path=None)
        errors = validation.source_validation_errors([source])
        self.assertTrue(any("官方来源缺少快照" in error for error in errors))

    def test_trusted_secondary_source_requires_public_url_snapshot_and_no_local_path(self):
        stable_url = "https://example.com/public/post/42"
        for status in ("verified", "superseded"):
            status_reason = "已有更新证据" if status == "superseded" else None
            cases = (
                (
                    source_record(
                        kind="secondary",
                        status=status,
                        status_reason=status_reason,
                        url=None,
                        final_url=None,
                        redirect_chain=[],
                    ),
                    "secondary 来源缺少公开 URL",
                ),
                (
                    source_record(
                        kind="secondary",
                        status=status,
                        status_reason=status_reason,
                        url=stable_url,
                        final_url=stable_url,
                        snapshot_path=None,
                    ),
                    "secondary 来源缺少快照",
                ),
                (
                    source_record(
                        kind="secondary",
                        status=status,
                        status_reason=status_reason,
                        url=stable_url,
                        final_url=stable_url,
                        local_path="docs/QUALITY.md",
                    ),
                    "secondary 来源禁止使用 local_path",
                ),
            )
            for source, expected in cases:
                with self.subTest(status=status, expected=expected):
                    errors = validation.source_validation_errors([source])
                    self.assertTrue(
                        any(expected in error for error in errors),
                        errors,
                    )

    def test_secondary_source_rejects_local_path_in_every_status(self):
        for status in (
            "registered",
            "captured",
            "verified",
            "superseded",
            "conflict",
        ):
            source = source_record(
                kind="secondary",
                status=status,
                status_reason=(
                    "测试状态原因"
                    if status in {"superseded", "conflict"}
                    else None
                ),
                local_path="docs/QUALITY.md",
            )
            errors = validation.source_validation_errors([source])
            self.assertTrue(
                any(
                    "secondary 来源禁止使用 local_path" in error
                    for error in errors
                ),
                (status, errors),
            )

    def test_secondary_final_url_and_redirect_chain_use_strict_validation(self):
        original_url = "https://example.com/public/post/42"
        unsafe_final_url = "https://example.com/public/post/43#comments"
        source = source_record(
            kind="secondary",
            url=original_url,
            final_url=unsafe_final_url,
            redirect_chain=[original_url, unsafe_final_url],
        )
        errors = validation.source_validation_errors([source])
        self.assertTrue(
            any("final_url" in error and "fragment" in error for error in errors),
            errors,
        )
        self.assertTrue(
            any(
                "redirect_chain 第 2 项" in error and "fragment" in error
                for error in errors
            ),
            errors,
        )

    def test_official_source_rejects_unlisted_domain(self):
        source = source_record(url="https://example.com/not-official")
        errors = validation.source_validation_errors([source])
        self.assertTrue(any("官方域名范围" in error for error in errors))

    def test_verified_official_source_rejects_unlisted_publisher(self):
        source = source_record(publisher="未知培训机构")
        errors = validation.source_validation_errors([source])
        self.assertTrue(any("发布主体不在配置范围" in error for error in errors))

    def test_captured_local_source_is_valid(self):
        with temporary_material_project() as fixtures:
            raw_path = next(iter(fixtures))
            path = core.resolve_data_path(raw_path)
            metadata = file_content_metadata(path)
            source = source_record(
                publisher="待核验",
                kind="local",
                url=None,
                final_url=None,
                local_path=raw_path,
                snapshot_path=None,
                published_at=None,
                applicable_year=None,
                captured_at="2026-07-24T10:00:00+08:00",
                verified_at=None,
                sha256=core.sha256_file(path),
                claim="本地内容待核验",
                status="captured",
                **metadata,
            )
            self.assertEqual(validation.source_validation_errors([source]), [])

    def test_source_rejects_multiple_content_paths(self):
        raw_path = configured_material_paths()[0]
        source = source_record(
            local_path=raw_path,
        )
        errors = validation.source_validation_errors([source])
        self.assertTrue(
            any(
                "local_path 与 snapshot_path 不能同时存在" in error
                for error in errors
            )
        )

    def test_source_time_ordering_is_enforced(self):
        source = source_record(
            captured_at="2026-07-24T10:03:00+08:00",
            verified_at="2026-07-24T10:02:00+08:00",
        )
        errors = validation.source_validation_errors([source])
        self.assertTrue(any("verified_at 早于 captured_at" in error for error in errors))

    def test_conflict_source_requires_reason(self):
        source = source_record(status="conflict", status_reason=None)
        errors = validation.source_validation_errors([source])
        self.assertTrue(any("缺少 status_reason" in error for error in errors))

    def test_superseded_source_must_preserve_prior_verification(self):
        source = source_record(
            status="superseded",
            status_reason="已发布新年度材料",
            verified_at=None,
        )
        errors = validation.source_validation_errors([source])
        self.assertTrue(any("缺少 verified_at" in error for error in errors))

    def test_source_audit_reports_captured_state(self):
        source = source_record(
            applicable_year=None,
            status="captured",
            checked_at=core.today().isoformat(),
        )
        issues = domain.source_issues(source, stale_days=120)
        self.assertIn("SRC-0001 缺少适用年份", issues)
        self.assertIn("SRC-0001 状态为 captured", issues)

    def test_superseded_source_skips_freshness_and_year_audit(self):
        source = source_record(
            applicable_year=None,
            status="superseded",
            checked_at="2020-01-01",
        )
        issues = domain.source_issues(source, stale_days=120)
        self.assertFalse(any("适用年份" in issue for issue in issues))
        self.assertFalse(any("未核验" in issue for issue in issues))

    def test_valid_program_requires_verified_official_source(self):
        source_map = {"SRC-0001": source_record()}
        errors = validation.program_validation_errors(
            programs_data(program_record()), source_map
        )
        self.assertEqual(errors, [])

    def test_program_rejects_blank_identity_fields(self):
        source_map = {"SRC-0001": source_record()}
        errors = validation.program_validation_errors(
            programs_data(program_record(code="", name="", institution="")),
            source_map,
        )
        self.assertTrue(any("不能为空" in error for error in errors))

    def test_program_status_must_match_applicable_year(self):
        source_map = {
            "SRC-0001": source_record(applicable_year=2026)
        }
        program = program_record(
            applicable_year=2026,
            verification_status="confirmed_current",
        )
        errors = validation.program_validation_errors(
            programs_data(program), source_map
        )
        self.assertTrue(any("应为 baseline_previous" in error for error in errors))

    def test_baseline_program_accepts_superseded_same_year_source(self):
        source_map = {
            "SRC-0001": source_record(
                applicable_year=2026,
                status="superseded",
                status_reason="已发布 2027 年目录",
            )
        }
        program = program_record(
            applicable_year=2026,
            verification_status="baseline_previous",
        )
        errors = validation.program_validation_errors(
            programs_data(program), source_map
        )
        self.assertEqual(errors, [])

    def test_withdrawn_program_requires_reason_and_verified_source(self):
        source_map = {
            "SRC-0001": source_record(
                status="superseded",
                status_reason="目录已更新",
            )
        }
        program = program_record(
            verification_status="withdrawn",
            withdrawal_reason=None,
            withdrawn_at="2026-07-24T10:02:00+08:00",
        )
        errors = validation.program_validation_errors(
            programs_data(program),
            source_map,
        )
        self.assertTrue(any("缺少 withdrawal_reason" in error for error in errors))
        self.assertTrue(
            any(
                "verification_status" in error
                and "状态不可信" in error
                for error in errors
            )
        )

    def test_retirement_source_must_be_verified_official_and_same_year(self):
        invalid_sources = {
            "SRC-0001": source_record(status="captured"),
            "SRC-0002": source_record(id="SRC-0002", kind="secondary"),
            "SRC-0003": source_record(
                id="SRC-0003",
                applicable_year=2026,
            ),
        }
        for source_id, expected in (
            ("SRC-0001", "尚未 verified"),
            ("SRC-0002", "不是 official"),
            ("SRC-0003", "适用年份不一致"),
        ):
            with self.subTest(source_id=source_id):
                with self.assertRaisesRegex(core.HarnessError, expected):
                    validated_retirement_evidence(
                        [f"{source_id}@目录修订条目"],
                        2027,
                        invalid_sources,
                    )

    def test_program_rejects_null_verified_at(self):
        source_map = {"SRC-0001": source_record()}
        program = program_record(verified_at=None)
        errors = validation.program_validation_errors(
            programs_data(program), source_map
        )
        self.assertTrue(any("缺少 verified_at" in error for error in errors))

    def test_program_rejects_nonofficial_source(self):
        source_map = {"SRC-0001": source_record(kind="secondary")}
        errors = validation.program_validation_errors(
            programs_data(program_record()), source_map
        )
        self.assertTrue(any("引用非官方来源" in error for error in errors))

    def test_future_study_log_is_rejected(self):
        tomorrow = (core.today() + timedelta(days=1)).isoformat()
        log = {
            "id": "LOG-0001",
            "date": tomorrow,
            "subject": core.project_config()["required_subjects"][0],
            "minutes": 60,
            "topic": "专题甲",
            "created_at": core.now().isoformat(timespec="seconds"),
        }
        errors = validation.study_log_validation_errors([log])
        self.assertTrue(any("不能晚于今天" in error for error in errors))

    def test_malformed_field_types_report_errors_instead_of_crashing(self):
        malformed_task = task_record(
            id=["TASK-0001"],
            category=[],
            priority={},
            status=[],
            blocked_by=[{}],
            acceptance_criteria=[
                criterion_record(status=[], evidence=[{}])
            ],
        )
        malformed_source = source_record(
            kind=[],
            status=[],
            url=[],
            final_url=[],
            snapshot_path=[],
            content_type=[],
        )
        malformed_program = program_record(
            code=[],
            applicable_year=[],
            verification_status=[],
        )
        malformed_log = {
            "id": "LOG-0001",
            "date": core.today().isoformat(),
            "subject": core.project_config()["required_subjects"][0],
            "minutes": True,
            "topic": "专题甲",
            "created_at": core.now().isoformat(timespec="seconds"),
        }
        results = [
            validation.task_validation_errors([malformed_task], {}),
            validation.source_validation_errors([malformed_source]),
            validation.program_validation_errors(
                programs_data(malformed_program),
                {"SRC-0001": source_record()},
            ),
            validation.study_log_validation_errors([malformed_log]),
        ]
        for errors in results:
            self.assertTrue(errors)

    def test_schema_rejects_missing_canonical_fields(self):
        task = task_record()
        del task["due"]
        log = {
            "id": "LOG-0001",
            "date": core.today().isoformat(),
            "subject": core.project_config()["required_subjects"][0],
            "minutes": 60,
            "topic": "专题甲",
            "created_at": core.now().isoformat(timespec="seconds"),
        }
        program_data = programs_data()
        del program_data["notes"]
        self.assertTrue(
            any(
                "缺少字段：due" in error
                for error in validation.task_validation_errors([task], {})
            )
        )
        self.assertTrue(
            any(
                "缺少字段：note" in error
                for error in validation.study_log_validation_errors([log])
            )
        )
        self.assertTrue(
            any(
                "缺少字段：notes" in error
                for error in validation.program_validation_errors(
                    program_data,
                    {},
                )
            )
        )

    def test_weekly_minutes_excludes_future_logs(self):
        as_of = date(2026, 7, 24)
        logs = [
            {"date": "2026-07-20", "minutes": 30},
            {"date": "2026-07-25", "minutes": 90},
        ]
        self.assertEqual(domain.weekly_minutes(logs, as_of), 30)

    def test_generated_report_is_deterministic_for_date(self):
        report_one = domain.render_status_report(date(2026, 7, 24))
        report_two = domain.render_status_report(date(2026, 7, 24))
        self.assertEqual(report_one, report_two)
        self.assertIn(
            "<!-- generated by scripts/harness.py; DO NOT EDIT -->", report_one
        )
        self.assertIn("TASK-0001", report_one)
        self.assertIn("任务内容门禁：`make quality-worktree`", report_one)
        self.assertIn("Git 路径历史基线：`make quality-local`", report_one)
        self.assertIn("当前修改已经提交", report_one)
        self.assertIn("不代表任何命令已经通过", report_one)


if __name__ == "__main__":
    unittest.main()
