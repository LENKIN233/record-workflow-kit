import copy
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_PATH = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS_PATH))

from harnesslib import core
from harnesslib.validators.config import project_config_validation_errors
from harnesslib.validators.programs import program_validation_errors
from harnesslib.validators.sources import source_validation_errors
from harnesslib.validators.study import study_log_validation_errors
from harnesslib.validators.syllabus import syllabus_atom_validation_errors
from harnesslib.validators.tasks import task_validation_errors


def current_timestamp() -> str:
    return core.now().isoformat(timespec="seconds")


def source_record(**overrides):
    timestamp = current_timestamp()
    official_host = (
        f"records.{core.project_config()['official_domain_suffixes'][0]}"
    )
    record = {
        "id": "SRC-9001",
        "title": "测试来源",
        "publisher": "待核验",
        "kind": "official",
        "url": f"https://{official_host}/test",
        "final_url": None,
        "redirect_chain": [],
        "local_path": None,
        "snapshot_path": None,
        "published_at": None,
        "publication_note": None,
        "applicable_year": None,
        "checked_at": core.today().isoformat(),
        "captured_at": None,
        "verified_at": None,
        "content_type": None,
        "content_length": None,
        "sha256": None,
        "claim": "支持测试结论",
        "status": "registered",
        "status_reason": None,
        "status_changed_at": timestamp,
        "created_at": timestamp,
    }
    record.update(overrides)
    return record


def program_record(**overrides):
    timestamp = current_timestamp()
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
                    "source_id": "SRC-9001",
                    "locator": f"测试目录中的 {field}",
                }
            ]
            for field in core.PROGRAM_EVIDENCE_FIELDS
        },
        "verified_at": timestamp,
        "created_at": timestamp,
        "withdrawal_reason": None,
        "withdrawn_at": None,
    }
    record.update(overrides)
    return record


def programs_document(program):
    return {
        "schema_version": core.SCHEMA_VERSION,
        "admission_year": 2027,
        "institution_code": None,
        "institution_name": core.project_config()[
            "target_institution_working_name"
        ],
        "last_verified_at": program["verified_at"],
        "admission_lifecycle": {
            "artifact_schema_version": 1,
            "batch_count": 0,
            "last_batch_id": None,
            "head_digest": "0" * 64,
            "batches": [],
        },
        "programs": [program],
        "notes": [],
    }


def program_source_map():
    return {
        "SRC-9001": {
            "status": "verified",
            "kind": "official",
            "applicable_year": 2027,
        }
    }


def task_record(**overrides):
    record = {
        "id": "TASK-9001",
        "title": "测试任务",
        "category": "Harness",
        "due": None,
        "priority": "high",
        "status": "pending",
        "acceptance_criteria": [
            {
                "id": "AC-01",
                "description": "结果可验证",
                "status": "pending",
                "evidence": [],
                "record_evidence": [],
                "passed_at": None,
            }
        ],
        "evidence": [],
        "blocked_by": [],
        "block_reason": None,
        "created_at": current_timestamp(),
        "started_at": None,
        "completed_at": None,
    }
    record.update(overrides)
    return record


def study_log_record(**overrides):
    record = {
        "id": "LOG-9001",
        "date": core.today().isoformat(),
        "subject": core.project_config()["required_subjects"][0],
        "minutes": 60,
        "topic": "专题甲",
        "note": "",
        "created_at": current_timestamp(),
    }
    record.update(overrides)
    return record


def syllabus_atom_record(**overrides):
    record = {
        "id": "ATOM-A-01",
        "subject_code": "601",
        "subject_name": "模块甲",
        "module_id": "M1",
        "module_name": "基础模块",
        "source_id": "SRC-9001",
        "official_pages": [1, 2],
        "official_locator": "fixture/1",
        "title": "合成考纲原子",
        "primary_unit": "U1",
        "reinforcement_units": ["U8", "U16"],
    }
    record.update(overrides)
    return record


def source_projection_config():
    config = copy.deepcopy(core.project_config())
    config["public_projection"] = {
        "mode": "source",
        "target_sibling": "../fixture-output",
        "target_project": "fixture output",
        "target_remote": "https://records.example.org/fixture.git",
        "engine_paths": ["Makefile", "scripts/harness.py"],
        "forbidden_terms": ["private fixture marker"],
    }
    return config


class ExactSchemaTests(unittest.TestCase):
    def test_current_v5_records_match_exact_contracts(self):
        config = copy.deepcopy(core.project_config())
        program = program_record()

        self.assertEqual(project_config_validation_errors(config), [])
        self.assertEqual(
            program_validation_errors(
                programs_document(program),
                program_source_map(),
            ),
            [],
        )
        self.assertEqual(source_validation_errors([source_record()]), [])
        self.assertEqual(task_validation_errors([task_record()], {}), [])
        self.assertEqual(
            study_log_validation_errors([study_log_record()]),
            [],
        )
        self.assertEqual(
            syllabus_atom_validation_errors(
                core.load_jsonl(core.SYLLABUS_ATOMS_PATH)
            ),
            [],
        )

    def test_syllabus_atom_schema_is_generic_and_exact(self):
        atom = syllabus_atom_record()
        self.assertEqual(syllabus_atom_validation_errors([atom]), [])

        atom["official_page"] = atom.pop("official_pages")
        errors = syllabus_atom_validation_errors([atom])
        self.assertIn(
            "data/syllabus_atoms.jsonl 第 1 条 缺少字段：official_pages",
            errors,
        )
        self.assertIn(
            "data/syllabus_atoms.jsonl 第 1 条 包含未知字段：official_page",
            errors,
        )

    def test_syllabus_atom_rejects_duplicate_ids_pages_and_units(self):
        first = syllabus_atom_record(
            official_pages=[2, 1, 1],
            reinforcement_units=["U16", "U16"],
        )
        second = syllabus_atom_record()
        errors = syllabus_atom_validation_errors([first, second])
        self.assertTrue(any("official_pages 不得重复" in error for error in errors))
        self.assertTrue(any("official_pages 必须升序排列" in error for error in errors))
        self.assertTrue(any("reinforcement_units 不得重复" in error for error in errors))
        self.assertIn("考纲 atom ID 重复：ATOM-A-01", errors)

    def test_syllabus_atom_rejects_invalid_scalar_boundaries(self):
        atom = syllabus_atom_record(
            subject_name=" 模块甲",
            source_id="source-1",
            official_pages=[True],
            primary_unit="U17",
            reinforcement_units=["U0"],
        )
        errors = syllabus_atom_validation_errors([atom])
        self.assertTrue(any("subject_name" in error for error in errors))
        self.assertTrue(any("source_id 格式无效" in error for error in errors))
        self.assertTrue(any("official_pages" in error for error in errors))
        self.assertTrue(any("primary_unit" in error for error in errors))
        self.assertTrue(any("reinforcement_units" in error for error in errors))

    def test_config_rejects_unknown_top_level_and_exam_cycle_fields(self):
        config = copy.deepcopy(core.project_config())
        config["timezome"] = config.pop("timezone")
        config["exam_cycle"]["admission_yaer"] = config["exam_cycle"].pop(
            "admission_year"
        )

        errors = project_config_validation_errors(config)

        self.assertIn(
            "config/project.json 缺少字段：timezone",
            errors,
        )
        self.assertIn(
            "config/project.json 包含未知字段：timezome",
            errors,
        )
        self.assertIn(
            "config/project.json exam_cycle 缺少字段：admission_year",
            errors,
        )
        self.assertIn(
            "config/project.json exam_cycle 包含未知字段：admission_yaer",
            errors,
        )

    def test_source_projection_config_accepts_only_bounded_exact_fields(self):
        self.assertEqual(
            project_config_validation_errors(source_projection_config()),
            [],
        )

        missing = source_projection_config()
        del missing["public_projection"]["target_remote"]
        missing["public_projection"]["unexpected"] = "value"
        errors = project_config_validation_errors(missing)
        self.assertTrue(any("缺少字段：target_remote" in e for e in errors))
        self.assertTrue(any("包含未知字段：unexpected" in e for e in errors))

        invalid_scalar_cases = (
            ("target_sibling", ""),
            ("target_project", " fixture output"),
            ("target_remote", "first\nsecond"),
            ("target_remote", 42),
        )
        for field, value in invalid_scalar_cases:
            with self.subTest(field=field, value=value):
                config = source_projection_config()
                config["public_projection"][field] = value
                errors = project_config_validation_errors(config)
                self.assertTrue(
                    any(field in error and "单行非空字符串" in error for error in errors),
                    errors,
                )

    def test_source_projection_config_rejects_unsafe_sibling_paths(self):
        invalid_paths = (
            "/tmp/fixture-output",
            "fixture-output",
            "../../fixture-output",
            "..\\fixture-output",
            "../..",
        )
        for path in invalid_paths:
            with self.subTest(path=path):
                config = source_projection_config()
                config["public_projection"]["target_sibling"] = path
                errors = project_config_validation_errors(config)
                self.assertTrue(
                    any("必须是 ../目录名 形式" in error for error in errors),
                    errors,
                )

    def test_source_projection_config_rejects_unsafe_engine_paths(self):
        invalid_path_lists = (
            [],
            ["Makefile", "Makefile"],
            ["/tmp/tool.py"],
            ["../tool.py"],
            [".git/config"],
            ["docs/private.md"],
            ["scripts/../tool.py"],
            ["scripts\\tool.py"],
        )
        for paths in invalid_path_lists:
            with self.subTest(paths=paths):
                config = source_projection_config()
                config["public_projection"]["engine_paths"] = paths
                errors = project_config_validation_errors(config)
                self.assertTrue(
                    any("public_projection.engine_paths" in error for error in errors),
                    errors,
                )

    def test_projection_modes_and_forbidden_terms_are_exact(self):
        for terms in ([], ["marker", "marker"], [" marker"]):
            with self.subTest(terms=terms):
                config = source_projection_config()
                config["public_projection"]["forbidden_terms"] = terms
                errors = project_config_validation_errors(config)
                self.assertTrue(
                    any("forbidden_terms" in error for error in errors),
                    errors,
                )

        invalid_mode = source_projection_config()
        invalid_mode["public_projection"] = {"mode": "mirror"}
        self.assertTrue(
            any(
                "mode 必须是 source 或 fixture" in error
                for error in project_config_validation_errors(invalid_mode)
            )
        )

        fixture_with_extra = source_projection_config()
        fixture_with_extra["public_projection"] = {
            "mode": "fixture",
            "engine_paths": ["Makefile"],
        }
        self.assertTrue(
            any(
                "包含未知字段：engine_paths" in error
                for error in project_config_validation_errors(
                    fixture_with_extra
                )
            )
        )

    def test_programs_reject_unknown_fields_at_every_object_level(self):
        program = program_record()
        document = programs_document(program)
        document["program"] = document.pop("programs")
        errors = program_validation_errors(document, program_source_map())
        self.assertIn(
            "data/programs.json 缺少字段：programs",
            errors,
        )
        self.assertIn(
            "data/programs.json 包含未知字段：program",
            errors,
        )

        document = programs_document(program_record())
        document["programs"][0]["field_evidnce"] = document["programs"][0].pop(
            "field_evidence"
        )
        errors = program_validation_errors(document, program_source_map())
        self.assertIn(
            "实体 990101 缺少字段：field_evidence",
            errors,
        )
        self.assertIn(
            "实体 990101 包含未知字段：field_evidnce",
            errors,
        )

        document = programs_document(program_record())
        subject = document["programs"][0]["exam_subjects"][0]
        subject["subject_name"] = subject.pop("name")
        errors = program_validation_errors(document, program_source_map())
        self.assertIn(
            "实体 990101 第 1 个核验项目 缺少字段：name",
            errors,
        )
        self.assertIn(
            "实体 990101 第 1 个核验项目 包含未知字段：subject_name",
            errors,
        )

        document = programs_document(program_record())
        reference = document["programs"][0]["field_evidence"]["identity"][0]
        reference["source"] = reference.pop("source_id")
        errors = program_validation_errors(document, program_source_map())
        self.assertIn(
            "实体 990101 的 identity 第 1 条证据 缺少字段：source_id",
            errors,
        )
        self.assertIn(
            "实体 990101 的 identity 第 1 条证据 包含未知字段：source",
            errors,
        )

    def test_source_rejects_unknown_field_with_jsonl_location(self):
        source = source_record()
        source["publshed_at"] = source.pop("published_at")

        errors = source_validation_errors([source])

        self.assertIn(
            "data/sources.jsonl 第 1 条 缺少字段：published_at",
            errors,
        )
        self.assertIn(
            "data/sources.jsonl 第 1 条 包含未知字段：publshed_at",
            errors,
        )

    def test_task_and_criterion_reject_unknown_fields_with_location(self):
        task = task_record()
        task["acceptance_criterion"] = task.pop("acceptance_criteria")
        errors = task_validation_errors([task], {})
        self.assertIn(
            "data/tasks.jsonl 第 1 条 缺少字段：acceptance_criteria",
            errors,
        )
        self.assertIn(
            "data/tasks.jsonl 第 1 条 包含未知字段：acceptance_criterion",
            errors,
        )

        task = task_record()
        criterion = task["acceptance_criteria"][0]
        criterion["passsed_at"] = criterion.pop("passed_at")
        errors = task_validation_errors([task], {})
        self.assertIn(
            "TASK-9001 第 1 个验收条件 缺少字段：passed_at",
            errors,
        )
        self.assertIn(
            "TASK-9001 第 1 个验收条件 包含未知字段：passsed_at",
            errors,
        )

    def test_study_log_rejects_unknown_field_with_jsonl_location(self):
        log = study_log_record()
        log["notes"] = log.pop("note")

        errors = study_log_validation_errors([log])

        self.assertIn(
            "data/study_logs.jsonl 第 1 条 缺少字段：note",
            errors,
        )
        self.assertIn(
            "data/study_logs.jsonl 第 1 条 包含未知字段：notes",
            errors,
        )


if __name__ == "__main__":
    unittest.main()
