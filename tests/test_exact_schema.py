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
        "code": "070101",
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
        "schema_version": 4,
        "admission_year": 2027,
        "institution_code": None,
        "institution_name": core.project_config()[
            "target_institution_working_name"
        ],
        "last_verified_at": program["verified_at"],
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
        "topic": "极限",
        "note": "",
        "created_at": current_timestamp(),
    }
    record.update(overrides)
    return record


class ExactSchemaTests(unittest.TestCase):
    def test_current_v4_records_match_exact_contracts(self):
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
            "实体 070101 缺少字段：field_evidence",
            errors,
        )
        self.assertIn(
            "实体 070101 包含未知字段：field_evidnce",
            errors,
        )

        document = programs_document(program_record())
        subject = document["programs"][0]["exam_subjects"][0]
        subject["subject_name"] = subject.pop("name")
        errors = program_validation_errors(document, program_source_map())
        self.assertIn(
            "实体 070101 第 1 个核验项目 缺少字段：name",
            errors,
        )
        self.assertIn(
            "实体 070101 第 1 个核验项目 包含未知字段：subject_name",
            errors,
        )

        document = programs_document(program_record())
        reference = document["programs"][0]["field_evidence"]["identity"][0]
        reference["source"] = reference.pop("source_id")
        errors = program_validation_errors(document, program_source_map())
        self.assertIn(
            "实体 070101 的 identity 第 1 条证据 缺少字段：source_id",
            errors,
        )
        self.assertIn(
            "实体 070101 的 identity 第 1 条证据 包含未知字段：source",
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
