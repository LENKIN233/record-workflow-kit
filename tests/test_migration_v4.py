import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SOURCE_ROOT = Path(__file__).resolve().parents[1]


class MigrationV4Tests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.project = Path(self.temporary.name) / "样例记录项目"
        shutil.copytree(
            SOURCE_ROOT,
            self.project,
            ignore=shutil.ignore_patterns(
                ".git",
                ".harness-migrations",
                "__pycache__",
                ".coverage",
                ".coverage.*",
                "snapshots",
                "tmp",
            ),
        )
        (self.project / "snapshots" / "sources").mkdir(parents=True)
        self._configure_hermetic_fixture()
        self._downgrade_empty_project()

    def tearDown(self):
        self.temporary.cleanup()

    def _read_json(self, relative_path):
        return json.loads(
            (self.project / relative_path).read_text(encoding="utf-8")
        )

    def _write_json(self, relative_path, value):
        (self.project / relative_path).write_text(
            json.dumps(value, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    def _read_jsonl(self, relative_path):
        return [
            json.loads(line)
            for line in (self.project / relative_path)
            .read_text(encoding="utf-8")
            .splitlines()
            if line
        ]

    def _write_jsonl(self, relative_path, records):
        (self.project / relative_path).write_text(
            "".join(
                json.dumps(
                    record,
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
                + "\n"
                for record in records
            ),
            encoding="utf-8",
        )

    def _configure_hermetic_fixture(self):
        config = self._read_json("config/project.json")
        config["target_institution_working_name"] = "示例研究机构"
        config["required_subjects"] = ["模块甲", "模块乙"]
        config["required_official_publishers"] = list(
            dict.fromkeys(
                [
                    *config["required_official_publishers"],
                    "示例研究机构",
                    "示例登记机构",
                    "示例公共登记处",
                ]
            )
        )
        config["official_domain_suffixes"] = list(
            dict.fromkeys(
                [
                    *config["official_domain_suffixes"],
                    "example.net",
                    "example.org",
                    "registry.example.org",
                ]
            )
        )
        config["adjacent_material_directories"] = list(
            dict.fromkeys(
                [
                    *config["adjacent_material_directories"],
                    "../模块甲",
                    "../模块乙",
                ]
            )
        )
        config["research_categories"] = list(
            dict.fromkeys(
                [
                    *config.get("research_categories", []),
                    "记录政策",
                    "实体与负责人",
                    "阶段一",
                    "阶段二",
                    "结果数据",
                ]
            )
        )
        self._write_json("config/project.json", config)
        fixture_path = self.project / "docs" / "QUALITY.md"
        fixture_content = fixture_path.read_bytes()
        self._write_jsonl(
            "data/sources.jsonl",
            [
                {
                    "id": "SRC-0001",
                    "title": "仓库内迁移 fixture",
                    "publisher": "待核验",
                    "kind": "local",
                    "url": None,
                    "final_url": None,
                    "redirect_chain": [],
                    "local_path": "docs/QUALITY.md",
                    "snapshot_path": None,
                    "published_at": None,
                    "publication_note": None,
                    "applicable_year": None,
                    "checked_at": "2026-07-24",
                    "captured_at": "2026-07-24T00:00:00+08:00",
                    "verified_at": None,
                    "content_type": "text/markdown",
                    "content_length": len(fixture_content),
                    "sha256": hashlib.sha256(fixture_content).hexdigest(),
                    "claim": "仓库内迁移测试 fixture。",
                    "status": "captured",
                    "status_reason": None,
                    "status_changed_at": "2026-07-24T00:00:00+08:00",
                    "created_at": "2026-07-24T00:00:00+08:00",
                }
            ],
        )
        self._write_jsonl("data/tasks.jsonl", [])
        self._write_jsonl("data/study_logs.jsonl", [])

    def _downgrade_empty_project(self):
        config = self._read_json("config/project.json")
        config["schema_version"] = 3
        config["harness_version"] = "0.4.0"
        self._write_json("config/project.json", config)
        programs = self._read_json("data/programs.json")
        programs["schema_version"] = 3
        programs["institution_name"] = "示例研究机构"
        programs["programs"] = []
        programs["last_verified_at"] = None
        self._write_json("data/programs.json", programs)
        sources = self._read_jsonl("data/sources.jsonl")
        for source in sources:
            source.pop("redirect_chain", None)
        self._write_jsonl("data/sources.jsonl", sources)

    def _run(self, *arguments):
        return subprocess.run(
            [sys.executable, "scripts/migrate_v3_to_v4.py", *arguments],
            cwd=self.project,
            text=True,
            capture_output=True,
            check=False,
        )

    def test_empty_project_migrates_and_rerun_is_idempotent(self):
        first = self._run()
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        self.assertIn("迁移完成", first.stdout)
        self.assertEqual(
            self._read_json("config/project.json")["schema_version"],
            4,
        )
        self.assertEqual(
            self._read_json("data/programs.json")["schema_version"],
            4,
        )
        self.assertTrue(
            all(
                source["redirect_chain"] == []
                for source in self._read_jsonl("data/sources.jsonl")
            )
        )
        manifest = self._read_json(
            ".harness-migrations/v3-to-v4/manifest.json"
        )
        self.assertEqual(manifest["status"], "complete")

        second = self._run()
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertIn("此前已完成", second.stdout)

        programs = self._read_json("data/programs.json")
        programs["notes"].append("迁移完成后的合法 v4 修改")
        self._write_json("data/programs.json", programs)
        after_valid_change = self._run()
        self.assertEqual(
            after_valid_change.returncode,
            0,
            after_valid_change.stdout + after_valid_change.stderr,
        )
        self.assertIn("此前已完成", after_valid_change.stdout)

    def test_partial_application_resumes_from_manifest(self):
        first = self._run()
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        manifest_path = (
            self.project
            / ".harness-migrations"
            / "v3-to-v4"
            / "manifest.json"
        )
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        config_entry = manifest["files"]["config/project.json"]
        original_config = (
            manifest_path.parent / config_entry["original_file"]
        ).read_bytes()
        (self.project / "config" / "project.json").write_bytes(original_config)
        manifest["status"] = "applied"
        manifest_path.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

        resumed = self._run()
        self.assertEqual(resumed.returncode, 0, resumed.stdout + resumed.stderr)
        self.assertIn("续跑完成", resumed.stdout)
        self.assertEqual(
            self._read_json("config/project.json")["schema_version"],
            4,
        )

    def test_nonempty_program_requires_evidence_map_before_writes(self):
        programs = self._read_json("data/programs.json")
        programs["programs"] = [
            {
                "code": "990101",
                "applicable_year": 2027,
                "source_ids": ["SRC-0001"],
            }
        ]
        self._write_json("data/programs.json", programs)
        before_config = (
            self.project / "config" / "project.json"
        ).read_bytes()

        migrated = self._run()
        self.assertEqual(migrated.returncode, 2)
        self.assertIn("缺少 990101/2027", migrated.stdout)
        self.assertEqual(
            (self.project / "config" / "project.json").read_bytes(),
            before_config,
        )
        self.assertFalse(
            (
                self.project
                / ".harness-migrations"
                / "v3-to-v4"
                / "manifest.json"
            ).exists()
        )

    def test_nonempty_program_uses_explicit_field_evidence_map(self):
        snapshot_relative = "snapshots/sources/2026-07-24_catalog.html"
        snapshot = self.project / snapshot_relative
        snapshot.parent.mkdir(parents=True, exist_ok=True)
        content = b"<html>official catalog</html>\n"
        snapshot.write_bytes(content)
        source_url = "https://records.example.org/catalog"
        source = {
            "id": "SRC-9001",
            "title": "测试记录目录",
            "publisher": "示例登记机构",
            "kind": "official",
            "url": source_url,
            "final_url": source_url,
            "local_path": None,
            "snapshot_path": snapshot_relative,
            "published_at": "2026-07-01",
            "publication_note": None,
            "applicable_year": 2027,
            "checked_at": "2026-07-24",
            "captured_at": "2026-07-24T10:01:00+08:00",
            "verified_at": "2026-07-24T10:02:00+08:00",
            "content_type": "text/html",
            "content_length": len(content),
            "sha256": hashlib.sha256(content).hexdigest(),
            "claim": "目录列出基础模块及完整阶段一项目",
            "status": "verified",
            "status_reason": None,
            "status_changed_at": "2026-07-24T10:02:00+08:00",
            "created_at": "2026-07-24T10:00:00+08:00",
        }
        sources = self._read_jsonl("data/sources.jsonl")
        sources.append(source)
        self._write_jsonl("data/sources.jsonl", sources)
        program = {
            "code": "990101",
            "name": "基础模块",
            "institution": "示例研究机构",
            "research_directions": ["方向甲"],
            "exam_subjects": [
                {"code": "601", "name": "模块甲"},
                {"code": "801", "name": "模块乙"},
            ],
            "applicable_year": 2027,
            "verification_status": "confirmed_current",
            "source_ids": ["SRC-9001"],
            "verified_at": "2026-07-24T10:02:00+08:00",
            "created_at": "2026-07-24T10:02:00+08:00",
            "withdrawal_reason": None,
            "withdrawn_at": None,
        }
        programs = self._read_json("data/programs.json")
        programs["programs"] = [program]
        programs["last_verified_at"] = program["verified_at"]
        self._write_json("data/programs.json", programs)
        evidence_map = {
            "990101/2027": {
                field: [
                    {
                        "source_id": "SRC-9001",
                        "locator": f"记录目录中的 {field} 栏",
                    }
                ]
                for field in (
                    "identity",
                    "research_directions",
                    "exam_subjects",
                    "verification_status",
                )
            }
        }
        evidence_path = self.project / "evidence-map.json"
        evidence_path.write_text(
            json.dumps(evidence_map, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        redirect_chain_path = self.project / "redirect-chain-map.json"
        redirect_chain_path.write_text(
            json.dumps(
                {"SRC-9001": [source_url]},
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )

        migrated = self._run(
            "--evidence-map",
            str(evidence_path),
            "--redirect-chain-map",
            str(redirect_chain_path),
        )

        self.assertEqual(
            migrated.returncode,
            0,
            migrated.stdout + migrated.stderr,
        )
        migrated_program = self._read_json(
            "data/programs.json"
        )["programs"][0]
        self.assertNotIn("source_ids", migrated_program)
        self.assertEqual(
            set(migrated_program["field_evidence"]),
            {
                "identity",
                "research_directions",
                "exam_subjects",
                "verification_status",
            },
        )
        migrated_source = self._read_jsonl("data/sources.jsonl")[-1]
        self.assertEqual(
            migrated_source["redirect_chain"],
            [source_url],
        )

    def test_network_source_requires_explicit_redirect_chain_map(self):
        sources = self._read_jsonl("data/sources.jsonl")
        sources[0]["url"] = "https://records.example.org/source"
        sources[0]["final_url"] = "https://records.example.org/final"
        self._write_jsonl("data/sources.jsonl", sources)
        before_config = (
            self.project / "config" / "project.json"
        ).read_bytes()

        migrated = self._run()

        self.assertEqual(migrated.returncode, 2)
        self.assertIn("--redirect-chain-map", migrated.stdout)
        self.assertEqual(
            (self.project / "config" / "project.json").read_bytes(),
            before_config,
        )
        self.assertFalse(
            (
                self.project
                / ".harness-migrations"
                / "v3-to-v4"
                / "manifest.json"
            ).exists()
        )

    def test_invalid_legacy_source_ids_are_not_silently_normalized(self):
        programs = self._read_json("data/programs.json")
        programs["programs"] = [
            {
                "code": "990101",
                "applicable_year": 2027,
                "source_ids": ["SRC-0001", "SRC-0001", 42],
            }
        ]
        self._write_json("data/programs.json", programs)
        evidence_map = {
            "990101/2027": {
                field: [
                    {
                        "source_id": "SRC-0001",
                        "locator": "测试定位",
                    }
                ]
                for field in (
                    "identity",
                    "research_directions",
                    "exam_subjects",
                    "verification_status",
                )
            }
        }
        evidence_path = self.project / "evidence-map.json"
        evidence_path.write_text(
            json.dumps(evidence_map, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

        migrated = self._run("--evidence-map", str(evidence_path))

        self.assertEqual(migrated.returncode, 2)
        self.assertIn("原 source_ids 必须", migrated.stdout)
        self.assertFalse(
            (
                self.project
                / ".harness-migrations"
                / "v3-to-v4"
                / "manifest.json"
            ).exists()
        )


if __name__ == "__main__":
    unittest.main()
